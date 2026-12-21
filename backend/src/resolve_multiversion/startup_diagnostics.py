from __future__ import annotations

import ctypes
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .resolve_paths import ResolvePaths


STARTUP_DIAGNOSTIC_FILE = "startup-diagnostics.jsonl"
MAX_LOG_BYTES = 1_000_000
_WRITE_LOCK = threading.RLock()


def _runtime_root() -> Path:
    return Path(os.environ.get("RESOLVE_MV_RUNTIME_ROOT", ".resolve-mv")).expanduser().resolve()


def _resolve_processes() -> list[dict[str, object]]:
    if os.name != "nt":
        return []
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    command = (
        "Get-CimInstance Win32_Process -Filter \"name='Resolve.exe'\" "
        "| Select-Object ProcessId,ExecutablePath | ConvertTo-Json -Compress"
    )
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4,
            creationflags=creation_flags,
        )
        value = json.loads(result.stdout) if result.stdout.strip() else []
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return []
    rows = value if isinstance(value, list) else [value]
    return [
        {"pid": row.get("ProcessId"), "executable": row.get("ExecutablePath")}
        for row in rows
        if isinstance(row, dict)
    ]


def _listener_owners(port: int) -> dict[str, object]:
    if os.name != "nt":
        return {"status": "not_available", "owners": []}
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    command = (
        f"$connections=Get-NetTCPConnection -State Listen -LocalPort {port} -ErrorAction Stop;"
        "$connections | ForEach-Object {"
        "$process=Get-CimInstance Win32_Process -Filter \"ProcessId=$($_.OwningProcess)\" -ErrorAction SilentlyContinue;"
        "[pscustomobject]@{address=$_.LocalAddress;pid=$_.OwningProcess;name=$process.Name;"
        "executable=$process.ExecutablePath;parent_pid=$process.ParentProcessId}"
        "} | ConvertTo-Json -Compress"
    )
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4,
            creationflags=creation_flags,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"status": "probe_failed", "owners": [], "error": f"{type(exc).__name__}: {exc}"}
    if result.returncode != 0:
        error = result.stderr.strip().replace("\r", " ").replace("\n", " ")[:300]
        return {"status": "probe_failed", "owners": [], "error": error or f"exit_code={result.returncode}"}
    try:
        value = json.loads(result.stdout) if result.stdout.strip() else []
    except json.JSONDecodeError as exc:
        return {"status": "probe_failed", "owners": [], "error": f"JSONDecodeError: {exc}"}
    rows = value if isinstance(value, list) else [value]
    owners = [row for row in rows if isinstance(row, dict)]
    return {"status": "ok", "owners": owners}


def _file_sha256(path: Path | None) -> str | None:
    if path is None or not path.is_file():
        return None
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest().upper()


def _same_path(first: str | None, second: str | None) -> bool:
    if not first or not second:
        return False
    return os.path.normcase(os.path.abspath(first)) == os.path.normcase(os.path.abspath(second))


def _native_library_probe(lib_file: Path | None) -> dict[str, object]:
    if os.name != "nt" or lib_file is None:
        return {"status": "not_available"}
    try:
        library = ctypes.WinDLL(str(lib_file))
    except OSError as exc:
        return {"status": "load_failed", "error": str(exc)}
    try:
        port = ctypes.c_int.in_dll(library, "g_ScriptServerPort").value
    except (AttributeError, ValueError) as exc:
        return {"status": "loaded_port_unavailable", "error": str(exc)}
    if not 1 <= port <= 65535:
        return {"status": "loaded_invalid_port", "port": port}
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.settimeout(0.5)
        result = probe.connect_ex(("127.0.0.1", port))
    except OSError as exc:
        return {"status": "port_probe_failed", "port": port, "error": str(exc)}
    finally:
        probe.close()
    return {
        "status": "listening" if result == 0 else "not_listening",
        "port": port,
        "socket_error": result,
        "listener_probe": _listener_owners(port),
    }


def _rotate(path: Path) -> None:
    if not path.exists() or path.stat().st_size < MAX_LOG_BYTES:
        return
    archive = path.with_name(f"{path.stem}.1{path.suffix}")
    archive.unlink(missing_ok=True)
    path.replace(archive)


def record_fusionscript_initialization_failure(paths: ResolvePaths | None, error: BaseException) -> Path | None:
    """Persist a bounded, redacted native-extension failure record for support."""
    try:
        module_file = paths.module_file if paths else None
        lib_file = paths.lib_file if paths else None
        script_host_file = lib_file.with_name("fuscript.exe") if lib_file else None
        portable_python_home_value = os.environ.get("RESOLVE_MV_PORTABLE_PYTHON_HOME")
        portable_python_home = Path(portable_python_home_value) if portable_python_home_value else None
        python3_dll = portable_python_home / "python3.dll" if portable_python_home else None
        python311_dll = portable_python_home / "python311.dll" if portable_python_home else None
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "event": "fusionscript_initialization_failure",
            "error": {"type": type(error).__name__, "message": str(error)},
            "runtime": {
                "executable": sys.executable,
                "version": sys.version.replace("\n", " "),
                "bits": ctypes.sizeof(ctypes.c_void_p) * 8,
                "cwd": os.getcwd(),
                "isolated": bool(sys.flags.isolated),
                "ignore_environment": bool(sys.flags.ignore_environment),
                "no_user_site": bool(sys.flags.no_user_site),
                "path_entry_count": len([entry for entry in os.environ.get("PATH", "").split(os.pathsep) if entry]),
                "powershell_available": shutil.which("powershell.exe") is not None,
                "build_id": os.environ.get("RESOLVE_MV_BUILD_ID"),
                "python3home": {
                    "inherited": os.environ.get("RESOLVE_MV_PYTHON3HOME_INHERITED") == "1",
                    "effective": os.environ.get("PYTHON3HOME"),
                    "expected": portable_python_home_value,
                    "matches_expected": _same_path(os.environ.get("PYTHON3HOME"), portable_python_home_value),
                },
                "python3_dll": {
                    "file": str(python3_dll) if python3_dll else None,
                    "exists": bool(python3_dll and python3_dll.is_file()),
                    "sha256": _file_sha256(python3_dll),
                },
                "python311_dll": {
                    "file": str(python311_dll) if python311_dll else None,
                    "exists": bool(python311_dll and python311_dll.is_file()),
                    "sha256": _file_sha256(python311_dll),
                },
            },
            "resolve": {
                "module_file": str(module_file) if module_file else None,
                "library_file": str(lib_file) if lib_file else None,
                "library_size": lib_file.stat().st_size if lib_file and lib_file.is_file() else None,
                "library_sha256": _file_sha256(lib_file),
                "script_host_file": str(script_host_file) if script_host_file and script_host_file.is_file() else None,
                "script_host_sha256": _file_sha256(script_host_file),
                "dll_directory_in_path": bool(
                    lib_file
                    and any(
                        os.path.normcase(entry) == os.path.normcase(str(lib_file.parent))
                        for entry in os.environ.get("PATH", "").split(os.pathsep)
                        if entry
                    )
                ),
                "processes": _resolve_processes(),
                "native_probe": _native_library_probe(lib_file),
            },
        }
        path = _runtime_root() / "logs" / STARTUP_DIAGNOSTIC_FILE
        with _WRITE_LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            _rotate(path)
            with path.open("a", encoding="utf-8", newline="\n") as handle:
                json.dump(payload, handle, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
        return path
    except Exception:
        return None

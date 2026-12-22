from __future__ import annotations

import importlib.util
import json
import os
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType


_DLL_DIRECTORY_HANDLES: dict[str, object] = {}


@dataclass(frozen=True)
class ResolvePaths:
    module_file: Path | None
    api_dir: Path | None
    lib_file: Path | None

    @property
    def lib_dir(self) -> Path | None:
        if self.lib_file is None:
            return None
        return self.lib_file.parent


def _as_path(value: str | None) -> Path | None:
    return Path(value).expanduser() if value else None


def _prepend_path(directory: Path) -> None:
    """Make Resolve's sibling DLLs visible to extensions using legacy lookup."""
    resolved = str(directory.resolve())
    existing = os.environ.get("PATH", "")
    entries = [entry for entry in existing.split(os.pathsep) if entry]
    if any(os.path.normcase(entry) == os.path.normcase(resolved) for entry in entries):
        return
    os.environ["PATH"] = os.pathsep.join((resolved, *entries))


def _running_resolve_install_dirs() -> list[Path]:
    """Return install directories reported by running Resolve processes."""
    if os.name != "nt":
        return []
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        result = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Get-CimInstance Win32_Process -Filter \"name='Resolve.exe'\" "
                "| Select-Object -ExpandProperty ExecutablePath",
            ],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4,
            creationflags=creation_flags,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    directories: list[Path] = []
    seen: set[str] = set()
    for line in result.stdout.splitlines():
        executable = line.strip().strip('"')
        if not executable or Path(executable).name.casefold() != "resolve.exe":
            continue
        directory = Path(executable).parent
        key = os.path.normcase(str(directory.resolve(strict=False)))
        if key not in seen:
            seen.add(key)
            directories.append(directory)
    return directories


def _saved_resolve_install_dir() -> Path | None:
    appdata = os.environ.get("APPDATA") or str(Path.home())
    settings_file = Path(appdata) / "DreamX-Toolbox" / "settings.json"
    if not settings_file.is_file():
        return None
    try:
        data = json.loads(settings_file.read_text(encoding="utf-8"))
    except Exception:
        return None
    raw = str(data.get("resolve_install_dir") or "").strip() if isinstance(data, dict) else ""
    return Path(raw) if raw else None


def discover_resolve_paths() -> ResolvePaths:
    api_env = _as_path(os.environ.get("RESOLVE_SCRIPT_API"))
    lib_env = _as_path(os.environ.get("RESOLVE_SCRIPT_LIB"))
    install_env = _as_path(os.environ.get("RESOLVE_INSTALL_DIR"))
    saved_dir = _saved_resolve_install_dir()

    api_candidates = [
        api_env,
        Path(r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting\Modules"),
        Path(r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting\Modules"),
    ]
    module_file: Path | None = None
    api_dir: Path | None = None
    for candidate in api_candidates:
        if candidate is None:
            continue
        candidate_file = candidate if candidate.name == "DaVinciResolveScript.py" else candidate / "DaVinciResolveScript.py"
        if candidate_file.is_file():
            module_file = candidate_file
            api_dir = candidate_file.parent
            break

    lib_candidates = [
        lib_env,
        install_env,
        saved_dir,
        *_running_resolve_install_dirs(),
        Path(r"C:\Tools\DaVinci Resolve"),
        Path(r"D:\Davinci"),
        Path(r"C:\Program Files\Blackmagic Design\DaVinci Resolve\fusionscript.dll"),
        Path(r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting\Modules\fusionscript.dll"),
        Path(r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Support\Developer\Scripting\Modules\fusionscript.dll"),
    ]
    lib_file: Path | None = None
    for candidate in lib_candidates:
        if candidate is None:
            continue
        candidate_file = candidate if candidate.suffix.lower() == ".dll" else candidate / "fusionscript.dll"
        if candidate_file.is_file():
            lib_file = candidate_file
            break

    return ResolvePaths(module_file=module_file, api_dir=api_dir, lib_file=lib_file)


def load_resolve_module(paths: ResolvePaths | None = None) -> ModuleType:
    paths = paths or discover_resolve_paths()
    if paths.module_file is None:
        raise FileNotFoundError("未找到 DaVinciResolveScript.py")
    if paths.api_dir is not None and str(paths.api_dir) not in sys.path:
        sys.path.insert(0, str(paths.api_dir))
    if paths.lib_dir is not None:
        _prepend_path(paths.lib_dir)
        if str(paths.lib_dir) not in sys.path:
            sys.path.insert(0, str(paths.lib_dir))
        if os.name == "nt" and hasattr(os, "add_dll_directory"):
            # The directory is removed when this handle is closed or collected.
            # Keep it alive for every later call through the native extension.
            directory_key = os.path.normcase(str(paths.lib_dir.resolve()))
            if directory_key not in _DLL_DIRECTORY_HANDLES:
                _DLL_DIRECTORY_HANDLES[directory_key] = os.add_dll_directory(str(paths.lib_dir))
    if paths.lib_file is not None:
        # Discovery may have recovered from a stale environment variable. The
        # official wrapper must receive the exact file that was validated above.
        os.environ["RESOLVE_SCRIPT_LIB"] = str(paths.lib_file)

    spec = importlib.util.spec_from_file_location("DaVinciResolveScript", paths.module_file)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载模块: {paths.module_file}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        if sys.modules.get(spec.name) is module:
            sys.modules.pop(spec.name, None)
        python_runtime = f"Python {sys.version_info.major}.{sys.version_info.minor} {struct.calcsize('P') * 8}-bit"
        raise ImportError(
            "DaVinci Resolve scripting extension initialization failed; "
            f"runtime={python_runtime}, module={paths.module_file}, "
            f"library={paths.lib_file or 'default install location'}, "
            f"cause={type(exc).__name__}: {exc}"
        ) from exc
    # Resolve's wrapper replaces sys.modules[__name__] with the loaded DLL module.
    # Return that replacement so every caller receives the same scriptapp API.
    return sys.modules.get(spec.name, module)

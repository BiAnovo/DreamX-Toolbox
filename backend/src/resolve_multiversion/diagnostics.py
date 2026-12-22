from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .bridge import ResolveBridge
from .models import BridgeMode, InitializationStatus
from .resolve_paths import discover_resolve_paths
from .timeline_service import TimelineService


VERIFIED_RESOLVE_VERSION = "20.1.1.7"


def _running_resolve_processes() -> list[str]:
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
    return list(dict.fromkeys(line.strip() for line in result.stdout.splitlines() if line.strip()))


class DiagnosticsService:
    """Read-only initialization diagnostics for the current Resolve project."""

    def __init__(self, bridge: ResolveBridge) -> None:
        self.bridge = bridge
        self.timeline_service = TimelineService(bridge)
        self._status: InitializationStatus | None = None

    def _inspect(self) -> InitializationStatus:
        errors: list[str] = []
        warnings: list[str] = []
        details: dict[str, Any]
        paths = discover_resolve_paths()
        python_version = sys.version.replace("\n", " ")
        python_compatible = sys.version_info.major >= 3
        executable_candidates = [
            Path(os.environ["RESOLVE_INSTALL_DIR"]) / "Resolve.exe"
            if os.environ.get("RESOLVE_INSTALL_DIR")
            else None,
            paths.lib_file.parent / "Resolve.exe" if paths.lib_file else None,
            Path(r"D:\Davinci\Resolve.exe"),
            Path(r"C:\Program Files\Blackmagic Design\DaVinci Resolve\Resolve.exe"),
        ]
        resolve_executable = next(
            (str(candidate.resolve()) for candidate in executable_candidates if candidate and candidate.is_file()),
            None,
        )
        resolve_processes = _running_resolve_processes()
        # The Windows package launches the bundled Python interpreter with
        # ``-m`` rather than a frozen PyInstaller executable. The portable
        # home/build markers are therefore the authoritative package signal.
        packaged_runtime = bool(
            getattr(sys, "frozen", False)
            or os.environ.get("RESOLVE_MV_PORTABLE_PYTHON_HOME")
            or os.environ.get("RESOLVE_MV_BUILD_ID")
        )
        environment_details = {
            "runtime_kind": "embedded" if packaged_runtime else "development",
            "python_executable": sys.executable,
            "python_version": python_version,
            "python_compatible": python_compatible,
            "RESOLVE_SCRIPT_API": os.environ.get("RESOLVE_SCRIPT_API"),
            "RESOLVE_SCRIPT_LIB": os.environ.get("RESOLVE_SCRIPT_LIB"),
            "api_dir": str(paths.api_dir.resolve()) if paths.api_dir else None,
            "module_file": str(paths.module_file.resolve()) if paths.module_file else None,
            "module_exists": bool(paths.module_file and paths.module_file.is_file()),
            "lib_file": str(paths.lib_file.resolve()) if paths.lib_file else None,
            "library_exists": bool(paths.lib_file and paths.lib_file.is_file()),
            "resolve_executable": resolve_executable,
            "process_detected": bool(resolve_processes),
            "resolve_processes": resolve_processes,
        }
        try:
            details = dict(self.bridge.runtime_diagnostics())
        except Exception as exc:
            details = {}
            warnings.append(f"failed to read adapter diagnostics: {exc}")
        details["environment"] = environment_details
        try:
            context = self.bridge.get_context()
        except Exception as exc:
            mode = BridgeMode.RESOLVE
            status = InitializationStatus(
                ready=False,
                connected=False,
                mode=mode,
                details=details,
                errors=[f"failed to read Resolve context: {exc}"],
                warnings=warnings,
            )
            self._status = status
            return status
        errors.extend(context.errors)
        warnings.extend(context.warnings)
        if context.mode == BridgeMode.MOCK:
            inventory = self.timeline_service.list(include_internal=True)
            errors.extend(error for error in inventory.errors if error not in errors)
            warnings.extend(warning for warning in inventory.warnings if warning not in warnings)
            timeline_count = len(inventory.timelines)
        else:
            try:
                timeline_count = self.bridge.timeline_count()
            except Exception as exc:
                timeline_count = 0
                errors.append(f"failed to read timeline count: {exc}")
        if not context.connected and "Resolve is not connected" not in errors:
            errors.append("Resolve is not connected")
        if context.connected and not context.project_id:
            errors.append("the current project has no stable ID")
        if context.connected and not context.timeline_id:
            errors.append("there is no active timeline with a stable ID")
        preset_names = ("1_有字幕", "2_无字幕", "新纯净带SRT")
        preset_readiness = {name: bool(context.presets.get(name)) for name in preset_names}
        details["preset_readiness"] = preset_readiness
        details["monitoring_supported"] = context.monitoring_supported
        details["module_loaded"] = context.connected and context.mode == BridgeMode.RESOLVE
        details["library_loaded"] = context.connected and context.mode == BridgeMode.RESOLVE
        if context.mode == BridgeMode.RESOLVE:
            if not python_compatible:
                errors.append("real Resolve delivery requires Python 3.x (Python 2 is not supported)")
            if not environment_details["module_exists"]:
                errors.append("DaVinciResolveScript.py was not found")
            if not environment_details["library_exists"]:
                errors.append("fusionscript library was not found")
        resolve_version_raw = details.get("resolve_version")
        resolve_version = str(resolve_version_raw) if resolve_version_raw else None
        if context.mode == BridgeMode.RESOLVE and resolve_version and resolve_version != VERIFIED_RESOLVE_VERSION:
            warnings.append(
                f"Resolve {resolve_version} is not the verified {VERIFIED_RESOLVE_VERSION}; required capabilities remain gated"
            )
        capabilities = {
            "stable_project_id": bool(context.project_id),
            "stable_timeline_ids": bool(context.timeline_id and timeline_count),
            "timeline_inventory": timeline_count > 0,
            "timeline_activation": bool(context.timeline_id and timeline_count),
            "monitoring_control": context.monitoring_supported,
            "render_presets": all(preset_readiness.values()),
            "python_runtime": python_compatible,
            "scripting_module": bool(environment_details["module_exists"]),
            "scripting_library": bool(environment_details["library_exists"]),
        }
        status = InitializationStatus(
            ready=context.mode == BridgeMode.RESOLVE and context.connected and not errors,
            simulation_ready=context.mode == BridgeMode.MOCK and context.connected and not errors,
            connected=context.connected,
            mode=context.mode,
            resolve_version=resolve_version,
            python_version=python_version,
            python_compatible=python_compatible,
            project=context.project,
            project_id=context.project_id,
            timeline_count=timeline_count,
            capabilities=capabilities,
            details=details,
            errors=errors,
            warnings=warnings,
        )
        self._status = status
        return status

    def get(self) -> InitializationStatus:
        status = self._status or self._inspect()
        return status.model_copy(deep=True)

    def refresh(self, bridge_factory: Callable[[], ResolveBridge]) -> InitializationStatus:
        """Reconnect and inspect. The caller must hold the process-wide Resolve guard."""
        bridge = bridge_factory()
        self.bridge = bridge
        self.timeline_service = TimelineService(bridge)
        self._status = None
        return self._inspect().model_copy(deep=True)

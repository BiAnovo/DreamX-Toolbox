from __future__ import annotations

import copy
import os
import re
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from ..edit_page_controls import (
    EditPageControlError,
    EditPageMonitoringController,
    targets_from_mapping,
)
from ..models import BridgeMode, BridgeSnapshot, ResolveContext
from ..models import TimelineSummary, TrackInfo
from ..resolve_paths import _running_resolve_install_dirs, discover_resolve_paths, load_resolve_module
from ..startup_diagnostics import record_fusionscript_initialization_failure
from ..render_contract import (
    RenderContractError,
    render_job_id,
    render_job_snapshot,
    require_bool,
    validate_render_jobs,
    wait_for_render,
)
from .base import RenderRequest, ResolveBridge, ResolveBridgeError


RENDER_TIMEOUT_SECONDS = 24 * 60 * 60
RENDER_POLL_INTERVAL_SECONDS = 0.25
RENDER_STOP_TIMEOUT_SECONDS = 30.0
TASK_TIMELINE_BIN_NAME = "~Temp"
TIMELINE_ACTIVATION_READBACK_ATTEMPTS = 10
TIMELINE_ACTIVATION_READBACK_DELAY_SECONDS = 0.05
TRACK_ENABLEMENT_READBACK_ATTEMPTS = 30
TRACK_ENABLEMENT_READBACK_DELAY_SECONDS = 0.1
LEGACY_TASK_TIMELINE_BIN_NAME = "__RVM_TASK_TIMELINES__"


_SAFE_PROBE_CACHE: dict[tuple[str, str], tuple[bool, str]] = {}


def clear_fusionscript_probe_cache() -> None:
    _SAFE_PROBE_CACHE.clear()


def _probe_fusionscript_in_subprocess(lib_file: Path, api_dir: Path | None) -> tuple[bool, str]:
    """Probe loading fusionscript.dll in an isolated child process so an ABI mismatch
    between the current Python and Resolve's loaded Python never crashes the server."""
    key = (os.path.normcase(os.path.abspath(sys.executable)), os.path.normcase(str(lib_file)))
    cached = _SAFE_PROBE_CACHE.get(key)
    if cached is not None:
        return cached
    if os.name != "nt":
        _SAFE_PROBE_CACHE[key] = (True, "")
        return True, ""

    env = os.environ.copy()
    env["RESOLVE_SCRIPT_LIB"] = str(lib_file)
    if api_dir is not None:
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{api_dir}{os.pathsep}{existing_pp}" if existing_pp else str(api_dir)
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    code = (
        "import DaVinciResolveScript as d; "
        "r = d.scriptapp('Resolve'); "
        "print('OK' if r is not None else 'NONE')"
    )
    try:
        result = subprocess.run(
            [sys.executable, "-u", "-c", code],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=6,
            creationflags=creation_flags,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"探测脚本模块超时或失败：{exc}"

    if result.returncode == 0:
        _SAFE_PROBE_CACHE[key] = (True, "")
        return True, ""

    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    err_detail = (result.stderr or result.stdout or f"exit_code={result.returncode}").strip()
    msg = (
        f"当前 Python {py_ver} 与运行中的 DaVinci Resolve 脚本运行时不兼容（exit={result.returncode}）。"
        "请在「环境与设置」中切换匹配 Resolve 的 Python 3.x 运行时后重启。"
    )
    if err_detail and len(err_detail) < 220:
        msg = f"{msg} ({err_detail})"
    _SAFE_PROBE_CACHE[key] = (False, msg)
    return False, msg


class DaVinciResolveBridge(ResolveBridge):
    """Thin adapter; every unverified Resolve call remains isolated here."""

    def __init__(
        self,
        *,
        render_timeout_seconds: float = RENDER_TIMEOUT_SECONDS,
        render_poll_interval_seconds: float = RENDER_POLL_INTERVAL_SECONDS,
        render_stop_timeout_seconds: float = RENDER_STOP_TIMEOUT_SECONDS,
        monitoring_controller: EditPageMonitoringController | None = None,
    ) -> None:
        if render_timeout_seconds <= 0 or render_poll_interval_seconds <= 0 or render_stop_timeout_seconds < 0:
            raise ResolveBridgeError("渲染 timeout/poll interval/stop timeout 配置无效")
        self._render_timeout_seconds = render_timeout_seconds
        self._render_poll_interval_seconds = render_poll_interval_seconds
        self._render_stop_timeout_seconds = render_stop_timeout_seconds
        if monitoring_controller is not None:
            self._monitoring_controller = monitoring_controller
        elif os.name == "nt":
            try:
                self._monitoring_controller = EditPageMonitoringController()
            except (EditPageControlError, OSError):
                self._monitoring_controller = None
        else:
            self._monitoring_controller = None
        self._resolve = self._connect()
        self._timeline_object_cache: dict[str, tuple[Any, str, int]] = {}
        self._timeline_object_cache_project_id: str | None = None

    @staticmethod
    def _connect():
        if os.name == "nt" and not _running_resolve_install_dirs():
            raise ResolveBridgeError("无法连接 DaVinci Resolve，请确认 DaVinci Resolve 正在运行。")
        paths = discover_resolve_paths()
        if paths.lib_file is not None:
            ok, probe_err = _probe_fusionscript_in_subprocess(paths.lib_file, paths.api_dir)
            if not ok:
                raise ResolveBridgeError(probe_err)
        try:
            module = load_resolve_module(paths)
        except Exception as exc:
            if "fusionscript" in str(exc).casefold():
                record_fusionscript_initialization_failure(paths, exc)
            raise ResolveBridgeError(
                "无法加载 DaVinciResolveScript 或 fusionscript.dll。请设置 RESOLVE_SCRIPT_API/RESOLVE_SCRIPT_LIB，"
                f"并确认 Resolve 正在运行。详细信息：{exc}"
            ) from exc
        try:
            scriptapp = module.scriptapp
        except AttributeError as exc:
            raise ResolveBridgeError("DaVinciResolveScript 已加载，但未暴露 scriptapp。请确认 fusionscript 运行时与 Python 版本兼容。") from exc
        try:
            resolve = scriptapp("Resolve")
        except Exception as exc:
            raise ResolveBridgeError(f"连接 DaVinci Resolve 失败: {exc}") from exc
        if resolve is None:
            raise ResolveBridgeError("无法连接 DaVinci Resolve，请确认 Resolve 正在运行。")
        return resolve

    def get_context(self) -> ResolveContext:
        project_manager = self._resolve.GetProjectManager()
        project = project_manager.GetCurrentProject() if project_manager else None
        timeline = project.GetCurrentTimeline() if project else None
        if project is None or timeline is None:
            return ResolveContext(connected=True, mode=BridgeMode.RESOLVE)

        tracks: list[TrackInfo] = []
        for kind in ("video", "audio", "subtitle"):
            count = self._safe_call(timeline, "GetTrackCount", kind, default=0) or 0
            for index in range(1, int(count) + 1):
                name = self._safe_call(timeline, "GetTrackName", kind, index, default="") or ""
                enabled = self._safe_call(timeline, "GetIsTrackEnabled", kind, index, default=True)
                tracks.append(TrackInfo(kind=kind, index=index, name=str(name), enabled=bool(enabled)))

        frame_rate = self._read_frame_rate(timeline, project)
        start_frame = self._read_int(timeline, "GetStartFrame")
        end_frame = self._read_int(timeline, "GetEndFrame")
        preset_names = self._safe_call(project, "GetRenderPresetList", default=[]) or []
        presets = {str(name): True for name in preset_names}
        return ResolveContext(
            connected=True,
            mode=BridgeMode.RESOLVE,
            project=str(self._safe_call(project, "GetName", default="") or ""),
            project_id=str(self._safe_call(project, "GetUniqueId", default="") or "") or None,
            timeline=str(self._safe_call(timeline, "GetName", default="") or ""),
            timeline_id=str(self._safe_call(timeline, "GetUniqueId", default="") or "") or None,
            frame_rate=frame_rate,
            start_frame=start_frame,
            end_frame=end_frame,
            tracks=tracks,
            presets=presets,
            monitoring_supported=self._monitoring_ui_available(),
        )

    def _current_project(self):
        try:
            project_manager = self._resolve.GetProjectManager()
            project = project_manager.GetCurrentProject() if project_manager else None
        except Exception as exc:
            raise ResolveBridgeError(f"读取当前工程失败: {exc}") from exc
        if project is None:
            raise ResolveBridgeError("当前没有打开工程")
        return project

    def list_timelines(self) -> tuple[TimelineSummary, ...]:
        project = self._current_project()
        project_id = str(self._required_call(project, "GetUniqueId") or "")
        if not project_id:
            raise ResolveBridgeError("当前工程没有唯一 ID，拒绝列出时间线")
        current = self._required_call(project, "GetCurrentTimeline")
        current_id = (
            str(self._required_call(current, "GetUniqueId") or "")
            if current is not None
            else ""
        )
        raw_count = self._required_call(project, "GetTimelineCount")
        if type(raw_count) is not int or raw_count < 0:
            raise ResolveBridgeError(f"工程时间线数量无效: {raw_count!r}")
        inventory = [] if raw_count == 0 else self._timeline_inventory(project, raw_count)
        self._timeline_object_cache_project_id = project_id
        self._timeline_object_cache = {
            timeline_id: (timeline, name, index)
            for index, (timeline, name, timeline_id) in enumerate(inventory, 1)
        }
        active_tracks = self._read_inventory_track_states(project, project_id, current_id, inventory)
        summaries: list[TimelineSummary] = []
        for index, (timeline, name, timeline_id) in enumerate(inventory, 1):
            start_frame = self._read_int(timeline, "GetStartFrame")
            end_frame = self._read_int(timeline, "GetEndFrame")
            timeline_errors: list[str] = []
            try:
                io_marks = self._read_timeline_io_marks(timeline, start_frame, end_frame)
            except ResolveBridgeError as exc:
                # A stale/out-of-range Resolve mark makes this timeline unsafe to
                # render, but it must not erase the entire project inventory.
                io_marks = {"video": {}, "audio": {}}
                timeline_errors.append(f"failed to read timeline I/O marks: {exc}")
            tracks = active_tracks[timeline_id]
            summaries.append(TimelineSummary(
                project_id=project_id,
                timeline_id=timeline_id,
                name=name,
                index=index,
                is_current=timeline_id == current_id,
                is_internal=name.startswith("__RVM"),
                frame_rate=self._read_frame_rate(timeline, project),
                start_frame=start_frame,
                end_frame=end_frame,
                io_marks=io_marks,
                tracks=tracks,
                errors=timeline_errors,
            ))
        return tuple(summaries)

    def list_timeline_metadata(self) -> tuple[TimelineSummary, ...]:
        """Build the startup inventory without activating every timeline.

        Resolve exposes timeline objects by index, so names, IDs, track layout,
        frame bounds, and marks can be read directly from each object. Track
        enablement is refreshed authoritatively later by ``inspect_timelines``
        for the timelines the operator actually exports.
        """
        project = self._current_project()
        project_id = str(self._required_call(project, "GetUniqueId") or "")
        if not project_id:
            raise ResolveBridgeError("当前工程没有唯一 ID，拒绝列出时间线")
        current = self._required_call(project, "GetCurrentTimeline")
        current_id = str(self._required_call(current, "GetUniqueId") or "") if current is not None else ""
        raw_count = self._required_call(project, "GetTimelineCount")
        if type(raw_count) is not int or raw_count < 0:
            raise ResolveBridgeError(f"工程时间线数量无效: {raw_count!r}")
        inventory = [] if raw_count == 0 else self._timeline_inventory(project, raw_count)
        self._timeline_object_cache_project_id = project_id
        self._timeline_object_cache = {
            timeline_id: (timeline, name, index)
            for index, (timeline, name, timeline_id) in enumerate(inventory, 1)
        }
        summaries: list[TimelineSummary] = []
        for index, (timeline, name, timeline_id) in enumerate(inventory, 1):
            start_frame = self._read_int(timeline, "GetStartFrame")
            end_frame = self._read_int(timeline, "GetEndFrame")
            timeline_errors: list[str] = []
            try:
                io_marks = self._read_timeline_io_marks(timeline, start_frame, end_frame)
            except ResolveBridgeError as exc:
                io_marks = {"video": {}, "audio": {}}
                timeline_errors.append(f"failed to read timeline I/O marks: {exc}")
            # Direct object reads do not change Resolve's current timeline.
            tracks = self._read_track_states(timeline)
            summaries.append(TimelineSummary(
                project_id=project_id,
                timeline_id=timeline_id,
                name=name,
                index=index,
                is_current=timeline_id == current_id,
                is_internal=name.startswith("__RVM"),
                frame_rate=self._read_frame_rate(timeline, project),
                start_frame=start_frame,
                end_frame=end_frame,
                io_marks=io_marks,
                tracks=tracks,
                errors=timeline_errors,
            ))
        return tuple(summaries)

    def timeline_count(self) -> int:
        project = self._current_project()
        raw_count = self._required_call(project, "GetTimelineCount")
        if type(raw_count) is not int or raw_count < 0:
            raise ResolveBridgeError(f"invalid project timeline count: {raw_count!r}")
        return raw_count

    def inspect_timelines(
        self,
        project_id: str,
        timeline_ids: tuple[str, ...],
    ) -> tuple[TimelineSummary, ...]:
        snapshot = self.snapshot_navigation_state()
        summaries: list[TimelineSummary] = []
        try:
            for timeline_id in timeline_ids:
                activated = self.activate_timeline(project_id, timeline_id)
                project = self._current_project()
                timeline = self._required_call(project, "GetCurrentTimeline")
                observed_tracks: list[TrackInfo] = []
                for attempt in range(3):
                    observed_tracks = self._read_track_states(timeline)
                    if attempt < 2:
                        time.sleep(0.05)
                start_frame = self._read_int(timeline, "GetStartFrame")
                end_frame = self._read_int(timeline, "GetEndFrame")
                timeline_errors: list[str] = []
                try:
                    io_marks = self._read_timeline_io_marks(timeline, start_frame, end_frame)
                except ResolveBridgeError as exc:
                    io_marks = {"video": {}, "audio": {}}
                    timeline_errors.append(f"failed to read timeline I/O marks: {exc}")
                summaries.append(activated.model_copy(update={
                    "frame_rate": self._read_frame_rate(timeline, project),
                    "start_frame": start_frame,
                    "end_frame": end_frame,
                    "io_marks": io_marks,
                    "tracks": observed_tracks,
                    "errors": timeline_errors,
                }, deep=True))
        finally:
            self.restore_navigation_state(snapshot, expected_current_project_id=project_id)
        return tuple(summaries)

    def _read_inventory_track_states(
        self,
        project: Any,
        project_id: str,
        original_timeline_id: str,
        inventory: list[tuple[Any, str, str]],
    ) -> dict[str, list[TrackInfo]]:
        """Read enablement through the same activated-timeline path as execution."""
        states: dict[str, list[TrackInfo]] = {}
        try:
            for timeline, _name, timeline_id in inventory:
                if not self._required_bool_call(project, "SetCurrentTimeline", timeline):
                    raise ResolveBridgeError(f"无法激活时间线 ID: {timeline_id}")
                self._wait_for_current_timeline_id(
                    timeline_id,
                    "inspect timeline tracks",
                    project_id,
                )
                active = self._required_call(project, "GetCurrentTimeline")
                active_id = str(self._required_call(active, "GetUniqueId") or "")
                if active_id != timeline_id:
                    raise ResolveBridgeError(
                        f"时间线激活后稳定 ID 读回不一致: expected={timeline_id!r}, observed={active_id!r}"
                    )
                observed_tracks: list[TrackInfo] = []
                for attempt in range(3):
                    observed_tracks = self._read_track_states(active)
                    if attempt < 2:
                        time.sleep(0.05)
                states[timeline_id] = observed_tracks
        finally:
            if original_timeline_id:
                original = next((entry[0] for entry in inventory if entry[2] == original_timeline_id), None)
                if original is not None:
                    if not self._required_bool_call(project, "SetCurrentTimeline", original):
                        raise ResolveBridgeError("恢复清单扫描前的当前时间线失败")
                    self._wait_for_current_timeline_id(
                        original_timeline_id,
                        "restore timeline inventory scan",
                        project_id,
                    )
                    restored = self._required_call(project, "GetCurrentTimeline")
                    restored_id = str(self._required_call(restored, "GetUniqueId") or "")
                    if restored_id != original_timeline_id:
                        raise ResolveBridgeError("清单扫描后当前时间线恢复读回不一致")
        return states

    def get_timeline_context(self, project_id: str, timeline_id: str) -> ResolveContext:
        """Read a timeline after activation, filtering Resolve's stale first read."""
        self.activate_timeline(project_id, timeline_id)
        last: ResolveContext | None = None
        for attempt in range(3):
            context = self.get_context()
            if context.project_id != project_id or context.timeline_id != timeline_id:
                if attempt < 2:
                    time.sleep(0.05)
                continue
            last = context
            if attempt < 2:
                time.sleep(0.05)
        if last is None:
            raise ResolveBridgeError("时间线激活后上下文读回不一致")
        return last

    @classmethod
    def _read_track_states(cls, timeline: Any) -> list[TrackInfo]:
        tracks: list[TrackInfo] = []
        for kind in ("video", "audio", "subtitle"):
            count = int(cls._required_call(timeline, "GetTrackCount", kind) or 0)
            for track_index in range(1, count + 1):
                track_name = str(cls._required_call(timeline, "GetTrackName", kind, track_index) or "")
                enabled = cls._required_bool_call(timeline, "GetIsTrackEnabled", kind, track_index)
                tracks.append(TrackInfo(kind=kind, index=track_index, name=track_name, enabled=enabled))
        return tracks

    def activate_timeline(self, project_id: str, timeline_id: str) -> TimelineSummary:
        if not project_id or not timeline_id:
            raise ResolveBridgeError("工程 ID 和时间线 ID 不能为空")
        project = self._current_project()
        observed_project_id = str(self._required_call(project, "GetUniqueId") or "")
        if not observed_project_id or observed_project_id != project_id:
            raise ResolveBridgeError(
                "当前工程 ID 与请求不一致，拒绝切换时间线: "
                f"expected={project_id!r}, observed={observed_project_id!r}"
            )
        target_entry = (
            getattr(self, "_timeline_object_cache", {}).get(timeline_id)
            if getattr(self, "_timeline_object_cache_project_id", None) == project_id
            else None
        )
        if target_entry is None:
            # Compatibility for write-only callers that did not load the
            # workbench inventory first. Export/preflight always has the cache.
            inventory = self._timeline_inventory(project)
            target_entry = next(
                ((timeline, name, index) for index, (timeline, name, found_id) in enumerate(inventory, 1) if found_id == timeline_id),
                None,
            )
        if target_entry is None:
            raise ResolveBridgeError(f"找不到时间线稳定 ID: {timeline_id}")
        target, name, index = target_entry
        current = self._required_call(project, "GetCurrentTimeline")
        current_id = str(self._required_call(current, "GetUniqueId") or "") if current is not None else ""
        if current_id != timeline_id and not self._required_bool_call(project, "SetCurrentTimeline", target):
            raise ResolveBridgeError(f"无法激活时间线 ID: {timeline_id}")
        self._wait_for_current_timeline_id(
            timeline_id,
            "activate timeline",
            project_id,
        )
        observed_project = self._current_project()
        readback_project_id = str(self._required_call(observed_project, "GetUniqueId") or "")
        readback = self._required_call(observed_project, "GetCurrentTimeline")
        readback_timeline_id = (
            str(self._required_call(readback, "GetUniqueId") or "")
            if readback is not None
            else ""
        )
        if readback_project_id != project_id or readback_timeline_id != timeline_id:
            raise ResolveBridgeError(
                "时间线激活后稳定 ID 读回不一致: "
                f"project={readback_project_id!r}, timeline={readback_timeline_id!r}"
            )
        return TimelineSummary(
            project_id=project_id,
            timeline_id=timeline_id,
            name=name,
            index=index,
            is_current=True,
            is_internal=name.startswith("__RVM"),
            frame_rate=self._read_frame_rate(readback, observed_project),
            start_frame=self._read_int(readback, "GetStartFrame"),
            end_frame=self._read_int(readback, "GetEndFrame"),
        )

    def runtime_diagnostics(self) -> Mapping[str, object]:
        raw_version = self._safe_call(self._resolve, "GetVersionString", default=None)
        if raw_version is None:
            raw_version = self._safe_call(self._resolve, "GetVersion", default=None)
        if isinstance(raw_version, (list, tuple)):
            version = ".".join(str(part) for part in raw_version)
        else:
            version = str(raw_version or "") or None
        return {
            "adapter": "resolve",
            "resolve_version": version,
            "current_page": self._safe_call(self._resolve, "GetCurrentPage", default=None),
            "monitoring_ui_available": self._monitoring_ui_available(),
        }

    def _monitoring_ui_available(self) -> bool:
        if os.name != "nt":
            return False
        try:
            controller = getattr(self, "_monitoring_controller", None)
            if controller is None:
                return False
            controller.backend.find_resolve_window()
        except (EditPageControlError, OSError):
            return False
        return True

    def _ensure_edit_page(self) -> None:
        self._ensure_page("edit", "切回 Edit 页")

    def _ensure_deliver_page(self) -> None:
        page = str(self._safe_call(self._resolve, "GetCurrentPage", default="") or "").lower()
        # Some narrow script adapters expose render settings but not page
        # navigation. The subsequent settings read remains the hard gate.
        if not page:
            return
        self._ensure_page("deliver", "切换到 Deliver 页")

    def _ensure_page(self, target_page: str, action: str) -> None:
        page = str(self._safe_call(self._resolve, "GetCurrentPage", default="") or "").lower()
        if page == target_page:
            time.sleep(0.75)
            return
        opener = getattr(self._resolve, "OpenPage", None)
        if not callable(opener):
            raise ResolveBridgeError(
                f"{action}需要切换页面，当前页面为 {page or 'unknown'} 且 Resolve 未暴露 OpenPage"
            )
        try:
            result = opener(target_page)
        except Exception as exc:
            raise ResolveBridgeError(f"{action}失败: {exc}") from exc
        if result is False:
            raise ResolveBridgeError(f"{action}失败: OpenPage 返回 False")
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            current = str(self._safe_call(self._resolve, "GetCurrentPage", default="") or "").lower()
            if current == target_page:
                time.sleep(0.75)
                return
            time.sleep(0.05)
        current = str(self._safe_call(self._resolve, "GetCurrentPage", default="") or "").lower()
        raise ResolveBridgeError(f"{action}后读回页面仍为: {current or 'unknown'}")

    def workflow_preflight_errors(self, versions: tuple[str, ...]) -> tuple[str, ...]:
        if not versions:
            return ()
        if versions == ("5_SRT",):
            return ("真实 Resolve 的 5_SRT 必须复用同任务纯净版 sidecar，拒绝单独运行",)
        # Operator visual acceptance established the actual subtitle result:
        # V2 -> 1_有字幕 and V3 -> 2_无字幕. Keep this in JobManager's
        # explicit preset contract; do not infer behavior from preset names.
        return ()

    @staticmethod
    def _safe_call(target, method: str, *args, default=None):
        try:
            function = getattr(target, method)
        except AttributeError:
            return default
        try:
            return function(*args)
        except Exception:
            return default

    @classmethod
    def _read_int(cls, target, method: str) -> int | None:
        value = cls._safe_call(target, method)
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    @classmethod
    def _read_frame_rate(cls, timeline, project) -> float | None:
        for target in (timeline, project):
            value = cls._safe_call(target, "GetSetting", "timelineFrameRate")
            if value is None:
                continue
            try:
                return float(value)
            except (TypeError, ValueError):
                continue
        return None

    def _current_project_timeline(self):
        try:
            project_manager = self._resolve.GetProjectManager()
            project = project_manager.GetCurrentProject() if project_manager else None
            timeline = project.GetCurrentTimeline() if project else None
        except Exception as exc:
            raise ResolveBridgeError(f"读取当前工程和时间线失败: {exc}") from exc
        if project is None:
            raise ResolveBridgeError("当前没有打开工程")
        if timeline is None:
            raise ResolveBridgeError("当前没有打开时间线")
        return project, timeline

    def _assert_timeline_id(
        self,
        timeline: Any,
        expected_timeline_id: str | None,
        operation: str,
        project: Any | None = None,
        expected_project_id: str | None = None,
    ) -> str:
        if expected_project_id is not None:
            if project is None:
                raise ResolveBridgeError(f"无法读取当前工程，拒绝{operation}")
            actual_project_id = str(self._required_call(project, "GetUniqueId") or "")
            if not actual_project_id:
                raise ResolveBridgeError(f"当前工程没有唯一 ID，拒绝{operation}")
            if actual_project_id != expected_project_id:
                raise ResolveBridgeError(
                    f"当前工程 ID 与任务钉死工程不一致，拒绝{operation}: "
                    f"expected={expected_project_id!r}, observed={actual_project_id!r}"
                )

        if expected_timeline_id is None:
            return str(self._safe_call(timeline, "GetUniqueId", default="") or "")
        actual_timeline_id = str(self._required_call(timeline, "GetUniqueId") or "")
        if not actual_timeline_id:
            raise ResolveBridgeError(f"当前时间线没有唯一 ID，拒绝{operation}")
        if expected_timeline_id is not None and actual_timeline_id != expected_timeline_id:
            raise ResolveBridgeError(
                f"当前时间线 ID 与任务钉死时间线不一致，拒绝{operation}: "
                f"expected={expected_timeline_id!r}, observed={actual_timeline_id!r}"
            )
        return actual_timeline_id

    def _assert_current_timeline_id(
        self,
        expected_timeline_id: str | None,
        operation: str,
        expected_project_id: str | None = None,
    ) -> str:
        project, timeline = self._current_project_timeline()
        return self._assert_timeline_id(
            timeline,
            expected_timeline_id,
            operation,
            project,
            expected_project_id,
        )

    def _wait_for_current_timeline_id(
        self,
        expected_timeline_id: str,
        operation: str,
        expected_project_id: str,
    ) -> str:
        """Wait for Resolve's current-timeline proxy to settle after a switch.

        Resolve can return the previous timeline object for a short period after
        SetCurrentTimeline() reports success. Treating that transient proxy as a
        real identity change makes the batch fail before any work can start.
        The operation remains fail-closed: only the exact stable ID is accepted.
        """
        observed_project_id = ""
        observed_timeline_id = ""
        for attempt in range(TIMELINE_ACTIVATION_READBACK_ATTEMPTS):
            observed_project = self._current_project()
            observed_project_id = str(self._required_call(observed_project, "GetUniqueId") or "")
            current = self._required_call(observed_project, "GetCurrentTimeline")
            observed_timeline_id = (
                str(self._required_call(current, "GetUniqueId") or "")
                if current is not None
                else ""
            )
            if observed_project_id == expected_project_id and observed_timeline_id == expected_timeline_id:
                return observed_timeline_id
            if attempt + 1 < TIMELINE_ACTIVATION_READBACK_ATTEMPTS:
                time.sleep(TIMELINE_ACTIVATION_READBACK_DELAY_SECONDS)
        raise ResolveBridgeError(
            "时间线激活后稳定 ID 读回不一致: "
            f"project={observed_project_id!r}, timeline={observed_timeline_id!r}"
        )

    def _set_track_enable_verified(
        self,
        timeline: Any,
        kind: str,
        index: int,
        enabled: bool,
        operation: str,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        """Set one track state and verify it through a fresh Resolve proxy.

        Resolve can keep returning a stale timeline proxy immediately after a
        ``SetTrackEnable`` call on a duplicated task timeline. The write may
        succeed while readback still reports the previous state. Write once on
        the original proxy, retry once on the exact live timeline object, then
        poll without rewriting so Resolve has time to commit the state.
        """
        observed: Any = None
        changed: Any = None
        target = timeline
        if not isinstance(getattr(self, "_timeline_object_cache", None), dict):
            self._timeline_object_cache = {}
        for attempt in range(TRACK_ENABLEMENT_READBACK_ATTEMPTS):
            if attempt == 1:
                project = self._current_project()
                # Resolve may keep returning the same stale current-timeline
                # proxy after SetTrackEnable. Reacquire the object by its
                # stable timeline index and force activation before retrying.
                # The index is only a lookup aid; identity is still checked
                # below and the operation remains fail-closed.
                fresh = None
                if expected_timeline_id:
                    cache_project_id = getattr(self, "_timeline_object_cache_project_id", None)
                    cache = getattr(self, "_timeline_object_cache", {})
                    entry = cache.get(expected_timeline_id) if cache_project_id == expected_project_id else None
                    candidate = None
                    if entry is not None:
                        candidate = self._required_call(project, "GetTimelineByIndex", int(entry[2]))
                    else:
                        # Task timelines are created after startup inventory
                        # and therefore are not present in the object cache.
                        # Resolve can keep returning a stale current proxy;
                        # locate the exact task object in the live inventory.
                        raw_count = self._required_call(project, "GetTimelineCount")
                        if type(raw_count) is int and raw_count > 0:
                            for timeline_index in range(1, raw_count + 1):
                                candidate_probe = self._required_call(
                                    project, "GetTimelineByIndex", timeline_index
                                )
                                candidate_probe_id = (
                                    str(self._required_call(candidate_probe, "GetUniqueId") or "")
                                    if candidate_probe is not None
                                    else ""
                                )
                                if candidate_probe_id == expected_timeline_id:
                                    candidate = candidate_probe
                                    self._timeline_object_cache_project_id = expected_project_id
                                    self._timeline_object_cache[expected_timeline_id] = (
                                        candidate_probe,
                                        str(self._required_call(candidate_probe, "GetName") or ""),
                                        timeline_index,
                                    )
                                    break
                    candidate_id = str(self._required_call(candidate, "GetUniqueId") or "") if candidate is not None else ""
                    if candidate_id == expected_timeline_id:
                            if not self._required_bool_call(project, "SetCurrentTimeline", candidate):
                                raise ResolveBridgeError(f"{operation} 无法重新激活时间线")
                            # Prefer the exact object returned by
                            # GetTimelineByIndex. GetCurrentTimeline can itself
                            # remain stale briefly after SetCurrentTimeline.
                            fresh = candidate
                target = fresh or self._required_call(project, "GetCurrentTimeline")
                if target is None:
                    raise ResolveBridgeError(f"{operation} 无法读取当前时间线代理")
                if expected_project_id is not None:
                    observed_project_id = str(self._required_call(project, "GetUniqueId") or "")
                    if observed_project_id != expected_project_id:
                        raise ResolveBridgeError(
                            f"{operation} 工程身份读回不一致: expected={expected_project_id!r}, observed={observed_project_id!r}"
                        )
                if expected_timeline_id is not None:
                    observed_timeline_id = str(self._required_call(target, "GetUniqueId") or "")
                    if observed_timeline_id != expected_timeline_id:
                        raise ResolveBridgeError(
                            f"{operation} 时间线身份读回不一致: expected={expected_timeline_id!r}, observed={observed_timeline_id!r}"
                        )
            # Rewriting on every poll can restart Resolve's asynchronous track
            # state commit and keep readback permanently stale. Write at most
            # once per proxy, then only observe.
            if attempt < 2:
                changed = self._required_call(target, "SetTrackEnable", kind, index, enabled)
            observed = self._required_call(target, "GetIsTrackEnabled", kind, index)
            if changed is True and type(observed) is bool and observed == enabled:
                return
            if attempt + 1 < TRACK_ENABLEMENT_READBACK_ATTEMPTS:
                time.sleep(TRACK_ENABLEMENT_READBACK_DELAY_SECONDS)
        raise ResolveBridgeError(
            f"{operation} readback mismatch: {kind}:{index}={enabled} "
            f"(write={changed!r}, observed={observed!r})"
        )

    def _apply_queued_track_masks(
        self,
        timeline: Any,
        request: RenderRequest,
    ) -> None:
        """Apply and verify the frozen masks at the final pre-queue boundary.

        Resolve presets/settings can alter the active timeline state. The mask
        must therefore be written after those calls and immediately before
        ``AddRenderJob``; an earlier successful readback is not sufficient
        evidence for the job that will actually render.
        """
        # Subtitle visibility is owned by the loaded Resolve render preset.
        # Never call SetTrackEnable for subtitle tracks here, even if an old
        # caller still populates the deprecated request field.
        states = request.audio_enablement_by_index
        if states is None:
            return
        kind = "audio"
        count = int(self._required_call(timeline, "GetTrackCount", kind) or 0)
        if set(states) != set(range(1, count + 1)):
            raise ResolveBridgeError(
                "queued render audio mask must cover every task audio track by index"
            )
        for index, enabled in sorted(states.items()):
            if type(enabled) is not bool:
                raise ResolveBridgeError("queued render audio mask values must be boolean")
            self._set_track_enable_verified(
                timeline,
                kind,
                index,
                enabled,
                "queued render audio track enablement",
                request.expected_timeline_id,
                request.expected_project_id,
            )

    @staticmethod
    def _normalize_task_id(task_id: str) -> str:
        normalized = task_id.strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", normalized):
            raise ResolveBridgeError("自动化任务 ID 只能包含字母、数字、下划线和连字符，长度为 1-64")
        return normalized

    @staticmethod
    def _required_call(target: Any, method: str, *args: Any) -> Any:
        try:
            function = getattr(target, method)
        except AttributeError as exc:
            raise ResolveBridgeError(f"Resolve API 缺少 {method}") from exc
        try:
            return function(*args)
        except Exception as exc:
            raise ResolveBridgeError(f"Resolve API {method} 调用失败: {exc}") from exc

    @classmethod
    def _required_bool_call(cls, target: Any, method: str, *args: Any) -> bool:
        value = cls._required_call(target, method, *args)
        if not isinstance(value, bool):
            raise ResolveBridgeError(f"Resolve API {method} 返回值不是布尔值: {value!r}")
        return value

    @classmethod
    def _render_preset_names(cls, project: Any) -> tuple[str, ...]:
        value = cls._required_call(project, "GetRenderPresetList")
        if not isinstance(value, list) or any(
            not isinstance(name, str) or not name for name in value
        ):
            raise ResolveBridgeError(f"GetRenderPresetList 返回值无效: {value!r}")
        names = tuple(value)
        if len(set(names)) != len(names):
            raise ResolveBridgeError("GetRenderPresetList 返回重复预设名称")
        return names

    @classmethod
    def _observable_render_settings(cls, project: Any) -> tuple[str, str, int]:
        format_codec = cls._required_call(project, "GetCurrentRenderFormatAndCodec")
        if not isinstance(format_codec, dict):
            raise ResolveBridgeError(
                f"GetCurrentRenderFormatAndCodec 返回值无效: {format_codec!r}"
            )
        render_format = format_codec.get("format")
        render_codec = format_codec.get("codec")
        if not isinstance(render_format, str):
            raise ResolveBridgeError(f"当前渲染格式无效: {render_format!r}")
        if not isinstance(render_codec, str):
            raise ResolveBridgeError(f"当前渲染编码无效: {render_codec!r}")
        render_mode = cls._required_call(project, "GetCurrentRenderMode")
        if type(render_mode) is not int or render_mode not in (0, 1):
            raise ResolveBridgeError(f"GetCurrentRenderMode 返回值无效: {render_mode!r}")
        return render_format, render_codec, render_mode

    @classmethod
    def _track_names(cls, timeline: Any, kind: str) -> list[str]:
        count = int(cls._required_call(timeline, "GetTrackCount", kind) or 0)
        return [
            str(cls._required_call(timeline, "GetTrackName", kind, index) or "")
            for index in range(1, count + 1)
        ]

    @classmethod
    def _read_timeline_io_marks(
        cls,
        timeline: Any,
        start_frame: int | None,
        end_frame: int | None,
    ) -> dict[str, dict[str, int]]:
        raw = cls._required_call(timeline, "GetMarkInOut")
        if not isinstance(raw, dict):
            raise ResolveBridgeError(f"GetMarkInOut 返回值不是字典: {raw!r}")
        normalized: dict[str, dict[str, int]] = {}
        for kind in ("video", "audio"):
            values = raw.get(kind)
            if not isinstance(values, dict):
                raise ResolveBridgeError(f"GetMarkInOut 缺少 {kind} 字典: {values!r}")
            if not values:
                normalized[kind] = {}
                continue
            if not set(values).issubset({"in", "out"}):
                raise ResolveBridgeError(f"GetMarkInOut 的 {kind} 键无效: {values!r}")
            if any(type(value) is not int for value in values.values()):
                raise ResolveBridgeError(f"GetMarkInOut 的 {kind} 范围不是整数: {values!r}")
            if (
                start_frame is None
                or end_frame is None
                or end_frame <= start_frame
            ):
                raise ResolveBridgeError(
                    f"GetMarkInOut 的 {kind} 稀疏范围缺少可用的时间线长度"
                )
            duration = end_frame - start_frame
            raw_mark_in = values.get("in", 0)
            raw_mark_out = values.get("out", duration - 1)

            # Resolve normally reports relative marks, but some timelines return
            # an absolute frame for a non-zero In/Out mark.  Accept either
            # representation and expose one stable, relative contract to the
            # rest of the application.  Prefer the established relative
            # interpretation when both representations are possible.
            candidates: list[tuple[str, int, int]] = []
            for representation, offset, tail in (
                ("relative", 0, duration),
                ("absolute", start_frame, end_frame),
            ):
                mark_in = raw_mark_in - offset
                mark_out = raw_mark_out - offset
                if raw_mark_out == tail:
                    mark_out = duration - 1
                if 0 <= mark_in <= mark_out < duration:
                    candidates.append((representation, mark_in, mark_out))

            if not candidates:
                raise ResolveBridgeError(
                    f"GetMarkInOut 的 {kind} 范围无效：收到 {values!r}，"
                    f"既不符合相对帧 0..{duration - 1}，也不符合绝对帧 "
                    f"{start_frame}..{end_frame}"
                )
            _, mark_in, mark_out = candidates[0]
            normalized[kind] = {"in": mark_in, "out": mark_out}
        return normalized

    @classmethod
    def _track_item_ids(cls, timeline: Any, kind: str) -> list[list[str]]:
        count = int(cls._required_call(timeline, "GetTrackCount", kind) or 0)
        signatures: list[list[str]] = []
        seen: set[str] = set()
        for index in range(1, count + 1):
            items = cls._required_call(timeline, "GetItemListInTrack", kind, index) or []
            item_ids = [str(cls._required_call(item, "GetUniqueId") or "") for item in items]
            if any(not item_id for item_id in item_ids):
                raise ResolveBridgeError(f"{kind}:{index} 存在没有唯一 ID 的时间线项")
            duplicates = seen.intersection(item_ids)
            if duplicates or len(item_ids) != len(set(item_ids)):
                raise ResolveBridgeError(f"{kind} 轨道时间线项 ID 不唯一，无法执行稳定差分")
            seen.update(item_ids)
            signatures.append(item_ids)
        return signatures

    @staticmethod
    def _normalized_path(path: str | Path) -> str:
        return os.path.normcase(os.path.normpath(str(Path(path).expanduser().resolve())))

    @staticmethod
    def _srt_sidecar_paths(output_path: Path) -> tuple[Path, ...]:
        """Return canonical and observed Resolve sidecar names for an MP4 output."""
        canonical = output_path.with_suffix(".srt")
        native = output_path.with_name(f"{output_path.stem}_字幕.srt")
        numbered_native = sorted(output_path.parent.glob(f"{output_path.stem}_字幕 *.srt"))
        return tuple(dict.fromkeys((canonical, native, *numbered_native)))

    @classmethod
    def _media_item_path(cls, item: Any) -> str:
        properties = cls._required_call(item, "GetClipProperty") or {}
        if not isinstance(properties, dict):
            raise ResolveBridgeError(f"GetClipProperty 返回值不是字典: {properties!r}")
        return str(properties.get("File Path") or "")

    @classmethod
    def _timeline_item_identity(cls, item: Any) -> dict[str, Any]:
        track = cls._required_call(item, "GetTrackTypeAndIndex")
        if not isinstance(track, (list, tuple)) or len(track) != 2:
            raise ResolveBridgeError(f"GetTrackTypeAndIndex 返回值无效: {track!r}")
        pool_item = cls._required_call(item, "GetMediaPoolItem")
        if pool_item is None:
            raise ResolveBridgeError("回导时间线项没有关联 MediaPoolItem")
        return {
            "id": str(cls._required_call(item, "GetUniqueId") or ""),
            "track_type": str(track[0]),
            "track_index": int(track[1]),
            "start": cls._required_call(item, "GetStart", False),
            "end": cls._required_call(item, "GetEnd", False),
            "duration": cls._required_call(item, "GetDuration", False),
            "media_pool_item_id": str(cls._required_call(pool_item, "GetUniqueId") or ""),
            "source_path": cls._media_item_path(pool_item),
        }

    @classmethod
    def _new_timeline_items(
        cls,
        timeline: Any,
        before_ids: dict[str, set[str]],
    ) -> list[dict[str, Any]]:
        discovered: list[dict[str, Any]] = []
        for kind in ("video", "audio"):
            count = int(cls._required_call(timeline, "GetTrackCount", kind) or 0)
            for index in range(1, count + 1):
                items = cls._required_call(timeline, "GetItemListInTrack", kind, index) or []
                for item in items:
                    item_id = str(cls._required_call(item, "GetUniqueId") or "")
                    if not item_id:
                        raise ResolveBridgeError(f"{kind}:{index} 存在没有唯一 ID 的时间线项")
                    if item_id not in before_ids[kind]:
                        discovered.append(cls._timeline_item_identity(item))
        return discovered

    @classmethod
    def _timeline_items_for_media_pool_id(cls, timeline: Any, media_pool_item_id: str) -> list[Any]:
        matches: list[Any] = []
        for kind in ("video", "audio"):
            count = int(cls._required_call(timeline, "GetTrackCount", kind) or 0)
            for index in range(1, count + 1):
                items = cls._required_call(timeline, "GetItemListInTrack", kind, index) or []
                for item in items:
                    pool_item = cls._required_call(item, "GetMediaPoolItem")
                    if pool_item is None:
                        continue
                    item_pool_id = str(cls._required_call(pool_item, "GetUniqueId") or "")
                    if item_pool_id == media_pool_item_id:
                        matches.append(item)
        return matches

    @classmethod
    def _verify_completed_reimport(cls, timeline: Any, media: Path) -> bool:
        locations = {"CLEAN_VIDEO": [], "DIA_SUM": []}
        for kind in ("video", "audio", "subtitle"):
            for index, name in enumerate(cls._track_names(timeline, kind), 1):
                if name in locations:
                    locations[name].append((kind, index))
        if not locations["CLEAN_VIDEO"] and not locations["DIA_SUM"]:
            return False
        if len(locations["CLEAN_VIDEO"]) != 1 or len(locations["DIA_SUM"]) != 1:
            raise ResolveBridgeError("自动化时间线存在不完整或重复的 CLEAN_VIDEO/DIA_SUM，拒绝继续回导")
        video_kind, video_index = locations["CLEAN_VIDEO"][0]
        audio_kind, audio_index = locations["DIA_SUM"][0]
        if video_kind != "video" or audio_kind != "audio":
            raise ResolveBridgeError("CLEAN_VIDEO/DIA_SUM 位于错误轨道类型，拒绝继续回导")
        if str(cls._required_call(timeline, "GetTrackSubType", "audio", audio_index) or "").lower() != "stereo":
            raise ResolveBridgeError("现有 DIA_SUM 不是 stereo 音频轨，拒绝视为已完成回导")
        identities: list[dict[str, Any]] = []
        for kind, index in (("video", video_index), ("audio", audio_index)):
            items = cls._required_call(timeline, "GetItemListInTrack", kind, index) or []
            if len(items) != 1:
                raise ResolveBridgeError(f"现有 {kind}:{index} 专用轨道不是单素材状态，拒绝视为已完成回导")
            identities.append(cls._timeline_item_identity(items[0]))
        expected_path = cls._normalized_path(media)
        if any(cls._normalized_path(item["source_path"]) != expected_path for item in identities):
            raise ResolveBridgeError("现有专用轨道引用的素材路径与本次回导路径不一致")
        if len({item["media_pool_item_id"] for item in identities}) != 1:
            raise ResolveBridgeError("现有 CLEAN_VIDEO 与 DIA_SUM 未引用同一个 MediaPoolItem")
        if len({(item["start"], item["end"], item["duration"]) for item in identities}) != 1:
            raise ResolveBridgeError("现有 CLEAN_VIDEO 与 DIA_SUM 素材范围不一致")
        start_frame = int(cls._required_call(timeline, "GetStartFrame"))
        duration = identities[0]["duration"]
        if (
            identities[0]["start"] != start_frame
            or not isinstance(duration, (int, float))
            or duration <= 0
        ):
            raise ResolveBridgeError("现有专用轨道素材起点或时长无效")
        return True

    def snapshot_state(self) -> BridgeSnapshot:
        project, timeline = self._current_project_timeline()
        current_page = str(self._safe_call(self._resolve, "GetCurrentPage", default="") or "")
        timeline_id = str(self._required_call(timeline, "GetUniqueId") or "")
        if not timeline_id:
            raise ResolveBridgeError("当前时间线没有唯一 ID，无法创建可恢复快照")
        project_id = str(self._safe_call(project, "GetUniqueId", default="") or "")
        project_name = str(self._safe_call(project, "GetName", default="") or "")
        if not project_id and not project_name:
            raise ResolveBridgeError("当前工程没有可用的 ID 或名称，无法创建可恢复快照")
        marks = self._required_call(timeline, "GetMarkInOut") or {}
        if not isinstance(marks, dict):
            raise ResolveBridgeError(f"GetMarkInOut 返回值不是字典: {marks!r}")
        for kind in ("video", "audio"):
            if not isinstance(marks.get(kind, {}), dict):
                raise ResolveBridgeError(f"GetMarkInOut 的 {kind} 状态不是字典: {marks.get(kind)!r}")
        tracks: list[TrackInfo] = []
        track_item_ids: dict[str, list[list[str]]] = {}
        for kind in ("video", "audio", "subtitle"):
            names = self._track_names(timeline, kind)
            track_item_ids[kind] = self._track_item_ids(timeline, kind)
            for index, name in enumerate(names, 1):
                enabled = self._required_bool_call(timeline, "GetIsTrackEnabled", kind, index)
                tracks.append(
                    TrackInfo(
                        kind=kind,
                        index=index,
                        name=name,
                        enabled=enabled,
                    )
                )

        monitoring_captured = False
        monitoring_controller = getattr(self, "_monitoring_controller", None)
        if monitoring_controller is not None:
            self._ensure_edit_page()
            audio_tracks = [track for track in tracks if track.kind == "audio"]
            try:
                monitoring = monitoring_controller.read(
                    len(audio_tracks),
                    lambda: self._assert_current_timeline_id(
                        timeline_id,
                        "读取剪辑页监听快照",
                        project_id or None,
                    ),
                )
            except EditPageControlError as exc:
                raise ResolveBridgeError(f"读取剪辑页监听快照失败: {exc}") from exc
            if len(monitoring) != len(audio_tracks):
                raise ResolveBridgeError("剪辑页监听快照轨道数量不一致")
            for track, state in zip(audio_tracks, monitoring):
                if track.index != state.track_index:
                    raise ResolveBridgeError("剪辑页监听快照轨道索引不一致")
                track.solo = state.solo
                track.muted = state.muted
            monitoring_captured = True

        media_pool = self._required_call(project, "GetMediaPool")
        if media_pool is None:
            raise ResolveBridgeError("当前工程没有可用的媒体池，无法创建可恢复快照")
        current_folder = self._required_call(media_pool, "GetCurrentFolder")
        if current_folder is None:
            raise ResolveBridgeError("无法读取媒体池当前文件夹，无法创建可恢复快照")
        media_folder_id = str(self._required_call(current_folder, "GetUniqueId") or "")
        if not media_folder_id:
            raise ResolveBridgeError("媒体池当前文件夹没有唯一 ID，无法创建可恢复快照")
        video_marks = marks.get("video") if isinstance(marks.get("video"), dict) else {}
        audio_marks = marks.get("audio") if isinstance(marks.get("audio"), dict) else {}
        common_marks = video_marks if video_marks == audio_marks else {}
        return BridgeSnapshot(
            timeline=str(self._required_call(timeline, "GetName") or ""),
            tracks=tracks,
            mark_in=int(common_marks["in"]) if "in" in common_marks else None,
            mark_out=int(common_marks["out"]) if "out" in common_marks else None,
            extra={
                "project_id": project_id,
                "project_name": project_name,
                "timeline_id": timeline_id,
                "start_frame": self._read_int(timeline, "GetStartFrame"),
                "end_frame": self._read_int(timeline, "GetEndFrame"),
                "mark_in_out": copy.deepcopy(marks),
                "track_item_ids": track_item_ids,
                "media_pool_folder_id": media_folder_id,
                "monitoring_captured": monitoring_captured,
                "current_page": current_page or None,
            },
        )

    def snapshot_navigation_state(self) -> BridgeSnapshot:
        project, timeline = self._current_project_timeline()
        project_id = str(self._required_call(project, "GetUniqueId") or "")
        timeline_id = str(self._required_call(timeline, "GetUniqueId") or "")
        current_page = str(self._safe_call(self._resolve, "GetCurrentPage", default="") or "")
        if not project_id or not timeline_id:
            raise ResolveBridgeError("当前 Resolve 项目或时间线缺少唯一 ID，无法保存批次导航位置")
        if not current_page:
            raise ResolveBridgeError("无法读取 Resolve 当前页面，拒绝创建不可验证的批次导航快照")
        return BridgeSnapshot(
            timeline=str(self._required_call(timeline, "GetName") or ""),
            tracks=[],
            extra={
                "project_id": project_id,
                "project_name": str(self._safe_call(project, "GetName", default="") or ""),
                "timeline_id": timeline_id,
                "current_page": current_page,
                "navigation_only": True,
            },
        )

    def restore_navigation_state(
        self,
        snapshot: BridgeSnapshot,
        expected_current_project_id: str | None = None,
    ) -> None:
        project, current_timeline = self._current_project_timeline()
        self._assert_timeline_id(
            current_timeline,
            None,
            "恢复批次导航位置",
            project,
            expected_current_project_id,
        )
        project_id = str(snapshot.extra.get("project_id") or "")
        timeline_id = str(snapshot.extra.get("timeline_id") or "")
        if not project_id or not timeline_id:
            raise ResolveBridgeError("批次导航快照缺少项目或时间线唯一 ID")
        self.activate_timeline(project_id, timeline_id)
        current_page = snapshot.extra.get("current_page")
        if current_page:
            self._ensure_page(str(current_page), "恢复批次导航页面")

    def restore_state(
        self,
        snapshot: BridgeSnapshot,
        expected_current_timeline_id: str | None = None,
        expected_current_project_id: str | None = None,
    ) -> None:
        project, current_timeline = self._current_project_timeline()
        self._assert_timeline_id(
            current_timeline,
            expected_current_timeline_id,
            "恢复 Resolve 状态",
            project,
            expected_current_project_id,
        )
        expected_project_id = str(snapshot.extra.get("project_id") or "")
        actual_project_id = str(self._safe_call(project, "GetUniqueId", default="") or "")
        expected_project_name = str(snapshot.extra.get("project_name") or "")
        actual_project_name = str(self._safe_call(project, "GetName", default="") or "")
        if expected_project_id and actual_project_id:
            if expected_project_id != actual_project_id:
                raise ResolveBridgeError("当前工程与快照工程 ID 不一致，拒绝恢复")
        elif expected_project_name and actual_project_name:
            if expected_project_name != actual_project_name:
                raise ResolveBridgeError("当前工程与快照工程名称不一致，拒绝恢复")
        else:
            raise ResolveBridgeError("无法确认当前工程与快照工程身份一致，拒绝恢复")

        timeline_id = str(snapshot.extra.get("timeline_id") or "")
        if not timeline_id:
            raise ResolveBridgeError("快照缺少时间线唯一 ID，拒绝按名称猜测恢复目标")
        target = None
        count = int(self._required_call(project, "GetTimelineCount") or 0)
        for index in range(1, count + 1):
            candidate = self._required_call(project, "GetTimelineByIndex", index)
            if candidate is None:
                continue
            candidate_id = str(self._required_call(candidate, "GetUniqueId") or "")
            if candidate_id == timeline_id:
                target = candidate
                break
        if target is None:
            raise ResolveBridgeError(f"找不到快照来源时间线 ID: {timeline_id}")
        if not self._required_call(project, "SetCurrentTimeline", target):
            raise ResolveBridgeError("无法切回快照来源时间线")
        current = self._required_call(project, "GetCurrentTimeline")
        if current is None or str(self._required_call(current, "GetUniqueId") or "") != timeline_id:
            raise ResolveBridgeError("切回后当前时间线 ID 与快照不一致")

        errors: list[str] = []
        expected_layout = [(track.kind, track.index, track.name) for track in snapshot.tracks]
        actual_layout: list[tuple[str, int, str]] = []
        for kind in ("video", "audio", "subtitle"):
            actual_layout.extend(
                (kind, index, name)
                for index, name in enumerate(self._track_names(target, kind), 1)
            )
        layout_matches = actual_layout == expected_layout
        if not layout_matches:
            errors.append("来源时间线轨道结构或名称已变化")

        expected_item_ids = snapshot.extra.get("track_item_ids")
        if not isinstance(expected_item_ids, dict):
            errors.append("快照缺少轨道素材身份")
        else:
            try:
                actual_item_ids = {
                    kind: self._track_item_ids(target, kind)
                    for kind in ("video", "audio", "subtitle")
                }
                if actual_item_ids != expected_item_ids:
                    errors.append("来源时间线轨道素材身份或顺序已变化")
            except Exception as exc:
                errors.append(f"验证来源轨道素材身份失败: {exc}")

        if layout_matches:
            for track in snapshot.tracks:
                try:
                    observed = self._required_bool_call(
                        target, "GetIsTrackEnabled", track.kind, track.index
                    )
                    if observed != track.enabled:
                        if not self._required_call(
                            target,
                            "SetTrackEnable",
                            track.kind,
                            track.index,
                            track.enabled,
                        ):
                            raise ResolveBridgeError("SetTrackEnable 返回失败")
                    readback = self._required_bool_call(
                        target, "GetIsTrackEnabled", track.kind, track.index
                    )
                    if readback != track.enabled:
                        raise ResolveBridgeError(f"读回值为 {readback}")
                except Exception as exc:
                    errors.append(f"恢复轨道启用状态失败: {track.kind}:{track.index}:{track.name}: {exc}")

        if snapshot.extra.get("monitoring_captured"):
            if not layout_matches:
                errors.append("来源轨道结构变化，无法恢复剪辑页监听状态")
            else:
                try:
                    self._ensure_edit_page()
                    controller = getattr(self, "_monitoring_controller", None)
                    if controller is None:
                        raise ResolveBridgeError("剪辑页监听控制器不可用")
                    audio_tracks = [track for track in snapshot.tracks if track.kind == "audio"]
                    if any(type(track.solo) is not bool or type(track.muted) is not bool for track in audio_tracks):
                        raise ResolveBridgeError("监听快照缺少绝对 S/M 状态")
                    targets = tuple(
                        targets_from_mapping(
                            {track.name: track.index for track in audio_tracks},
                            {
                                track.name: {"solo": bool(track.solo), "muted": bool(track.muted)}
                                for track in audio_tracks
                            },
                        )
                    )
                    controller.apply(
                        len(audio_tracks),
                        targets,
                        lambda: self._assert_current_timeline_id(
                            timeline_id,
                            "恢复剪辑页监听状态",
                            expected_project_id or None,
                        ),
                    )
                except Exception as exc:
                    errors.append(f"恢复剪辑页监听状态失败: {exc}")

        marks = snapshot.extra.get("mark_in_out")
        if not isinstance(marks, dict):
            errors.append("快照缺少视频/音频 I/O 状态")
        else:
            try:
                self._restore_mark_in_out(target, marks)
            except Exception as exc:
                errors.append(f"恢复时间线 I/O 失败: {exc}")

        media_folder_id = snapshot.extra.get("media_pool_folder_id")
        if media_folder_id:
            try:
                media_pool = self._required_call(project, "GetMediaPool")
                root_folder = self._required_call(media_pool, "GetRootFolder")
                folder = self._find_media_folder(root_folder, str(media_folder_id))
                if folder is None:
                    raise ResolveBridgeError(f"找不到媒体池文件夹 ID: {media_folder_id}")
                if not self._required_call(media_pool, "SetCurrentFolder", folder):
                    raise ResolveBridgeError("SetCurrentFolder 返回失败")
                current_folder = self._required_call(media_pool, "GetCurrentFolder")
                current_folder_id = str(self._required_call(current_folder, "GetUniqueId") or "")
                if current_folder_id != str(media_folder_id):
                    raise ResolveBridgeError("媒体池文件夹读回 ID 不一致")
            except Exception as exc:
                errors.append(f"恢复媒体池文件夹失败: {exc}")
        current_page = snapshot.extra.get("current_page")
        if current_page:
            try:
                self._ensure_page(str(current_page), "恢复 Resolve 页面")
            except Exception as exc:
                errors.append(f"恢复 Resolve 页面失败: {exc}")
        if errors:
            raise ResolveBridgeError("；".join(errors))

    @classmethod
    def _restore_mark_in_out(cls, timeline: Any, expected: dict[str, Any]) -> None:
        start_frame = int(cls._required_call(timeline, "GetStartFrame"))
        end_frame = int(cls._required_call(timeline, "GetEndFrame"))
        duration = end_frame - start_frame
        if duration <= 0:
            raise ResolveBridgeError("时间线帧范围无效")
        prepared: dict[str, tuple[int, int] | None] = {}
        for kind in ("video", "audio"):
            values = expected.get(kind, {})
            if not isinstance(values, dict):
                raise ResolveBridgeError(f"快照 {kind} I/O 不是字典")
            if not values:
                prepared[kind] = None
                continue
            try:
                mark_in = int(values.get("in", 0))
                mark_out = int(values.get("out", duration - 1))
            except (TypeError, ValueError) as exc:
                raise ResolveBridgeError(f"快照 {kind} I/O 无效: {values!r}") from exc
            if not 0 <= mark_in <= mark_out < duration:
                raise ResolveBridgeError(f"快照 {kind} I/O 超出相对范围: {mark_in}/{mark_out}")
            prepared[kind] = (mark_in, mark_out)

        if not cls._required_call(timeline, "ClearMarkInOut", "all"):
            raise ResolveBridgeError("ClearMarkInOut 返回失败")
        for kind, pair in prepared.items():
            if pair is None:
                continue
            mark_in, mark_out = pair
            if not cls._required_call(timeline, "SetMarkInOut", mark_in, mark_out, kind):
                raise ResolveBridgeError(f"恢复 {kind} I/O 写入失败")
        observed = cls._required_call(timeline, "GetMarkInOut") or {}
        if not isinstance(observed, dict):
            raise ResolveBridgeError("恢复后 GetMarkInOut 返回值不是字典")
        for kind in ("video", "audio"):
            expected_values = expected.get(kind, {})
            observed_values = observed.get(kind) or {}
            if not expected_values:
                if observed_values:
                    raise ResolveBridgeError(f"恢复后 {kind} I/O 应为空，实际: {observed_values!r}")
                continue
            expected_pair = (
                int(expected_values.get("in", 0)),
                int(expected_values.get("out", duration - 1)),
            )
            if not isinstance(observed_values, dict):
                raise ResolveBridgeError(f"恢复后 {kind} I/O 不是字典")
            observed_pair = (
                int(observed_values.get("in", 0)),
                int(observed_values.get("out", duration - 1)),
            )
            if observed_pair != expected_pair:
                raise ResolveBridgeError(
                    f"恢复后 {kind} I/O 不一致: expected={expected_pair}, observed={observed_pair}"
                )

    @classmethod
    def _copy_timeline_io_marks(cls, source: Any, target: Any) -> None:
        """Persist source timeline marks on a duplicate and verify readback."""
        source_marks = cls._read_timeline_io_marks(
            source,
            cls._read_int(source, "GetStartFrame"),
            cls._read_int(source, "GetEndFrame"),
        )
        cls._restore_mark_in_out(target, source_marks)

    @classmethod
    def _find_media_folder(cls, root_folder: Any, folder_id: str, limit: int = 5000) -> Any | None:
        pending = [root_folder]
        visited: set[str] = set()
        while pending:
            folder = pending.pop()
            current_id = str(cls._required_call(folder, "GetUniqueId") or "")
            visit_key = current_id or f"object:{id(folder)}"
            if visit_key in visited:
                continue
            visited.add(visit_key)
            if len(visited) > limit:
                raise ResolveBridgeError(f"媒体池文件夹遍历超过上限 {limit}")
            if current_id == folder_id:
                return folder
            children = cls._required_call(folder, "GetSubFolderList") or []
            pending.extend(reversed(list(children)))
        return None

    @classmethod
    def _timeline_inventory(
        cls,
        project: Any,
        raw_count: int | None = None,
    ) -> list[tuple[Any, str, str]]:
        if raw_count is None:
            raw_count = cls._required_call(project, "GetTimelineCount")
        if type(raw_count) is not int or raw_count < 1:
            raise ResolveBridgeError(f"工程时间线数量无效: {raw_count!r}")
        inventory: list[tuple[Any, str, str]] = []
        for index in range(1, raw_count + 1):
            timeline = cls._required_call(project, "GetTimelineByIndex", index)
            if timeline is None:
                raise ResolveBridgeError(f"无法读取工程时间线: index={index}")
            name = str(cls._required_call(timeline, "GetName") or "")
            timeline_id = str(cls._required_call(timeline, "GetUniqueId") or "")
            if not timeline_id:
                raise ResolveBridgeError(f"工程时间线缺少唯一 ID: index={index}")
            inventory.append((timeline, name, timeline_id))
        timeline_ids = [entry[2] for entry in inventory]
        if len(set(timeline_ids)) != len(timeline_ids):
            raise ResolveBridgeError("工程时间线唯一 ID 重复")
        return inventory

    @classmethod
    def _root_folder_inventory(cls, root_folder: Any) -> list[tuple[Any, str, str]]:
        raw_folders = cls._required_call(root_folder, "GetSubFolderList")
        if not isinstance(raw_folders, (list, tuple)):
            raise ResolveBridgeError("媒体池根文件夹的子文件夹列表无效")
        inventory: list[tuple[Any, str, str]] = []
        for folder in raw_folders:
            name = str(cls._required_call(folder, "GetName") or "")
            folder_id = str(cls._required_call(folder, "GetUniqueId") or "")
            if not folder_id:
                raise ResolveBridgeError("媒体池根子文件夹缺少唯一 ID")
            inventory.append((folder, name, folder_id))
        folder_ids = [entry[2] for entry in inventory]
        if len(set(folder_ids)) != len(folder_ids):
            raise ResolveBridgeError("媒体池根子文件夹唯一 ID 重复")
        return inventory

    @classmethod
    def _media_item_folder_locations(
        cls,
        root_folder: Any,
        media_item_id: str,
        limit: int = 5000,
        clip_limit: int = 100000,
    ) -> list[tuple[Any, str, str]]:
        pending = [root_folder]
        visited: set[str] = set()
        locations: list[tuple[Any, str, str]] = []
        inspected_clips = 0
        while pending:
            folder = pending.pop()
            folder_id = str(cls._required_call(folder, "GetUniqueId") or "")
            if not folder_id:
                raise ResolveBridgeError("media-pool folder is missing a unique ID")
            if folder_id in visited:
                continue
            visited.add(folder_id)
            if len(visited) > limit:
                raise ResolveBridgeError(f"media-pool folder traversal exceeded {limit}")
            folder_name = str(cls._required_call(folder, "GetName") or "")
            clips = cls._required_call(folder, "GetClipList")
            children = cls._required_call(folder, "GetSubFolderList")
            if not isinstance(clips, (list, tuple)) or not isinstance(children, (list, tuple)):
                raise ResolveBridgeError("media-pool folder inventory is invalid")
            for clip in clips:
                inspected_clips += 1
                if inspected_clips > clip_limit:
                    raise ResolveBridgeError(f"media-pool item traversal exceeded {clip_limit}")
                clip_id = str(cls._required_call(clip, "GetUniqueId") or "")
                if not clip_id:
                    raise ResolveBridgeError("media-pool item is missing a unique ID")
                if clip_id == media_item_id:
                    locations.append((folder, folder_name, folder_id))
            pending.extend(reversed(list(children)))
        return locations

    def _place_task_timeline_in_bin(
        self,
        project: Any,
        timeline: Any,
        timeline_id: str,
        expected_project_id: str,
    ) -> str:
        self._assert_timeline_id(
            timeline,
            timeline_id,
            "place task timeline in dedicated bin",
            project,
            expected_project_id,
        )
        timeline_name = str(self._required_call(timeline, "GetName") or "")
        if not timeline_name.startswith("__RVM_"):
            raise ResolveBridgeError("dedicated Bin placement is restricted to task-owned __RVM_ timelines")
        media_item = self._required_call(timeline, "GetMediaPoolItem")
        if media_item is None:
            raise ResolveBridgeError("task timeline has no MediaPoolItem")
        media_item_id = str(self._required_call(media_item, "GetUniqueId") or "")
        if not media_item_id:
            raise ResolveBridgeError("task timeline MediaPoolItem is missing a unique ID")
        media_pool = self._required_call(project, "GetMediaPool")
        root_folder = self._required_call(media_pool, "GetRootFolder")
        before = self._root_folder_inventory(root_folder)
        matches = [entry for entry in before if entry[1] == TASK_TIMELINE_BIN_NAME]
        if len(matches) > 1:
            raise ResolveBridgeError(f"dedicated task timeline Bin name is not unique: {TASK_TIMELINE_BIN_NAME}")
        if matches:
            target_folder, _, target_folder_id = matches[0]
        else:
            before_ids = {entry[2] for entry in before}
            target_folder = self._required_call(
                media_pool,
                "AddSubFolder",
                root_folder,
                TASK_TIMELINE_BIN_NAME,
            )
            if target_folder is None:
                raise ResolveBridgeError("AddSubFolder returned no dedicated task timeline Bin")
            target_folder_id = str(self._required_call(target_folder, "GetUniqueId") or "")
            after = self._root_folder_inventory(root_folder)
            added_ids = {entry[2] for entry in after} - before_ids
            added_matches = [entry for entry in after if entry[1] == TASK_TIMELINE_BIN_NAME]
            if not target_folder_id or added_ids != {target_folder_id} or len(added_matches) != 1:
                raise ResolveBridgeError("dedicated task timeline Bin creation readback failed")
            if added_matches[0][2] != target_folder_id:
                raise ResolveBridgeError("dedicated task timeline Bin identity readback failed")

        locations = self._media_item_folder_locations(root_folder, media_item_id)
        if len(locations) != 1:
            raise ResolveBridgeError("task timeline MediaPoolItem location is not unique")
        if locations[0][2] == target_folder_id:
            return target_folder_id
        self._assert_current_timeline_id(
            timeline_id,
            "move task timeline to dedicated bin",
            expected_project_id,
        )
        if not self._required_bool_call(media_pool, "MoveClips", [media_item], target_folder):
            raise ResolveBridgeError("MoveClips rejected dedicated task timeline Bin placement")
        observed = self._media_item_folder_locations(root_folder, media_item_id)
        if len(observed) != 1 or observed[0][2] != target_folder_id:
            raise ResolveBridgeError("dedicated task timeline Bin placement readback failed")
        return target_folder_id

    def place_task_timeline_in_bin(
        self,
        timeline_id: str,
        expected_project_id: str,
    ) -> str:
        """Move one exact retained task timeline into the auditable root Bin."""
        self.activate_timeline(expected_project_id, timeline_id)
        project, timeline = self._current_project_timeline()
        return self._place_task_timeline_in_bin(
            project,
            timeline,
            timeline_id,
            expected_project_id,
        )

    def set_io(
        self,
        mark_in: int,
        mark_out: int,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        project, timeline = self._current_project_timeline()
        self._assert_timeline_id(
            timeline,
            expected_timeline_id,
            "设置 I/O",
            project,
            expected_project_id,
        )
        start_frame = self._read_int(timeline, "GetStartFrame")
        end_frame = self._read_int(timeline, "GetEndFrame")
        if start_frame is None or end_frame is None or end_frame <= start_frame:
            raise ResolveBridgeError("无法读取有效的当前时间线帧范围")
        duration = end_frame - start_frame
        if type(mark_in) is not int or type(mark_out) is not int:
            raise ResolveBridgeError("I/O 必须使用整数相对帧")
        if not 0 <= mark_in <= mark_out < duration:
            raise ResolveBridgeError(f"I/O 超出时间线相对范围 0..{duration - 1}: {mark_in}/{mark_out}")
        try:
            full_range = mark_in == 0 and mark_out == duration - 1
            changed = (
                timeline.ClearMarkInOut("all")
                if full_range
                else timeline.SetMarkInOut(mark_in, mark_out, "all")
            )
            observed = timeline.GetMarkInOut()
        except Exception as exc:
            raise ResolveBridgeError(f"设置时间线相对 I/O 失败: {exc}") from exc
        if not changed or not isinstance(observed, dict):
            raise ResolveBridgeError("设置时间线相对 I/O 未成功返回可验证结果")
        if full_range:
            for mark_type in ("video", "audio"):
                if mark_type not in observed or observed[mark_type] != {}:
                    raise ResolveBridgeError(
                        f"清空后 {mark_type} I/O 读回不一致: expected={{}}, observed={observed.get(mark_type)!r}"
                    )
            return
        expected = {"in": mark_in, "out": mark_out}
        for mark_type in ("video", "audio"):
            values = observed.get(mark_type)
            if not isinstance(values, dict):
                raise ResolveBridgeError(f"设置后缺少 {mark_type} I/O 读回值")
            try:
                normalized = {
                    "in": int(values.get("in", 0)),
                    "out": int(values.get("out", duration - 1)),
                }
            except (TypeError, ValueError) as exc:
                raise ResolveBridgeError(f"设置后 {mark_type} I/O 读回值无效: {values!r}") from exc
            if normalized != expected:
                raise ResolveBridgeError(
                    f"设置后 {mark_type} I/O 读回不一致: expected={expected}, observed={normalized}"
                )

    def set_track_enabled(
        self,
        name: str,
        enabled: bool,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        project, timeline = self._current_project_timeline()
        self._assert_timeline_id(
            timeline,
            expected_timeline_id,
            "设置轨道启用状态",
            project,
            expected_project_id,
        )
        matches: list[tuple[str, int]] = []
        for kind in ("video", "audio", "subtitle"):
            count = self._safe_call(timeline, "GetTrackCount", kind, default=0) or 0
            for index in range(1, int(count) + 1):
                track_name = self._safe_call(timeline, "GetTrackName", kind, index, default="") or ""
                if str(track_name) == name:
                    matches.append((kind, index))
        if not matches:
            raise ResolveBridgeError(f"未找到轨道: {name}")
        if len(matches) > 1:
            locations = ", ".join(f"{kind}:{index}" for kind, index in matches)
            raise ResolveBridgeError(f"轨道名称不唯一: {name} ({locations})")

        kind, index = matches[0]
        self._assert_current_timeline_id(
            expected_timeline_id,
            "设置轨道启用状态",
            expected_project_id,
        )
        try:
            changed = timeline.SetTrackEnable(kind, index, bool(enabled))
            observed = timeline.GetIsTrackEnabled(kind, index)
        except Exception as exc:
            raise ResolveBridgeError(f"设置轨道状态失败: {name}: {exc}") from exc
        if changed is not True or type(observed) is not bool or observed != bool(enabled):
            raise ResolveBridgeError(f"设置轨道状态未生效: {name}={bool(enabled)}")

    def apply_track_enablement_batch(
        self,
        applications: tuple[tuple[str, Mapping[str, bool]], ...],
        expected_project_id: str,
    ) -> None:
        """Apply complete task-copy masks without rescanning every track per write."""
        for timeline_id, states in applications:
            self.activate_timeline(expected_project_id, timeline_id)
            project, timeline = self._current_project_timeline()
            self._assert_timeline_id(
                timeline,
                timeline_id,
                "apply task timeline track enablement",
                project,
                expected_project_id,
            )
            timeline_name = str(self._required_call(timeline, "GetName") or "")
            if not timeline_name.startswith("__RVM_"):
                raise ResolveBridgeError("track enablement is restricted to task-owned __RVM_ timelines")
            count = int(self._required_call(timeline, "GetTrackCount", "audio") or 0)
            indexed_names = [
                (index, str(self._required_call(timeline, "GetTrackName", "audio", index) or ""))
                for index in range(1, count + 1)
            ]
            audio_names = [name for _, name in indexed_names]
            if any(not name for name in audio_names) or len(set(audio_names)) != len(audio_names):
                raise ResolveBridgeError("task timeline audio track names must be non-empty and unique")
            if set(states) != set(audio_names):
                raise ResolveBridgeError("track enablement must cover every task timeline audio track")
            if any(type(enabled) is not bool for enabled in states.values()):
                raise ResolveBridgeError("track enablement values must be boolean")
            for index, name in indexed_names:
                self._assert_current_timeline_id(
                    timeline_id,
                    "apply task audio track enablement",
                    expected_project_id,
                )
                try:
                    self._set_track_enable_verified(
                        timeline,
                        "audio",
                        index,
                        states[name],
                        "task audio track enablement",
                        timeline_id,
                        expected_project_id,
                    )
                except Exception as exc:
                    raise ResolveBridgeError(f"task audio track enablement failed: {name}: {exc}") from exc

    def apply_task_track_masks(
        self,
        timeline_id: str,
        audio_states: Mapping[int, bool],
        subtitle_states: Mapping[int, bool] | None,
        expected_subtitle_layout: tuple[tuple[int, str, bool], ...],
        expected_project_id: str,
    ) -> None:
        # ``subtitle_states``/``expected_subtitle_layout`` are retained only
        # for compatibility with older callers. Subtitle visibility is a
        # render-preset concern; this method intentionally writes audio only.
        self.activate_timeline(expected_project_id, timeline_id)
        project, timeline = self._current_project_timeline()
        self._assert_timeline_id(
            timeline, timeline_id, "apply task track masks", project, expected_project_id
        )
        name = str(self._required_call(timeline, "GetName") or "")
        if not name.startswith("__RVM_"):
            raise ResolveBridgeError("track masks are restricted to task-owned __RVM_ timelines")
        audio_count = int(self._required_call(timeline, "GetTrackCount", "audio") or 0)
        if set(audio_states) != set(range(1, audio_count + 1)):
            raise ResolveBridgeError("audio mask must cover every task audio track by index")
        for index, enabled in sorted(audio_states.items()):
            if type(enabled) is not bool:
                raise ResolveBridgeError("audio mask values must be boolean")
            self._assert_current_timeline_id(timeline_id, "apply task audio mask", expected_project_id)
            self._set_track_enable_verified(
                timeline, "audio", index, enabled, "task audio track enablement",
                timeline_id, expected_project_id,
            )

    def set_track_solo(
        self,
        name: str,
        solo: bool,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        self._assert_current_timeline_id(
            expected_timeline_id,
            "设置轨道单独监听",
            expected_project_id,
        )
        raise ResolveBridgeError("当前 Resolve 脚本接口未暴露 Fairlight 单独监听（S）控制，已跳过真实写入")

    def set_track_muted(
        self,
        name: str,
        muted: bool,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        self._assert_current_timeline_id(
            expected_timeline_id,
            "设置轨道屏蔽",
            expected_project_id,
        )
        raise ResolveBridgeError("当前 Resolve 脚本接口未暴露 Fairlight 屏蔽（M）控制，已跳过真实写入")

    def set_monitoring_state(
        self,
        states: Mapping[str, Mapping[str, bool]],
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        project, timeline = self._current_project_timeline()
        self._assert_timeline_id(
            timeline,
            expected_timeline_id,
            "设置剪辑页批量监听状态",
            project,
            expected_project_id,
        )
        timeline_name = str(self._required_call(timeline, "GetName") or "")
        if not timeline_name.startswith("__RVM"):
            raise ResolveBridgeError("剪辑页监听控制只允许在授权的 __RVM 测试或自动化时间线上执行")
        audio_count = int(self._required_call(timeline, "GetTrackCount", "audio") or 0)
        track_indices: dict[str, int] = {}
        for index in range(1, audio_count + 1):
            name = str(self._required_call(timeline, "GetTrackName", "audio", index) or "")
            if not name:
                raise ResolveBridgeError(f"音频轨道 A{index} 缺少名称")
            if name in track_indices:
                raise ResolveBridgeError(f"音频轨道名称重复: {name}")
            track_indices[name] = index
        if set(states) != set(track_indices):
            missing = sorted(set(track_indices) - set(states))
            extra = sorted(set(states) - set(track_indices))
            raise ResolveBridgeError(f"批量监听状态必须完整覆盖当前音频轨道: missing={missing}, extra={extra}")
        try:
            targets = targets_from_mapping(track_indices, states)
            if any(target.solo is None or target.muted is None for target in targets):
                raise EditPageControlError("every audio track requires absolute solo and muted state")
            # Native rendering leaves Resolve on Deliver. Each version must
            # return to Edit immediately before direct S/M pointer control.
            self._ensure_edit_page()
            controller = getattr(self, "_monitoring_controller", None) or EditPageMonitoringController()
            controller.apply(
                audio_count,
                targets,
                lambda: self._assert_current_timeline_id(
                    expected_timeline_id,
                    "设置剪辑页批量监听状态",
                    expected_project_id,
                ),
            )
        except EditPageControlError as exc:
            raise ResolveBridgeError(f"剪辑页批量监听控制失败: {exc}") from exc

    def apply_monitoring_batch(
        self,
        applications: tuple[tuple[str, Mapping[str, Mapping[str, bool]]], ...],
        expected_project_id: str,
    ) -> None:
        """Keep one explicit foreground reservation across every task timeline."""
        if not applications:
            return
        controller = getattr(self, "_monitoring_controller", None) or EditPageMonitoringController()
        session = None
        try:
            session = controller.begin_foreground_session()
            for timeline_id, states in applications:
                self.activate_timeline(expected_project_id, timeline_id)
                project, timeline = self._current_project_timeline()
                self._assert_timeline_id(
                    timeline, timeline_id, "apply batch monitoring", project, expected_project_id
                )
                name = str(self._required_call(timeline, "GetName") or "")
                if not name.startswith("__RVM_"):
                    raise ResolveBridgeError("batch monitoring is allowed only on task-owned timelines")
                audio_count = int(self._required_call(timeline, "GetTrackCount", "audio") or 0)
                names: dict[str, int] = {}
                for index in range(1, audio_count + 1):
                    track_name = str(self._required_call(timeline, "GetTrackName", "audio", index) or "")
                    if not track_name or track_name in names:
                        raise ResolveBridgeError("task audio-track names are missing or duplicated")
                    names[track_name] = index
                if set(states) != set(names):
                    raise ResolveBridgeError("batch monitoring state does not fully cover task audio tracks")
                targets = targets_from_mapping(names, states)
                if any(target.solo is None or target.muted is None for target in targets):
                    raise ResolveBridgeError("every task audio track needs absolute Solo and Mute")
                self._ensure_edit_page()
                controller.apply(
                    audio_count,
                    targets,
                    lambda: self._assert_current_timeline_id(
                        timeline_id, "apply batch monitoring", expected_project_id
                    ),
                    session=session,
                )
        except EditPageControlError as exc:
            raise ResolveBridgeError(f"batch foreground monitoring failed: {exc}") from exc
        finally:
            if session is not None:
                try:
                    controller.end_foreground_session(session)
                except Exception as exc:
                    raise ResolveBridgeError(f"could not restore foreground after monitoring: {exc}") from exc

    def render(
        self,
        preset: str,
        output_dir: str,
        filename: str,
        progress: Callable[[float], None],
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> str:
        project, timeline = self._current_project_timeline()
        self._assert_timeline_id(
            timeline,
            expected_timeline_id,
            "渲染",
            project,
            expected_project_id,
        )
        timeline_name = str(self._required_call(timeline, "GetName") or "")
        if not timeline_name.startswith("__RVM"):
            raise ResolveBridgeError("真实渲染只允许在授权的 __RVM 测试或自动化时间线上执行")
        preset_name = preset.strip()
        preset_names_before = self._render_preset_names(project)
        if preset_name not in preset_names_before:
            raise ResolveBridgeError(f"当前工程缺少渲染预设: {preset_name}")
        self._ensure_deliver_page()
        render_settings_before = self._observable_render_settings(project)

        output_name = filename.strip()
        output_path = Path(output_dir).expanduser().resolve() / output_name
        if not output_name or Path(output_name).name != output_name:
            raise ResolveBridgeError("渲染文件名必须是不含目录的文件名")
        if output_path.suffix.lower() != ".mp4":
            raise ResolveBridgeError("真实渲染当前只接受 .mp4 输出契约")
        sidecar_path = output_path.with_suffix(".srt") if preset_name == "新纯净带SRT" else None
        expected_outputs = (output_path,) if sidecar_path is None else (output_path, sidecar_path)
        managed_outputs = (
            expected_outputs if sidecar_path is None else (output_path, *self._srt_sidecar_paths(output_path))
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        existing_outputs = [path for path in managed_outputs if path.exists()]
        if existing_outputs:
            raise ResolveBridgeError(
                f"真实 Bridge 尚未开放覆盖写，输出组必须全部不存在: {existing_outputs!r}"
            )

        start_frame = self._read_int(timeline, "GetStartFrame")
        end_frame = self._read_int(timeline, "GetEndFrame")
        if start_frame is None or end_frame is None or end_frame <= start_frame:
            raise ResolveBridgeError("无法读取有效的当前时间线帧范围")
        duration = end_frame - start_frame
        marks = self._required_call(timeline, "GetMarkInOut")
        if not isinstance(marks, dict):
            raise ResolveBridgeError(f"GetMarkInOut 返回值不是字典: {marks!r}")
        mark_pairs: list[tuple[int, int] | None] = []
        for kind in ("video", "audio"):
            if kind not in marks or not isinstance(marks[kind], dict):
                raise ResolveBridgeError(f"渲染前 {kind} I/O 状态无效: {marks.get(kind)!r}")
            values = marks[kind]
            if not values:
                mark_pairs.append(None)
                continue
            if type(values.get("in")) is not int or type(values.get("out")) is not int:
                raise ResolveBridgeError(f"渲染前 {kind} I/O 状态无效: {values!r}")
            mark_pairs.append((values["in"], values["out"]))
        full_range_from_empty_marks = mark_pairs == [None, None]
        if full_range_from_empty_marks:
            mark_in, mark_out = 0, duration - 1
        elif None in mark_pairs:
            raise ResolveBridgeError(f"video/audio I/O 不能一侧为空: {mark_pairs!r}")
        elif mark_pairs[0] != mark_pairs[1]:
            raise ResolveBridgeError(f"video/audio I/O 不一致: {mark_pairs!r}")
        else:
            mark_in, mark_out = mark_pairs[0]
        if not 0 <= mark_in <= mark_out < duration:
            raise ResolveBridgeError(f"渲染 I/O 超出时间线相对范围 0..{duration - 1}: {mark_in}/{mark_out}")
        if mark_in == 0 and not full_range_from_empty_marks:
            raise ResolveBridgeError("显式相对第 0 帧 I/O 未被 Resolve 支持；完整范围必须使用双空 I/O")
        absolute_mark_in = start_frame + mark_in
        absolute_mark_out = start_frame + mark_out

        def current_jobs() -> list[dict[str, Any]]:
            try:
                return validate_render_jobs(self._required_call(project, "GetRenderJobList"))
            except RenderContractError as exc:
                raise ResolveBridgeError(str(exc)) from exc

        if self._required_bool_call(project, "IsRenderingInProgress"):
            raise ResolveBridgeError("Resolve 当前正在渲染，拒绝加入新的 Bridge job")
        queue_before = current_jobs()
        queue_before_snapshot = render_job_snapshot(queue_before)
        queue_before_by_id = dict(queue_before_snapshot)
        before_ids = set(queue_before_by_id)
        owned_job_id: str | None = None
        start_invoked = False
        start_confirmed = False
        owned_render_finished = False
        output_cleanup_eligible = False
        primary_error: Exception | None = None
        result_path: str | None = None
        cleanup_errors: list[str] = []
        settings_backup_name = f"__RVM_RENDER_SETTINGS__{uuid.uuid4().hex}"
        settings_backup_attempted = False
        settings_backup_expected = False

        try:
            self._assert_current_timeline_id(
                expected_timeline_id,
                "保存 Deliver 设置备份",
                expected_project_id,
            )
            settings_backup_attempted = True
            raw_backup_result = self._required_call(
                project, "SaveAsNewRenderPreset", settings_backup_name
            )
            try:
                settings_backup_expected = require_bool(
                    raw_backup_result, "SaveAsNewRenderPreset"
                )
            except RenderContractError as exc:
                raise ResolveBridgeError(str(exc)) from exc
            preset_names_with_backup = self._render_preset_names(project)
            added_presets = set(preset_names_with_backup) - set(preset_names_before)
            if not settings_backup_expected or added_presets != {settings_backup_name}:
                raise ResolveBridgeError(
                    "无法创建唯一的临时 Deliver 设置预设: "
                    f"result={raw_backup_result!r}, added={sorted(added_presets)!r}"
                )
            if len(preset_names_with_backup) != len(preset_names_before) + 1:
                raise ResolveBridgeError("保存临时 Deliver 设置后预设列表数量异常")
            existing_presets_with_backup_removed = tuple(
                name for name in preset_names_with_backup if name != settings_backup_name
            )
            if existing_presets_with_backup_removed != preset_names_before:
                raise ResolveBridgeError("保存临时 Deliver 设置时既有预设列表发生变化")
            progress(0.0)
            self._assert_current_timeline_id(
                expected_timeline_id,
                "加载渲染预设",
                expected_project_id,
            )
            if not self._required_bool_call(project, "LoadRenderPreset", preset_name):
                raise ResolveBridgeError(f"无法加载渲染预设: {preset_name}")
            settings = {
                "SelectAllFrames": False,
                "MarkIn": absolute_mark_in,
                "MarkOut": absolute_mark_out,
                "TargetDir": str(output_path.parent),
                "CustomName": output_path.stem,
                "ExportVideo": True,
            }
            self._assert_current_timeline_id(
                expected_timeline_id,
                "设置渲染参数",
                expected_project_id,
            )
            if not self._required_bool_call(project, "SetRenderSettings", settings):
                raise ResolveBridgeError("无法设置渲染范围和输出路径")
            self._assert_current_timeline_id(
                expected_timeline_id,
                "加入渲染队列",
                expected_project_id,
            )
            raw_job_id = self._required_call(project, "AddRenderJob")
            if not isinstance(raw_job_id, str) or not raw_job_id:
                raise ResolveBridgeError(f"AddRenderJob 未返回字符串唯一 ID: {raw_job_id!r}")
            if raw_job_id in before_ids:
                raise ResolveBridgeError(f"AddRenderJob 返回已有 job ID，拒绝启动或删除: {raw_job_id}")
            owned_job_id = raw_job_id
            queue_with_job = current_jobs()
            queue_with_job_snapshot = render_job_snapshot(queue_with_job)
            queue_with_job_by_id = dict(queue_with_job_snapshot)
            added_ids = set(queue_with_job_by_id) - before_ids
            if added_ids != {owned_job_id}:
                raise ResolveBridgeError(f"加入队列后新增 job 不唯一: {sorted(added_ids)!r}")
            observed_existing = tuple(
                (job_id, job)
                for job_id, job in queue_with_job_snapshot
                if job_id in before_ids
            )
            if observed_existing != queue_before_snapshot:
                raise ResolveBridgeError("加入 job 后既有渲染队列发生变化，拒绝启动")
            queued_job = next(job for job in queue_with_job if render_job_id(job) == owned_job_id)
            if type(queued_job.get("MarkIn")) is not int or type(queued_job.get("MarkOut")) is not int:
                raise ResolveBridgeError(f"队列项缺少可验证的 MarkIn/MarkOut: {queued_job!r}")
            queued_range = (queued_job["MarkIn"], queued_job["MarkOut"])
            if queued_range != (absolute_mark_in, absolute_mark_out):
                raise ResolveBridgeError(
                    "队列渲染范围不一致: "
                    f"expected={absolute_mark_in}..{absolute_mark_out}, observed={queued_range!r}"
                )
            queued_timeline = str(queued_job.get("TimelineName") or "")
            if queued_timeline != timeline_name:
                raise ResolveBridgeError(f"队列目标时间线不一致: {queued_timeline}")
            queued_filename = str(queued_job.get("OutputFilename") or "")
            if queued_filename != output_path.name:
                raise ResolveBridgeError(f"队列输出文件名不一致: {queued_filename}")
            queued_target_dir = str(queued_job.get("TargetDir") or "")
            if self._normalized_path(queued_target_dir) != self._normalized_path(output_path.parent):
                raise ResolveBridgeError(f"队列输出目录不一致: {queued_target_dir}")
            if queued_job.get("IsExportVideo") is not True:
                raise ResolveBridgeError("队列项未确认启用视频导出")
            raced_outputs = [path for path in managed_outputs if path.exists()]
            if raced_outputs:
                raise ResolveBridgeError(f"启动前输出组被其他进程创建，拒绝渲染: {raced_outputs!r}")

            self._assert_current_timeline_id(
                expected_timeline_id,
                "启动渲染",
                expected_project_id,
            )
            start_invoked = True
            start_result = self._required_call(project, "StartRendering", owned_job_id)
            try:
                started = require_bool(start_result, "StartRendering")
            except RenderContractError as exc:
                raise ResolveBridgeError(str(exc)) from exc
            if not started:
                if self._required_bool_call(project, "IsRenderingInProgress"):
                    raise ResolveBridgeError(
                        "StartRendering 返回失败且检测到全局渲染；无法证明该渲染归本次 job 所有"
                    )
                raise ResolveBridgeError("StartRendering 返回失败")
            start_confirmed = True
            output_cleanup_eligible = True
            wait_for_render(
                lambda job_id: self._required_call(project, "GetRenderJobStatus", job_id),
                lambda: self._required_call(project, "IsRenderingInProgress"),
                owned_job_id,
                getattr(self, "_render_timeout_seconds", RENDER_TIMEOUT_SECONDS),
                getattr(self, "_render_poll_interval_seconds", RENDER_POLL_INTERVAL_SECONDS),
                progress,
            )
            owned_render_finished = True
            if sidecar_path is not None:
                sidecar_candidates = [
                    path
                    for path in self._srt_sidecar_paths(output_path)
                    if path.is_file() and path.stat().st_size > 0
                ]
                if len(sidecar_candidates) != 1:
                    raise ResolveBridgeError(
                        f"纯净版渲染未产生唯一的非空 SRT sidecar: {sidecar_candidates!r}"
                    )
                if sidecar_candidates[0] != sidecar_path:
                    try:
                        sidecar_candidates[0].replace(sidecar_path)
                    except OSError as exc:
                        raise ResolveBridgeError(
                            f"无法将 Resolve 原生 SRT 文件规范化为 {sidecar_path}: {exc}"
                        ) from exc
            invalid_outputs = [
                path for path in expected_outputs if not path.is_file() or path.stat().st_size <= 0
            ]
            if invalid_outputs:
                raise ResolveBridgeError(f"渲染未产生预期的非空输出组: {invalid_outputs!r}")
            progress(1.0)
            result_path = str(output_path)
        except Exception as exc:
            primary_error = exc
        finally:
            safe_to_delete = True
            if owned_job_id is not None and start_invoked and not owned_render_finished:
                try:
                    rendering = self._required_bool_call(project, "IsRenderingInProgress")
                    if rendering:
                        if not start_confirmed:
                            safe_to_delete = False
                            cleanup_errors.append(
                                "本次 StartRendering 未确认成功且检测到全局渲染，"
                                "拒绝停止或删除归属不明的 job"
                            )
                        else:
                            self._required_bool_call(project, "StopRendering")
                            deadline = time.monotonic() + getattr(
                                self, "_render_stop_timeout_seconds", RENDER_STOP_TIMEOUT_SECONDS
                            )
                            while self._required_bool_call(
                                project, "IsRenderingInProgress"
                            ) and time.monotonic() < deadline:
                                time.sleep(0.1)
                            if self._required_bool_call(project, "IsRenderingInProgress"):
                                safe_to_delete = False
                                cleanup_errors.append("停止 Bridge 渲染超时")
                except Exception as exc:
                    safe_to_delete = False
                    cleanup_errors.append(f"无法证明 Bridge 渲染已停止: {exc}")
            if owned_job_id is not None and safe_to_delete:
                try:
                    if not self._required_bool_call(project, "DeleteRenderJob", owned_job_id):
                        cleanup_errors.append("无法删除 Bridge 创建的 render job")
                except Exception as exc:
                    cleanup_errors.append(f"删除 Bridge render job 异常: {exc}")
            elif owned_job_id is not None:
                cleanup_errors.append("无法证明渲染已停止，拒绝删除可能仍在运行的 Bridge job")
            try:
                if render_job_snapshot(current_jobs()) != queue_before_snapshot:
                    cleanup_errors.append("既有渲染队列未恢复到 Bridge 调用前的完整快照")
            except Exception as exc:
                cleanup_errors.append(f"无法验证最终渲染队列: {exc}")
            if settings_backup_attempted:
                try:
                    current_presets = self._render_preset_names(project)
                    backup_present = settings_backup_name in current_presets
                    if backup_present:
                        if self._required_bool_call(project, "IsRenderingInProgress"):
                            cleanup_errors.append(
                                "检测到正在进行的渲染，拒绝加载临时 Deliver 设置预设，已保留: "
                                f"{settings_backup_name}"
                            )
                        else:
                            restored = self._required_bool_call(
                                project, "LoadRenderPreset", settings_backup_name
                            )
                            if not restored:
                                cleanup_errors.append(
                                    f"无法加载临时 Deliver 设置预设，已保留: {settings_backup_name}"
                                )
                            else:
                                observed_settings = self._observable_render_settings(project)
                                if observed_settings != render_settings_before:
                                    cleanup_errors.append(
                                        "加载临时 Deliver 设置后可观察状态不一致，已保留预设: "
                                        f"expected={render_settings_before!r}, "
                                        f"observed={observed_settings!r}, preset={settings_backup_name}"
                                    )
                                elif not self._required_bool_call(
                                    project, "DeleteRenderPreset", settings_backup_name
                                ):
                                    cleanup_errors.append(
                                        "Deliver 设置已恢复，但无法删除临时预设: "
                                        f"{settings_backup_name}"
                                    )
                    elif settings_backup_expected:
                        cleanup_errors.append(
                            f"临时 Deliver 设置预设在恢复前丢失: {settings_backup_name}"
                        )
                    final_presets = self._render_preset_names(project)
                    if final_presets != preset_names_before:
                        cleanup_errors.append(
                            "渲染预设列表未恢复到 Bridge 调用前状态: "
                            f"expected={preset_names_before!r}, observed={final_presets!r}"
                        )
                except Exception as exc:
                    cleanup_errors.append(
                        f"恢复临时 Deliver 设置异常，预设可能保留为 {settings_backup_name}: {exc}"
                    )
            if (
                (primary_error is not None or cleanup_errors)
                and output_cleanup_eligible
                and safe_to_delete
            ):
                for failed_output in managed_outputs:
                    if not failed_output.exists():
                        continue
                    try:
                        if not failed_output.is_file():
                            cleanup_errors.append(f"失败输出路径不是普通文件，拒绝删除: {failed_output}")
                        else:
                            failed_output.unlink()
                    except OSError as exc:
                        cleanup_errors.append(f"无法删除本次失败渲染的输出文件 {failed_output}: {exc}")

        if cleanup_errors:
            detail = "；".join(cleanup_errors)
            if primary_error is not None:
                raise ResolveBridgeError(f"{primary_error}；失败恢复: {detail}") from primary_error
            raise ResolveBridgeError(f"Bridge 渲染恢复失败: {detail}")
        if primary_error is not None:
            if isinstance(primary_error, InterruptedError):
                raise primary_error
            if isinstance(primary_error, ResolveBridgeError):
                raise primary_error
            if isinstance(primary_error, RenderContractError):
                raise ResolveBridgeError(str(primary_error)) from primary_error
            raise ResolveBridgeError(f"Resolve 渲染失败: {primary_error}") from primary_error
        if result_path is None:
            raise ResolveBridgeError("Resolve 渲染未返回结果路径")
        return result_path

    def render_queue(
        self,
        requests: tuple[RenderRequest, ...],
        progress: Callable[[float], None],
    ) -> tuple[str, ...]:
        """Add every owned job before starting Resolve once for the owned job IDs."""
        if not requests:
            return ()
        project, _ = self._current_project_timeline()
        if self._required_bool_call(project, "IsRenderingInProgress"):
            raise ResolveBridgeError("Resolve is already rendering; refusing to add batch jobs")

        def current_jobs() -> list[dict[str, Any]]:
            try:
                return validate_render_jobs(self._required_call(project, "GetRenderJobList"))
            except RenderContractError as exc:
                raise ResolveBridgeError(str(exc)) from exc

        queue_before = render_job_snapshot(current_jobs())
        known_ids = {job_id for job_id, _ in queue_before}
        owned_ids: list[str] = []
        outputs: list[Path] = []
        sidecars: list[tuple[Path, Path]] = []
        start_invoked = False
        started = False
        finished = False
        primary_error: Exception | None = None
        cleanup_errors: list[str] = []
        try:
            self._ensure_deliver_page()
            for request in requests:
                self.activate_timeline(request.expected_project_id, request.expected_timeline_id)
                project_now, timeline = self._current_project_timeline()
                # Keep the per-request project proxy aligned with the active
                # timeline as well; Resolve may hand back a refreshed project
                # wrapper after activation.
                project = project_now
                self._assert_timeline_id(
                    timeline, request.expected_timeline_id, "queue render", project_now, request.expected_project_id
                )
                timeline_name = str(self._required_call(timeline, "GetName") or "")
                if not timeline_name.startswith("__RVM_"):
                    raise ResolveBridgeError("queue rendering is restricted to task-owned timelines")
                output_name = request.filename.strip()
                output = Path(request.output_dir).expanduser().resolve() / output_name
                if not output_name or Path(output_name).name != output_name or output.suffix.lower() != ".mp4":
                    raise ResolveBridgeError("queue render output must be a simple .mp4 filename")
                sidecar = output.with_suffix(".srt") if request.expects_srt else None
                managed_outputs = (output,) if sidecar is None else (output, *self._srt_sidecar_paths(output))
                output.parent.mkdir(parents=True, exist_ok=True)
                if any(path.exists() for path in managed_outputs):
                    raise ResolveBridgeError(f"queue render output group already exists: {managed_outputs!r}")
                start_frame = self._read_int(timeline, "GetStartFrame")
                end_frame = self._read_int(timeline, "GetEndFrame")
                if start_frame is None or end_frame is None or end_frame <= start_frame:
                    raise ResolveBridgeError("could not read a valid timeline frame range")
                if request.render_mark_in is None and request.render_mark_out is None:
                    mark_in, mark_out = start_frame, end_frame - 1
                else:
                    relative_in, relative_out = request.render_mark_in, request.render_mark_out
                    if type(relative_in) is not int or type(relative_out) is not int:
                        raise ResolveBridgeError("queue render frozen I/O must contain both integer marks")
                    duration = end_frame - start_frame
                    if not 0 <= relative_in <= relative_out < duration:
                        raise ResolveBridgeError(
                            f"queue render frozen I/O is outside 0..{duration - 1}: "
                            f"{relative_in}/{relative_out}"
                        )
                    mark_in, mark_out = start_frame + relative_in, start_frame + relative_out
                if not self._required_bool_call(project, "LoadRenderPreset", request.preset.strip()):
                    raise ResolveBridgeError(f"could not load render preset: {request.preset}")
                if not self._required_bool_call(project, "SetRenderSettings", {
                    "SelectAllFrames": False, "MarkIn": mark_in, "MarkOut": mark_out,
                    "TargetDir": str(output.parent), "CustomName": output.stem, "ExportVideo": True,
                }):
                    raise ResolveBridgeError("could not configure queued render settings")
                # Resolve may replace the active project/timeline proxy while
                # loading a preset or applying render settings.  The proxy
                # captured before those calls can therefore point at a stale
                # timeline: writes may report success but affect an object
                # that is no longer used by AddRenderJob.  Re-read both
                # objects at this last-mile boundary and only then apply the
                # frozen track masks.
                project, timeline = self._current_project_timeline()
                self._assert_timeline_id(
                    timeline,
                    request.expected_timeline_id,
                    "refresh final queued render timeline",
                    project,
                    request.expected_project_id,
                )
                self._assert_current_timeline_id(
                    request.expected_timeline_id,
                    "apply final queued render track masks",
                    request.expected_project_id,
                )
                self._apply_queued_track_masks(timeline, request)
                self._assert_current_timeline_id(request.expected_timeline_id, "add queued render job", request.expected_project_id)
                queue_before_add = render_job_snapshot(current_jobs())
                queue_ids_before_add = {job_id for job_id, _ in queue_before_add}
                def claim_unreturned_job() -> str | None:
                    """Claim only the one provable side-effect job from a failed Add call."""
                    observed_jobs = current_jobs()
                    observed_snapshot = render_job_snapshot(observed_jobs)
                    candidates = {job_id for job_id, _ in observed_snapshot} - queue_ids_before_add
                    if len(candidates) != 1:
                        return None
                    candidate_id = next(iter(candidates))
                    if tuple(
                        entry for entry in observed_snapshot if entry[0] != candidate_id
                    ) != queue_before_add:
                        return None
                    candidate = next(job for job in observed_jobs if render_job_id(job) == candidate_id)
                    if (
                        candidate.get("TimelineName") == timeline_name
                        and candidate.get("MarkIn") == mark_in
                        and candidate.get("MarkOut") == mark_out
                        and candidate.get("OutputFilename") == output.name
                        and candidate.get("IsExportVideo") is True
                        and self._normalized_path(str(candidate.get("TargetDir") or ""))
                        == self._normalized_path(output.parent)
                    ):
                        return candidate_id
                    return None

                try:
                    raw_job_id = self._required_call(project, "AddRenderJob")
                except Exception:
                    claimed = claim_unreturned_job()
                    if claimed is not None:
                        owned_ids.append(claimed)
                    raise
                if not isinstance(raw_job_id, str) or not raw_job_id or raw_job_id in queue_ids_before_add:
                    claimed = claim_unreturned_job()
                    if claimed is not None:
                        owned_ids.append(claimed)
                    raise ResolveBridgeError(f"AddRenderJob returned an invalid or unowned ID: {raw_job_id!r}")
                # Ownership is recorded before post-add queue inspection so every
                # subsequent validation failure can roll this job back.
                owned_ids.append(raw_job_id)
                observed = current_jobs()
                observed_snapshot = render_job_snapshot(observed)
                observed_ids = {job_id for job_id, _ in observed_snapshot}
                expected_ids = known_ids | set(owned_ids) | {raw_job_id}
                if observed_ids != expected_ids:
                    raise ResolveBridgeError("render queue changed externally while adding batch jobs")
                existing_snapshot = tuple((job_id, job) for job_id, job in observed_snapshot if job_id in known_ids)
                if existing_snapshot != queue_before:
                    raise ResolveBridgeError("existing render queue changed while adding batch jobs")
                outputs.append(output)
                if sidecar is not None:
                    sidecars.append((output, sidecar))
            # Passing exactly our IDs prevents an operator's pre-existing jobs from being started.
            start_invoked = True
            start_result = self._required_call(project, "StartRendering", owned_ids)
            try:
                if not require_bool(start_result, "StartRendering"):
                    raise ResolveBridgeError("StartRendering returned failure")
            except RenderContractError as exc:
                raise ResolveBridgeError(str(exc)) from exc
            started = True
            for index, job_id in enumerate(owned_ids, start=1):
                wait_for_render(
                    lambda identifier: self._required_call(project, "GetRenderJobStatus", identifier),
                    lambda: self._required_call(project, "IsRenderingInProgress"), job_id,
                    getattr(self, "_render_timeout_seconds", RENDER_TIMEOUT_SECONDS),
                    getattr(self, "_render_poll_interval_seconds", RENDER_POLL_INTERVAL_SECONDS),
                    lambda value, index=index: progress((index - 1 + value) / len(owned_ids)),
                )
            finished = True
            for output, sidecar in sidecars:
                candidates = [
                    path for path in self._srt_sidecar_paths(output)
                    if path.is_file() and path.stat().st_size > 0
                ]
                if len(candidates) != 1:
                    raise ResolveBridgeError(
                        f"queued clean render did not produce one non-empty SRT sidecar: {candidates!r}"
                    )
                if candidates[0] != sidecar:
                    candidates[0].replace(sidecar)
            for output in outputs:
                if not output.is_file() or output.stat().st_size <= 0:
                    raise ResolveBridgeError(f"queued render did not produce a non-empty output: {output}")
            progress(1.0)
        except Exception as exc:
            primary_error = exc
        finally:
            safe_to_delete = True
            if owned_ids:
                try:
                    rendering = self._required_bool_call(project, "IsRenderingInProgress")
                    if rendering and start_invoked and started and not finished:
                        self._required_bool_call(project, "StopRendering")
                        deadline = time.monotonic() + getattr(
                            self, "_render_stop_timeout_seconds", RENDER_STOP_TIMEOUT_SECONDS
                        )
                        while self._required_bool_call(project, "IsRenderingInProgress") and time.monotonic() < deadline:
                            time.sleep(0.1)
                        rendering = self._required_bool_call(project, "IsRenderingInProgress")
                    if rendering:
                        safe_to_delete = False
                        cleanup_errors.append("Resolve is rendering or ownership is ambiguous; owned jobs retained")
                except Exception as exc:
                    safe_to_delete = False
                    cleanup_errors.append(f"could not prove queued render stopped: {exc}")
            if owned_ids and safe_to_delete:
                for job_id in owned_ids:
                    try:
                        if not self._required_bool_call(project, "DeleteRenderJob", job_id):
                            cleanup_errors.append(f"could not delete owned queue job: {job_id}")
                    except Exception as exc:
                        cleanup_errors.append(f"could not delete owned queue job {job_id}: {exc}")
            try:
                if render_job_snapshot(current_jobs()) != queue_before:
                    cleanup_errors.append("render queue was not restored to its pre-batch snapshot")
            except Exception as exc:
                cleanup_errors.append(f"could not verify final render queue snapshot: {exc}")
            if primary_error is not None:
                # Queue-first batches are an operator-auditable workflow. Keep any
                # files Resolve did produce when validation fails, rather than
                # deleting the evidence and leaving only an opaque batch error.
                retained_outputs = tuple(
                    str(path)
                    for path in (*outputs, *(path for output, _sidecar in sidecars for path in self._srt_sidecar_paths(output)))
                    if path.is_file() and path.stat().st_size > 0
                )
                if retained_outputs:
                    primary_error = ResolveBridgeError(
                        f"{primary_error}；已保留已生成文件，便于核对: {'；'.join(retained_outputs)}"
                    )
        if cleanup_errors:
            detail = "; ".join(cleanup_errors)
            if primary_error is not None:
                raise ResolveBridgeError(f"{primary_error}; queue recovery failed: {detail}") from primary_error
            raise ResolveBridgeError(f"queued render recovery failed: {detail}")
        if primary_error is not None:
            if isinstance(primary_error, (InterruptedError, ResolveBridgeError)):
                raise primary_error
            raise ResolveBridgeError(f"queued render failed: {primary_error}") from primary_error
        return tuple(str(path) for path in outputs)

    def export_srt(self, output_path: str) -> str:
        raise ResolveBridgeError("Resolve SRT 导出 API 尚未完成 POC")

    def prepare_automation_timeline(
        self,
        task_id: str,
        expected_source_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> str:
        normalized_task_id = self._normalize_task_id(task_id)
        project, timeline = self._current_project_timeline()
        timeline_name = f"__RVM__{normalized_task_id}"
        duplicate = None
        timeline_ids_before: set[str] = set()
        source_id = ""
        duplicate_id = ""
        try:
            source_id = self._assert_timeline_id(
                timeline,
                expected_source_timeline_id,
                "创建自动化时间线",
                project,
                expected_project_id,
            )
            if not source_id:
                raise ResolveBridgeError("源时间线没有唯一 ID，拒绝创建自动化副本")
            inventory_before = self._timeline_inventory(project)
            timeline_ids_before = {entry[2] for entry in inventory_before}
            existing_names = {entry[1] for entry in inventory_before}
            if timeline_name in existing_names:
                raise ResolveBridgeError(f"自动化时间线已存在: {timeline_name}")
            if source_id not in timeline_ids_before:
                raise ResolveBridgeError("当前源时间线不在工程时间线库存中")
            self._assert_current_timeline_id(
                source_id,
                "复制自动化时间线",
                expected_project_id,
            )
            duplicate = timeline.DuplicateTimeline(timeline_name)
            if duplicate is None:
                raise ResolveBridgeError("复制自动化时间线失败")
            duplicate_name = str(duplicate.GetName() or "")
            duplicate_id = str(self._required_call(duplicate, "GetUniqueId") or "")
            if not duplicate_id:
                raise ResolveBridgeError("自动化时间线没有唯一 ID")
            if duplicate_name != timeline_name:
                raise ResolveBridgeError(f"自动化时间线名称不符合预期: {duplicate_name}")
            if duplicate_id == source_id:
                raise ResolveBridgeError("自动化时间线与原时间线 ID 相同")
            self._copy_timeline_io_marks(timeline, duplicate)
            observed_project, observed_timeline = self._current_project_timeline()
            observed_id = self._assert_timeline_id(
                observed_timeline,
                None,
                "确认复制后的当前时间线",
                observed_project,
                expected_project_id,
            )
            if observed_id == source_id:
                if not project.SetCurrentTimeline(duplicate):
                    raise ResolveBridgeError("无法切换到自动化时间线")
            elif observed_id != duplicate_id:
                raise ResolveBridgeError(
                    "复制自动化时间线期间当前选择发生变化: "
                    f"source={source_id!r}, duplicate={duplicate_id!r}, observed={observed_id!r}"
                )
            self._assert_current_timeline_id(
                duplicate_id,
                "确认自动化时间线",
                expected_project_id,
            )
            inventory_after = self._timeline_inventory(project)
            timeline_ids_after = {entry[2] for entry in inventory_after}
            expected_ids = timeline_ids_before | {duplicate_id}
            if timeline_ids_after != expected_ids:
                raise ResolveBridgeError(
                    "复制后时间线身份异常: "
                    f"expected={sorted(expected_ids)!r}, observed={sorted(timeline_ids_after)!r}"
                )
            return duplicate_id
        except Exception as exc:
            rollback_errors: list[str] = []
            if duplicate is not None:
                current_id = ""
                try:
                    current = self._required_call(project, "GetCurrentTimeline")
                    current_id = str(self._required_call(current, "GetUniqueId") or "")
                    if not current_id:
                        rollback_errors.append("无法读取失败回滚时的当前时间线 ID")
                    elif current_id == duplicate_id:
                        if not self._required_bool_call(project, "SetCurrentTimeline", timeline):
                            rollback_errors.append("无法切回源时间线")
                        else:
                            current_id = self._assert_current_timeline_id(
                                source_id,
                                "确认失败回滚源时间线",
                                expected_project_id,
                            )
                except Exception as restore_exc:
                    rollback_errors.append(str(restore_exc))
                if (
                    duplicate_id
                    and source_id
                    and duplicate_id != source_id
                    and current_id != duplicate_id
                    and not rollback_errors
                ):
                    delete_error: str | None = None
                    try:
                        media_pool = self._required_call(project, "GetMediaPool")
                        try:
                            if not self._required_bool_call(
                                media_pool, "DeleteTimelines", [duplicate]
                            ):
                                delete_error = "DeleteTimelines 返回失败"
                        except Exception as delete_exc:
                            delete_error = str(delete_exc)
                        remaining_ids = {
                            entry[2] for entry in self._timeline_inventory(project)
                        }
                        if remaining_ids != timeline_ids_before:
                            detail = "失败清理后自动化时间线仍存在或库存异常"
                            if delete_error:
                                detail = f"{delete_error}；{detail}"
                            rollback_errors.append(detail)
                    except Exception as cleanup_exc:
                        rollback_errors.append(f"删除失败创建的自动化时间线异常: {cleanup_exc}")
                elif duplicate_id == source_id:
                    rollback_errors.append("副本 ID 与源时间线相同，拒绝自动删除")
                elif not duplicate_id:
                    rollback_errors.append("副本缺少唯一 ID，无法安全删除")
                elif current_id == duplicate_id:
                    rollback_errors.append("失败创建的自动化时间线仍被选中，拒绝删除")
            detail = str(exc) if isinstance(exc, ResolveBridgeError) else f"准备自动化时间线失败: {exc}"
            if rollback_errors:
                detail = f"{detail}；失败恢复或清理不完整: {'；'.join(rollback_errors)}"
            raise ResolveBridgeError(detail) from exc

    def discard_automation_timeline(
        self,
        task_id: str,
        expected_project_id: str | None = None,
        expected_current_timeline_id: str | None = None,
    ) -> None:
        normalized_task_id = self._normalize_task_id(task_id)
        timeline_name = f"__RVM__{normalized_task_id}"
        folder_name = f"__RVM_MEDIA__{normalized_task_id}"
        project, current_timeline = self._current_project_timeline()
        current_timeline_id = self._assert_timeline_id(
            current_timeline,
            expected_current_timeline_id,
            "清理自动化资源",
            project,
            expected_project_id,
        )
        if self._required_bool_call(project, "IsRenderingInProgress"):
            raise ResolveBridgeError("Resolve 正在渲染，拒绝删除自动化时间线或媒体")
        if not current_timeline_id:
            raise ResolveBridgeError("当前时间线没有唯一 ID，拒绝清理自动化资源")

        timeline_inventory = self._timeline_inventory(project)
        timeline_ids_before = {entry[2] for entry in timeline_inventory}
        timeline_matches = [entry for entry in timeline_inventory if entry[1] == timeline_name]
        if len(timeline_matches) > 1:
            raise ResolveBridgeError(f"自动化时间线名称不唯一，拒绝清理: {timeline_name}")
        target_timeline = timeline_matches[0] if timeline_matches else None
        if target_timeline is not None and target_timeline[2] == current_timeline_id:
            raise ResolveBridgeError("拒绝删除当前仍选中的自动化时间线")

        media_pool = self._required_call(project, "GetMediaPool")
        if media_pool is None:
            raise ResolveBridgeError("无法读取当前工程媒体池")
        root_folder = self._required_call(media_pool, "GetRootFolder")
        current_folder = self._required_call(media_pool, "GetCurrentFolder")
        if root_folder is None or current_folder is None:
            raise ResolveBridgeError("无法读取媒体池根文件夹或当前文件夹")
        current_folder_id = str(self._required_call(current_folder, "GetUniqueId") or "")
        if not current_folder_id:
            raise ResolveBridgeError("当前媒体池文件夹缺少唯一 ID，拒绝清理")
        root_inventory = self._root_folder_inventory(root_folder)
        root_folder_ids_before = {entry[2] for entry in root_inventory}
        folder_matches = [
            entry for entry in root_inventory if entry[1] == folder_name
        ]
        if len(folder_matches) > 1:
            raise ResolveBridgeError(f"自动化媒体池文件夹名称不唯一，拒绝清理: {folder_name}")
        target_folder_entry = folder_matches[0] if folder_matches else None
        target_folder = target_folder_entry[0] if target_folder_entry else None
        target_folder_id = None
        folder_clips: list[Any] = []
        if target_folder is not None:
            target_folder_id = target_folder_entry[2]
            if target_folder_id == current_folder_id:
                raise ResolveBridgeError("拒绝删除当前仍选中的自动化媒体池文件夹")
            nested = self._required_call(target_folder, "GetSubFolderList")
            if not isinstance(nested, (list, tuple)) or nested:
                raise ResolveBridgeError("自动化媒体池文件夹包含未知子文件夹，拒绝清理")
            raw_clips = self._required_call(target_folder, "GetClipList")
            if not isinstance(raw_clips, (list, tuple)) or len(raw_clips) > 1:
                raise ResolveBridgeError("自动化媒体池文件夹内容不符合单素材所有权契约")
            folder_clips = list(raw_clips)
            for clip in folder_clips:
                clip_id = str(self._required_call(clip, "GetUniqueId") or "")
                clip_path = self._media_item_path(clip)
                if not clip_id or not clip_path or Path(clip_path).suffix.lower() != ".mp4":
                    raise ResolveBridgeError("自动化媒体池文件夹包含身份或类型无效的素材")

        if target_timeline is None and target_folder is None:
            return

        def verify_runtime_guard() -> None:
            self._assert_current_timeline_id(
                expected_current_timeline_id or current_timeline_id,
                "继续清理自动化资源",
                expected_project_id,
            )
            if self._required_bool_call(project, "IsRenderingInProgress"):
                raise ResolveBridgeError("Resolve 开始渲染，拒绝继续清理自动化资源")
            observed_timeline = self._required_call(project, "GetCurrentTimeline")
            observed_timeline_id = str(
                self._required_call(observed_timeline, "GetUniqueId") or ""
            )
            if observed_timeline_id != current_timeline_id:
                raise ResolveBridgeError("清理期间当前时间线发生变化")
            observed_folder = self._required_call(media_pool, "GetCurrentFolder")
            observed_folder_id = str(
                self._required_call(observed_folder, "GetUniqueId") or ""
            )
            if observed_folder_id != current_folder_id:
                raise ResolveBridgeError("清理期间当前媒体池文件夹发生变化")

        cleanup_errors: list[str] = []
        if target_timeline is not None:
            target_object, _, target_id = target_timeline
            try:
                verify_runtime_guard()
                current_ids = {entry[2] for entry in self._timeline_inventory(project)}
                if current_ids != timeline_ids_before:
                    raise ResolveBridgeError("删除前工程时间线库存发生变化")
                delete_error: str | None = None
                try:
                    if not self._required_bool_call(
                        media_pool, "DeleteTimelines", [target_object]
                    ):
                        delete_error = "DeleteTimelines 返回失败"
                except Exception as exc:
                    delete_error = str(exc)
                remaining_ids = {entry[2] for entry in self._timeline_inventory(project)}
                expected_ids = timeline_ids_before - {target_id}
                if remaining_ids != expected_ids:
                    detail = "删除后自动化时间线库存不符合预期"
                    if delete_error:
                        detail = f"{delete_error}；{detail}"
                    cleanup_errors.append(detail)
            except Exception as exc:
                cleanup_errors.append(f"删除自动化时间线异常: {exc}")
        if target_folder is not None and not cleanup_errors:
            try:
                verify_runtime_guard()
                current_folder_ids = {
                    entry[2] for entry in self._root_folder_inventory(root_folder)
                }
                if current_folder_ids != root_folder_ids_before:
                    raise ResolveBridgeError("删除前媒体池根文件夹库存发生变化")
                if folder_clips:
                    clip_delete_error: str | None = None
                    try:
                        if not self._required_bool_call(
                            media_pool, "DeleteClips", folder_clips
                        ):
                            clip_delete_error = "DeleteClips 返回失败"
                    except Exception as exc:
                        clip_delete_error = str(exc)
                    raw_remaining_clips = self._required_call(target_folder, "GetClipList")
                    if not isinstance(raw_remaining_clips, (list, tuple)):
                        raise ResolveBridgeError("删除后自动化媒体池文件夹素材列表无效")
                    if raw_remaining_clips:
                        detail = "删除后自动化媒体池文件夹仍包含素材"
                        if clip_delete_error:
                            detail = f"{clip_delete_error}；{detail}"
                        raise ResolveBridgeError(detail)
                verify_runtime_guard()
                current_folder_ids = {
                    entry[2] for entry in self._root_folder_inventory(root_folder)
                }
                if current_folder_ids != root_folder_ids_before:
                    raise ResolveBridgeError("删除文件夹前媒体池根文件夹库存发生变化")
                folder_delete_error: str | None = None
                try:
                    if not self._required_bool_call(
                        media_pool, "DeleteFolders", [target_folder]
                    ):
                        folder_delete_error = "DeleteFolders 返回失败"
                except Exception as exc:
                    folder_delete_error = str(exc)
                remaining_folder_ids = {
                    entry[2] for entry in self._root_folder_inventory(root_folder)
                }
                expected_folder_ids = root_folder_ids_before - {target_folder_id}
                if remaining_folder_ids != expected_folder_ids:
                    detail = "删除后自动化媒体池根文件夹库存不符合预期"
                    if folder_delete_error:
                        detail = f"{folder_delete_error}；{detail}"
                    raise ResolveBridgeError(detail)
            except Exception as exc:
                cleanup_errors.append(f"删除自动化媒体池资源异常: {exc}")
        try:
            verify_runtime_guard()
        except Exception as exc:
            cleanup_errors.append(str(exc))
        if cleanup_errors:
            raise ResolveBridgeError("自动化资源清理不完整: " + "；".join(cleanup_errors))

    def reimport_clean_asset(
        self,
        media_path: str,
        task_id: str,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        normalized_task_id = self._normalize_task_id(task_id)
        media = Path(media_path).expanduser()
        if not media.is_absolute():
            raise ResolveBridgeError(f"回导素材必须使用绝对路径: {media}")
        media = media.resolve()
        if not media.is_file():
            raise ResolveBridgeError(f"回导素材不是存在的普通文件: {media}")
        if media.suffix.lower() != ".mp4":
            raise ResolveBridgeError(f"回导只接受单个 MP4 纯净素材: {media}")

        project, timeline = self._current_project_timeline()
        pinned_timeline_id = self._assert_timeline_id(
            timeline,
            expected_timeline_id,
            "回导纯净版素材",
            project,
            expected_project_id,
        )
        expected_timeline_name = f"__RVM__{normalized_task_id}"
        actual_timeline_name = str(self._required_call(timeline, "GetName") or "")
        if actual_timeline_name != expected_timeline_name:
            raise ResolveBridgeError(
                f"当前时间线不是本任务的自动化副本: {actual_timeline_name!r} != {expected_timeline_name!r}"
            )
        if self._verify_completed_reimport(timeline, media):
            return

        video_before = self._track_item_ids(timeline, "video")
        audio_before = self._track_item_ids(timeline, "audio")
        video_count_before = len(video_before)
        audio_count_before = len(audio_before)
        media_pool = self._required_call(project, "GetMediaPool")
        if media_pool is None:
            raise ResolveBridgeError("无法读取当前工程媒体池")
        root_folder = self._required_call(media_pool, "GetRootFolder")
        original_folder = self._required_call(media_pool, "GetCurrentFolder")
        if root_folder is None or original_folder is None:
            raise ResolveBridgeError("无法读取媒体池根文件夹或当前文件夹")
        folder_name = f"__RVM_MEDIA__{normalized_task_id}"
        existing_folders = self._required_call(root_folder, "GetSubFolderList") or []
        if any(str(self._required_call(folder, "GetName") or "") == folder_name for folder in existing_folders):
            raise ResolveBridgeError(f"自动化媒体池文件夹已存在但专用轨道不完整: {folder_name}")

        video_add_attempted = False
        audio_add_attempted = False
        created_video_index: int | None = None
        created_audio_index: int | None = None
        created_folder = None
        imported_item = None
        try:
            self._assert_current_timeline_id(
                pinned_timeline_id,
                "新增 CLEAN_VIDEO 轨道",
                expected_project_id,
            )
            video_add_attempted = True
            if not self._required_call(timeline, "AddTrack", "video"):
                raise ResolveBridgeError("新增 CLEAN_VIDEO 视频轨失败")
            video_index = int(self._required_call(timeline, "GetTrackCount", "video") or 0)
            if video_index != video_count_before + 1:
                raise ResolveBridgeError(f"新增视频轨没有追加到末尾: {video_count_before} -> {video_index}")
            video_after_add = self._track_item_ids(timeline, "video")
            if video_after_add[:video_count_before] != video_before or video_after_add[-1]:
                raise ResolveBridgeError("新增视频轨的位置或初始内容不符合预期")
            created_video_index = video_index
            if not self._required_call(timeline, "SetTrackName", "video", video_index, "CLEAN_VIDEO"):
                raise ResolveBridgeError("命名 CLEAN_VIDEO 视频轨失败")

            audio_options: Any = {"audioType": "stereo", "index": 1} if audio_count_before else "stereo"
            self._assert_current_timeline_id(
                pinned_timeline_id,
                "新增 DIA_SUM 轨道",
                expected_project_id,
            )
            audio_add_attempted = True
            if not self._required_call(timeline, "AddTrack", "audio", audio_options):
                raise ResolveBridgeError("新增 DIA_SUM stereo 音频轨失败")
            audio_index = 1
            if int(self._required_call(timeline, "GetTrackCount", "audio") or 0) != audio_count_before + 1:
                raise ResolveBridgeError("新增 DIA_SUM 后音频轨数量不符合预期")
            audio_after_add = self._track_item_ids(timeline, "audio")
            expected_audio_after = [[], *audio_before] if audio_count_before else [[]]
            if audio_after_add != expected_audio_after:
                raise ResolveBridgeError("新增 DIA_SUM 没有以空轨状态插入音频第 1 轨")
            created_audio_index = audio_index
            if not self._required_call(timeline, "SetTrackName", "audio", audio_index, "DIA_SUM"):
                raise ResolveBridgeError("命名 DIA_SUM 音频轨失败")
            if self._track_names(timeline, "video")[video_index - 1] != "CLEAN_VIDEO":
                raise ResolveBridgeError("CLEAN_VIDEO 名称读回不一致")
            if self._track_names(timeline, "audio")[audio_index - 1] != "DIA_SUM":
                raise ResolveBridgeError("DIA_SUM 名称读回不一致")
            subtype = str(self._required_call(timeline, "GetTrackSubType", "audio", audio_index) or "")
            if subtype.lower() != "stereo":
                raise ResolveBridgeError(f"DIA_SUM 不是 stereo 音频轨: {subtype!r}")
            if self._track_item_ids(timeline, "video")[:video_count_before] != video_before:
                raise ResolveBridgeError("新增 CLEAN_VIDEO 后原视频轨素材身份或顺序发生变化")
            if self._track_item_ids(timeline, "audio")[1:] != audio_before:
                raise ResolveBridgeError("插入 DIA_SUM 后原音频轨素材身份未完整顺延")

            self._assert_current_timeline_id(
                pinned_timeline_id,
                "创建自动化媒体池文件夹",
                expected_project_id,
            )
            created_folder = self._required_call(media_pool, "AddSubFolder", root_folder, folder_name)
            if created_folder is None:
                raise ResolveBridgeError("创建自动化媒体池文件夹失败")
            if not self._required_call(media_pool, "SetCurrentFolder", created_folder):
                raise ResolveBridgeError("无法切换到自动化媒体池文件夹")
            self._assert_current_timeline_id(
                pinned_timeline_id,
                "导入纯净版媒体",
                expected_project_id,
            )
            imported_items = self._required_call(media_pool, "ImportMedia", [str(media)]) or []
            if not isinstance(imported_items, (list, tuple)) or len(imported_items) != 1:
                raise ResolveBridgeError("ImportMedia 必须返回一个新 MediaPoolItem")
            imported_item = imported_items[0]
            imported_id = str(self._required_call(imported_item, "GetUniqueId") or "")
            if not imported_id:
                raise ResolveBridgeError("ImportMedia 返回的 MediaPoolItem 没有唯一 ID")
            if self._normalized_path(self._media_item_path(imported_item)) != self._normalized_path(media):
                raise ResolveBridgeError("ImportMedia 返回对象的源路径与请求路径不一致")

            before_ids = {
                "video": set().union(*video_before) if video_before else set(),
                "audio": set().union(*audio_before) if audio_before else set(),
            }
            record_frame = int(self._required_call(timeline, "GetStartFrame"))
            clip_infos = [
                {
                    "mediaPoolItem": imported_item,
                    "mediaType": 1,
                    "trackIndex": video_index,
                    "recordFrame": record_frame,
                },
                {
                    "mediaPoolItem": imported_item,
                    "mediaType": 2,
                    "trackIndex": audio_index,
                    "recordFrame": record_frame,
                },
            ]
            self._assert_current_timeline_id(
                pinned_timeline_id,
                "放置纯净版媒体",
                expected_project_id,
            )
            self._required_call(media_pool, "AppendToTimeline", clip_infos)
            placed = self._new_timeline_items(timeline, before_ids)
            relevant = [item for item in placed if item["media_pool_item_id"] == imported_id]
            expected_locations = {("video", video_index), ("audio", audio_index)}
            actual_locations = {(item["track_type"], item["track_index"]) for item in relevant}
            if len(relevant) != 2 or actual_locations != expected_locations:
                raise ResolveBridgeError(
                    f"纯净 MP4 未精确落到专用轨道: expected={sorted(expected_locations)!r}, "
                    f"actual={sorted(actual_locations)!r}"
                )
            if any(item["start"] != record_frame for item in relevant):
                raise ResolveBridgeError(f"专用轨道素材没有从 recordFrame={record_frame} 开始")
            if any(not isinstance(item["duration"], (int, float)) or item["duration"] <= 0 for item in relevant):
                raise ResolveBridgeError("专用轨道素材时长无效")
            if len({(item["start"], item["end"], item["duration"]) for item in relevant}) != 1:
                raise ResolveBridgeError("专用视频与音频范围不一致")
            if not self._required_call(media_pool, "SetCurrentFolder", original_folder):
                raise ResolveBridgeError("回导完成后无法恢复原媒体池文件夹")
        except Exception as exc:
            rollback_errors: list[str] = []
            try:
                if not self._required_call(media_pool, "SetCurrentFolder", original_folder):
                    rollback_errors.append("无法恢复原媒体池文件夹")
            except Exception as rollback_exc:
                rollback_errors.append(str(rollback_exc))
            if imported_item is not None:
                try:
                    imported_id = str(self._required_call(imported_item, "GetUniqueId") or "")
                    misplaced_items = self._timeline_items_for_media_pool_id(timeline, imported_id)
                    if misplaced_items and not self._required_call(
                        timeline,
                        "DeleteClips",
                        misplaced_items,
                        False,
                    ):
                        rollback_errors.append("无法删除失败回导创建的时间线项")
                except Exception as rollback_exc:
                    rollback_errors.append(str(rollback_exc))
            if created_audio_index is not None:
                try:
                    if not self._required_call(timeline, "DeleteTrack", "audio", created_audio_index):
                        rollback_errors.append("无法删除失败回导创建的 DIA_SUM")
                except Exception as rollback_exc:
                    rollback_errors.append(str(rollback_exc))
            elif audio_add_attempted and int(self._safe_call(timeline, "GetTrackCount", "audio", default=0) or 0) != audio_count_before:
                rollback_errors.append("新增音轨位置不可安全识别，未自动删除")
            if created_video_index is not None:
                try:
                    if not self._required_call(timeline, "DeleteTrack", "video", created_video_index):
                        rollback_errors.append("无法删除失败回导创建的 CLEAN_VIDEO")
                except Exception as rollback_exc:
                    rollback_errors.append(str(rollback_exc))
            elif video_add_attempted and int(self._safe_call(timeline, "GetTrackCount", "video", default=0) or 0) != video_count_before:
                rollback_errors.append("新增视频轨位置不可安全识别，未自动删除")
            if imported_item is not None:
                try:
                    if not self._required_call(media_pool, "DeleteClips", [imported_item]):
                        rollback_errors.append("无法删除失败回导导入的媒体项")
                except Exception as rollback_exc:
                    rollback_errors.append(str(rollback_exc))
            if created_folder is not None:
                try:
                    if not self._required_call(media_pool, "DeleteFolders", [created_folder]):
                        rollback_errors.append("无法删除失败回导创建的媒体池文件夹")
                except Exception as rollback_exc:
                    rollback_errors.append(str(rollback_exc))
            detail = str(exc) if isinstance(exc, ResolveBridgeError) else f"回导纯净素材失败: {exc}"
            if rollback_errors:
                detail = f"{detail}；失败回滚不完整: {'；'.join(rollback_errors)}"
            raise ResolveBridgeError(detail) from exc

    def prepare_task_timeline(
        self,
        task_id: str,
        source_timeline_id: str,
        version: str,
        expected_project_id: str,
    ) -> str:
        """Create one owned delivery copy; source identity is always read back."""
        normalized_task_id = self._normalize_task_id(task_id)
        normalized_version = str(version).strip().upper()
        if not re.fullmatch(r"[A-Z0-9_-]{1,32}", normalized_version):
            raise ResolveBridgeError(f"invalid task timeline version: {version!r}")
        project, source = self._current_project_timeline()
        source_id = self._assert_timeline_id(
            source, source_timeline_id, "create task timeline", project, expected_project_id
        )
        name = f"__RVM_{normalized_task_id}_{source_id}_{normalized_version}"
        inventory_before = self._timeline_inventory(project)
        if name in {entry[1] for entry in inventory_before}:
            raise ResolveBridgeError(f"task timeline already exists: {name}")
        duplicate = self._required_call(source, "DuplicateTimeline", name)
        if duplicate is None:
            raise ResolveBridgeError("DuplicateTimeline returned no task timeline")
        duplicate_id = str(self._required_call(duplicate, "GetUniqueId") or "")
        duplicate_name = str(self._required_call(duplicate, "GetName") or "")
        if not duplicate_id or duplicate_id == source_id or duplicate_name != name:
            raise ResolveBridgeError("task timeline identity readback failed")
        try:
            self._copy_timeline_io_marks(source, duplicate)
            if not self._required_bool_call(project, "SetCurrentTimeline", duplicate):
                raise ResolveBridgeError("could not select the new task timeline")
            self._wait_for_current_timeline_id(
                duplicate_id,
                "verify task timeline",
                expected_project_id,
            )
            self._place_task_timeline_in_bin(
                project,
                duplicate,
                duplicate_id,
                expected_project_id,
            )
            after_ids = {entry[2] for entry in self._timeline_inventory(project)}
            expected_ids = {entry[2] for entry in inventory_before} | {duplicate_id}
            if after_ids != expected_ids:
                raise ResolveBridgeError("task timeline inventory changed unexpectedly")
            return duplicate_id
        except Exception as exc:
            # This is the only creation rollback. It targets the exact object we
            # just received, never an inferred name.
            try:
                self._required_bool_call(project, "SetCurrentTimeline", source)
                self._assert_current_timeline_id(source_id, "restore source after task creation", expected_project_id)
                media_pool = self._required_call(project, "GetMediaPool")
                if not self._required_bool_call(media_pool, "DeleteTimelines", [duplicate]):
                    raise ResolveBridgeError("could not remove failed task timeline")
            except Exception as rollback_exc:
                raise ResolveBridgeError(
                    f"task timeline creation failed: {exc}; exact-ID rollback failed: {rollback_exc}"
                ) from exc
            raise ResolveBridgeError(f"task timeline creation failed and was rolled back: {exc}") from exc

    def rename_audio_tracks(
        self,
        names_by_index: Mapping[int, str],
        expected_timeline_id: str,
        expected_project_id: str,
    ) -> None:
        project, timeline = self._current_project_timeline()
        self._assert_timeline_id(timeline, expected_timeline_id, "rename task audio tracks", project, expected_project_id)
        count = int(self._required_call(timeline, "GetTrackCount", "audio") or 0)
        if not names_by_index or any(type(index) is not int or index < 1 or index > count for index in names_by_index):
            raise ResolveBridgeError("audio track rename references a missing track")
        values = [str(name).strip() for name in names_by_index.values()]
        if any(not value for value in values) or len(set(values)) != len(values):
            raise ResolveBridgeError("audio track rename names must be non-empty and unique")
        current_names = {
            index: str(self._required_call(timeline, "GetTrackName", "audio", index) or "")
            for index in range(1, count + 1)
        }
        final_names = {
            index: names_by_index.get(index, current_names[index]).strip()
            for index in range(1, count + 1)
        }
        if any(not name for name in final_names.values()) or len(set(final_names.values())) != count:
            raise ResolveBridgeError("audio track rename would create duplicate or empty track names")
        changed: list[int] = []
        try:
            for index, name in sorted(names_by_index.items()):
                self._assert_current_timeline_id(expected_timeline_id, "rename task audio track", expected_project_id)
                if current_names[index] == name:
                    continue
                if not self._required_bool_call(timeline, "SetTrackName", "audio", index, name):
                    raise ResolveBridgeError(f"SetTrackName failed for A{index}")
                observed = str(self._required_call(timeline, "GetTrackName", "audio", index) or "")
                if observed != name:
                    raise ResolveBridgeError(f"SetTrackName readback failed for A{index}: {observed!r}")
                changed.append(index)
        except Exception as exc:
            rollback_errors: list[str] = []
            for index in reversed(changed):
                try:
                    if not self._required_bool_call(timeline, "SetTrackName", "audio", index, current_names[index]):
                        raise ResolveBridgeError("SetTrackName returned failure")
                    observed = str(self._required_call(timeline, "GetTrackName", "audio", index) or "")
                    if observed != current_names[index]:
                        raise ResolveBridgeError(f"readback={observed!r}")
                except Exception as rollback_exc:
                    rollback_errors.append(f"A{index}: {rollback_exc}")
            if rollback_errors:
                raise ResolveBridgeError(
                    f"audio track rename failed: {exc}; rollback failed: {', '.join(rollback_errors)}"
                ) from exc
            raise ResolveBridgeError(f"audio track rename failed and was rolled back: {exc}") from exc

    def audio_tracks_with_media(self, project_id: str, timeline_id: str) -> tuple[int, ...]:
        self.activate_timeline(project_id, timeline_id)
        project, timeline = self._current_project_timeline()
        self._assert_timeline_id(timeline, timeline_id, "inspect source audio material", project, project_id)
        count = int(self._required_call(timeline, "GetTrackCount", "audio") or 0)
        occupied: list[int] = []
        for index in range(1, count + 1):
            items = self._required_call(timeline, "GetItemListInTrack", "audio", index)
            if not isinstance(items, (list, tuple)):
                raise ResolveBridgeError(f"GetItemListInTrack returned invalid data for A{index}")
            if items:
                occupied.append(index)
        return tuple(occupied)

    def discard_timeline_by_id(self, timeline_id: str, expected_project_id: str) -> None:
        project, current = self._current_project_timeline()
        current_id = self._assert_timeline_id(current, None, "delete task timeline", project, expected_project_id)
        if self._required_bool_call(project, "IsRenderingInProgress"):
            raise ResolveBridgeError("Resolve is rendering; refusing task-timeline cleanup")
        matches = [entry for entry in self._timeline_inventory(project) if entry[2] == timeline_id]
        if len(matches) != 1:
            raise ResolveBridgeError(f"manifest timeline ID is not uniquely present: {timeline_id}")
        target, name, target_id = matches[0]
        if target_id == current_id:
            raise ResolveBridgeError("refusing to delete the current task timeline")
        if not name.startswith("__RVM_"):
            raise ResolveBridgeError("refusing to delete a non-task timeline")
        media_pool = self._required_call(project, "GetMediaPool")
        if not self._required_bool_call(media_pool, "DeleteTimelines", [target]):
            raise ResolveBridgeError(f"DeleteTimelines failed for manifest ID: {timeline_id}")
        if any(entry[2] == timeline_id for entry in self._timeline_inventory(project)):
            raise ResolveBridgeError(f"deleted task timeline remained in inventory: {timeline_id}")

    def discard_empty_task_timeline_bin(self, expected_project_id: str) -> None:
        project, current = self._current_project_timeline()
        self._assert_timeline_id(
            current,
            None,
            "delete empty task timeline Bin",
            project,
            expected_project_id,
        )
        media_pool = self._required_call(project, "GetMediaPool")
        root_folder = self._required_call(media_pool, "GetRootFolder")
        before = self._root_folder_inventory(root_folder)
        current_folder = self._required_call(media_pool, "GetCurrentFolder")
        current_folder_id = str(self._required_call(current_folder, "GetUniqueId") or "")
        owned_matches: list[tuple[Any, str, str]] = []
        for bin_name in (TASK_TIMELINE_BIN_NAME, LEGACY_TASK_TIMELINE_BIN_NAME):
            matches = [entry for entry in before if entry[1] == bin_name]
            if len(matches) > 1:
                raise ResolveBridgeError(
                    f"dedicated task timeline Bin name is not unique: {bin_name}"
                )
            owned_matches.extend(matches)
        for target_folder, _, target_folder_id in owned_matches:
            clips = self._required_call(target_folder, "GetClipList")
            children = self._required_call(target_folder, "GetSubFolderList")
            if not isinstance(clips, (list, tuple)) or not isinstance(children, (list, tuple)):
                raise ResolveBridgeError("dedicated task timeline Bin inventory is invalid")
            if clips or children or current_folder_id == target_folder_id:
                continue
            if not self._required_bool_call(media_pool, "DeleteFolders", [target_folder]):
                raise ResolveBridgeError("DeleteFolders failed for empty task timeline Bin")
            after = self._root_folder_inventory(root_folder)
            if any(entry[2] == target_folder_id for entry in after):
                raise ResolveBridgeError("deleted task timeline Bin remained in root inventory")

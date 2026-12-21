from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path

from ..models import BridgeMode, BridgeSnapshot, ResolveContext, TimelineSummary, TrackInfo
from ..rules import semantic_audio_groups
from .base import RenderRequest, ResolveBridge


class MockResolveBridge(ResolveBridge):
    """Deterministic bridge for rule, API and UI work before Resolve is available."""

    def __init__(self) -> None:
        self.context = ResolveContext(
            connected=True,
            mode=BridgeMode.MOCK,
            project="Mock Project",
            project_id="mock-project-id",
            timeline="Mock Timeline",
            timeline_id="mock-timeline-id",
            frame_rate=25,
            start_frame=0,
            end_frame=250,
            tracks=[
                TrackInfo(kind="video", index=1, name="SOURCE_VIDEO", enabled=True),
                *[
                    TrackInfo(kind="audio", index=index, name=f"DIA_{index:02d}", enabled=True, solo=False, muted=False)
                    for index in range(1, 6)
                ],
                *[
                    TrackInfo(kind="audio", index=index + 5, name=f"BGM_{index:02d}", enabled=True, solo=False, muted=False)
                    for index in range(1, 4)
                ],
                TrackInfo(kind="audio", index=9, name="SFX", enabled=True, solo=False, muted=False),
                TrackInfo(kind="subtitle", index=1, name="字幕", enabled=True),
            ],
            presets={
                "1_有字幕": True,
                "2_无字幕": True,
                "新纯净带SRT": True,
            },
            monitoring_supported=True,
        )
        self.mark_in: int | None = None
        self.mark_out: int | None = None
        self.automation_timeline: str | None = None
        self.automation_timelines: set[str] = set()
        self.reimported_clean_asset: str | None = None
        self.reimport_task_id: str | None = None
        self._timeline_names: dict[str, str] = {"mock-timeline-id": "Mock Timeline"}
        self._timeline_tracks: dict[str, list[TrackInfo]] = {
            "mock-timeline-id": [track.model_copy(deep=True) for track in self.context.tracks]
        }
        self._timeline_marks: dict[str, dict[str, dict[str, int]]] = {
            "mock-timeline-id": {"video": {}, "audio": {}}
        }
        try:
            fixture_count = max(1, min(int(os.environ.get("RESOLVE_MV_MOCK_TIMELINES", "1")), 500))
        except ValueError:
            fixture_count = 1
        for index in range(2, fixture_count + 1):
            timeline_id = f"mock-timeline-{index:04d}"
            self._timeline_names[timeline_id] = f"Timeline {index:03d}"
            self._timeline_tracks[timeline_id] = [track.model_copy(deep=True) for track in self.context.tracks]
            self._timeline_marks[timeline_id] = {"video": {}, "audio": {}}
        self._last_synced_tracks: dict[str, list[TrackInfo]] = {
            timeline_id: [track.model_copy(deep=True) for track in tracks]
            for timeline_id, tracks in self._timeline_tracks.items()
        }
        self.current_page = "edit"

    def get_context(self) -> ResolveContext:
        return self.context.model_copy(deep=True)

    def timeline_count(self) -> int:
        return len(self._timeline_names)

    def inspect_timelines(self, project_id: str, timeline_ids: tuple[str, ...]) -> tuple[TimelineSummary, ...]:
        if project_id != self.context.project_id:
            raise RuntimeError("current project ID changed; refusing scoped timeline inspection")
        snapshot = self.snapshot_navigation_state()
        try:
            return tuple(self.activate_timeline(project_id, timeline_id) for timeline_id in timeline_ids)
        finally:
            self.restore_navigation_state(snapshot, expected_current_project_id=project_id)

    def list_timelines(self) -> tuple[TimelineSummary, ...]:
        project_id = self.context.project_id
        if not project_id:
            raise RuntimeError("current mock project has no stable ID")
        current_id = self.context.timeline_id
        # Local fixtures historically customized either ``context.tracks`` or
        # the per-timeline map. Reconcile the side that changed since the last
        # synchronization so both supported mock customization paths remain valid.
        if current_id in self._timeline_tracks:
            baseline = self._last_synced_tracks.get(current_id, [])
            context_changed = self.context.tracks != baseline
            stored_changed = self._timeline_tracks[current_id] != baseline
            if context_changed and not stored_changed:
                self._timeline_tracks[current_id] = [
                    track.model_copy(deep=True) for track in self.context.tracks
                ]
            elif stored_changed and not context_changed:
                self.context.tracks = [
                    track.model_copy(deep=True)
                    for track in self._timeline_tracks[current_id]
                ]
            authoritative = self._timeline_tracks[current_id]
            self._last_synced_tracks[current_id] = [
                track.model_copy(deep=True) for track in authoritative
            ]
        return tuple(
            TimelineSummary(
                project_id=project_id,
                timeline_id=timeline_id,
                name=name,
                index=index,
                is_current=timeline_id == current_id,
                is_internal=name.startswith("__RVM"),
                frame_rate=self.context.frame_rate,
                start_frame=self.context.start_frame,
                end_frame=self.context.end_frame,
                io_marks={
                    kind: dict(values)
                    for kind, values in self._timeline_marks.get(
                        timeline_id, {"video": {}, "audio": {}}
                    ).items()
                },
                tracks=[
                    track.model_copy(deep=True)
                    for track in self._timeline_tracks.get(timeline_id, self.context.tracks)
                ],
            )
            for index, (timeline_id, name) in enumerate(self._timeline_names.items(), 1)
        )

    def activate_timeline(self, project_id: str, timeline_id: str) -> TimelineSummary:
        if not project_id or project_id != self.context.project_id:
            raise RuntimeError(
                "current project ID changed; refusing timeline activation: "
                f"expected={project_id!r}, observed={self.context.project_id!r}"
            )
        try:
            name = self._timeline_names[timeline_id]
        except KeyError as exc:
            raise RuntimeError(f"timeline stable ID not found: {timeline_id!r}") from exc
        tracks = self._timeline_tracks.get(timeline_id)
        if tracks is None:
            tracks = [track.model_copy(deep=True) for track in self.context.tracks]
            self._timeline_tracks[timeline_id] = tracks
        self._last_synced_tracks[timeline_id] = [
            track.model_copy(deep=True) for track in tracks
        ]
        self._timeline_marks.setdefault(timeline_id, {"video": {}, "audio": {}})
        self.context.timeline_id = timeline_id
        self.context.timeline = name
        self.context.tracks = [track.model_copy(deep=True) for track in tracks]
        marks = self._timeline_marks.get(timeline_id, {"video": {}, "audio": {}})
        pair = marks.get("video", {}) if marks.get("video") == marks.get("audio") else {}
        self.mark_in = pair.get("in")
        self.mark_out = pair.get("out")
        if self.context.project_id != project_id or self.context.timeline_id != timeline_id:
            raise RuntimeError("timeline activation readback did not match requested stable IDs")
        return TimelineSummary(
            project_id=project_id,
            timeline_id=timeline_id,
            name=name,
            index=list(self._timeline_names).index(timeline_id) + 1,
            is_current=True,
            is_internal=name.startswith("__RVM"),
            frame_rate=self.context.frame_rate,
            start_frame=self.context.start_frame,
            end_frame=self.context.end_frame,
            io_marks={kind: dict(values) for kind, values in self._timeline_marks[timeline_id].items()},
            tracks=[track.model_copy(deep=True) for track in self._timeline_tracks[timeline_id]],
        )

    def runtime_diagnostics(self) -> Mapping[str, object]:
        return {"adapter": "mock", "resolve_version": "mock", "timeline_inventory": True}

    def _assert_timeline_id(
        self,
        expected_timeline_id: str | None,
        operation: str,
        expected_project_id: str | None = None,
    ) -> None:
        if expected_project_id is not None and self.context.project_id != expected_project_id:
            raise RuntimeError(
                f"当前工程 ID 与任务钉死工程不一致，拒绝{operation}: "
                f"expected={expected_project_id!r}, observed={self.context.project_id!r}"
            )
        if expected_timeline_id is not None and self.context.timeline_id != expected_timeline_id:
            raise RuntimeError(
                f"当前时间线 ID 与任务钉死时间线不一致，拒绝{operation}: "
                f"expected={expected_timeline_id!r}, observed={self.context.timeline_id!r}"
            )

    def snapshot_state(self) -> BridgeSnapshot:
        return BridgeSnapshot(
            timeline=self.context.timeline,
            tracks=[track.model_copy(deep=True) for track in self.context.tracks],
            mark_in=self.mark_in,
            mark_out=self.mark_out,
            extra={
                "project_id": self.context.project_id,
                "project_name": self.context.project,
                "timeline_id": self.context.timeline_id,
                "automation_timeline": self.automation_timeline,
                "reimported_clean_asset": self.reimported_clean_asset,
                "reimport_task_id": self.reimport_task_id,
                "start_frame": self.context.start_frame,
                "end_frame": self.context.end_frame,
                "current_page": self.current_page,
            },
        )

    def restore_state(
        self,
        snapshot: BridgeSnapshot,
        expected_current_timeline_id: str | None = None,
        expected_current_project_id: str | None = None,
    ) -> None:
        self._assert_timeline_id(
            expected_current_timeline_id,
            "恢复 Resolve 状态",
            expected_current_project_id,
        )
        self.context.project = snapshot.extra.get("project_name")
        self.context.project_id = snapshot.extra.get("project_id")
        self.context.timeline = snapshot.timeline
        self.context.timeline_id = snapshot.extra.get("timeline_id")
        self.context.tracks = [track.model_copy(deep=True) for track in snapshot.tracks]
        self.mark_in = snapshot.mark_in
        self.mark_out = snapshot.mark_out
        self.automation_timeline = snapshot.extra.get("automation_timeline")
        self.reimported_clean_asset = snapshot.extra.get("reimported_clean_asset")
        self.reimport_task_id = snapshot.extra.get("reimport_task_id")
        self.context.start_frame = snapshot.extra.get("start_frame")
        self.context.end_frame = snapshot.extra.get("end_frame")
        self.current_page = str(snapshot.extra.get("current_page") or self.current_page)

    def set_io(
        self,
        mark_in: int,
        mark_out: int,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        self._assert_timeline_id(expected_timeline_id, "设置 I/O", expected_project_id)
        assert self.context.start_frame is not None and self.context.end_frame is not None
        duration = self.context.end_frame - self.context.start_frame
        if type(mark_in) is not int or type(mark_out) is not int:
            raise RuntimeError("I/O 必须使用整数相对帧")
        if not 0 <= mark_in <= mark_out < duration:
            raise RuntimeError(f"I/O 超出时间线相对范围 0..{duration - 1}: {mark_in}/{mark_out}")
        self.mark_in, self.mark_out = mark_in, mark_out
        if self.context.timeline_id:
            self._timeline_marks[self.context.timeline_id] = {
                "video": {"in": mark_in, "out": mark_out},
                "audio": {"in": mark_in, "out": mark_out},
            }

    def set_track_enabled(
        self,
        name: str,
        enabled: bool,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        self._assert_timeline_id(expected_timeline_id, "设置轨道启用状态", expected_project_id)
        for track in self.context.tracks:
            if track.name == name:
                track.enabled = enabled
                if self.context.timeline_id:
                    self._timeline_tracks[self.context.timeline_id] = [
                        item.model_copy(deep=True) for item in self.context.tracks
                    ]
                return
        raise RuntimeError(f"未找到轨道: {name}")

    def apply_task_track_masks(
        self,
        timeline_id: str,
        audio_states: Mapping[int, bool],
        subtitle_states: Mapping[int, bool] | None,
        expected_subtitle_layout: tuple[tuple[int, str, bool], ...],
        expected_project_id: str,
    ) -> None:
        self.activate_timeline(expected_project_id, timeline_id)
        if not (self.context.timeline or "").startswith("__RVM_"):
            raise RuntimeError("track masks are restricted to task-owned timelines")
        audio = {track.index: track for track in self.context.tracks if track.kind == "audio"}
        if set(audio_states) != set(audio):
            raise RuntimeError("task audio mask must cover every audio track")
        for index, enabled in audio_states.items():
            if type(enabled) is not bool:
                raise RuntimeError("audio mask values must be boolean")
            audio[index].enabled = enabled
        self._timeline_tracks[timeline_id] = [
            track.model_copy(deep=True) for track in self.context.tracks
        ]

    def _set_monitoring_value(self, name: str, field: str, value: bool) -> None:
        for track in self.context.tracks:
            if track.kind == "audio" and track.name == name:
                setattr(track, field, value)
                return
        raise RuntimeError(f"未找到音频轨道: {name}")

    def set_track_solo(
        self,
        name: str,
        solo: bool,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        self._assert_timeline_id(expected_timeline_id, "设置轨道单独监听", expected_project_id)
        self._set_monitoring_value(name, "solo", bool(solo))

    def set_track_muted(
        self,
        name: str,
        muted: bool,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        self._assert_timeline_id(expected_timeline_id, "设置轨道屏蔽", expected_project_id)
        self._set_monitoring_value(name, "muted", bool(muted))

    def set_monitoring_state(
        self,
        states: Mapping[str, Mapping[str, bool]],
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        self._assert_timeline_id(expected_timeline_id, "设置批量监听状态", expected_project_id)
        audio = {track.name: track for track in self.context.tracks if track.kind == "audio"}
        if set(states) != set(audio):
            raise RuntimeError("批量监听状态必须完整覆盖当前音频轨道")
        for name, controls in states.items():
            if set(controls) != {"solo", "muted"}:
                raise RuntimeError(f"批量监听状态字段不完整: {name}")
            if type(controls["solo"]) is not bool or type(controls["muted"]) is not bool:
                raise RuntimeError(f"批量监听状态必须是布尔值: {name}")
        for name, controls in states.items():
            audio[name].solo = controls["solo"]
            audio[name].muted = controls["muted"]
        if self.context.timeline_id:
            self._timeline_tracks[self.context.timeline_id] = [track.model_copy(deep=True) for track in self.context.tracks]

    def render(
        self,
        preset: str,
        output_dir: str,
        filename: str,
        progress: Callable[[float], None],
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> str:
        self._assert_timeline_id(expected_timeline_id, "渲染", expected_project_id)
        progress(0.25)
        path = Path(output_dir) / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        solo = ",".join(track.name for track in self.context.tracks if track.kind == "audio" and track.solo) or "none"
        muted = ",".join(track.name for track in self.context.tracks if track.kind == "audio" and track.muted) or "none"
        enabled = ",".join(track.name for track in self.context.tracks if track.enabled) or "none"
        partial = path.with_name(f".{path.name}.{uuid.uuid4().hex}.partial")
        sidecar = path.with_suffix(".srt") if preset == "新纯净带SRT" else None
        sidecar_partial = (
            sidecar.with_name(f".{sidecar.name}.{uuid.uuid4().hex}.partial")
            if sidecar is not None
            else None
        )
        try:
            partial.write_text(
                "MOCK RENDER\n"
                f"preset={preset}\n"
                f"timeline={self.context.timeline}\n"
                f"mark_in={self.mark_in}\n"
                f"mark_out={self.mark_out}\n"
                f"solo={solo}\n"
                f"muted={muted}\n"
                f"enabled={enabled}\n"
                f"clean_asset={self.reimported_clean_asset or 'none'}\n",
                encoding="utf-8",
            )
            if sidecar_partial is not None:
                sidecar_partial.write_text(
                    "1\n00:00:00,000 --> 00:00:01,000\nMock subtitle\n",
                    encoding="utf-8",
                )
            progress(1.0)
            if sidecar_partial is not None and sidecar is not None:
                sidecar_partial.replace(sidecar)
            partial.replace(path)
        finally:
            partial.unlink(missing_ok=True)
            if sidecar_partial is not None:
                sidecar_partial.unlink(missing_ok=True)
        return str(path)

    def render_queue(
        self,
        requests: tuple[RenderRequest, ...],
        progress: Callable[[float], None],
    ) -> tuple[str, ...]:
        outputs: list[str] = []
        for index, request in enumerate(requests, 1):
            self.activate_timeline(request.expected_project_id, request.expected_timeline_id)
            self.mark_in = request.render_mark_in
            self.mark_out = request.render_mark_out
            output = self.render(
                    request.preset,
                    request.output_dir,
                    request.filename,
                    lambda value, index=index: progress((index - 1 + value) / len(requests)),
                    request.expected_timeline_id,
                    request.expected_project_id,
                )
            if request.expects_srt:
                sidecar = Path(output).with_suffix(".srt")
                if not sidecar.exists():
                    sidecar.write_text(
                        "1\n00:00:00,000 --> 00:00:01,000\nMock subtitle\n",
                        encoding="utf-8",
                    )
            outputs.append(output)
        if requests:
            progress(1.0)
        return tuple(outputs)

    def export_srt(self, output_path: str) -> str:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("1\n00:00:00,000 --> 00:00:01,000\nMock subtitle\n", encoding="utf-8")
        return str(path)

    def prepare_automation_timeline(
        self,
        task_id: str,
        expected_source_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> str:
        self._assert_timeline_id(expected_source_timeline_id, "创建自动化时间线", expected_project_id)
        timeline_name = f"__RVM__{task_id}"
        if timeline_name in self.automation_timelines:
            raise RuntimeError(f"自动化时间线已存在: {timeline_name}")
        self.automation_timelines.add(timeline_name)
        self.automation_timeline = timeline_name
        self.context.timeline = self.automation_timeline
        self.context.timeline_id = f"mock-timeline-{task_id}"
        self._timeline_names[self.context.timeline_id] = self.automation_timeline
        return self.context.timeline_id

    def discard_automation_timeline(
        self,
        task_id: str,
        expected_project_id: str | None = None,
        expected_current_timeline_id: str | None = None,
    ) -> None:
        self._assert_timeline_id(
            expected_current_timeline_id,
            "清理自动化资源",
            expected_project_id,
        )
        timeline_name = f"__RVM__{task_id}"
        if self.context.timeline == timeline_name:
            raise RuntimeError("拒绝删除当前仍选中的自动化时间线")
        self.automation_timelines.discard(timeline_name)
        for timeline_id, name in tuple(self._timeline_names.items()):
            if name == timeline_name:
                self._timeline_names.pop(timeline_id, None)
                self._timeline_tracks.pop(timeline_id, None)
        if self.automation_timeline == timeline_name:
            self.automation_timeline = None

    def prepare_task_timeline(
        self,
        task_id: str,
        source_timeline_id: str,
        version: str,
        expected_project_id: str,
    ) -> str:
        self._assert_timeline_id(source_timeline_id, "prepare task timeline", expected_project_id)
        normalized = "".join(char for char in task_id if char.isalnum() or char in "_-")
        if not normalized:
            raise RuntimeError("task ID is invalid")
        name = f"__RVM_{normalized}_{source_timeline_id}_{version}"
        if name in self._timeline_names.values():
            raise RuntimeError(f"task timeline already exists: {name}")
        timeline_id = f"mock-rvm-{uuid.uuid4().hex}"
        self._timeline_names[timeline_id] = name
        self._timeline_tracks[timeline_id] = [track.model_copy(deep=True) for track in self.context.tracks]
        source_marks = self._timeline_marks.get(
            source_timeline_id, {"video": {}, "audio": {}}
        )
        self._timeline_marks[timeline_id] = {
            kind: dict(values) for kind, values in source_marks.items()
        }
        self.activate_timeline(expected_project_id, timeline_id)
        return timeline_id

    def rename_audio_tracks(
        self,
        names_by_index: Mapping[int, str],
        expected_timeline_id: str,
        expected_project_id: str,
    ) -> None:
        self._assert_timeline_id(expected_timeline_id, "rename audio tracks", expected_project_id)
        audio = {track.index: track for track in self.context.tracks if track.kind == "audio"}
        if not names_by_index or any(index not in audio for index in names_by_index):
            raise RuntimeError("audio track rename references a missing track")
        if len(set(names_by_index.values())) != len(names_by_index.values()):
            raise RuntimeError("audio track rename contains duplicate names")
        for index, name in names_by_index.items():
            audio[index].name = name
            if audio[index].name != name:
                raise RuntimeError(f"audio track rename readback failed: A{index}")
        self._timeline_tracks[expected_timeline_id] = [track.model_copy(deep=True) for track in self.context.tracks]

    def audio_tracks_with_media(self, project_id: str, timeline_id: str) -> tuple[int, ...]:
        if project_id != self.context.project_id or timeline_id not in self._timeline_tracks:
            raise RuntimeError("source timeline stable ID not found")
        return tuple(track.index for track in self._timeline_tracks[timeline_id] if track.kind == "audio")

    def discard_timeline_by_id(self, timeline_id: str, expected_project_id: str) -> None:
        if expected_project_id != self.context.project_id:
            raise RuntimeError("current project changed")
        if self.context.timeline_id == timeline_id:
            raise RuntimeError("refusing to delete the current task timeline")
        name = self._timeline_names.get(timeline_id)
        if name is None or not name.startswith("__RVM_"):
            raise RuntimeError("refusing to delete an unowned timeline")
        self._timeline_names.pop(timeline_id, None)
        self._timeline_tracks.pop(timeline_id, None)
        self._timeline_marks.pop(timeline_id, None)

    def reimport_clean_asset(
        self,
        media_path: str,
        task_id: str,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        self._assert_timeline_id(expected_timeline_id, "回导纯净版素材", expected_project_id)
        expected_timeline = f"__RVM__{task_id}"
        if (
            expected_timeline not in self.automation_timelines
            or self.automation_timeline != expected_timeline
            or self.context.timeline != expected_timeline
        ):
            raise RuntimeError("纯净版回导只能写入当前任务的 __RVM 自动化时间线")
        path = Path(media_path)
        if not path.is_absolute() or not path.is_file():
            raise RuntimeError(f"纯净版回导素材必须是存在的绝对文件路径: {media_path}")
        normalized = str(path.resolve())
        if self.reimported_clean_asset is not None:
            if self.reimported_clean_asset == normalized and self.reimport_task_id == task_id:
                return
            raise RuntimeError("当前自动化时间线已绑定其他纯净版回导素材")
        if any(track.name in {"CLEAN_VIDEO", "DIA_SUM"} for track in self.context.tracks):
            raise RuntimeError("自动化时间线已存在 CLEAN_VIDEO 或 DIA_SUM，拒绝重复回导")

        dialogue_tracks, _ = semantic_audio_groups(
            track.name for track in self.context.tracks if track.kind == "audio"
        )
        for track in self.context.tracks:
            if track.kind == "video" or (track.kind == "audio" and track.name in dialogue_tracks):
                track.enabled = False
        next_video = max((track.index for track in self.context.tracks if track.kind == "video"), default=0) + 1
        next_audio = max((track.index for track in self.context.tracks if track.kind == "audio"), default=0) + 1
        self.context.tracks.extend(
            [
                TrackInfo(kind="video", index=next_video, name="CLEAN_VIDEO", enabled=True),
                TrackInfo(kind="audio", index=next_audio, name="DIA_SUM", enabled=True, solo=False, muted=False),
            ]
        )
        self.reimported_clean_asset = normalized
        self.reimport_task_id = task_id

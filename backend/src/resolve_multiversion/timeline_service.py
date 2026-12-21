from __future__ import annotations

import hashlib
import json
from collections import Counter

from .bridge import ResolveBridge
from .models import TimelineListResult, TimelineSummary, VersionId
from .rules import semantic_audio_groups


class TimelineService:
    """Stable-ID timeline inventory for API and batch consumers."""

    def __init__(self, bridge: ResolveBridge) -> None:
        self.bridge = bridge

    @staticmethod
    def fingerprint(project_id: str, timelines: tuple[TimelineSummary, ...]) -> str:
        payload = {
            "project_id": project_id,
            # Task-owned timelines are expected to appear and remain after a
            # recoverable failed batch. They must not invalidate a source
            # selection that is addressed exclusively by stable timeline IDs.
            "sources": sorted(
                (
                    item.timeline_id,
                    [
                        (track.index, track.name, track.enabled)
                        for track in item.tracks
                        if track.kind == "audio"
                    ],
                    [
                        (track.index, track.name, track.enabled)
                        for track in item.tracks
                        if track.kind == "subtitle"
                    ],
                    item.io_marks,
                    item.upstream_errors,
                )
                for item in timelines
                if not item.is_internal
            ),
        }
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def list(
        self,
        include_internal: bool = False,
        *,
        authoritative: bool = False,
    ) -> TimelineListResult:
        try:
            context = self.bridge.get_context()
        except Exception as exc:
            return TimelineListResult(connected=False, errors=[f"failed to read Resolve context: {exc}"])
        errors = list(context.errors)
        warnings = list(context.warnings)
        if not context.connected:
            return TimelineListResult(
                connected=False,
                project=context.project,
                project_id=context.project_id,
                errors=errors or ["Resolve is not connected"],
                warnings=warnings,
            )
        try:
            if authoritative:
                all_timelines = self.bridge.list_timelines()
            else:
                metadata_reader = getattr(self.bridge, "list_timeline_metadata", self.bridge.list_timelines)
                all_timelines = metadata_reader()
        except Exception as exc:
            errors.append(f"failed to list timelines: {exc}")
            return TimelineListResult(
                connected=True,
                project=context.project,
                project_id=context.project_id,
                errors=errors,
                warnings=warnings,
            )
        normalized_timelines: list[TimelineSummary] = []
        for timeline in all_timelines:
            video = [track for track in timeline.tracks if track.kind == "video"]
            audio = [track for track in timeline.tracks if track.kind == "audio"]
            subtitles = [track for track in timeline.tracks if track.kind == "subtitle"]
            audio_name_counts = Counter(track.name for track in audio)
            dialogue_names, bgm_names = semantic_audio_groups(audio_name_counts)
            upstream_errors = list(timeline.errors)
            direct_render_errors = list(upstream_errors)
            if not audio:
                direct_render_errors.append("timeline has no audio tracks")
            if not subtitles:
                direct_render_errors.append("缺失 SRT 字幕轨")
            compliance_errors = list(direct_render_errors)
            if not dialogue_names:
                compliance_errors.append("未识别到 DIA_数字 格式的对白轨道")
            if not bgm_names:
                compliance_errors.append("未识别到 BGM_数字 格式的音乐轨道")
            for name in (*dialogue_names, *bgm_names):
                count = audio_name_counts[name]
                if count > 1:
                    label = "dialogue" if name.startswith("DIA_") else "BGM"
                    compliance_errors.append(f"duplicate {label} tracks: {name} ({count})")
            eligible_versions: list[VersionId] = []
            if not upstream_errors:
                if audio and subtitles:
                    eligible_versions.append(VersionId.V0)
                if audio and dialogue_names and bgm_names:
                    if subtitles:
                        eligible_versions.extend((VersionId.V1, VersionId.V2))
                    eligible_versions.extend((VersionId.V3, VersionId.V4))
                    if subtitles:
                        eligible_versions.append(VersionId.V5)
            timeline_warnings = list(timeline.warnings)
            if len(subtitles) > 1:
                timeline_warnings.append(
                    f"检测到 {len(subtitles)} 条字幕轨；导出含字幕版本前必须明确选择一条"
                )
            normalized_timelines.append(
                timeline.model_copy(
                    update={
                        "video_track_count": len(video),
                        "audio_track_count": len(audio),
                        "subtitle_track_count": len(subtitles),
                        "dialogue_track_count": sum(audio_name_counts[name] for name in dialogue_names),
                        "bgm_track_count": sum(audio_name_counts[name] for name in bgm_names),
                        "eligible_versions": eligible_versions,
                        "errors": compliance_errors,
                        "upstream_errors": upstream_errors,
                        "warnings": timeline_warnings,
                        "compliant": not compliance_errors,
                    },
                    deep=True,
                )
            )
        all_timelines = tuple(normalized_timelines)
        if not all_timelines:
            warnings.append("the current project has no timelines")
        project_ids = {item.project_id for item in all_timelines}
        if len(project_ids) > 1:
            errors.append("timeline inventory contains multiple project IDs")
        project_id = context.project_id or (next(iter(project_ids)) if len(project_ids) == 1 else None)
        if not project_id:
            errors.append("current project has no stable ID")
        elif project_ids and project_ids != {project_id}:
            errors.append("timeline inventory project ID does not match current project")
        fingerprint = self.fingerprint(project_id, all_timelines) if project_id and not errors else None
        visible = [item for item in all_timelines if include_internal or not item.is_internal]
        return TimelineListResult(
            connected=True,
            project=context.project,
            project_id=project_id,
            timelines=visible,
            fingerprint=fingerprint,
            errors=errors,
            warnings=warnings,
        )

    def inspect_selected(
        self,
        project_id: str,
        timeline_ids: tuple[str, ...],
        include_internal: bool = True,
    ) -> TimelineListResult:
        """Build the same validation view for selected IDs only."""
        try:
            context = self.bridge.get_context()
            if not context.connected:
                return TimelineListResult(connected=False, project=context.project, project_id=context.project_id, errors=list(context.errors) or ["Resolve is not connected"])
            if context.project_id != project_id:
                return TimelineListResult(connected=True, project=context.project, project_id=context.project_id, errors=["current project ID does not match requested timeline inspection"])
            timelines = self.bridge.inspect_timelines(project_id, timeline_ids)
        except Exception as exc:
            return TimelineListResult(connected=True, project=context.project if 'context' in locals() else None, project_id=context.project_id if 'context' in locals() else project_id, errors=[f"failed to inspect selected timelines: {exc}"])
        # Reuse the normalization rules without invoking the full bridge inventory.
        result = self._normalize(context, timelines, include_internal=include_internal)
        return result

    def _normalize(self, context, timelines, *, include_internal: bool) -> TimelineListResult:
        errors = list(context.errors)
        warnings = list(context.warnings)
        normalized_timelines: list[TimelineSummary] = []
        for timeline in timelines:
            video = [track for track in timeline.tracks if track.kind == "video"]
            audio = [track for track in timeline.tracks if track.kind == "audio"]
            subtitles = [track for track in timeline.tracks if track.kind == "subtitle"]
            audio_name_counts = Counter(track.name for track in audio)
            dialogue_names, bgm_names = semantic_audio_groups(audio_name_counts)
            upstream_errors = list(timeline.errors)
            direct_render_errors = list(upstream_errors)
            if not audio: direct_render_errors.append("timeline has no audio tracks")
            if not subtitles: direct_render_errors.append("缺少 SRT 字幕轨")
            compliance_errors = list(direct_render_errors)
            if not dialogue_names: compliance_errors.append("未识别到 DIA_数字 格式的对白轨道")
            if not bgm_names: compliance_errors.append("未识别到 BGM_数字 格式的音乐轨道")
            for name in (*dialogue_names, *bgm_names):
                if audio_name_counts[name] > 1:
                    label = "dialogue" if name.startswith("DIA_") else "BGM"
                    compliance_errors.append(f"duplicate {label} tracks: {name} ({audio_name_counts[name]})")
            eligible_versions: list[VersionId] = []
            if not upstream_errors:
                if audio and subtitles: eligible_versions.append(VersionId.V0)
                if audio and dialogue_names and bgm_names:
                    if subtitles: eligible_versions.extend((VersionId.V1, VersionId.V2))
                    eligible_versions.extend((VersionId.V3, VersionId.V4))
                    if subtitles: eligible_versions.append(VersionId.V5)
            timeline_warnings = list(timeline.warnings)
            if len(subtitles) > 1: timeline_warnings.append(f"检测到 {len(subtitles)} 条字幕轨；导出含字幕版本前必须明确选择一条")
            normalized_timelines.append(timeline.model_copy(update={
                "video_track_count": len(video), "audio_track_count": len(audio), "subtitle_track_count": len(subtitles),
                "dialogue_track_count": sum(audio_name_counts[name] for name in dialogue_names), "bgm_track_count": sum(audio_name_counts[name] for name in bgm_names),
                "eligible_versions": eligible_versions, "errors": compliance_errors, "upstream_errors": upstream_errors,
                "warnings": timeline_warnings, "compliant": not compliance_errors,
            }, deep=True))
        project_id = context.project_id
        visible = [item for item in normalized_timelines if include_internal or not item.is_internal]
        return TimelineListResult(connected=True, project=context.project, project_id=project_id, timelines=visible, fingerprint=self.fingerprint(project_id, tuple(normalized_timelines)) if project_id else None, errors=errors, warnings=warnings)

    def activate(self, project_id: str, timeline_id: str) -> TimelineSummary:
        return self.bridge.activate_timeline(project_id, timeline_id)

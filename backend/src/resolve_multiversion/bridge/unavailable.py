from __future__ import annotations

from collections.abc import Callable, Mapping

from ..models import BridgeMode, BridgeSnapshot, ResolveContext, TimelineSummary
from .base import ResolveBridge, ResolveBridgeError


class UnavailableResolveBridge(ResolveBridge):
    """Bridge used when Resolve mode is requested but the live adapter cannot connect."""

    def __init__(self, reason: str) -> None:
        self.reason = reason

    def get_context(self) -> ResolveContext:
        return ResolveContext(connected=False, mode=BridgeMode.RESOLVE, errors=[self.reason])

    def list_timelines(self) -> tuple[TimelineSummary, ...]:
        raise ResolveBridgeError(self.reason)

    def activate_timeline(self, project_id: str, timeline_id: str) -> TimelineSummary:
        raise ResolveBridgeError(self.reason)

    def runtime_diagnostics(self) -> Mapping[str, object]:
        return {"adapter": "unavailable", "error": self.reason}

    def snapshot_state(self) -> BridgeSnapshot:
        raise ResolveBridgeError(self.reason)

    def restore_state(
        self,
        snapshot: BridgeSnapshot,
        expected_current_timeline_id: str | None = None,
        expected_current_project_id: str | None = None,
    ) -> None:
        raise ResolveBridgeError(self.reason)

    def set_io(
        self,
        mark_in: int,
        mark_out: int,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        raise ResolveBridgeError(self.reason)

    def set_track_enabled(
        self,
        name: str,
        enabled: bool,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        raise ResolveBridgeError(self.reason)

    def set_track_solo(
        self,
        name: str,
        solo: bool,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        raise ResolveBridgeError(self.reason)

    def set_track_muted(
        self,
        name: str,
        muted: bool,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        raise ResolveBridgeError(self.reason)

    def set_monitoring_state(
        self,
        states: Mapping[str, Mapping[str, bool]],
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        raise ResolveBridgeError(self.reason)

    def render(
        self,
        preset: str,
        output_dir: str,
        filename: str,
        progress: Callable[[float], None],
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> str:
        raise ResolveBridgeError(self.reason)

    def export_srt(self, output_path: str) -> str:
        raise ResolveBridgeError(self.reason)

    def prepare_automation_timeline(
        self,
        task_id: str,
        expected_source_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> str:
        raise ResolveBridgeError(self.reason)

    def discard_automation_timeline(
        self,
        task_id: str,
        expected_project_id: str | None = None,
        expected_current_timeline_id: str | None = None,
    ) -> None:
        raise ResolveBridgeError(self.reason)

    def prepare_task_timeline(
        self,
        task_id: str,
        source_timeline_id: str,
        version: str,
        expected_project_id: str,
    ) -> str:
        raise ResolveBridgeError(self.reason)

    def rename_audio_tracks(
        self,
        names_by_index: Mapping[int, str],
        expected_timeline_id: str,
        expected_project_id: str,
    ) -> None:
        raise ResolveBridgeError(self.reason)

    def audio_tracks_with_media(self, project_id: str, timeline_id: str) -> tuple[int, ...]:
        raise ResolveBridgeError(self.reason)

    def discard_timeline_by_id(self, timeline_id: str, expected_project_id: str) -> None:
        raise ResolveBridgeError(self.reason)

    def reimport_clean_asset(
        self,
        media_path: str,
        task_id: str,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        raise ResolveBridgeError(self.reason)

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from ..models import BridgeSnapshot, ResolveContext, TimelineSummary


class ResolveBridgeError(RuntimeError):
    """A user-actionable failure from Resolve or its adapter."""


@dataclass(frozen=True)
class RenderRequest:
    """One task-owned Deliver job that may be queued with sibling versions."""

    preset: str
    output_dir: str
    filename: str
    expected_timeline_id: str
    expected_project_id: str
    render_mark_in: int | None = None
    render_mark_out: int | None = None
    # Optional absolute audio mask. Real Resolve is re-checked immediately
    # before a job is queued because timeline activation can restore defaults.
    audio_enablement_by_index: Mapping[int, bool] | None = None
    # Deprecated compatibility field. Subtitle visibility belongs to the
    # selected Resolve render preset and is never written by the bridge.
    subtitle_enablement_by_index: Mapping[int, bool] | None = None
    expects_srt: bool = False


class ResolveBridge(ABC):
    def workflow_preflight_errors(self, versions: tuple[str, ...]) -> tuple[str, ...]:
        """Return operation-specific blockers before any Resolve mutation."""
        return ()

    @abstractmethod
    def list_timelines(self) -> tuple[TimelineSummary, ...]:
        """Read inventory using stable IDs, restoring any temporary selection."""
        raise NotImplementedError

    def list_timeline_metadata(self) -> tuple[TimelineSummary, ...]:
        """Read the workbench inventory without changing Resolve's selection.

        Adapters with a cheap object-level inventory should override this. The
        fallback keeps older bridges compatible and preserves their existing
        behavior until they opt into the non-activating path.
        """
        return self.list_timelines()

    def timeline_count(self) -> int:
        """Read only the project count when an adapter supports it."""
        return len(self.list_timelines())

    def inspect_timelines(
        self,
        project_id: str,
        timeline_ids: tuple[str, ...],
    ) -> tuple[TimelineSummary, ...]:
        """Inspect selected stable IDs and restore the operator location."""
        snapshot = self.snapshot_navigation_state()
        try:
            return tuple(self.activate_timeline(project_id, timeline_id) for timeline_id in timeline_ids)
        finally:
            self.restore_navigation_state(snapshot, expected_current_project_id=project_id)

    @abstractmethod
    def activate_timeline(self, project_id: str, timeline_id: str) -> TimelineSummary:
        """Select a timeline by stable IDs and verify the selection by readback."""
        raise NotImplementedError

    def runtime_diagnostics(self) -> Mapping[str, object]:
        """Return non-mutating adapter-specific initialization details."""
        return {}

    @abstractmethod
    def get_context(self) -> ResolveContext:
        raise NotImplementedError

    def get_timeline_context(self, project_id: str, timeline_id: str) -> ResolveContext:
        """Activate a stable timeline ID and read its current-timeline context."""
        self.activate_timeline(project_id, timeline_id)
        context = self.get_context()
        if context.project_id != project_id or context.timeline_id != timeline_id:
            raise ResolveBridgeError("timeline context readback did not match stable IDs")
        return context

    @abstractmethod
    def snapshot_state(self) -> BridgeSnapshot:
        raise NotImplementedError

    def snapshot_navigation_state(self) -> BridgeSnapshot:
        """Capture the operator location without requiring a new bridge contract."""
        return self.snapshot_state()

    @abstractmethod
    def restore_state(
        self,
        snapshot: BridgeSnapshot,
        expected_current_timeline_id: str | None = None,
        expected_current_project_id: str | None = None,
    ) -> None:
        raise NotImplementedError

    def restore_navigation_state(
        self,
        snapshot: BridgeSnapshot,
        expected_current_project_id: str | None = None,
    ) -> None:
        self.restore_state(
            snapshot,
            expected_current_project_id=expected_current_project_id,
        )

    @abstractmethod
    def set_io(
        self,
        mark_in: int,
        mark_out: int,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        """Set inclusive timeline-relative frame indices for video and audio."""
        raise NotImplementedError

    @abstractmethod
    def set_track_enabled(
        self,
        name: str,
        enabled: bool,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        raise NotImplementedError

    @abstractmethod
    def set_track_solo(
        self,
        name: str,
        solo: bool,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        raise NotImplementedError

    @abstractmethod
    def set_track_muted(
        self,
        name: str,
        muted: bool,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        raise NotImplementedError

    @abstractmethod
    def set_monitoring_state(
        self,
        states: Mapping[str, Mapping[str, bool]],
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        """Apply one complete version's S/M state in a single control session."""
        raise NotImplementedError

    def apply_monitoring_batch(
        self,
        applications: tuple[tuple[str, Mapping[str, Mapping[str, bool]]], ...],
        expected_project_id: str,
    ) -> None:
        """Apply a complete S/M plan. Adapters may keep one foreground session."""
        for timeline_id, states in applications:
            self.activate_timeline(expected_project_id, timeline_id)
            self.set_monitoring_state(states, timeline_id, expected_project_id)

    def apply_track_enablement_batch(
        self,
        applications: tuple[tuple[str, Mapping[str, bool]], ...],
        expected_project_id: str,
    ) -> None:
        """Apply complete audio enable masks with stable-ID and per-track readback guards."""
        for timeline_id, states in applications:
            self.activate_timeline(expected_project_id, timeline_id)
            context = self.get_context()
            if context.project_id != expected_project_id or context.timeline_id != timeline_id:
                raise ResolveBridgeError("task timeline activation readback did not match stable IDs")
            if not context.timeline or not context.timeline.startswith("__RVM_"):
                raise ResolveBridgeError("track enablement is restricted to task-owned __RVM_ timelines")
            audio_names = [track.name for track in context.tracks if track.kind == "audio"]
            if len(set(audio_names)) != len(audio_names):
                raise ResolveBridgeError("task timeline audio track names are not unique")
            if set(states) != set(audio_names):
                raise ResolveBridgeError("track enablement must cover every task timeline audio track")
            if any(type(enabled) is not bool for enabled in states.values()):
                raise ResolveBridgeError("track enablement values must be boolean")
            for name, enabled in states.items():
                self.set_track_enabled(name, enabled, timeline_id, expected_project_id)

    def apply_task_track_masks(
        self,
        timeline_id: str,
        audio_states: Mapping[int, bool],
        subtitle_states: Mapping[int, bool] | None,
        expected_subtitle_layout: tuple[tuple[int, str, bool], ...],
        expected_project_id: str,
    ) -> None:
        """Apply the index-addressed audio mask on one exact task timeline.

        ``subtitle_states`` and ``expected_subtitle_layout`` remain in the
        compatibility signature for older adapters, but subtitle visibility is
        owned by the selected Resolve render preset and must not be mutated.
        """
        raise NotImplementedError

    @abstractmethod
    def render(
        self,
        preset: str,
        output_dir: str,
        filename: str,
        progress: Callable[[float], None],
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> str:
        raise NotImplementedError

    def render_queue(
        self,
        requests: tuple[RenderRequest, ...],
        progress: Callable[[float], None],
    ) -> tuple[str, ...]:
        """Render task-owned jobs as one queue; adapters may override for native batching."""
        if not requests:
            return ()
        outputs: list[str] = []
        for index, request in enumerate(requests, start=1):
            self.activate_timeline(request.expected_project_id, request.expected_timeline_id)
            outputs.append(
                self.render(
                    request.preset,
                    request.output_dir,
                    request.filename,
                    lambda value, index=index: progress((index - 1 + value) / len(requests)),
                    request.expected_timeline_id,
                    request.expected_project_id,
                )
            )
        progress(1.0)
        return tuple(outputs)

    @abstractmethod
    def export_srt(self, output_path: str) -> str:
        raise NotImplementedError

    @abstractmethod
    def prepare_automation_timeline(
        self,
        task_id: str,
        expected_source_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> str:
        """Create and select the task timeline, returning its stable ID."""
        raise NotImplementedError

    @abstractmethod
    def discard_automation_timeline(
        self,
        task_id: str,
        expected_project_id: str | None = None,
        expected_current_timeline_id: str | None = None,
    ) -> None:
        """Delete only the failed task's owned automation timeline and media folder."""
        raise NotImplementedError

    @abstractmethod
    def prepare_task_timeline(
        self,
        task_id: str,
        source_timeline_id: str,
        version: str,
        expected_project_id: str,
    ) -> str:
        """Duplicate one source into a named task resource and return its exact ID."""
        raise NotImplementedError

    @abstractmethod
    def rename_audio_tracks(
        self,
        names_by_index: Mapping[int, str],
        expected_timeline_id: str,
        expected_project_id: str,
    ) -> None:
        """Rename only the selected task timeline and verify every API readback."""
        raise NotImplementedError

    @abstractmethod
    def audio_tracks_with_media(
        self,
        project_id: str,
        timeline_id: str,
    ) -> tuple[int, ...]:
        """Return source audio indices containing clips, using stable timeline IDs."""
        raise NotImplementedError

    @abstractmethod
    def discard_timeline_by_id(
        self,
        timeline_id: str,
        expected_project_id: str,
    ) -> None:
        """Delete only one manifest-recorded, non-current task timeline by exact ID."""
        raise NotImplementedError

    def discard_empty_task_timeline_bin(self, expected_project_id: str) -> None:
        """Delete the dedicated task Bin only when it is empty and safe to remove."""
        return None

    @abstractmethod
    def reimport_clean_asset(
        self,
        media_path: str,
        task_id: str,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        """Reimport one clean video file containing its mixed dialogue audio."""
        raise NotImplementedError

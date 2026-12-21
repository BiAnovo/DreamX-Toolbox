from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .bridge import RenderRequest, ResolveBridge
from .audio_roles import (
    AudioRoleError,
    absolute_monitoring,
    absolute_track_enablement,
    absolute_track_enablement_by_index,
    mapping_preview,
    parse_track_expression,
    renamed_tracks,
    resolve_mapping,
)
from .log_store import JsonlLogStore
from .models import (
    ArtifactInfo,
    BatchCreateRequest,
    BatchEvent,
    BatchExecutionRequest,
    BatchInfo,
    BatchFailure,
    BatchItemInfo,
    BatchItemRequest,
    BatchItemStatus,
    BatchPreflightRequest,
    BatchPreflightResult,
    BatchPreflightIssue,
    BatchRetryFailedRequest,
    BatchStatus,
    DeliveryEntry,
    DEFAULT_RENDER_PRESETS,
    OutputConflict,
    StageStatus,
    TemporaryTimelineResource,
    VersionId,
)
from .timeline_service import TimelineService
from .errors import classify_failure


BATCH_SCHEMA_VERSION = 3
SUPPORTED_BATCH_SCHEMA_VERSIONS = frozenset({1, 2, BATCH_SCHEMA_VERSION})
ROLE_MAPPED_PRESETS = DEFAULT_RENDER_PRESETS.copy()
TERMINAL_BATCH_STATUSES = {
    BatchStatus.COMPLETED,
    BatchStatus.COMPLETED_WITH_ERRORS,
    BatchStatus.FAILED,
    BatchStatus.CANCELLED,
}
TERMINAL_ITEM_STATUSES = {
    BatchItemStatus.COMPLETED,
    BatchItemStatus.FAILED,
    BatchItemStatus.CANCELLED,
    BatchItemStatus.SKIPPED,
}
SUBTITLE_OUTPUT_VERSIONS = {
    VersionId.V0,
    VersionId.V1,
    VersionId.V2,
    VersionId.V5,
}


@dataclass(frozen=True)
class ExecutionResult:
    status: BatchItemStatus
    error: str | None = None
    recovery_verified: bool = False
    safe_to_continue: bool = False
    artifacts: tuple[ArtifactInfo, ...] = field(default_factory=tuple)
    logs: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class _QueuedRender:
    item: BatchItemInfo
    delivery_id: str
    resource: TemporaryTimelineResource
    artifact: str
    is_delivery: bool


ExecutionCallback = Callable[[BatchExecutionRequest], ExecutionResult]
BatchReservationCallback = Callable[[str], None]


class WarningAcknowledgementRequired(RuntimeError):
    """Carries the exact preflight whose warnings still need confirmation."""

    def __init__(self, preflight: BatchPreflightResult, message: str) -> None:
        super().__init__(message)
        self.preflight = preflight.model_copy(deep=True)


class StalePreflightError(RuntimeError):
    """Indicates that an accepted preflight no longer authorizes creation."""


@dataclass(frozen=True)
class _PreflightRecord:
    request: BatchPreflightRequest
    result: BatchPreflightResult


class BatchManager:
    """Fail-closed, strictly serial multi-timeline batch coordinator."""

    _INVALID_FILENAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
    _RESERVED_NAMES = {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{index}" for index in range(1, 10)),
        *(f"LPT{index}" for index in range(1, 10)),
    }

    def __init__(
        self,
        bridge: ResolveBridge,
        execute_item: ExecutionCallback,
        shared_lock: threading.RLock,
        runtime_root: str | Path,
        *,
        preflight_ttl_seconds: float = 300.0,
        reserve_batch: BatchReservationCallback | None = None,
        release_batch: BatchReservationCallback | None = None,
    ) -> None:
        if preflight_ttl_seconds <= 0:
            raise ValueError("preflight_ttl_seconds must be positive")
        self.bridge = bridge
        self.execute_item = execute_item
        self.shared_lock = shared_lock
        self.runtime_root = Path(runtime_root).expanduser().resolve()
        self.batch_root = self.runtime_root / "batches"
        self.log_store = JsonlLogStore(self.runtime_root)
        self.timeline_service = TimelineService(bridge)
        self.reserve_batch = reserve_batch or (lambda _batch_id: None)
        self.release_batch = release_batch or (lambda _batch_id: None)
        self.preflight_ttl = timedelta(seconds=preflight_ttl_seconds)
        self._state_lock = threading.RLock()
        self._batches: dict[str, BatchInfo] = {}
        self._preflights: dict[str, _PreflightRecord] = {}
        self._client_requests: dict[str, str] = {}
        self._cancel: set[str] = set()
        self._active_batch_id: str | None = None
        self._load_summaries()

    @staticmethod
    def _fingerprint_request(request: BatchPreflightRequest) -> str:
        payload = request.model_dump(mode="json")
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _version_value(version: VersionId | str) -> str:
        return version.value if isinstance(version, VersionId) else str(version)

    @staticmethod
    def _entry_artifacts(request: BatchPreflightRequest) -> dict[str, DeliveryEntry]:
        return {entry.id: entry for entry in request.delivery_entries}

    @staticmethod
    def _builtin_version(delivery_id: str) -> VersionId | None:
        try:
            return VersionId(delivery_id)
        except ValueError:
            return None

    @staticmethod
    def _task_resource_token(delivery_id: str, ordinal: int) -> str:
        digest = hashlib.sha256(delivery_id.encode("utf-8")).hexdigest()[:8].upper()
        return f"C{ordinal:03d}_{digest}"

    @staticmethod
    def _custom_audio_enablement_by_index(
        mapping,
        entry: DeliveryEntry,
        tracks,
    ) -> dict[int, bool]:
        roles = resolve_mapping(mapping)
        dialogue = set(roles["DIA"])
        bgm = set(roles["BGM"])
        raw = set(roles["RAW"])
        result: dict[int, bool] = {}
        for track in tracks:
            if track.kind != "audio":
                continue
            if track.index in result:
                raise AudioRoleError(f"duplicate audio track index: A{track.index}")
            if track.index in dialogue:
                result[track.index] = entry.include_dia
            elif track.index in bgm:
                result[track.index] = entry.include_bgm
            elif track.index in raw:
                result[track.index] = entry.include_raw
            else:
                result[track.index] = entry.include_ots
        return result

    @staticmethod
    def _warning_code(warning: str) -> str:
        digest = hashlib.sha256(warning.encode("utf-8")).hexdigest()
        return f"warning_{digest[:16]}"

    @staticmethod
    def _windows_path_key(path: Path) -> str:
        return str(path.resolve(strict=False)).replace("/", "\\").casefold()

    @classmethod
    def _validate_basename(cls, basename: str) -> str | None:
        if basename != basename.strip():
            return "basename must not have leading or trailing whitespace"
        if basename in {".", ".."} or basename.endswith((".", " ")):
            return "basename has an invalid Windows suffix"
        if cls._INVALID_FILENAME.search(basename):
            return "basename contains invalid Windows filename characters"
        if "." in basename:
            return "basename must not include a file extension"
        if basename.split(".", 1)[0].upper() in cls._RESERVED_NAMES:
            return "basename is a reserved Windows device name"
        if len(basename) > 240:
            return "basename is too long"
        return None

    @staticmethod
    def _normalize_directories(
        directories: dict[VersionId | str, str],
        entry_ids: set[str] | None = None,
    ) -> tuple[dict[VersionId | str, str], list[str]]:
        errors: list[str] = []
        expected = set(VersionId)
        keys = set(directories)
        built_in_keys = {version.value for version in VersionId}
        custom_ids = set(entry_ids or ())
        required = custom_ids if entry_ids is not None else built_in_keys
        normalized_keys = {str(key) for key in keys}
        missing = sorted(required - normalized_keys)
        allowed_extra = built_in_keys if entry_ids is not None else set()
        extra = sorted(normalized_keys - required - allowed_extra)
        if missing or extra:
            errors.append(f"directories must map every version; missing={missing}, extra={extra}")
        normalized: dict[VersionId | str, str] = {}
        for raw_version, raw_directory in directories.items():
            version = raw_version.value if isinstance(raw_version, VersionId) else str(raw_version)
            if version not in required:
                continue
            raw = str(raw_directory).strip()
            path = Path(raw).expanduser()
            if not raw or not path.is_absolute():
                errors.append(f"directory for {version} must be an absolute path")
                continue
            normalized[version] = str(path.resolve(strict=False))
        return normalized, errors

    @staticmethod
    def _directory_error(path: Path) -> str | None:
        if not path.exists():
            parent = path.parent
            while not parent.exists() and parent != parent.parent:
                parent = parent.parent
            if not parent.exists() or not parent.is_dir():
                return f"output directory has no usable existing parent: {path}"
            parent_error = BatchManager._probe_writable_directory(parent)
            if parent_error:
                return f"cannot create output directory {path}: {parent_error}"
            return None
        if not path.is_dir():
            return f"output path is not a directory: {path}"
        return BatchManager._probe_writable_directory(path)

    @staticmethod
    def _probe_writable_directory(path: Path) -> str | None:
        probe = path / f".resolve-mv-write-probe-{uuid.uuid4().hex}.tmp"
        try:
            with probe.open("x", encoding="utf-8") as handle:
                handle.write("probe")
                handle.flush()
                os.fsync(handle.fileno())
        except OSError as exc:
            return f"output directory is not writable: {path}: {exc}"
        finally:
            probe.unlink(missing_ok=True)
        return None

    @staticmethod
    def _item_output_paths(
        item: BatchItemRequest,
        directories: dict[VersionId | str, str],
        entries: dict[str, DeliveryEntry] | None = None,
    ) -> list[tuple[VersionId | str, Path]]:
        outputs: list[tuple[VersionId | str, Path]] = []
        for version in item.versions:
            directory = Path(directories[version])
            entry = (entries or {}).get(BatchManager._version_value(version))
            artifact = entry.artifact if entry else None
            if version == VersionId.V1:
                # Resolve's clean preset emits an SRT sidecar.  It is rendered
                # into the task work area and is delivered only through the
                # dedicated SRT entry, never beside the clean MP4.
                outputs.append((version, directory / f"{item.basename}.mp4"))
            elif version == VersionId.V5 or artifact == "srt":
                outputs.append((version, directory / f"{item.basename}.srt"))
            elif artifact == "video_srt":
                outputs.extend((
                    (version, directory / f"{item.basename}.mp4"),
                    (version, directory / f"{item.basename}.srt"),
                ))
            else:
                outputs.append((version, directory / f"{item.basename}.mp4"))
        return outputs

    @staticmethod
    def _atomic_copy(source: Path, destination: Path) -> None:
        """Publish a copied artifact without exposing a partially written file."""
        if not source.is_file():
            raise RuntimeError(f"rendered source is not a regular file: {source}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        partial = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.partial")
        try:
            shutil.copy2(source, partial)
            try:
                os.link(partial, destination)
            except FileExistsError as exc:
                raise RuntimeError(f"output target was created during publish: {destination}") from exc
            partial.unlink()
        finally:
            partial.unlink(missing_ok=True)

    @staticmethod
    def _atomic_copy_group(pairs: tuple[tuple[Path, Path], ...]) -> None:
        partials: list[tuple[Path, Path]] = []
        published: list[Path] = []
        try:
            for source, destination in pairs:
                if not source.is_file() or source.stat().st_size <= 0:
                    raise RuntimeError(f"rendered source is unavailable: {source}")
                if destination.exists():
                    raise RuntimeError(f"output target already exists: {destination}")
                destination.parent.mkdir(parents=True, exist_ok=True)
                partial = destination.with_name(
                    f".{destination.name}.{uuid.uuid4().hex}.partial"
                )
                shutil.copy2(source, partial)
                partials.append((partial, destination))
            for partial, destination in partials:
                os.link(partial, destination)
                published.append(destination)
        except Exception:
            for destination in reversed(published):
                destination.unlink(missing_ok=True)
            raise
        finally:
            for partial, _destination in partials:
                partial.unlink(missing_ok=True)

    @staticmethod
    def _frozen_render_range(timeline) -> tuple[int | None, int | None, str | None]:
        marks = timeline.io_marks
        if not isinstance(marks, dict) or set(marks) != {"video", "audio"}:
            return None, None, "timeline I/O must contain exactly video and audio state"
        normalized: dict[str, tuple[int, int] | None] = {}
        for kind in ("video", "audio"):
            values = marks.get(kind)
            if not isinstance(values, dict):
                return None, None, f"timeline {kind} I/O state must be an object"
            if not values:
                normalized[kind] = None
                continue
            if set(values) != {"in", "out"}:
                return None, None, f"timeline {kind} I/O must contain exactly in/out"
            mark_in, mark_out = values["in"], values["out"]
            if type(mark_in) is not int or type(mark_out) is not int:
                return None, None, f"timeline {kind} I/O must use integer relative frames"
            normalized[kind] = (mark_in, mark_out)
        if normalized["video"] != normalized["audio"]:
            return None, None, "timeline video/audio I/O marks must be equal or both empty"
        pair = normalized["video"]
        if pair is None:
            return None, None, None
        if timeline.start_frame is None or timeline.end_frame is None:
            return None, None, "timeline frame range is unavailable for I/O validation"
        duration = timeline.end_frame - timeline.start_frame
        if duration <= 0 or not 0 <= pair[0] <= pair[1] < duration:
            return None, None, f"timeline I/O is outside relative range 0..{max(duration - 1, -1)}"
        return pair[0], pair[1], None

    def preflight(self, request: BatchPreflightRequest) -> BatchPreflightResult:
        entry_map = self._entry_artifacts(request)
        errors: list[str] = []
        entry_keys = [entry.id.casefold() for entry in request.delivery_entries]
        if len(entry_map) != len(request.delivery_entries) or len(entry_keys) != len(set(entry_keys)):
            errors.append("delivery entry IDs must be unique")
        selected_version_ids = {
            self._version_value(version)
            for item in request.items
            for version in item.versions
        }
        unknown_custom = sorted(
            version_id
            for version_id in selected_version_ids
            if version_id not in {version.value for version in VersionId}
            and version_id not in entry_map
        )
        if unknown_custom:
            errors.append("selected delivery entries are not defined: " + ", ".join(unknown_custom))
        normalized_directories, directory_errors = self._normalize_directories(
            request.directories,
            (set(entry_map) | selected_version_ids) if request.delivery_entries else None,
        )
        errors.extend(directory_errors)
        issues = [
            BatchPreflightIssue(code="invalid_directories", severity="error", message=message)
            for message in errors
        ]
        if request.conflict != OutputConflict.SKIP:
            message = "multi-timeline batches require skip conflict policy; overwrite and new_version are disabled"
            errors.append(message)
            issues.append(BatchPreflightIssue(code="invalid_conflict_policy", severity="error", message=message))
        normalized_request = request.model_copy(update={"directories": normalized_directories}, deep=True)
        warnings: list[str] = []
        stable_warning_codes: list[str] = []
        stable_warning_messages: set[str] = set()
        role_preview: dict[str, dict[str, list[str]]] = {}
        navigation_snapshot = None
        render_context = None
        with self.shared_lock:
            selected_ids = tuple(dict.fromkeys(item.timeline_id for item in request.items))
            if request.timeline_snapshot:
                inventory = self.timeline_service.inspect_selected(request.project_id, selected_ids)
                expected_snapshot = tuple(
                    item for item in request.timeline_snapshot if item.timeline_id in selected_ids
                )
                expected_fingerprint = self.timeline_service.fingerprint(request.project_id, expected_snapshot)
                # Startup inventory intentionally uses a lightweight metadata
                # read. For non-current Resolve timelines that read can expose
                # generic audio names, while the selected-timeline inspection
                # below reads the authoritative DIA/BGM names. Do not reject a
                # first preflight solely because those two read paths differ;
                # genuine changes remain protected once the snapshot contains
                # semantic role names or the authoritative read cannot recover
                # them.
                expected_role_names = {
                    track.name
                    for item in expected_snapshot
                    for track in item.tracks
                    if track.kind == "audio"
                    and (track.name.startswith("DIA_") or track.name.startswith("BGM_"))
                }
                observed_role_names = {
                    track.name
                    for item in inventory.timelines
                    for track in item.tracks
                    if track.kind == "audio"
                    and (track.name.startswith("DIA_") or track.name.startswith("BGM_"))
                }
                metadata_read_mismatch = not expected_role_names and bool(observed_role_names)
                if inventory.fingerprint != expected_fingerprint and not metadata_read_mismatch:
                    errors.append("selected timeline state changed since the workbench snapshot")
            else:
                inventory = self.timeline_service.list(include_internal=True)
            render_context = self.bridge.get_context()
            if inventory.project_id == request.project_id:
                try:
                    navigation_snapshot = self.bridge.snapshot_navigation_state()
                except Exception as exc:
                    errors.append(f"could not capture navigation before role preflight: {exc}")
            errors.extend(inventory.errors)
            warnings.extend(inventory.warnings)
            all_versions = {version for item in request.items for version in item.versions}
            workflow_version_ids = {
                self._version_value(version)
                for version in all_versions
                if self._builtin_version(self._version_value(version)) is not None
            }
            if any(
                self._version_value(version) == VersionId.V5.value
                or (
                    self._version_value(version) in entry_map
                    and entry_map[self._version_value(version)].artifact == "srt"
                )
                for version in all_versions
            ):
                workflow_version_ids.add(VersionId.V1.value)
            errors.extend(
                self.bridge.workflow_preflight_errors(
                    tuple(version.value for version in VersionId if version.value in workflow_version_ids)
                )
            )
        required_render_ids: set[str] = set()
        for version in all_versions:
            version_id = self._version_value(version)
            entry = entry_map.get(version_id)
            if version_id == VersionId.V5.value or (entry is not None and entry.artifact == "srt"):
                required_render_ids.add(VersionId.V1.value)
            else:
                required_render_ids.add(version_id)
        for version_id in sorted(required_render_ids):
            built_in = self._builtin_version(version_id)
            preset = (
                normalized_request.render_presets.get(version_id)
                or (normalized_request.render_presets.get(built_in) if built_in is not None else None)
            )
            if not preset:
                message = f"missing render preset for {version_id}"
                errors.append(message)
                issues.append(BatchPreflightIssue(code="missing_render_preset", severity="error", message=message, version=version_id))
                continue
            if render_context is not None and render_context.presets.get(preset, False):
                continue
            message = f"缺少所选渲染预设: {preset}（{version_id}）"
            errors.append(message)
            issues.append(
                BatchPreflightIssue(
                    code="missing_render_preset",
                    severity="error",
                    message=message,
                    version=version_id,
                )
            )
        if inventory.project_id != request.project_id:
            errors.append(
                "current project ID does not match the preflight request: "
                f"expected={request.project_id!r}, observed={inventory.project_id!r}"
            )
        if not request.timeline_snapshot and inventory.fingerprint != request.timeline_fingerprint:
            errors.append(
                "timeline inventory fingerprint changed: "
                f"expected={request.timeline_fingerprint!r}, observed={inventory.fingerprint!r}"
            )
        timeline_by_id = {timeline.timeline_id: timeline for timeline in inventory.timelines}
        requested_ids = [item.timeline_id for item in request.items]
        if len(requested_ids) != len(set(requested_ids)):
            errors.append("a timeline may appear only once in a batch")
        planned: list[str] = []
        path_owners: dict[str, tuple[str, VersionId]] = {}
        normalized_items: list[BatchItemRequest] = []
        checked_directories: set[str] = set()
        for version, raw_path in normalized_directories.items():
            if version not in all_versions:
                continue
            path = Path(raw_path)
            key = self._windows_path_key(path)
            if key in checked_directories:
                continue
            checked_directories.add(key)
            directory_error = self._directory_error(path)
            if directory_error:
                errors.append(directory_error)
                issues.append(BatchPreflightIssue(
                    code="directory_unavailable",
                    severity="error",
                    message=directory_error,
                    version=version,
                    path=str(path),
                ))
        try:
            for item in request.items:
                selected_subtitle = item.subtitle_track_index
                render_mark_in: int | None = None
                render_mark_out: int | None = None
                timeline = timeline_by_id.get(item.timeline_id)
                if timeline is None:
                    errors.append(f"timeline stable ID is not present: {item.timeline_id}")
                elif timeline.is_internal:
                    errors.append(f"protected internal timeline may not be a batch source: {item.timeline_id}")
                else:
                    for upstream_error in timeline.upstream_errors:
                        message = f"{item.timeline_id}: timeline inventory error: {upstream_error}"
                        errors.append(message)
                        issues.append(BatchPreflightIssue(
                            code="timeline_inventory_error",
                            severity="error",
                            message=message,
                            timeline_id=item.timeline_id,
                        ))
                    # Duplicate semantic audio names are unsafe for role-based
                    # routing even when the selected version does not require
                    # every dialogue/BGM group. Keep this as a targeted
                    # preflight error rather than rejecting valid V0 timelines
                    # that simply do not contain DIA/BGM groups.
                    for compliance_error in timeline.errors:
                        if compliance_error.startswith((
                            "duplicate dialogue tracks:",
                            "duplicate BGM tracks:",
                        )):
                            message = f"{item.timeline_id}: {compliance_error}"
                            errors.append(message)
                            issues.append(BatchPreflightIssue(
                                code="duplicate_audio_track",
                                severity="error",
                                message=message,
                                timeline_id=item.timeline_id,
                            ))
                    subtitles = [track for track in timeline.tracks if track.kind == "subtitle"]
                    subtitle_by_index = {track.index: track for track in subtitles}
                    subtitle_required = bool(
                        set(self._version_value(version) for version in item.versions)
                        & {version.value for version in SUBTITLE_OUTPUT_VERSIONS}
                    ) or any(
                        entry_map.get(self._version_value(version), None) is not None
                        and entry_map[self._version_value(version)].artifact in {"srt", "video_srt"}
                        for version in item.versions
                    )
                    if selected_subtitle is not None and selected_subtitle not in subtitle_by_index:
                        message = (
                            f"{item.timeline_id}: selected subtitle track does not exist: "
                            f"subtitle:{selected_subtitle}"
                        )
                        errors.append(message)
                        issues.append(BatchPreflightIssue(
                            code="subtitle_track_missing",
                            severity="error",
                            message=message,
                            timeline_id=item.timeline_id,
                        ))
                    elif subtitle_required and not subtitles:
                        message = f"{item.timeline_id}: subtitle output requires at least one subtitle track"
                        errors.append(message)
                        issues.append(BatchPreflightIssue(
                            code="subtitle_track_required",
                            severity="error",
                            message=message,
                            timeline_id=item.timeline_id,
                        ))
                    elif subtitle_required and len(subtitles) == 1:
                        only_index = subtitles[0].index
                        if selected_subtitle is None:
                            selected_subtitle = only_index
                        elif selected_subtitle != only_index:
                            message = f"{item.timeline_id}: selected subtitle track does not exist: subtitle:{selected_subtitle}"
                            errors.append(message)
                    elif subtitle_required and len(subtitles) > 1:
                        if selected_subtitle is None:
                            message = (
                                f"{item.timeline_id}: multiple subtitle tracks require an explicit selection"
                            )
                            errors.append(message)
                            issues.append(BatchPreflightIssue(
                                code="subtitle_selection_required",
                                severity="error",
                                message=message,
                                timeline_id=item.timeline_id,
                            ))
                        elif selected_subtitle in subtitle_by_index:
                            message = (
                                f"{item.timeline_id}: detected {len(subtitles)} subtitle tracks; "
                                f"subtitle:{selected_subtitle} will be the only enabled subtitle track"
                            )
                            warnings.append(message)
                            stable_warning_messages.add(message)
                            stable_warning_codes.append("multiple_subtitle_tracks")
                            issues.append(BatchPreflightIssue(
                                code="multiple_subtitle_tracks",
                                severity="warning",
                                message=message,
                                timeline_id=item.timeline_id,
                            ))
                    render_mark_in, render_mark_out, io_error = self._frozen_render_range(timeline)
                    if io_error:
                        message = f"{item.timeline_id}: {io_error}"
                        errors.append(message)
                        issues.append(BatchPreflightIssue(
                            code="invalid_timeline_io",
                            severity="error",
                            message=message,
                            timeline_id=item.timeline_id,
                        ))
                    if VersionId.V0 in item.versions and VersionId.V0 not in timeline.eligible_versions:
                        errors.append(f"{item.timeline_id}: final render requires audio and at least one SRT subtitle track")
                    role_mapping_required = (
                        any(self._version_value(version) != VersionId.V0.value for version in item.versions)
                        or bool(item.role_mapping.raw)
                    )
                    if role_mapping_required:
                        try:
                            if set(item.versions) == {VersionId.V0}:
                                raw_indices = parse_track_expression(
                                    item.role_mapping.raw, allow_empty=True
                                )
                                audio_by_index = {
                                    track.index: track
                                    for track in timeline.tracks
                                    if track.kind == "audio"
                                }
                                missing_raw = [
                                    index for index in raw_indices if index not in audio_by_index
                                ]
                                if missing_raw:
                                    raise AudioRoleError(
                                        "mapped RAW tracks do not exist: "
                                        + ", ".join(f"A{index}" for index in missing_raw)
                                    )
                                preview = {
                                    "DIA": [],
                                    "BGM": [],
                                    "RAW": [
                                        f"A{index}: {audio_by_index[index].name} -> RAW_{offset:02d}"
                                        for offset, index in enumerate(raw_indices, 1)
                                        if audio_by_index[index].name != f"RAW_{offset:02d}"
                                    ],
                                }
                            else:
                                resolve_mapping(item.role_mapping)
                                preview = mapping_preview(item.role_mapping, timeline.tracks)
                            role_preview[item.timeline_id] = preview
                        except (AudioRoleError, RuntimeError) as exc:
                            errors.append(f"{item.timeline_id}: audio role mapping validation failed: {exc}")
                normalized_items.append(item.model_copy(update={
                    "subtitle_track_index": selected_subtitle,
                    "render_mark_in": render_mark_in,
                    "render_mark_out": render_mark_out,
                }, deep=True))
                basename_error = self._validate_basename(item.basename)
                if basename_error:
                    errors.append(f"{item.timeline_id}: {basename_error}")
                    continue
                if any(version not in normalized_directories for version in item.versions):
                    continue
                for version, output in self._item_output_paths(item, normalized_directories, entry_map):
                    output_text = str(output)
                    planned.append(output_text)
                    key = self._windows_path_key(output)
                    owner = path_owners.get(key)
                    if owner is not None:
                        message = (
                            "case-insensitive full-batch output collision: "
                            f"{output_text} is shared by {owner[0]} and {item.timeline_id}"
                        )
                        errors.append(message)
                        issues.append(BatchPreflightIssue(
                            code="output_collision",
                            severity="error",
                            message=message,
                            timeline_id=item.timeline_id,
                            version=version,
                            path=output_text,
                            conflicting_owner=owner[0],
                            conflicting_version=owner[1],
                        ))
                    else:
                        path_owners[key] = (item.timeline_id, version)
                    if output.exists():
                        message = f"output already exists and overwrite is disabled: {output_text}"
                        errors.append(message)
                        issues.append(BatchPreflightIssue(
                            code="output_exists",
                            severity="error",
                            message=message,
                            timeline_id=item.timeline_id,
                            version=version,
                            path=output_text,
                        ))
        finally:
            if navigation_snapshot is not None:
                try:
                    with self.shared_lock:
                        self.bridge.restore_navigation_state(
                            navigation_snapshot,
                            expected_current_project_id=request.project_id,
                        )
                except Exception as exc:
                    errors.append(f"could not restore navigation after role preflight: {exc}")
        normalized_request = normalized_request.model_copy(
            update={"items": normalized_items}, deep=True
        )
        now = datetime.now(timezone.utc)
        preflight_id = uuid.uuid4().hex
        request_fingerprint = self._fingerprint_request(normalized_request)
        unique_warnings = list(dict.fromkeys(warnings))
        warning_codes = list(dict.fromkeys([
            *stable_warning_codes,
            *(self._warning_code(warning) for warning in unique_warnings if warning not in stable_warning_messages),
        ]))
        result = BatchPreflightResult(
            preflight_id=preflight_id,
            ok=not errors,
            request_fingerprint=request_fingerprint,
            inventory_fingerprint=inventory.fingerprint,
            project_id=request.project_id,
            planned_outputs=planned,
            role_preview=role_preview,
            errors=list(dict.fromkeys(errors)),
            warnings=unique_warnings,
            warning_codes=warning_codes,
            issues=issues,
            created_at=now,
            expires_at=now + self.preflight_ttl,
        )
        with self._state_lock:
            self._preflights[preflight_id] = _PreflightRecord(normalized_request, result)
            self._prune_preflights_locked(now)
        return result.model_copy(deep=True)

    def _prune_preflights_locked(self, now: datetime) -> None:
        expired = [
            preflight_id
            for preflight_id, record in self._preflights.items()
            if record.result.expires_at <= now
        ]
        for preflight_id in expired:
            self._preflights.pop(preflight_id, None)

    def create(self, request: BatchCreateRequest, *, retry_of_batch_id: str | None = None) -> BatchInfo:
        with self._state_lock:
            existing_id = self._client_requests.get(request.client_request_id)
            if existing_id is not None:
                existing = self._batches[existing_id]
                if retry_of_batch_id is not None and existing.retry_of_batch_id == retry_of_batch_id:
                    return existing.model_copy(deep=True)
                if existing.preflight_id != request.preflight_id:
                    raise RuntimeError("client_request_id was already used with a different preflight")
                return existing.model_copy(deep=True)
            record = self._preflights.get(request.preflight_id)
            if record is None:
                raise KeyError(request.preflight_id)
            result = record.result.model_copy(deep=True)
            preflight_request = record.request.model_copy(deep=True)
        now = datetime.now(timezone.utc)
        if not result.ok:
            raise RuntimeError("cannot create a batch from a failed preflight")
        if result.expires_at <= now:
            raise StalePreflightError("preflight is stale: it has expired")
        missing_acknowledgements = sorted(set(result.warning_codes) - set(request.acknowledged_warning_codes))
        if missing_acknowledgements:
            raise WarningAcknowledgementRequired(
                result,
                "preflight warnings must be acknowledged before creation: "
                + ", ".join(missing_acknowledgements),
            )
        with self.shared_lock:
            if preflight_request.timeline_snapshot:
                inventory = self.timeline_service.inspect_selected(
                    preflight_request.project_id,
                    tuple(dict.fromkeys(item.timeline_id for item in preflight_request.items)),
                )
            else:
                inventory = self.timeline_service.list(include_internal=True)
        if inventory.errors or inventory.project_id != preflight_request.project_id:
            raise StalePreflightError("preflight is stale: current project identity is unavailable or changed")
        if inventory.fingerprint != result.inventory_fingerprint:
            raise StalePreflightError("preflight is stale: timeline inventory changed")
        if self._fingerprint_request(preflight_request) != result.request_fingerprint:
            raise StalePreflightError("preflight is stale: request snapshot changed")
        recheck = self.preflight(preflight_request)
        if not recheck.ok:
            if recheck.warning_codes and not recheck.errors:
                raise WarningAcknowledgementRequired(
                    recheck,
                    "current warnings must be acknowledged before creation: "
                    + ", ".join(recheck.warning_codes),
                )
            raise StalePreflightError("preflight is stale: " + "; ".join(recheck.errors))
        if (
            recheck.inventory_fingerprint != result.inventory_fingerprint
            or recheck.request_fingerprint != result.request_fingerprint
        ):
            raise StalePreflightError("preflight is stale: project, timelines, or request changed")
        missing_recheck_acknowledgements = sorted(
            set(recheck.warning_codes) - set(request.acknowledged_warning_codes)
        )
        if missing_recheck_acknowledgements:
            raise WarningAcknowledgementRequired(
                recheck,
                "current warnings must be acknowledged before creation: "
                + ", ".join(missing_recheck_acknowledgements),
            )
        if any(Path(path).exists() for path in result.planned_outputs):
            raise StalePreflightError("preflight is stale: an output target now exists")
        timeline_names = {item.timeline_id: item.name for item in inventory.timelines}
        timelines_by_id = {item.timeline_id: item for item in inventory.timelines}
        with self._state_lock:
            existing_id = self._client_requests.get(request.client_request_id)
            if existing_id is not None:
                existing = self._batches[existing_id]
                if retry_of_batch_id is not None and existing.retry_of_batch_id == retry_of_batch_id:
                    return existing.model_copy(deep=True)
                if existing.preflight_id != request.preflight_id:
                    raise RuntimeError("client_request_id was already used with a different preflight")
                return existing.model_copy(deep=True)
            if self._active_batch_id is not None:
                raise RuntimeError("another batch is already running")
            batch_id = uuid.uuid4().hex[:12]
            batch = BatchInfo(
                id=batch_id,
                client_request_id=request.client_request_id,
                preflight_id=request.preflight_id,
                retry_of_batch_id=retry_of_batch_id,
                project_id=preflight_request.project_id,
                directories=preflight_request.directories,
                render_presets=preflight_request.render_presets,
                delivery_entries=preflight_request.delivery_entries,
                items=[
                    BatchItemInfo(
                        id=f"{batch_id}-{index:04d}",
                        timeline_id=item.timeline_id,
                        timeline_name=timeline_names.get(item.timeline_id),
                        basename=item.basename,
                        versions=item.versions,
                        role_mapping=item.role_mapping,
                        subtitle_track_index=item.subtitle_track_index,
                        audio_layout=[
                            (track.index, track.name, track.enabled)
                            for track in timelines_by_id[item.timeline_id].tracks
                            if track.kind == "audio"
                        ],
                        subtitle_layout=[
                            (track.index, track.name, track.enabled)
                            for track in timelines_by_id[item.timeline_id].tracks
                            if track.kind == "subtitle"
                        ],
                        render_mark_in=item.render_mark_in,
                        render_mark_out=item.render_mark_out,
                    )
                    for index, item in enumerate(preflight_request.items, 1)
                ],
                log_path=str(self.log_store.path(batch_id)),
            )
            self._batches[batch_id] = batch
            self._client_requests[request.client_request_id] = batch_id
            self._active_batch_id = batch_id
            try:
                self._persist_locked(batch)
                self._emit_locked(batch, "batch_created", "Batch created")
            except Exception:
                self._batches.pop(batch_id, None)
                self._client_requests.pop(request.client_request_id, None)
                self._active_batch_id = None
                raise
        thread = threading.Thread(target=self._run, args=(batch_id,), daemon=True)
        thread.start()
        return batch.model_copy(deep=True)

    def _run(self, batch_id: str) -> None:
        try:
            self._run_inner(batch_id)
        except Exception as exc:
            with self._state_lock:
                batch = self._batches[batch_id]
                batch.status = BatchStatus.FAILED
                batch.stage = "coordinator_failed"
                batch.error = f"batch coordinator failed: {exc}"
                batch.recovery_verified = False
                batch.safe_to_continue = False
                self._active_batch_id = None
                self._cancel.discard(batch_id)
                self._touch(batch)
                try:
                    self._persist_locked(batch)
                except OSError:
                    pass

    def _run_role_mapped_inner(self, batch_id: str) -> None:
        """Task-owned V0-V4 workflow. Resolve API work stays outside the one S/M pass."""
        with self._state_lock:
            batch = self._batches[batch_id]
            batch.status = BatchStatus.RUNNING
            batch.stage = "provisioning_task_timelines"
            self._touch(batch)
            self._emit_locked(batch, "batch_started", "Batch execution started")

        snapshot = None
        reservation_acquired = False
        completed = False
        failure: str | None = None
        cancelled = False
        try:
            self.reserve_batch(batch_id)
            reservation_acquired = True
            with self.shared_lock:
                snapshot = self.bridge.snapshot_navigation_state()
                context = self.bridge.get_context()
                if not context.connected or context.project_id != batch.project_id:
                    raise RuntimeError("current project changed before task provisioning")
                entry_map = {entry.id: entry for entry in batch.delivery_entries}
                for item in batch.items:
                    if self.cancel_requested(batch_id):
                        raise InterruptedError("batch cancellation requested")
                    source_context = self.bridge.get_timeline_context(batch.project_id, item.timeline_id)
                    if source_context.timeline_id != item.timeline_id:
                        raise RuntimeError("source timeline activation readback failed")
                    observed_audio_layout = [
                        (track.index, track.name, track.enabled)
                        for track in source_context.tracks
                        if track.kind == "audio"
                    ]
                    if observed_audio_layout != item.audio_layout:
                        raise RuntimeError(
                            "source audio layout changed after preflight: "
                            f"expected={item.audio_layout!r}, observed={observed_audio_layout!r}"
                        )
                    mapping = item.role_mapping
                    requested_resources: list[tuple[VersionId | str, DeliveryEntry | None, str]] = []
                    requested_keys: set[str] = set()
                    needs_clean_sidecar = False
                    for ordinal, selected in enumerate(item.versions, 1):
                        delivery_id = self._version_value(selected)
                        built_in = self._builtin_version(delivery_id)
                        entry = entry_map.get(delivery_id)
                        if built_in == VersionId.V5 or (entry is not None and entry.artifact == "srt"):
                            needs_clean_sidecar = True
                            continue
                        resource_version: VersionId | str = built_in if built_in is not None else delivery_id
                        if delivery_id in requested_keys:
                            continue
                        requested_keys.add(delivery_id)
                        label = (
                            f"V{built_in.value[0]}"
                            if built_in is not None
                            else self._task_resource_token(delivery_id, ordinal)
                        )
                        requested_resources.append((resource_version, entry, label))
                    if needs_clean_sidecar and VersionId.V1.value not in requested_keys:
                        requested_resources.append((VersionId.V1, None, "V1"))
                        requested_keys.add(VersionId.V1.value)

                    for resource_version, entry, resource_label in requested_resources:
                        selected_source = self.bridge.activate_timeline(batch.project_id, item.timeline_id)
                        if (
                            selected_source.project_id != batch.project_id
                            or selected_source.timeline_id != item.timeline_id
                        ):
                            raise RuntimeError("source timeline reactivation readback failed")
                        current_source = self.bridge.get_timeline_context(batch.project_id, item.timeline_id)
                        current_audio_layout = [
                            (track.index, track.name, track.enabled)
                            for track in current_source.tracks
                            if track.kind == "audio"
                        ]
                        if current_audio_layout != item.audio_layout:
                            raise RuntimeError("source audio layout changed during task provisioning")
                        resource_id = self.bridge.prepare_task_timeline(
                            batch.id, item.timeline_id, resource_label, batch.project_id
                        )
                        built_in = (
                            resource_version if isinstance(resource_version, VersionId) else None
                        )
                        if built_in is not None:
                            audio_mask = absolute_track_enablement_by_index(
                                mapping, built_in, source_context.tracks
                            )
                            monitoring = (
                                {} if built_in == VersionId.V0
                                else absolute_monitoring(mapping, built_in, source_context.tracks)
                            )
                            track_enablement = (
                                None if built_in == VersionId.V0
                                else absolute_track_enablement(mapping, built_in, source_context.tracks)
                            )
                            subtitle_output = built_in in SUBTITLE_OUTPUT_VERSIONS
                            preset = batch.render_presets[built_in]
                        else:
                            if entry is None:
                                raise RuntimeError(f"delivery entry is unavailable: {resource_version}")
                            audio_mask = self._custom_audio_enablement_by_index(
                                mapping, entry, source_context.tracks
                            )
                            renamed = renamed_tracks(mapping)
                            monitoring = {}
                            track_enablement = {
                                renamed.get(track.index, track.name): audio_mask[track.index]
                                for track in source_context.tracks
                                if track.kind == "audio"
                            }
                            subtitle_output = entry.artifact == "video_srt"
                            preset = batch.render_presets[entry.id]
                        resource = TemporaryTimelineResource(
                            version=resource_version,
                            timeline_id=resource_id,
                            name=f"__RVM_{batch.id}_{item.timeline_id}_{resource_label}",
                            source_timeline_id=item.timeline_id,
                            monitoring=monitoring,
                            track_enablement=track_enablement,
                            audio_enablement_by_index=audio_mask,
                            # Kept as planning metadata only. Resolve's render
                            # preset owns subtitle visibility; the bridge must
                            # never write subtitle track enablement.
                            subtitle_track_enablement={
                                index: (
                                    subtitle_output
                                    and item.subtitle_track_index == index
                                )
                                for index, _name, _enabled in item.subtitle_layout
                            },
                            preparation_state="created",
                            preset=preset,
                        )
                        with self._state_lock:
                            item.temporary_timelines.append(resource)
                            self._touch(batch)
                            self._persist_locked(batch)
                        copied_context = self.bridge.get_context()
                        if (
                            copied_context.project_id != batch.project_id
                            or copied_context.timeline_id != resource_id
                        ):
                            raise RuntimeError("prepared task timeline identity readback failed")
                        copied_audio_layout = [
                            (track.index, track.name, track.enabled)
                            for track in copied_context.tracks
                            if track.kind == "audio"
                        ]
                        if copied_audio_layout != item.audio_layout:
                            raise RuntimeError(
                                "task timeline audio layout differs from its source before masking"
                            )
                        if built_in != VersionId.V0:
                            self.bridge.rename_audio_tracks(
                                renamed_tracks(mapping), resource_id, batch.project_id
                            )
                        resource_context = self.bridge.get_context()
                        if (
                            resource_context.project_id != batch.project_id
                            or resource_context.timeline_id != resource_id
                        ):
                            raise RuntimeError("prepared task timeline identity readback failed")
                        with self._state_lock:
                            resource.name = resource_context.timeline or resource.name
                            resource.preparation_state = "copied" if built_in == VersionId.V0 else "renamed"
                            self._touch(batch)
                            self._persist_locked(batch)
                    with self._state_lock:
                        self._persist_locked(batch)
                        self._emit_locked(batch, "task_timelines_provisioned", "Task timelines created and prepared", item=item)

                with self._state_lock:
                    batch.stage = "task_timeline_track_enablement"
                    self._touch(batch)
                    self._emit_locked(
                        batch,
                        "task_timeline_track_enablement_started",
                        "Task timeline audio enablement started",
                    )
                for item in batch.items:
                    for resource in item.temporary_timelines:
                        if resource.audio_enablement_by_index is None:
                            raise RuntimeError("task timeline audio mask is unavailable")
                        self.bridge.apply_task_track_masks(
                            resource.timeline_id,
                            resource.audio_enablement_by_index,
                            None,
                            tuple(item.subtitle_layout),
                            batch.project_id,
                        )
                        with self._state_lock:
                            resource.preparation_state = (
                                "preserved"
                                if resource.version == VersionId.V0 and not item.role_mapping.raw
                                else "track_masked"
                            )
                            self._touch(batch)
                            self._persist_locked(batch)
                with self._state_lock:
                    batch.stage = "rendering"
                    self._touch(batch)
                    self._persist_locked(batch)
                    self._emit_locked(
                        batch,
                        "task_timeline_track_enablement_finished",
                        "Task timeline audio enablement finished",
                    )

                total = sum(len(item.versions) for item in batch.items)
                rendered = 0
                queued: list[_QueuedRender] = []
                render_requests: list[RenderRequest] = []
                for item in batch.items:
                    item.status = BatchItemStatus.RUNNING
                    item.started_at = datetime.now(timezone.utc)
                    resources = {
                        self._version_value(resource.version): resource
                        for resource in item.temporary_timelines
                    }
                    queued_ids: set[str] = set()
                    needs_clean_sidecar = False
                    plans: list[_QueuedRender] = []
                    for selected in item.versions:
                        delivery_id = self._version_value(selected)
                        built_in = self._builtin_version(delivery_id)
                        entry = entry_map.get(delivery_id)
                        if built_in == VersionId.V5 or (entry is not None and entry.artifact == "srt"):
                            needs_clean_sidecar = True
                            continue
                        resource = resources[delivery_id]
                        artifact = entry.artifact if entry is not None else (
                            "video_srt" if built_in == VersionId.V1 else "video"
                        )
                        plans.append(_QueuedRender(
                            item=item,
                            delivery_id=delivery_id,
                            resource=resource,
                            artifact=artifact,
                            is_delivery=True,
                        ))
                        queued_ids.add(delivery_id)
                    if needs_clean_sidecar and VersionId.V1.value not in queued_ids:
                        plans.append(_QueuedRender(
                            item=item,
                            delivery_id=VersionId.V1.value,
                            resource=resources[VersionId.V1.value],
                            artifact="video_srt",
                            is_delivery=False,
                        ))
                    for plan in plans:
                        if self.cancel_requested(batch_id):
                            raise InterruptedError("batch cancellation requested")
                        resource = plan.resource
                        self.bridge.activate_timeline(batch.project_id, resource.timeline_id)
                        built_in = self._builtin_version(plan.delivery_id)
                        is_custom = plan.delivery_id in entry_map and built_in is None
                        if built_in == VersionId.V1:
                            render_directory = (
                                self.runtime_root / "work" / batch.id / item.id / ".srt-staging"
                            )
                        elif is_custom:
                            digest = hashlib.sha256(plan.delivery_id.encode("utf-8")).hexdigest()[:12]
                            render_directory = (
                                self.runtime_root / "work" / batch.id / item.id
                                / ".delivery-staging" / digest
                            )
                        else:
                            render_directory = Path(batch.directories[plan.delivery_id])
                        render_directory.mkdir(parents=True, exist_ok=True)
                        render_requests.append(
                            RenderRequest(
                                preset=resource.preset or batch.render_presets[plan.delivery_id],
                                output_dir=str(render_directory),
                                filename=f"{item.basename}.mp4",
                                expected_timeline_id=resource.timeline_id,
                                expected_project_id=batch.project_id,
                                render_mark_in=item.render_mark_in,
                                render_mark_out=item.render_mark_out,
                                audio_enablement_by_index=resource.audio_enablement_by_index,
                                subtitle_enablement_by_index=None,
                                expects_srt=(
                                    self._builtin_version(plan.delivery_id) == VersionId.V1
                                    or plan.artifact == "video_srt"
                                ),
                            )
                        )
                        queued.append(plan)
                def check_cancel(_progress: float) -> None:
                    if self.cancel_requested(batch_id):
                        raise InterruptedError("batch cancellation requested")

                rendered_outputs = self.bridge.render_queue(tuple(render_requests), check_cancel)
                if len(rendered_outputs) != len(queued):
                    raise RuntimeError("render queue returned an unexpected number of outputs")
                v1_srts: dict[str, Path] = {}
                for plan, output in zip(queued, rendered_outputs, strict=True):
                    item = plan.item
                    resource = plan.resource
                    built_in = self._builtin_version(plan.delivery_id)
                    if built_in == VersionId.V1:
                        rendered_video = Path(output)
                        rendered_srt = rendered_video.with_suffix(".srt")
                        if (
                            not rendered_video.is_file()
                            or rendered_video.stat().st_size <= 0
                            or not rendered_srt.is_file()
                            or rendered_srt.stat().st_size <= 0
                        ):
                            raise RuntimeError(
                                "clean render did not produce the expected internal MP4 + SRT pair: "
                                f"{rendered_video}, {rendered_srt}"
                            )
                        v1_srts[item.id] = rendered_srt
                        if plan.is_delivery:
                            delivery_video = (
                                Path(batch.directories[VersionId.V1])
                                / f"{item.basename}.mp4"
                            )
                            self._atomic_copy(rendered_video, delivery_video)
                            resource.output_path = str(delivery_video)
                            resource.validation = "validated"
                            item.artifacts.append(
                                ArtifactInfo(
                                    version=plan.delivery_id,
                                    path=str(delivery_video),
                                    status=StageStatus.SUCCEEDED,
                                )
                            )
                            rendered += 1
                        with self._state_lock:
                            batch.progress = rendered / max(total, 1)
                            self._touch(batch)
                        continue
                    if built_in is None:
                        rendered_video = Path(output)
                        if not rendered_video.is_file() or rendered_video.stat().st_size <= 0:
                            raise RuntimeError(f"custom render output is unavailable: {rendered_video}")
                        delivery_dir = Path(batch.directories[plan.delivery_id])
                        delivery_video = delivery_dir / f"{item.basename}.mp4"
                        rendered_srt = rendered_video.with_suffix(".srt")
                        delivery_srt = delivery_dir / f"{item.basename}.srt"
                        if plan.artifact == "video_srt":
                            self._atomic_copy_group((
                                (rendered_video, delivery_video),
                                (rendered_srt, delivery_srt),
                            ))
                        else:
                            self._atomic_copy(rendered_video, delivery_video)
                        resource.output_path = str(delivery_video)
                        resource.validation = "validated"
                        item.artifacts.append(ArtifactInfo(
                            version=plan.delivery_id,
                            path=str(delivery_video),
                            status=StageStatus.SUCCEEDED,
                        ))
                        if plan.artifact == "video_srt":
                            item.artifacts.append(ArtifactInfo(
                                version=plan.delivery_id,
                                path=str(delivery_srt),
                                status=StageStatus.SUCCEEDED,
                            ))
                        rendered += 1
                    elif plan.is_delivery:
                        resource.output_path = output
                        resource.validation = "validated"
                        item.artifacts.append(ArtifactInfo(
                            version=plan.delivery_id,
                            path=output,
                            status=StageStatus.SUCCEEDED,
                        ))
                        rendered += 1
                    with self._state_lock:
                        batch.progress = rendered / max(total, 1)
                        self._touch(batch)
                for item in batch.items:
                    for selected in item.versions:
                        delivery_id = self._version_value(selected)
                        built_in = self._builtin_version(delivery_id)
                        entry = entry_map.get(delivery_id)
                        if built_in != VersionId.V5 and not (
                            entry is not None and entry.artifact == "srt"
                        ):
                            continue
                        v1_srt = v1_srts.get(item.id)
                        if v1_srt is None or not v1_srt.is_file() or v1_srt.stat().st_size <= 0:
                            raise RuntimeError(f"V1 SRT is unavailable for {delivery_id}")
                        output = Path(batch.directories[delivery_id]) / f"{item.basename}.srt"
                        self._atomic_copy(v1_srt, output)
                        item.artifacts.append(ArtifactInfo(
                            version=delivery_id,
                            path=str(output),
                            status=StageStatus.SUCCEEDED,
                        ))
                        rendered += 1
                        with self._state_lock:
                            batch.progress = rendered / max(total, 1)
                            self._touch(batch)
                    item.status = BatchItemStatus.COMPLETED
                    item.finished_at = datetime.now(timezone.utc)
                    item.recovery_verified = True
                    item.safe_to_continue = True

                # Return to the original, non-task timeline before exact-ID cleanup.
                self.bridge.restore_navigation_state(snapshot, expected_current_project_id=batch.project_id)
                for item in batch.items:
                    for resource in item.temporary_timelines:
                        with self._state_lock:
                            resource.cleanup_state = "deleting"
                            self._touch(batch)
                            self._persist_locked(batch)
                        self.bridge.discard_timeline_by_id(resource.timeline_id, batch.project_id)
                        with self._state_lock:
                            resource.cleanup_state = "deleted"
                            self._touch(batch)
                            self._persist_locked(batch)
                self.bridge.discard_empty_task_timeline_bin(batch.project_id)
                completed = True
        except InterruptedError as exc:
            cancelled = True
            failure = str(exc)
        except Exception as exc:
            failure = str(exc)
        finally:
            recovery_ok = snapshot is not None
            if snapshot is not None:
                try:
                    with self.shared_lock:
                        self.bridge.restore_navigation_state(snapshot, expected_current_project_id=batch.project_id)
                except Exception as exc:
                    recovery_ok = False
                    failure = f"{failure}; final navigation restore failed: {exc}" if failure else f"final navigation restore failed: {exc}"
            if reservation_acquired:
                try:
                    self.release_batch(batch_id)
                except Exception as exc:
                    recovery_ok = False
                    failure = f"{failure}; batch reservation release failed: {exc}" if failure else f"batch reservation release failed: {exc}"
            with self._state_lock:
                failure_stage = batch.stage
                recovery_failed = snapshot is not None and not recovery_ok
                for item in batch.items:
                    if item.status == BatchItemStatus.PENDING:
                        item.status = BatchItemStatus.CANCELLED if cancelled else BatchItemStatus.SKIPPED
                        item.error = failure
                        item.finished_at = datetime.now(timezone.utc)
                    elif item.status == BatchItemStatus.RUNNING and not completed:
                        item.status = BatchItemStatus.CANCELLED if cancelled else BatchItemStatus.FAILED
                        item.error = failure
                        item.finished_at = datetime.now(timezone.utc)
                    if item.status != BatchItemStatus.COMPLETED:
                        item.recovery_verified = recovery_ok
                        item.safe_to_continue = recovery_ok
                if completed and recovery_ok:
                    batch.status = BatchStatus.COMPLETED
                    batch.stage = "completed"
                    batch.progress = 1.0
                    batch.failure = None
                elif recovery_failed:
                    # A failed restore is a safety incident even when a cancel
                    # request arrived while the render was still running.
                    batch.status = BatchStatus.FAILED
                    batch.stage = "unsafe_recovery"
                    batch.error = failure or "final navigation recovery was not verified"
                    batch.failure = classify_failure(batch.error)
                elif cancelled:
                    batch.status = BatchStatus.CANCELLED
                    batch.stage = "cancelled"
                    batch.error = failure
                    batch.failure = classify_failure(batch.error) if batch.error else None
                else:
                    batch.status = BatchStatus.FAILED
                    batch.stage = (
                        "setup_failed"
                        if failure_stage in {"provisioning_task_timelines", "task_timeline_track_enablement"}
                        else "failed"
                    )
                    batch.error = failure or "role-mapped batch failed"
                    batch.failure = classify_failure(batch.error)
                batch.recovery_verified = recovery_ok
                batch.safe_to_continue = recovery_ok
                self._active_batch_id = None
                self._cancel.discard(batch_id)
                self._touch(batch)
                self._persist_locked(batch)
                self._emit_locked(
                    batch,
                    "batch_finished",
                    f"Batch finished with status {batch.status.value}",
                    level="error" if batch.status == BatchStatus.FAILED else "warning" if batch.status == BatchStatus.CANCELLED else "info",
                    failure=batch.failure,
                )

    def _run_inner(self, batch_id: str) -> None:
        self._run_role_mapped_inner(batch_id)
        return
        with self._state_lock:
            batch = self._batches[batch_id]
            batch.status = BatchStatus.RUNNING
            batch.stage = "running"
            self._touch(batch)
            self._emit_locked(batch, "batch_started", "Batch execution started")
        unsafe_error: str | None = None
        saw_failure = False
        cancelled = False
        reservation_acquired = False
        original_snapshot = None
        snapshot_attempted = False
        setup_error: str | None = None
        batch_restore_verified = True
        try:
            required_versions = {version for item in batch.items for version in item.versions}
            unique_directories = {
                self._windows_path_key(Path(batch.directories[version])): Path(batch.directories[version])
                for version in required_versions
            }
            for directory in unique_directories.values():
                existed = directory.exists()
                directory.mkdir(parents=True, exist_ok=True)
                if not directory.is_dir():
                    raise RuntimeError(f"output path is not a directory: {directory}")
                if not existed:
                    with self._state_lock:
                        self._emit_locked(
                            batch,
                            "directory_created",
                            f"Created output directory: {directory}",
                            data={"path": str(directory)},
                        )

            with self.shared_lock:
                self.reserve_batch(batch_id)
                reservation_acquired = True
                batch_restore_verified = False
                context = self.bridge.get_context()
                if not context.connected or context.project_id != batch.project_id:
                    raise RuntimeError(
                        "current project changed before batch start: "
                        f"expected={batch.project_id!r}, observed={context.project_id!r}"
                    )
                snapshot_attempted = True
                original_snapshot = self.bridge.snapshot_navigation_state()

            for item_index, item in enumerate(batch.items, 1):
                with self._state_lock:
                    if batch_id in self._cancel:
                        cancelled = True
                        break
                    item.status = BatchItemStatus.RUNNING
                    batch.stage = "executing_item"
                    item.started_at = datetime.now(timezone.utc)
                    self._touch(batch)
                    self._emit_locked(batch, "item_started", "Batch item started", item=item)
                try:
                    with self.shared_lock:
                        with self._state_lock:
                            if batch_id in self._cancel:
                                cancelled = True
                                result = None
                            else:
                                result = ...
                        if result is ...:
                            selected = self.bridge.activate_timeline(batch.project_id, item.timeline_id)
                            execution_request = BatchExecutionRequest(
                                batch_id=batch.id,
                                item_id=item.id,
                                project_id=batch.project_id,
                                timeline_id=item.timeline_id,
                                basename=item.basename,
                                delivery_versions=item.versions,
                                directories=batch.directories,
                                delivery_entries=batch.delivery_entries,
                                v5_only=item.versions == [VersionId.V5],
                            )
                            result = self.execute_item(execution_request)
                            if not isinstance(result, ExecutionResult):
                                raise TypeError("execute_item must return ExecutionResult")
                            if selected.timeline_id != item.timeline_id or selected.project_id != batch.project_id:
                                raise RuntimeError("timeline activation returned mismatched stable IDs")
                    if cancelled:
                        break
                    assert isinstance(result, ExecutionResult)
                except Exception as exc:
                    result = ExecutionResult(
                        status=BatchItemStatus.FAILED,
                        error=f"batch execution callback failed: {exc}",
                        recovery_verified=False,
                        safe_to_continue=False,
                    )
                if result.status not in TERMINAL_ITEM_STATUSES:
                    result = ExecutionResult(
                        status=BatchItemStatus.FAILED,
                        error=f"execute_item returned non-terminal status: {result.status}",
                        recovery_verified=False,
                        safe_to_continue=False,
                        artifacts=result.artifacts,
                        logs=result.logs,
                    )
                with self._state_lock:
                    item.status = result.status
                    item.error = result.error
                    item.recovery_verified = result.recovery_verified
                    item.safe_to_continue = result.safe_to_continue
                    item.artifacts = [artifact.model_copy(deep=True) for artifact in result.artifacts]
                    item.logs.extend(result.logs)
                    item.finished_at = datetime.now(timezone.utc)
                    batch.progress = item_index / len(batch.items)
                    self._touch(batch)
                    for message in result.logs:
                        self._emit_locked(batch, "item_log", message, item=item)
                    self._emit_locked(
                        batch,
                        "item_finished",
                        f"Batch item finished with status {item.status.value}",
                        item=item,
                        data={
                            "status": item.status.value,
                            "recovery_verified": item.recovery_verified,
                            "safe_to_continue": item.safe_to_continue,
                        },
                    )
                if result.status == BatchItemStatus.CANCELLED:
                    cancelled = True
                    break
                if result.status != BatchItemStatus.COMPLETED:
                    saw_failure = True
                if not (result.recovery_verified is True and result.safe_to_continue is True):
                    unsafe_error = result.error or "item recovery was not explicitly verified safe"
                    break
        except Exception as exc:
            setup_error = f"batch setup or execution failed: {exc}"
        finally:
            if reservation_acquired:
                try:
                    if original_snapshot is not None:
                        with self.shared_lock:
                            observed = self.bridge.get_context()
                            if not observed.connected or observed.project_id != batch.project_id:
                                raise RuntimeError(
                                    "current project changed before final batch recovery: "
                                    f"expected={batch.project_id!r}, observed={observed.project_id!r}"
                                )
                            self.bridge.restore_navigation_state(
                                original_snapshot,
                                expected_current_project_id=batch.project_id,
                            )
                            restored = self.bridge.get_context()
                            expected_timeline_id = original_snapshot.extra.get("timeline_id")
                            if (
                                not restored.connected
                                or restored.project_id != batch.project_id
                                or (expected_timeline_id and restored.timeline_id != expected_timeline_id)
                            ):
                                raise RuntimeError("final batch recovery readback did not match the operator snapshot")
                            batch_restore_verified = True
                    elif snapshot_attempted:
                        # A real snapshot may switch Resolve pages or scroll the
                        # track viewport before failing. Without a completed
                        # snapshot there is no state object that can be safely
                        # replayed, so retain the primary error and mark safety
                        # as unverified instead of inventing a recovery error.
                        batch_restore_verified = False
                    else:
                        batch_restore_verified = True
                except Exception as exc:
                    batch_restore_verified = False
                    recovery_error = f"final batch recovery failed: {exc}"
                    unsafe_error = f"{unsafe_error}; {recovery_error}" if unsafe_error else recovery_error
                finally:
                    try:
                        self.release_batch(batch_id)
                    except Exception as exc:
                        batch_restore_verified = False
                        release_error = f"failed to release the Resolve batch reservation: {exc}"
                        unsafe_error = f"{unsafe_error}; {release_error}" if unsafe_error else release_error
        with self._state_lock:
            if unsafe_error is not None:
                batch.status = BatchStatus.FAILED
                batch.stage = "unsafe_recovery"
                batch.error = f"{setup_error}; {unsafe_error}" if setup_error else unsafe_error
            elif setup_error is not None:
                batch.status = BatchStatus.FAILED
                batch.stage = "setup_failed"
                batch.error = setup_error
            elif cancelled or batch_id in self._cancel:
                batch.status = BatchStatus.CANCELLED
                batch.stage = "cancelled"
                batch.error = "batch cancellation requested"
            elif saw_failure:
                batch.status = BatchStatus.COMPLETED_WITH_ERRORS
                batch.stage = "completed_with_errors"
            else:
                batch.status = BatchStatus.COMPLETED
                batch.stage = "completed"
            for pending in batch.items:
                if pending.status not in TERMINAL_ITEM_STATUSES:
                    pending.status = BatchItemStatus.CANCELLED if batch.status == BatchStatus.CANCELLED else BatchItemStatus.SKIPPED
                    pending.error = batch.error
                    pending.finished_at = datetime.now(timezone.utc)
                    if batch.status == BatchStatus.CANCELLED and pending.started_at is not None:
                        pending.recovery_verified = True
                        pending.safe_to_continue = True
            processed = [item for item in batch.items if item.started_at is not None]
            batch.recovery_verified = batch_restore_verified and all(
                item.recovery_verified is True for item in processed
            )
            batch.safe_to_continue = batch_restore_verified and all(
                item.safe_to_continue is True for item in processed
            )
            self._active_batch_id = None
            self._cancel.discard(batch_id)
            self._touch(batch)
            self._emit_locked(
                batch,
                "batch_finished",
                f"Batch finished with status {batch.status.value}",
                data={
                    "status": batch.status.value,
                    "recovery_verified": batch.recovery_verified,
                    "safe_to_continue": batch.safe_to_continue,
                },
            )

    def list(self) -> list[BatchInfo]:
        with self._state_lock:
            return [
                batch.model_copy(deep=True)
                for batch in sorted(self._batches.values(), key=lambda item: item.created_at, reverse=True)
            ]

    def is_busy(self) -> bool:
        with self._state_lock:
            return self._active_batch_id is not None

    def cancel_requested(self, batch_id: str) -> bool:
        with self._state_lock:
            return batch_id in self._cancel

    def get(self, batch_id: str) -> BatchInfo | None:
        with self._state_lock:
            batch = self._batches.get(batch_id)
            return batch.model_copy(deep=True) if batch is not None else None

    def cancel(self, batch_id: str) -> BatchInfo:
        with self._state_lock:
            batch = self._batches[batch_id]
            if batch.status in TERMINAL_BATCH_STATUSES:
                return batch.model_copy(deep=True)
            self._cancel.add(batch_id)
            batch.status = BatchStatus.CANCELLING
            batch.stage = "cancelling"
            self._touch(batch)
            self._emit_locked(batch, "batch_cancelling", "Batch cancellation requested")
            return batch.model_copy(deep=True)

    def retry_failed(self, batch_id: str, request: BatchRetryFailedRequest) -> BatchInfo:
        with self._state_lock:
            batch = self._batches[batch_id].model_copy(deep=True)
            existing_id = self._client_requests.get(request.client_request_id)
            if existing_id is not None:
                existing = self._batches[existing_id]
                if existing.retry_of_batch_id != batch_id:
                    raise RuntimeError("client_request_id was already used for a different batch operation")
                return existing.model_copy(deep=True)
        if batch.status not in TERMINAL_BATCH_STATUSES:
            raise RuntimeError("only a terminal batch may be retried")
        failed = [
            BatchItemRequest(
                timeline_id=item.timeline_id,
                basename=item.basename,
                versions=item.versions,
                role_mapping=item.role_mapping,
                subtitle_track_index=item.subtitle_track_index,
            )
            for item in batch.items
            if item.status == BatchItemStatus.FAILED
        ]
        if not failed:
            raise RuntimeError("batch has no failed items to retry")
        # A failed-item retry only operates on the failed source timelines.
        # Do not rebuild the complete project inventory here: on real Resolve
        # that path activates every timeline and makes a retry unnecessarily
        # slow (and can disturb the operator's current timeline).  Carry the
        # scoped snapshot into the fresh preflight so its create-time recheck
        # remains scoped as well.
        retry_timeline_ids = tuple(dict.fromkeys(item.timeline_id for item in failed))
        with self.shared_lock:
            retry_inventory = self.timeline_service.inspect_selected(
                batch.project_id,
                retry_timeline_ids,
            )
        if retry_inventory.errors or retry_inventory.project_id != batch.project_id:
            raise RuntimeError(
                "failed-item retry could not inspect the selected source timelines: "
                + "; ".join(retry_inventory.errors or ["project identity changed"])
            )
        preflight = self.preflight(
            BatchPreflightRequest(
                project_id=batch.project_id,
                timeline_fingerprint=retry_inventory.fingerprint or "unavailable",
                directories=batch.directories,
                render_presets=batch.render_presets,
                delivery_entries=batch.delivery_entries,
                items=failed,
                timeline_snapshot=list(retry_inventory.timelines),
            )
        )
        if not preflight.ok:
            raise RuntimeError("failed-item retry preflight did not pass: " + "; ".join(preflight.errors))
        if preflight.warning_codes:
            raise WarningAcknowledgementRequired(
                preflight,
                "retry warnings must be acknowledged before creation",
            )
        return self.create(
            BatchCreateRequest(
                preflight_id=preflight.preflight_id,
                client_request_id=request.client_request_id,
            ),
            retry_of_batch_id=batch_id,
        )

    def events(self, batch_id: str, after_seq: int = 0, limit: int = 200) -> list[BatchEvent]:
        with self._state_lock:
            if batch_id not in self._batches:
                raise KeyError(batch_id)
        return self.log_store.read(batch_id, after_seq=after_seq, limit=limit)

    def log_path(self, batch_id: str) -> Path:
        with self._state_lock:
            if batch_id not in self._batches:
                raise KeyError(batch_id)
        return self.log_store.path(batch_id)

    @staticmethod
    def _touch(batch: BatchInfo) -> None:
        batch.updated_at = datetime.now(timezone.utc)

    @staticmethod
    def _error_code(message: str) -> str:
        return classify_failure(message).code

    def _emit_locked(
        self,
        batch: BatchInfo,
        event_name: str,
        message: str,
        *,
        item: BatchItemInfo | None = None,
        data: dict[str, object] | None = None,
        level: str = "info",
        error_code: str | None = None,
        failure: BatchFailure | None = None,
    ) -> None:
        batch.last_event_seq += 1
        event = BatchEvent(
            seq=batch.last_event_seq,
            batch_id=batch.id,
            event=event_name,
            level=level,
            error_code=error_code or (failure.code if failure else (self._error_code(message) if level == "error" else None)),
            failure=failure,
            timeline_id=item.timeline_id if item else None,
            stage=batch.stage,
            message=message,
            item_id=item.id if item else None,
            data=data or {},
        )
        self.log_store.append(event)
        self._persist_locked(batch)

    def _summary_path(self, batch_id: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", batch_id):
            raise ValueError("invalid batch ID")
        path = (self.batch_root / f"{batch_id}.json").resolve()
        if path.parent != self.batch_root:
            raise ValueError("batch summary path escaped its root")
        return path

    def _persist_locked(self, batch: BatchInfo) -> None:
        self.batch_root.mkdir(parents=True, exist_ok=True)
        path = self._summary_path(batch.id)
        document = {"schema_version": BATCH_SCHEMA_VERSION, "batch": batch.model_dump(mode="json")}
        payload = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    def _load_summaries(self) -> None:
        if not self.batch_root.exists():
            return
        for path in sorted(self.batch_root.glob("*.json")):
            try:
                document = json.loads(path.read_text(encoding="utf-8"))
                if document.get("schema_version") not in SUPPORTED_BATCH_SCHEMA_VERSIONS:
                    continue
                batch = BatchInfo.model_validate(document["batch"])
                if batch.id in self._batches or batch.client_request_id in self._client_requests:
                    continue
                if batch.status not in TERMINAL_BATCH_STATUSES:
                    batch.status = BatchStatus.FAILED
                    batch.error = "process restarted before the batch reached a terminal state"
                    batch.recovery_verified = False
                    batch.safe_to_continue = False
                    for item in batch.items:
                        if item.status not in TERMINAL_ITEM_STATUSES:
                            item.status = BatchItemStatus.SKIPPED
                            item.error = batch.error
                    self._touch(batch)
                self._batches[batch.id] = batch
                self._client_requests[batch.client_request_id] = batch.id
                if batch.status == BatchStatus.FAILED and batch.error == "process restarted before the batch reached a terminal state":
                    self._persist_locked(batch)
            except (OSError, ValueError, KeyError, TypeError):
                continue

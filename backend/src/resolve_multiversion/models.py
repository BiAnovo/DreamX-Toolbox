from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from pathlib import PureWindowsPath
from typing import Any, Literal

from pydantic import BaseModel, Field, StrictStr, computed_field, field_validator, model_validator


class BridgeMode(StrEnum):
    MOCK = "mock"
    RESOLVE = "resolve"


class JobStatus(StrEnum):
    CREATED = "created"
    PREFLIGHT = "preflight"
    RUNNING = "running"
    CANCELLING = "cancelling"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StageStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    SKIPPED = "skipped"


class ArtifactRole(StrEnum):
    DELIVERY = "delivery"
    INTERMEDIATE = "intermediate"


class VersionId(StrEnum):
    V0 = "0_成片"
    V1 = "1_纯净版"
    V2 = "2_有字幕版"
    V3 = "3_无字幕完整版"
    V4 = "4_人声音效版"
    V5 = "5_SRT"


RENDER_VERSION_IDS = (VersionId.V0, VersionId.V1, VersionId.V2, VersionId.V3, VersionId.V4)
DEFAULT_RENDER_PRESETS = {
    VersionId.V0: "1_有字幕",
    VersionId.V1: "新纯净带SRT",
    VersionId.V2: "1_有字幕",
    VersionId.V3: "2_无字幕",
    VersionId.V4: "2_无字幕",
}


def default_render_presets() -> dict[VersionId, str]:
    return DEFAULT_RENDER_PRESETS.copy()


def normalize_render_presets(
    value: dict[VersionId | StrictStr, str],
    required_ids: set[str] | None = None,
) -> dict[VersionId | str, str]:
    normalized_input = {str(key): raw for key, raw in value.items()}
    scoped = required_ids is not None
    expected = set(required_ids) if scoped else {version.value for version in RENDER_VERSION_IDS}
    keys = set(normalized_input)
    invalid = keys != expected if not scoped else not expected.issubset(keys)
    if invalid:
        missing = sorted(expected - keys)
        extra = sorted(keys - expected) if not scoped else []
        raise ValueError(f"render presets must map every rendered version; missing={missing}, extra={extra}")
    normalized: dict[VersionId | str, str] = {}
    for version in expected:
        preset = str(normalized_input[version]).strip()
        if not preset:
            raise ValueError(f"render preset is blank for {version}")
        normalized[version] = preset
    return normalized


class OutputConflict(StrEnum):
    SKIP = "skip"
    OVERWRITE = "overwrite"
    NEW_VERSION = "new_version"


class MaintenanceStatus(BaseModel):
    instance_id: str = Field(min_length=32, max_length=128)
    process_id: int = Field(ge=1)
    accepting_mutations: bool
    inflight_mutations: int = Field(ge=0)
    quiesce_id_present: bool
    quiesced: bool
    ready_for_restart: bool
    blockers: list[str] = Field(default_factory=list)


class MaintenanceQuiesceRequest(BaseModel):
    timeout_seconds: float = Field(default=5.0, ge=0.0, le=30.0)


class MaintenanceQuiesceResult(MaintenanceStatus):
    quiesce_id: str = Field(min_length=32, max_length=128)


class MaintenanceResumeRequest(BaseModel):
    quiesce_id: str = Field(min_length=32, max_length=128)


class MaintenanceConflictResponse(BaseModel):
    detail: str
    code: str
    maintenance: MaintenanceStatus


class JobCreateRequest(BaseModel):
    output_dir: str = Field(min_length=1)
    versions: list[VersionId] = Field(default_factory=lambda: list(VersionId), min_length=1)
    conflict: OutputConflict = OutputConflict.SKIP


class TrackInfo(BaseModel):
    kind: str
    index: int
    name: str
    enabled: bool
    solo: bool | None = None
    muted: bool | None = None


class ResolveContext(BaseModel):
    connected: bool
    mode: BridgeMode
    project: str | None = None
    project_id: str | None = None
    timeline: str | None = None
    timeline_id: str | None = None
    frame_rate: float | None = None
    start_frame: int | None = None
    end_frame: int | None = None
    tracks: list[TrackInfo] = Field(default_factory=list)
    presets: dict[str, bool] = Field(default_factory=dict)
    monitoring_supported: bool = False
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class ArtifactInfo(BaseModel):
    version: str
    path: str
    status: StageStatus
    role: ArtifactRole = ArtifactRole.DELIVERY
    size: int | None = None
    error: str | None = None


class ManifestEntry(BaseModel):
    path: str
    filename: str
    ok: bool
    job_id: str | None = None
    status: str | None = None
    updated_at: datetime | None = None
    artifact_count: int | None = None
    error: str | None = None


class ManifestListResult(BaseModel):
    output_dir: str
    manifests: list[ManifestEntry] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class JobInfo(BaseModel):
    id: str
    status: JobStatus
    stage: str
    progress: float = 0
    selected_versions: list[VersionId]
    output_dir: str
    conflict: OutputConflict = OutputConflict.SKIP
    artifacts: list[ArtifactInfo] = Field(default_factory=list)
    logs: list[str] = Field(default_factory=list)
    error: str | None = None
    manifest_path: str | None = None
    recovery_verified: bool | None = None
    safe_to_continue: bool | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class BridgeSnapshot(BaseModel):
    timeline: str | None = None
    tracks: list[TrackInfo] = Field(default_factory=list)
    mark_in: int | None = None
    mark_out: int | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class TimelineSummary(BaseModel):
    project_id: str
    timeline_id: str
    name: str
    index: int = Field(ge=1)
    is_current: bool = False
    is_internal: bool = False
    frame_rate: float | None = None
    start_frame: int | None = None
    end_frame: int | None = None
    io_marks: dict[str, dict[str, int]] = Field(
        default_factory=lambda: {"video": {}, "audio": {}}
    )
    tracks: list[TrackInfo] = Field(default_factory=list)
    video_track_count: int = 0
    audio_track_count: int = 0
    subtitle_track_count: int = 0
    dialogue_track_count: int = 0
    bgm_track_count: int = 0
    eligible_versions: list[VersionId] = Field(default_factory=list)
    compliant: bool = False
    errors: list[str] = Field(default_factory=list)
    upstream_errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    @computed_field
    @property
    def id(self) -> str:
        return self.timeline_id

    @computed_field
    @property
    def short_id(self) -> str:
        return self.timeline_id[:8]


class TimelineListResult(BaseModel):
    connected: bool
    project: str | None = None
    project_id: str | None = None
    timelines: list[TimelineSummary] = Field(default_factory=list)
    fingerprint: str | None = None
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class InitializationStatus(BaseModel):
    ready: bool
    simulation_ready: bool = False
    connected: bool
    mode: BridgeMode
    checked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    resolve_version: str | None = None
    verified_resolve_version: str = "20.1.1.7"
    python_version: str | None = None
    python_compatible: bool = False
    project: str | None = None
    project_id: str | None = None
    timeline_count: int = 0
    capabilities: dict[str, bool] = Field(default_factory=dict)
    details: dict[str, Any] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class DirectoryPickResult(BaseModel):
    path: str | None = None
    cancelled: bool


class DirectoryOpenResult(BaseModel):
    opened: bool = True


class DirectoryLayoutResult(BaseModel):
    root_directory: str
    directories: dict[VersionId, str]
    missing: list[VersionId] = Field(default_factory=list)


class DeliveryEntry(BaseModel):
    """One user-visible delivery rule.

    ``id`` is intentionally a string rather than VersionId so profiles can add
    arbitrary entries while legacy V0-V5 payloads remain accepted elsewhere.
    """

    id: str = Field(min_length=1, max_length=128)
    number: int = Field(ge=1)
    name: str = Field(min_length=1, max_length=100)
    folder_name: str | None = Field(default=None, max_length=100)
    directory: str = Field(min_length=1)
    render_preset: str | None = None
    include_dia: bool = True
    include_bgm: bool = True
    include_ots: bool = True
    include_raw: bool = False
    artifact: Literal["video", "video_srt", "srt"] = "video"

    @field_validator("id", "name", "directory")
    @classmethod
    def _trim_required(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("delivery entry value must not be blank")
        return normalized

    @field_validator("folder_name")
    @classmethod
    def _trim_folder_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized or normalized != value or any(
            char in '<>:"/\\|?*' or ord(char) < 32 for char in normalized
        ):
            raise ValueError("folder name must be a valid folder name")
        if normalized.endswith((".", " ")) or PureWindowsPath(normalized).is_reserved():
            raise ValueError("folder name has an invalid Windows suffix")
        return normalized


def legacy_delivery_entries(
    directories: dict[VersionId, str],
    render_presets: dict[VersionId, str] | None = None,
) -> list[DeliveryEntry]:
    """Materialize the built-in V0-V5 rules for old profile documents."""
    presets = render_presets or default_render_presets()
    flags = {
        VersionId.V0: (True, True, True, False, "video"),
        VersionId.V1: (True, False, False, False, "video_srt"),
        VersionId.V2: (True, False, False, False, "video"),
        VersionId.V3: (True, True, True, False, "video"),
        VersionId.V4: (True, False, True, False, "video"),
        VersionId.V5: (False, False, False, False, "srt"),
    }
    return [
        DeliveryEntry(
            id=version.value,
            number=index + 1,
            name=version.value,
            directory=directories[version],
            render_preset=presets.get(version),
            include_dia=flags[version][0],
            include_bgm=flags[version][1],
            include_ots=flags[version][2],
            include_raw=flags[version][3],
            artifact=flags[version][4],
        )
        for index, version in enumerate(VersionId)
        if version in directories
    ]


class VersionMonitoringContract(BaseModel):
    solo: list[str] = Field(default_factory=list)
    muted: list[str] = Field(default_factory=list)


class VersionSubtitleContract(BaseModel):
    kind: str
    index: int = Field(ge=1)


class VersionContract(BaseModel):
    id: VersionId
    preset: str | None = None
    monitoring: VersionMonitoringContract
    subtitle: VersionSubtitleContract
    output: str
    depends_on: list[VersionId] = Field(default_factory=list)
    timeline_phase: str
    clean_reimport_required: bool = False


class RenderPresetCatalog(BaseModel):
    presets: list[str] = Field(default_factory=list)
    defaults: dict[VersionId, str] = Field(default_factory=default_render_presets)


class JobPreflightResult(BaseModel):
    ok: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class DeliveryProfile(BaseModel):
    id: str
    name: str = Field(min_length=1, max_length=100)
    directories: dict[str, str]
    render_presets: dict[VersionId | StrictStr, str] = Field(default_factory=default_render_presets)
    entries: list[DeliveryEntry] = Field(default_factory=list)
    built_in: bool = False
    revision: int = Field(default=1, ge=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("name")
    @classmethod
    def _trim_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("profile name must not be blank")
        return normalized

    @model_validator(mode="after")
    def _normalize_entries(self) -> "DeliveryProfile":
        if not self.entries:
            self.entries = legacy_delivery_entries(self.directories, self.render_presets)
        # Numbers are presentation-only. Normalize persisted gaps (for example
        # after deleting S2/S3) while keeping each stable entry ID unchanged.
        self.entries = sorted(self.entries, key=lambda entry: (entry.number, entry.id.casefold()))
        for index, entry in enumerate(self.entries, 1):
            entry.number = index
        ids = [entry.id.casefold() for entry in self.entries]
        if len(ids) != len(set(ids)):
            raise ValueError("delivery entry IDs must be unique")
        required_render_ids = {
            entry.id for entry in self.entries
            if entry.artifact != "srt" and entry.render_preset
        }
        self.render_presets = normalize_render_presets(self.render_presets, required_render_ids)
        return self


class DeliveryProfileCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    directories: dict[str, str]
    render_presets: dict[VersionId | StrictStr, str] = Field(default_factory=default_render_presets)
    entries: list[DeliveryEntry] | None = None

    @model_validator(mode="after")
    def _normalize_render_presets_for_entries(self) -> "DeliveryProfileCreate":
        if self.entries is None:
            self.render_presets = normalize_render_presets(self.render_presets or default_render_presets())
            return self
        required = {
            entry.id for entry in (self.entries or [])
            if entry.artifact != "srt" and entry.render_preset
        }
        self.render_presets = normalize_render_presets(self.render_presets, required)
        return self

    @field_validator("name")
    @classmethod
    def _trim_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("profile name must not be blank")
        return normalized


class DeliveryProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    directories: dict[str, str] | None = None
    render_presets: dict[VersionId | StrictStr, str] | None = None
    entries: list[DeliveryEntry] | None = None
    expected_revision: int | None = Field(default=None, ge=1)

    @field_validator("name")
    @classmethod
    def _trim_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("profile name must not be blank")
        return normalized

class BatchStatus(StrEnum):
    CREATED = "created"
    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_ERRORS = "completed_with_errors"
    FAILED = "failed"
    CANCELLING = "cancelling"
    CANCELLED = "cancelled"


class BatchItemStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SKIPPED = "skipped"


class AudioRole(StrEnum):
    DIA = "dia"
    BGM = "bgm"
    RAW = "raw"


class AudioRoleMapping(BaseModel):
    """Operator supplied source-track roles, expressed as A-track ranges."""

    dia: str = Field(default="", max_length=2048)
    bgm: str = Field(default="", max_length=2048)
    raw: str = Field(default="", max_length=2048)

    @field_validator("dia", "bgm", "raw")
    @classmethod
    def _trim_expression(cls, value: str) -> str:
        return value.strip().upper()


class ApplyAudioRoleMappingRequest(BaseModel):
    """Explicit, operator-confirmed source timeline track naming request."""

    project_id: str = Field(min_length=1, max_length=512)
    role_mapping: AudioRoleMapping

    @field_validator("project_id")
    @classmethod
    def _trim_project_id(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("project_id must not be blank")
        return normalized


class AudioRoleMappingApplication(BaseModel):
    timeline_id: str = Field(min_length=1, max_length=512)
    role_mapping: AudioRoleMapping

    @field_validator("timeline_id")
    @classmethod
    def _trim_timeline_id(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("timeline_id must not be blank")
        return normalized


class ApplyAudioRoleMappingsRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=512)
    applications: list[AudioRoleMappingApplication] = Field(min_length=1)

    @field_validator("project_id")
    @classmethod
    def _trim_project_id(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("project_id must not be blank")
        return normalized


class TemporaryTimelineResource(BaseModel):
    """One task-owned timeline. Cleanup is permitted only by this exact ID."""

    version: VersionId | StrictStr
    timeline_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    source_timeline_id: str = Field(min_length=1)
    monitoring: dict[str, dict[str, bool]] = Field(default_factory=dict)
    track_enablement: dict[str, bool] | None = None
    audio_enablement_by_index: dict[int, bool] | None = None
    subtitle_track_enablement: dict[int, bool] | None = None
    preparation_state: str = "unknown"
    preset: str | None = None
    output_path: str | None = None
    validation: str | None = None
    cleanup_state: str = "retained"


class BatchItemRequest(BaseModel):
    timeline_id: str = Field(min_length=1, max_length=512)
    basename: str = Field(min_length=1, max_length=240)
    # Built-in IDs continue to validate as ``VersionId`` while profile-defined
    # entries are accepted as stable string IDs.
    versions: list[VersionId | StrictStr] = Field(min_length=1)

    @field_validator("versions", mode="before")
    @classmethod
    def _coerce_builtin_versions(cls, value: object) -> object:
        if not isinstance(value, list):
            return value
        return [VersionId(item) if isinstance(item, str) and item in {version.value for version in VersionId} else item for item in value]
    role_mapping: AudioRoleMapping = Field(
        default_factory=lambda: AudioRoleMapping(dia="A1~A5", bgm="A6~A8")
    )
    subtitle_track_index: int | None = Field(default=None, ge=1)
    render_mark_in: int | None = Field(default=None, ge=0)
    render_mark_out: int | None = Field(default=None, ge=0)

    @field_validator("timeline_id", "basename")
    @classmethod
    def _trim_required(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("value must not be blank")
        return normalized

    @field_validator("versions")
    @classmethod
    def _unique_versions(cls, value: list[VersionId | StrictStr]) -> list[VersionId | StrictStr]:
        if len(set(value)) != len(value):
            raise ValueError("versions must not contain duplicates")
        return value


class BatchPreflightRequest(BaseModel):
    project_id: str = Field(min_length=1, max_length=512)
    timeline_fingerprint: str = Field(min_length=1, max_length=128)
    directories: dict[VersionId | StrictStr, str]
    render_presets: dict[VersionId | StrictStr, str] = Field(default_factory=default_render_presets)
    delivery_entries: list[DeliveryEntry] = Field(default_factory=list)
    items: list[BatchItemRequest] = Field(min_length=1)
    timeline_snapshot: list[TimelineSummary] | None = None
    conflict: OutputConflict = OutputConflict.SKIP

    @field_validator("project_id")
    @classmethod
    def _trim_project_id(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("project_id must not be blank")
        return normalized

    @field_validator("render_presets")
    @classmethod
    def _normalize_render_presets(cls, value: dict[VersionId | StrictStr, str]) -> dict[VersionId | StrictStr, str]:
        # Legacy requests must still contain the complete built-in catalog;
        # custom entries may add keys without weakening that requirement.
        missing = [version.value for version in RENDER_VERSION_IDS if version not in value]
        if missing:
            raise ValueError(f"render presets must map every built-in version; missing={missing}")
        normalized = {key: str(raw).strip() for key, raw in value.items()}
        if any(not preset for preset in normalized.values()):
            raise ValueError("render preset must not be blank")
        return normalized


class BatchPreflightIssue(BaseModel):
    code: str = Field(min_length=1, max_length=128)
    severity: Literal["error", "warning"]
    message: str = Field(min_length=1)
    timeline_id: str | None = None
    version: VersionId | StrictStr | None = None
    path: str | None = None
    conflicting_owner: str | None = None
    conflicting_version: VersionId | StrictStr | None = None


class BatchPreflightResult(BaseModel):
    preflight_id: str
    ok: bool
    request_fingerprint: str
    inventory_fingerprint: str | None = None
    project_id: str
    planned_outputs: list[str] = Field(default_factory=list)
    role_preview: dict[str, dict[str, list[str]]] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    warning_codes: list[str] = Field(default_factory=list)
    issues: list["BatchPreflightIssue"] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    expires_at: datetime

    @computed_field
    @property
    def id(self) -> str:
        return self.preflight_id


class BatchCreateRequest(BaseModel):
    preflight_id: str = Field(min_length=1, max_length=128)
    client_request_id: str = Field(min_length=1, max_length=128)
    acknowledged_warning_codes: list[str] = Field(default_factory=list)

    @field_validator("preflight_id", "client_request_id")
    @classmethod
    def _trim_id(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("identifier must not be blank")
        return normalized


class BatchRetryFailedRequest(BaseModel):
    client_request_id: str = Field(min_length=1, max_length=128)

    @field_validator("client_request_id")
    @classmethod
    def _trim_client_request_id(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("identifier must not be blank")
        return normalized


class BatchConflictResponse(BaseModel):
    detail: str
    code: str | None = None
    preflight: BatchPreflightResult | None = None


class BatchFailure(BaseModel):
    """Stable, user-actionable description of a terminal batch failure."""

    code: str
    title: str
    problem: str
    solution: str
    retryable: bool = True
    technical_detail: str | None = None


class BatchItemInfo(BaseModel):
    id: str
    timeline_id: str
    timeline_name: str | None = None
    basename: str
    versions: list[VersionId | StrictStr]
    role_mapping: AudioRoleMapping = Field(
        default_factory=lambda: AudioRoleMapping(dia="A1~A5", bgm="A6~A8")
    )
    subtitle_track_index: int | None = Field(default=None, ge=1)
    audio_layout: list[tuple[int, str, bool]] = Field(default_factory=list)
    subtitle_layout: list[tuple[int, str, bool]] = Field(default_factory=list)
    render_mark_in: int | None = Field(default=None, ge=0)
    render_mark_out: int | None = Field(default=None, ge=0)
    temporary_timelines: list[TemporaryTimelineResource] = Field(default_factory=list)
    status: BatchItemStatus = BatchItemStatus.PENDING
    artifacts: list[ArtifactInfo] = Field(default_factory=list)
    logs: list[str] = Field(default_factory=list)
    error: str | None = None
    recovery_verified: bool | None = None
    safe_to_continue: bool | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class BatchInfo(BaseModel):
    id: str
    client_request_id: str
    preflight_id: str
    retry_of_batch_id: str | None = None
    project_id: str
    directories: dict[VersionId | StrictStr, str]
    render_presets: dict[VersionId | StrictStr, str] = Field(default_factory=default_render_presets)
    delivery_entries: list[DeliveryEntry] = Field(default_factory=list)
    status: BatchStatus = BatchStatus.CREATED
    stage: str = "created"
    progress: float = Field(default=0.0, ge=0.0, le=1.0)
    items: list[BatchItemInfo]
    error: str | None = None
    failure: BatchFailure | None = None
    recovery_verified: bool | None = None
    safe_to_continue: bool | None = None
    log_path: str | None = None
    last_event_seq: int = 0
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class BatchEvent(BaseModel):
    seq: int = Field(ge=1)
    batch_id: str
    event: str
    level: str = "info"
    error_code: str | None = None
    failure: BatchFailure | None = None
    timeline_id: str | None = None
    stage: str | None = None
    message: str
    item_id: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class BatchExecutionRequest(BaseModel):
    batch_id: str
    item_id: str
    project_id: str
    timeline_id: str
    basename: str
    delivery_versions: list[VersionId | StrictStr]
    directories: dict[VersionId | StrictStr, str]
    delivery_entries: list[DeliveryEntry] = Field(default_factory=list)
    v5_only: bool = False

from __future__ import annotations

import json
import os
import stat
import shutil
import threading
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from .bridge import DaVinciResolveBridge, MockResolveBridge, ResolveBridge, ResolveBridgeError, UnavailableResolveBridge
from .models import (
    ArtifactInfo,
    ArtifactRole,
    BridgeMode,
    BridgeSnapshot,
    DEFAULT_RENDER_PRESETS,
    DeliveryEntry,
    JobCreateRequest,
    JobInfo,
    JobStatus,
    ManifestEntry,
    ManifestListResult,
    OutputConflict,
    StageStatus,
    ResolveContext,
    RenderPresetCatalog,
    VersionId,
)
from .rules import PreflightResult, expected_monitoring_state, monitoring_contract, validate_context


PRESETS = DEFAULT_RENDER_PRESETS.copy()
NATIVE_RENDER_PRESETS = frozenset(
    {
        "H.264 Master",
        "HyperDeck",
        "H.265 Master",
        "ProRes 422 HQ",
        "YouTube - 720p",
        "YouTube - 1080p",
        "YouTube - 1440p",
        "YouTube - 2160p",
        "Vimeo - 720p",
        "Vimeo - 1080p",
        "Vimeo - 2160p",
        "TikTok - 720p",
        "TikTok - 1080p",
        "Presentations",
        "Dropbox - 720p",
        "Dropbox - 1080p",
        "Dropbox - 2160p",
        "Replay - 720p",
        "Replay - 1080p",
        "Replay - 2160p",
        "IMF - Generic",
        "IMF - 20th Century Fox",
        "IMF - Netflix",
        "IMF - Sony Pictures",
        "IMF - iQIYI",
        "FCP - Final Cut Pro 7",
        "FCP - Final Cut Pro X",
        "Premiere XML",
        "Audio Only",
        "AVID AAF",
        "Pro Tools",
        "Tencent - IMF",
        "Tencent - MOV",
        "Tencent - MP4",
    }
)
OUTPUTS = {
    VersionId.V0: "视频",
    VersionId.V1: "视频 + SRT sidecar",
    VersionId.V2: "视频",
    VersionId.V3: "视频",
    VersionId.V4: "视频",
    VersionId.V5: "SRT 文档（复用纯净版 sidecar）",
}
VERSION_OUTPUT_FOLDERS = {
    VersionId.V0: "成片",
    VersionId.V1: "1、无BGM、无字幕、纯净版",
    VersionId.V2: "2、无BGM、有字幕",
    VersionId.V3: "3、有BGM，无字幕",
    VersionId.V4: "4、无BGM、有音效、无字幕",
    VersionId.V5: "5、SRT文档",
}
OUTPUT_LAYOUT_NAMES = frozenset(VERSION_OUTPUT_FOLDERS.values())
POST_REIMPORT_VERSIONS = {VersionId.V2, VersionId.V3, VersionId.V4}
TERMINAL_STATUSES = {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED}
MAX_MANIFEST_BYTES = 1_000_000


@dataclass(frozen=True)
class RenderedVersion:
    video: Path | None = None
    sidecar: Path | None = None


@dataclass(frozen=True)
class OwnedIntermediateFile:
    path: Path
    signature: tuple[int, int, int, int]


@dataclass(frozen=True)
class OutputWritePlan:
    destinations: tuple[Path, ...]
    work_paths: tuple[Path, ...]
    original_signatures: tuple[tuple[int, int, int, int] | None, ...]
    staging_dir: Path | None = None


@dataclass(frozen=True)
class JobExecutionConfig:
    basename: str
    version_directories: Mapping[VersionId, str]
    work_dir: str
    allow_v5_only: bool = False
    cancel_requested: Callable[[], bool] | None = None


class JobManager:
    def __init__(
        self,
        bridge: ResolveBridge | None = None,
        operation_lock: threading.RLock | None = None,
    ) -> None:
        self.bridge = bridge or self._make_bridge()
        self._jobs: dict[str, JobInfo] = {}
        self._cancel: set[str] = set()
        self._lock = threading.Lock()
        self.operation_lock = operation_lock or threading.RLock()
        self._active_job: str | None = None
        self._active_batch: str | None = None
        self._batch_job_ids: set[str] = set()
        self._execution_configs: dict[str, JobExecutionConfig] = {}

    @staticmethod
    def _make_bridge() -> ResolveBridge:
        if os.environ.get("RESOLVE_MV_BRIDGE", "mock").lower() == "resolve":
            try:
                return DaVinciResolveBridge()
            except Exception as exc:
                reason = str(exc) or f"{type(exc).__name__} while initializing Resolve scripting"
                return UnavailableResolveBridge(reason)
        return MockResolveBridge()

    def context(self):
        try:
            return self.bridge.get_context()
        except Exception as exc:
            mode = BridgeMode.MOCK if isinstance(self.bridge, MockResolveBridge) else BridgeMode.RESOLVE
            return ResolveContext(
                connected=False,
                mode=mode,
                errors=[f"读取 Resolve 上下文失败: {exc}"],
            )

    def render_preset_catalog(self) -> RenderPresetCatalog:
        context = self.context()
        personal = [
            name
            for name, available in context.presets.items()
            if available
            and name not in NATIVE_RENDER_PRESETS
            and not name.startswith("__RVM_RENDER_SETTINGS__")
        ]
        return RenderPresetCatalog(presets=personal, defaults=PRESETS)

    def preflight(self, request: JobCreateRequest):
        context = self.context()
        return self._preflight_context(request, context)

    def _preflight_context(
        self,
        request: JobCreateRequest,
        context: ResolveContext,
        execution: JobExecutionConfig | None = None,
    ) -> PreflightResult:
        required_presets = {PRESETS[v] for v in request.versions if v in PRESETS}
        if any(version in POST_REIMPORT_VERSIONS for version in request.versions) or (
            VersionId.V5 in request.versions and VersionId.V1 not in request.versions
        ):
            required_presets.add(PRESETS[VersionId.V1])
        required = tuple(sorted(required_presets))
        result = validate_context(
            context,
            required,
            require_monitoring=any(version != VersionId.V5 for version in request.versions)
            or (execution is not None and VersionId.V5 in request.versions),
        )
        workflow_versions = tuple(version.value for version in request.versions)
        if execution is not None and workflow_versions == (VersionId.V5.value,):
            workflow_versions = (VersionId.V1.value, VersionId.V5.value)
        workflow_errors = self.bridge.workflow_preflight_errors(workflow_versions)
        if execution is None:
            output_errors = self._validate_output_dir(request.output_dir)
        else:
            missing_directories = tuple(
                f"Missing output directory for {version.value}"
                for version in request.versions
                if version not in execution.version_directories
            )
            output_errors = missing_directories + tuple(
                error
                for version in request.versions
                if version in execution.version_directories
                for error in self._validate_output_dir(execution.version_directories[version])
            )
            output_errors += self._validate_output_dir(execution.work_dir)
        dependency_errors = self._version_dependency_errors(
            request.versions,
            allow_v5_only=execution.allow_v5_only if execution else False,
        )
        if not output_errors and not workflow_errors and not dependency_errors:
            return result
        return PreflightResult(
            False,
            (*result.errors, *dependency_errors, *workflow_errors, *output_errors),
            result.warnings,
        )

    @staticmethod
    def _track_fingerprint(context_or_snapshot: ResolveContext | BridgeSnapshot) -> tuple[tuple, ...]:
        return tuple(
            (
                track.kind,
                track.index,
                track.name,
                track.enabled,
                track.solo,
                track.muted,
            )
            for track in context_or_snapshot.tracks
        )

    @staticmethod
    def _track_fingerprints_match(
        source: tuple[tuple, ...],
        snapshot: tuple[tuple, ...],
        observed: tuple[tuple, ...],
    ) -> bool:
        if len(source) != len(snapshot) or len(snapshot) != len(observed):
            return False
        for before, captured, after in zip(source, snapshot, observed):
            # Resolve's API does not expose Edit-page S/M state. None is unknown,
            # so only compare monitoring controls when every side provides it.
            if before[:4] != captured[:4] or captured[:4] != after[:4]:
                return False
            for index in (4, 5):
                values = (before[index], captured[index], after[index])
                if any(value is None for value in values):
                    continue
                if not (values[0] == values[1] == values[2]):
                    return False
        return True

    @classmethod
    def _assert_snapshot_matches_source(
        cls,
        source: ResolveContext,
        snapshot: BridgeSnapshot,
        observed: ResolveContext,
    ) -> None:
        changes: list[str] = []

        def compare(label: str, before: object, captured: object, after: object) -> None:
            if before != captured or captured != after:
                changes.append(
                    f"{label}: before={before!r}, snapshot={captured!r}, after={after!r}"
                )

        if not source.connected or not observed.connected:
            changes.append(
                f"连接状态: before={source.connected!r}, after={observed.connected!r}"
            )
        compare("工程名称", source.project, snapshot.extra.get("project_name"), observed.project)
        compare("时间线名称", source.timeline, snapshot.timeline, observed.timeline)

        source_project_id = source.project_id or None
        snapshot_project_id = snapshot.extra.get("project_id") or None
        observed_project_id = observed.project_id or None
        if source_project_id or snapshot_project_id or observed_project_id:
            compare("工程 ID", source_project_id, snapshot_project_id, observed_project_id)

        source_timeline_id = source.timeline_id or None
        snapshot_timeline_id = snapshot.extra.get("timeline_id") or None
        observed_timeline_id = observed.timeline_id or None
        if source_timeline_id or snapshot_timeline_id or observed_timeline_id:
            compare("时间线 ID", source_timeline_id, snapshot_timeline_id, observed_timeline_id)

        compare(
            "起始帧",
            source.start_frame,
            snapshot.extra.get("start_frame"),
            observed.start_frame,
        )
        compare(
            "结束帧",
            source.end_frame,
            snapshot.extra.get("end_frame"),
            observed.end_frame,
        )
        if source.frame_rate != observed.frame_rate:
            changes.append(
                f"帧率: before={source.frame_rate!r}, after={observed.frame_rate!r}"
            )
        source_tracks = cls._track_fingerprint(source)
        snapshot_tracks = cls._track_fingerprint(snapshot)
        observed_tracks = cls._track_fingerprint(observed)
        if not cls._track_fingerprints_match(source_tracks, snapshot_tracks, observed_tracks):
            compare("轨道状态", source_tracks, snapshot_tracks, observed_tracks)
        if changes:
            raise RuntimeError(
                "任务源工程或时间线在预检/快照期间发生变化，拒绝开始写入: "
                + "；".join(changes)
            )

    @staticmethod
    def _assert_active_context(
        context: ResolveContext,
        expected_project_id: str,
        expected_timeline_id: str,
        operation: str,
    ) -> None:
        if not context.connected:
            raise RuntimeError(f"{operation}前 Resolve 已断开，拒绝继续写入")
        if context.project_id != expected_project_id or context.timeline_id != expected_timeline_id:
            raise RuntimeError(
                f"{operation}前工程或时间线 ID 与任务钉死目标不一致，拒绝继续写入: "
                f"expected=({expected_project_id!r}, {expected_timeline_id!r}), "
                f"observed=({context.project_id!r}, {context.timeline_id!r})"
            )

    @staticmethod
    def _version_dependency_errors(
        versions: list[VersionId],
        allow_v5_only: bool = False,
    ) -> tuple[str, ...]:
        if len(set(versions)) != len(versions):
            return ("版本列表包含重复项，请每个交付版本只选择一次",)
        if VersionId.V5 in versions and VersionId.V1 not in versions and not allow_v5_only:
            return ("5_SRT 依赖 1_纯净版随渲染预设生成的 SRT sidecar，请同时选择 1_纯净版",)
        return ()

    @staticmethod
    def _ordered_versions(versions: list[VersionId]) -> list[VersionId]:
        order = {version: index for index, version in enumerate(VersionId)}
        return sorted(versions, key=order.__getitem__)

    def list(self) -> list[JobInfo]:
        return sorted(
            (job for job_id, job in self._jobs.items() if job_id not in self._batch_job_ids),
            key=lambda item: item.created_at,
            reverse=True,
        )

    def is_busy(self) -> bool:
        with self._lock:
            return self._active_job is not None or self._active_batch is not None

    def reserve_batch(self, batch_id: str) -> None:
        with self._lock:
            if self._active_job is not None or self._active_batch is not None:
                raise RuntimeError("Resolve is already running another job or batch")
            self._active_batch = batch_id

    def release_batch(self, batch_id: str) -> None:
        with self._lock:
            if self._active_batch != batch_id:
                raise RuntimeError("Batch does not own the active Resolve reservation")
            if self._active_job is not None:
                raise RuntimeError("Cannot release a batch while its item is running")
            self._active_batch = None

    def list_manifests(self, output_dir: str) -> ManifestListResult:
        path = Path(output_dir).expanduser()
        if path.exists() and not path.is_dir():
            return ManifestListResult(
                output_dir=str(path),
                warnings=[f"Output path is not a directory: {path}"],
            )
        if not path.exists():
            return ManifestListResult(
                output_dir=str(path),
                warnings=[f"Output directory does not exist: {path}"],
            )

        entries = [self._read_manifest_file(manifest_path) for manifest_path in path.glob("*_manifest.json")]
        entries.sort(key=self._manifest_sort_key, reverse=True)
        return ManifestListResult(output_dir=str(path), manifests=entries)

    def version_contract(self) -> list[dict]:
        context = self.context()
        audio_names = tuple(track.name for track in context.tracks if track.kind == "audio")
        return [
            {
                "id": version.value,
                "preset": PRESETS.get(version),
                "monitoring": monitoring_contract(version.value, audio_names),
                "subtitle": {"kind": "subtitle", "index": 1},
                "output": OUTPUTS[version],
                "depends_on": [VersionId.V1.value] if version == VersionId.V5 else [],
                "timeline_phase": "automation" if version in POST_REIMPORT_VERSIONS else "source",
                "clean_reimport_required": version in POST_REIMPORT_VERSIONS,
            }
            for version in VersionId
        ]

    def create(self, request: JobCreateRequest) -> JobInfo:
        with self._lock:
            if self._active_job is not None or self._active_batch is not None:
                raise RuntimeError("已有任务正在运行")
            output_errors = self._validate_output_dir(request.output_dir)
            if output_errors:
                raise RuntimeError("；".join(output_errors))
            job_id = uuid.uuid4().hex[:12]
            job = JobInfo(
                id=job_id,
                status=JobStatus.CREATED,
                stage="created",
                selected_versions=request.versions,
                output_dir=request.output_dir,
                conflict=request.conflict,
            )
            self._jobs[job_id] = job
            self._active_job = job_id
        thread = threading.Thread(target=self._run_guarded, args=(job_id, request), daemon=True)
        thread.start()
        return job

    def run_batch_item(
        self,
        batch_id: str,
        request: JobCreateRequest,
        basename: str,
        version_directories: Mapping[VersionId, str],
        work_dir: str,
        cancel_requested: Callable[[], bool] | None = None,
    ) -> JobInfo:
        with self._lock:
            if self._active_batch != batch_id:
                raise RuntimeError("Batch does not own the active Resolve reservation")
            if self._active_job is not None:
                raise RuntimeError("Another batch item is already running")
            job_id = uuid.uuid4().hex[:12]
            job = JobInfo(
                id=job_id,
                status=JobStatus.CREATED,
                stage="created",
                selected_versions=request.versions,
                output_dir=request.output_dir,
                conflict=request.conflict,
            )
            self._jobs[job_id] = job
            self._batch_job_ids.add(job_id)
            self._active_job = job_id
            self._execution_configs[job_id] = JobExecutionConfig(
                basename=basename,
                version_directories=dict(version_directories),
                work_dir=work_dir,
                allow_v5_only=True,
                cancel_requested=cancel_requested,
            )
        self._run_guarded(job_id, request)
        return job

    def _run_guarded(self, job_id: str, request: JobCreateRequest) -> None:
        with self.operation_lock:
            self._run(job_id, request)

    def get(self, job_id: str) -> JobInfo | None:
        return self._jobs.get(job_id)

    def cancel(self, job_id: str) -> JobInfo:
        with self._lock:
            job = self._jobs[job_id]
            if job.status in TERMINAL_STATUSES or job.stage == "finalizing":
                return job
            self._cancel.add(job_id)
            job.status = JobStatus.CANCELLING
            self._touch(job)
            return job

    def retry(self, job_id: str) -> JobInfo:
        job = self._jobs[job_id]
        if job.status not in TERMINAL_STATUSES:
            raise RuntimeError("只能重试已结束任务")
        return self.create(
            JobCreateRequest(
                output_dir=job.output_dir,
                versions=job.selected_versions,
                conflict=job.conflict,
            )
        )

    def _touch(self, job: JobInfo) -> None:
        job.updated_at = datetime.now(timezone.utc)

    def _log(self, job: JobInfo, message: str) -> None:
        job.logs.append(message)
        self._touch(job)

    def _run(self, job_id: str, request: JobCreateRequest) -> None:
        job = self._jobs[job_id]
        execution = self._execution_configs.get(job_id)
        snapshot = None
        outcome_status: JobStatus | None = None
        outcome_stage: str | None = None
        automation_prepare_attempted = False
        automation_prepared = False
        mutation_started = False
        intermediate_files: dict[Path, OwnedIntermediateFile] = {}
        try:
            self._raise_if_cancelled(job_id)
            job.status = JobStatus.PREFLIGHT
            job.stage = "preflight"
            context = self.context()
            check = self._preflight_context(request, context, execution)
            if not check.ok:
                raise RuntimeError("；".join(check.errors))
            self._log(job, "Preflight 通过")
            self._raise_if_cancelled(job_id)
            snapshot = self.bridge.snapshot_state()
            observed_context = self.context()
            self._assert_snapshot_matches_source(context, snapshot, observed_context)
            check = self._preflight_context(request, observed_context, execution)
            if not check.ok:
                raise RuntimeError("快照后 Preflight 失败: " + "；".join(check.errors))
            final_context = self.context()
            self._assert_snapshot_matches_source(context, snapshot, final_context)
            self._raise_if_cancelled(job_id)
            context = final_context
            active_project_id = context.project_id
            active_timeline_id = context.timeline_id
            if not active_project_id or not active_timeline_id:
                raise RuntimeError("当前工程或时间线缺少稳定唯一 ID，拒绝开始写入")
            ordered_versions = self._ordered_versions(request.versions)
            positions = {version: index for index, version in enumerate(ordered_versions)}
            mutation_started = True
            self._set_full_range_io(
                job,
                context,
                active_timeline_id,
                active_project_id,
            )

            clean_result: RenderedVersion | None = None

            def render_selected(version: VersionId, srt_source: Path | None = None) -> RenderedVersion:
                with self._lock:
                    if job_id in self._cancel:
                        raise InterruptedError("任务已取消")
                    job.status = JobStatus.RUNNING
                    job.stage = version.value
                    job.progress = positions[version] / max(len(ordered_versions), 1)
                return self._render_version(
                    job,
                    version,
                    self._execution_output_dir(request.output_dir, version, execution),
                    request.conflict,
                    srt_source,
                    active_project_id,
                    active_timeline_id,
                )

            for version in (VersionId.V0, VersionId.V1):
                if version in request.versions:
                    result = render_selected(version)
                    if version == VersionId.V1:
                        clean_result = result

            needs_reimport = any(version in POST_REIMPORT_VERSIONS for version in request.versions)
            if needs_reimport:
                if clean_result is None:
                    job.stage = "clean_intermediate"
                    clean_result = self._render_clean_intermediate(
                        job,
                        execution.work_dir if execution is not None else request.output_dir,
                        intermediate_files,
                        active_project_id,
                        active_timeline_id,
                    )
                clean_video = clean_result.video
                if clean_video is None or not clean_video.is_file():
                    raise RuntimeError("纯净版视频未成功生成，不能进入回导阶段")
                self._raise_if_cancelled(job_id)
                automation_prepare_attempted = True
                active_timeline_id = self.bridge.prepare_automation_timeline(
                    job.id,
                    active_timeline_id,
                    active_project_id,
                )
                if not active_timeline_id:
                    raise RuntimeError("Bridge 未返回自动化时间线唯一 ID")
                automation_prepared = True
                context = self.context()
                self._assert_active_context(
                    context,
                    active_project_id,
                    active_timeline_id,
                    "回导",
                )
                self.bridge.reimport_clean_asset(
                    str(clean_video.resolve()),
                    job.id,
                    active_timeline_id,
                    active_project_id,
                )
                self._log(job, f"已准备自动化时间线并回导纯净版素材: {clean_video.resolve()}")
                self._raise_if_cancelled(job_id)
                context = self.context()
                self._assert_active_context(
                    context,
                    active_project_id,
                    active_timeline_id,
                    "设置回导时间线 I/O",
                )
                self._set_full_range_io(
                    job,
                    context,
                    active_timeline_id,
                    active_project_id,
                )
                for version in (VersionId.V2, VersionId.V3, VersionId.V4):
                    if version in request.versions:
                        render_selected(version)

            if (
                VersionId.V5 in request.versions
                and VersionId.V1 not in request.versions
                and clean_result is None
            ):
                job.stage = "clean_intermediate"
                clean_result = self._render_clean_intermediate(
                    job,
                    execution.work_dir if execution is not None else request.output_dir,
                    intermediate_files,
                    active_project_id,
                    active_timeline_id,
                )
            if VersionId.V5 in request.versions:
                sidecar = clean_result.sidecar if clean_result is not None else None
                render_selected(VersionId.V5, sidecar)
            if intermediate_files and VersionId.V5 in request.versions and not needs_reimport:
                if not self._discard_failed_intermediates(
                    job,
                    tuple(intermediate_files.values()),
                ):
                    raise RuntimeError("Unable to safely remove V5-only temporary outputs")
                intermediate_files.clear()
            with self._lock:
                if job_id in self._cancel:
                    raise InterruptedError("任务已取消")
                outcome_status = JobStatus.COMPLETED
                outcome_stage = "completed"
                job.progress = 1
            self._log(job, "任务完成")
        except InterruptedError as exc:
            outcome_status = JobStatus.CANCELLED
            outcome_stage = "cancelled"
            job.error = str(exc)
            self._log(job, str(exc))
        except Exception as exc:
            outcome_status = JobStatus.FAILED
            outcome_stage = "failed"
            job.error = str(exc)
            self._log(job, f"任务失败: {exc}")
        finally:
            final_status = outcome_status or JobStatus.FAILED
            final_stage = outcome_stage or "failed"
            job.status = JobStatus.RUNNING
            job.stage = "finalizing"
            restore_succeeded = snapshot is None or not mutation_started
            automation_cleanup_attempted = False
            automation_cleanup_succeeded = not automation_prepare_attempted
            intermediate_cleanup_attempted = False
            if snapshot is not None and mutation_started:
                try:
                    self.bridge.restore_state(
                        snapshot,
                        active_timeline_id,
                        active_project_id,
                    )
                    restore_succeeded = True
                    self._log(job, "已恢复 Resolve 原始状态")
                except Exception as exc:
                    final_status = JobStatus.FAILED
                    final_stage = "restore_failed"
                    job.stage = final_stage
                    restore_error = f"恢复状态失败: {exc}"
                    job.error = (
                        f"{job.error}；{restore_error}"
                        if job.error
                        else restore_error
                    )
                    self._log(job, restore_error)
            if automation_prepared and final_status != JobStatus.COMPLETED:
                if restore_succeeded:
                    automation_cleanup_attempted = True
                    automation_cleanup_succeeded = self._discard_failed_automation(
                        job,
                        snapshot,
                    )
                    if not automation_cleanup_succeeded:
                        final_status = JobStatus.FAILED
                        final_stage = job.stage
                else:
                    self._log(job, "原始状态未恢复，拒绝删除可能仍被选中的自动化时间线")
            elif (
                automation_prepare_attempted
                and not automation_prepared
                and final_status != JobStatus.COMPLETED
            ):
                self._log(
                    job,
                    "自动化时间线准备结果不明确，保留内部中间文件供人工诊断",
                )
            if (
                intermediate_files
                and final_status != JobStatus.COMPLETED
                and restore_succeeded
                and automation_cleanup_succeeded
            ):
                intermediate_cleanup_attempted = True
                if not self._discard_failed_intermediates(
                    job,
                    tuple(intermediate_files.values()),
                ):
                    final_status = JobStatus.FAILED
                    final_stage = job.stage
            try:
                self._write_manifest(job, final_status, final_stage)
            except Exception as exc:
                previous_error = job.error
                previous_stage = final_stage
                final_status = JobStatus.FAILED
                if previous_stage in {
                    "automation_cleanup_failed",
                    "intermediate_cleanup_failed",
                }:
                    job.stage = previous_stage
                else:
                    final_stage = "manifest_failed"
                    job.stage = final_stage
                manifest_error = f"写入任务清单失败: {exc}"
                job.error = (
                    f"{previous_error}；{manifest_error}"
                    if previous_error
                    else manifest_error
                )
                self._log(job, manifest_error)
                if (
                    automation_prepared
                    and restore_succeeded
                    and not automation_cleanup_attempted
                ):
                    automation_cleanup_succeeded = self._discard_failed_automation(
                        job,
                        snapshot,
                    )
                    if not automation_cleanup_succeeded:
                        final_stage = job.stage
                if (
                    intermediate_files
                    and restore_succeeded
                    and automation_cleanup_succeeded
                    and not intermediate_cleanup_attempted
                ):
                    if not self._discard_failed_intermediates(
                        job,
                        tuple(intermediate_files.values()),
                    ):
                        final_stage = job.stage
            job.recovery_verified = restore_succeeded
            job.safe_to_continue = (
                restore_succeeded
                and (final_status == JobStatus.COMPLETED or automation_cleanup_succeeded)
                and final_stage
                not in {
                    "restore_failed",
                    "automation_cleanup_failed",
                    "intermediate_cleanup_failed",
                    "manifest_failed",
                }
            )
            with self._lock:
                self._active_job = None
                self._cancel.discard(job_id)
                self._execution_configs.pop(job_id, None)
                job.stage = final_stage
                job.status = final_status
            self._touch(job)

    def _discard_failed_automation(
        self,
        job: JobInfo,
        snapshot: BridgeSnapshot,
    ) -> bool:
        expected_project_id = str(snapshot.extra.get("project_id") or "") or None
        expected_timeline_id = str(snapshot.extra.get("timeline_id") or "") or None
        cleanup_error: Exception | None = None
        cleanup_attempts = 0
        for cleanup_attempts in range(1, 3):
            try:
                self.bridge.discard_automation_timeline(
                    job.id,
                    expected_project_id,
                    expected_timeline_id,
                )
                cleanup_error = None
                break
            except Exception as exc:
                cleanup_error = exc
                if cleanup_attempts == 1:
                    self._log(job, f"首次自动化资源清理未完成，将重试一次: {exc}")
        if cleanup_error is None:
            retry_note = "（经一次幂等重试）" if cleanup_attempts == 2 else ""
            self._log(
                job,
                f"已清理失败任务的自动化时间线和隔离媒体{retry_note}",
            )
            return True
        previous_error = job.error
        job.stage = "automation_cleanup_failed"
        cleanup_message = f"清理失败任务的自动化资源失败: {cleanup_error}"
        job.error = (
            f"{previous_error}；{cleanup_message}"
            if previous_error
            else cleanup_message
        )
        self._log(job, cleanup_message)
        return False

    def _discard_failed_intermediates(
        self,
        job: JobInfo,
        owned_files: tuple[OwnedIntermediateFile, ...],
    ) -> bool:
        staged: list[tuple[OwnedIntermediateFile, Path]] = []
        cleanup_token = uuid.uuid4().hex
        try:
            for owned in owned_files:
                observed = self._intermediate_file_signature(owned.path)
                if observed is not None and observed != owned.signature:
                    raise RuntimeError(
                        "中间文件身份已变化，拒绝删除: "
                        f"path={owned.path}, expected={owned.signature!r}, observed={observed!r}"
                    )

            for owned in owned_files:
                observed = self._intermediate_file_signature(owned.path)
                if observed is None:
                    continue
                if observed != owned.signature:
                    raise RuntimeError(
                        "中间文件在隔离前发生身份变化，拒绝删除: "
                        f"path={owned.path}, expected={owned.signature!r}, observed={observed!r}"
                    )
                quarantine = owned.path.with_name(
                    f".rvm-cleanup-{cleanup_token}-{owned.path.name}"
                )
                if os.path.lexists(quarantine):
                    raise RuntimeError(f"中间文件隔离目标已存在: {quarantine}")
                owned.path.rename(quarantine)
                staged.append((owned, quarantine))
                observed = self._intermediate_file_signature(quarantine)
                if observed != owned.signature:
                    raise RuntimeError(
                        "中间文件在隔离前被替换，拒绝删除: "
                        f"path={owned.path}, expected={owned.signature!r}, observed={observed!r}"
                    )
        except Exception as exc:
            rollback_errors = self._restore_quarantined_intermediates(staged)
            detail = str(exc)
            if rollback_errors:
                detail += f"；隔离回滚不完整: {'；'.join(rollback_errors)}"
            self._set_intermediate_cleanup_failure(job, detail)
            return False

        deleted: list[Path] = []
        cleanup_errors: list[str] = []
        for owned, quarantine in staged:
            try:
                observed = self._intermediate_file_signature(quarantine)
                if observed != owned.signature:
                    raise RuntimeError(
                        "隔离后的中间文件身份已变化: "
                        f"expected={owned.signature!r}, observed={observed!r}"
                    )
                quarantine.unlink()
                if os.path.lexists(quarantine):
                    raise RuntimeError("删除调用后文件仍存在")
                deleted.append(owned.path)
            except Exception as exc:
                cleanup_errors.append(f"无法删除中间文件 {owned.path}: {exc}")
                break

        if cleanup_errors:
            remaining = [item for item in staged if item[0].path not in deleted]
            rollback_errors = self._restore_quarantined_intermediates(remaining)
            detail = "；".join(cleanup_errors)
            if deleted:
                detail += f"；已删除: {', '.join(str(path) for path in deleted)}"
            if rollback_errors:
                detail += f"；未删除文件恢复不完整: {'；'.join(rollback_errors)}"
            self._set_intermediate_cleanup_failure(job, detail)
            return False

        self._log(
            job,
            "已清理失败任务的内部纯净版中间文件: "
            + ", ".join(str(owned.path) for owned in owned_files),
        )
        return True

    @staticmethod
    def _restore_quarantined_intermediates(
        staged: list[tuple[OwnedIntermediateFile, Path]],
    ) -> list[str]:
        errors: list[str] = []
        for owned, quarantine in reversed(staged):
            if not os.path.lexists(quarantine):
                continue
            try:
                if os.path.lexists(owned.path):
                    raise RuntimeError(
                        f"原路径已被重新占用，隔离文件保留在 {quarantine}"
                    )
                quarantine.rename(owned.path)
            except Exception as exc:
                errors.append(f"无法恢复 {owned.path}: {exc}")
        return errors

    def _set_intermediate_cleanup_failure(self, job: JobInfo, detail: str) -> None:
        previous_error = job.error
        job.stage = "intermediate_cleanup_failed"
        cleanup_message = f"清理失败任务的内部纯净版中间文件失败: {detail}"
        job.error = (
            f"{previous_error}；{cleanup_message}"
            if previous_error
            else cleanup_message
        )
        self._log(job, cleanup_message)

    def _raise_if_cancelled(self, job_id: str) -> None:
        with self._lock:
            execution = self._execution_configs.get(job_id)
            external_cancel = execution.cancel_requested if execution else None
            if job_id in self._cancel or (external_cancel is not None and external_cancel()):
                raise InterruptedError("任务已取消")

    def _set_full_range_io(
        self,
        job: JobInfo,
        context: ResolveContext,
        expected_timeline_id: str | None = None,
        expected_project_id: str | None = None,
    ) -> None:
        if context.start_frame is None or context.end_frame is None or context.end_frame <= context.start_frame:
            raise RuntimeError("无法读取有效的当前时间线帧范围")
        mark_in = 0
        mark_out = context.end_frame - context.start_frame - 1
        self.bridge.set_io(
            mark_in,
            mark_out,
            expected_timeline_id or context.timeline_id,
            expected_project_id or context.project_id,
        )
        self._log(job, f"已设置 In/Out: {mark_in}/{mark_out}")

    def _render_version(
        self,
        job: JobInfo,
        version: VersionId,
        output_dir: str,
        conflict: OutputConflict,
        pure_srt_source: Path | None = None,
        expected_project_id: str | None = None,
        expected_timeline_id: str | None = None,
    ) -> RenderedVersion:
        output = Path(output_dir).expanduser().resolve()
        extension = ".srt" if version == VersionId.V5 else ".mp4"
        execution = self._execution_configs.get(job.id)
        output_name = execution.basename if execution is not None else f"{job.id}_{version.value}"
        requested_path = output / f"{output_name}{extension}"
        path = requested_path
        clean_sidecar: Path | None = None
        output_plan: OutputWritePlan | None = None
        try:
            if version == VersionId.V1:
                clean_sidecar = requested_path.with_suffix(".srt")
                bundle = self._resolve_output_bundle((requested_path, clean_sidecar), conflict)
                if bundle is None:
                    missing = [candidate for candidate in (requested_path, clean_sidecar) if not candidate.is_file()]
                    if missing:
                        missing_text = ", ".join(str(candidate) for candidate in missing)
                        raise RuntimeError(f"纯净版输出组不完整，skip 不能视为完成；缺少: {missing_text}")
                    self._add_artifact(job, version, requested_path, StageStatus.SKIPPED)
                    self._add_artifact(job, VersionId.V1, clean_sidecar, StageStatus.SKIPPED)
                    self._log(job, f"跳过已有纯净版输出组: {requested_path}; {clean_sidecar}")
                    return RenderedVersion(video=requested_path, sidecar=clean_sidecar)
                path, clean_sidecar = bundle
            else:
                resolved_path = self._resolve_output_path(requested_path, conflict)
                if resolved_path is None:
                    if not requested_path.is_file():
                        raise RuntimeError(f"skip 目标不是普通文件，不能视为完成: {requested_path}")
                    self._add_artifact(job, version, requested_path, StageStatus.SKIPPED)
                    self._log(job, f"跳过已有文件: {requested_path}")
                    return RenderedVersion(video=None if version == VersionId.V5 else requested_path)
                path = resolved_path

            destinations = (path, clean_sidecar) if clean_sidecar is not None else (path,)
            output_plan = self._prepare_output_write_plan(destinations, conflict)
            work_path = output_plan.work_paths[0]
            work_sidecar = output_plan.work_paths[1] if clean_sidecar is not None else None

            self._raise_if_cancelled(job.id)
            self._apply_track_state(
                job,
                version,
                expected_project_id,
                expected_timeline_id,
            )
            if version == VersionId.V5:
                if pure_srt_source is not None and pure_srt_source.exists():
                    self._atomic_copy(pure_srt_source, work_path)
                    self._commit_output_write_plan(output_plan)
                    self._log(job, f"SRT 已复用纯净版 sidecar（复制）: {pure_srt_source} -> {path}")
                else:
                    raise RuntimeError("未找到纯净版渲染产生的 SRT sidecar，拒绝伪造独立 SRT 输出")
                self._add_artifact(job, version, path, StageStatus.SUCCEEDED)
                self._log(job, f"SRT 已输出: {path}")
                return RenderedVersion()
            preset = PRESETS[version]
            rendered_path = self.bridge.render(
                preset,
                str(work_path.parent),
                work_path.name,
                self._progress_callback(job.id, job),
                expected_timeline_id,
                expected_project_id,
            )
            rendered = Path(rendered_path)
            if rendered.resolve() != work_path.resolve() or not work_path.is_file():
                raise RuntimeError(
                    f"渲染未返回并产生预期视频文件: expected={work_path}, observed={rendered}"
                )
            if version == VersionId.V1:
                assert clean_sidecar is not None and work_sidecar is not None
                if not work_sidecar.is_file():
                    raise RuntimeError(f"纯净版预设未产生预期 SRT sidecar: {work_sidecar}")
                self._commit_output_write_plan(output_plan)
                self._add_artifact(job, version, path, StageStatus.SUCCEEDED)
                self._add_artifact(job, VersionId.V1, clean_sidecar, StageStatus.SUCCEEDED)
                self._log(job, f"{version.value} 已输出: {path}")
                self._log(job, f"纯净版预设已同时产生 SRT sidecar: {clean_sidecar}")
                return RenderedVersion(video=path, sidecar=clean_sidecar)
            self._commit_output_write_plan(output_plan)
            self._add_artifact(job, version, path, StageStatus.SUCCEEDED)
            self._log(job, f"{version.value} 已输出: {path}")
            return RenderedVersion(video=path)
        except InterruptedError:
            if output_plan is not None and output_plan.staging_dir is not None:
                try:
                    self._discard_output_write_plan(output_plan)
                except Exception as cleanup_exc:
                    raise RuntimeError(f"任务取消后覆盖暂存清理失败: {cleanup_exc}") from cleanup_exc
            raise
        except Exception as exc:
            failure = exc
            if output_plan is not None and output_plan.staging_dir is not None:
                try:
                    self._discard_output_write_plan(output_plan)
                except Exception as cleanup_exc:
                    failure = RuntimeError(f"{exc}；覆盖暂存清理失败: {cleanup_exc}")
            self._add_artifact(job, version, path, StageStatus.FAILED, str(failure))
            if version == VersionId.V1 and clean_sidecar is not None:
                self._add_artifact(job, VersionId.V1, clean_sidecar, StageStatus.FAILED, str(failure))
            if failure is not exc:
                raise failure from exc
            raise

    def _render_clean_intermediate(
        self,
        job: JobInfo,
        output_dir: str,
        owned_files: dict[Path, OwnedIntermediateFile],
        expected_project_id: str,
        expected_timeline_id: str,
    ) -> RenderedVersion:
        output = Path(output_dir).expanduser().resolve()
        requested_cache = output / ".rvm-cache"
        requested_cache.mkdir(parents=True, exist_ok=True)
        cache = requested_cache.resolve()
        if cache.parent != output:
            raise RuntimeError(
                f"内部缓存目录被重定向到输出目录之外，拒绝使用: {requested_cache} -> {cache}"
            )
        video = cache / f"{job.id}_clean_intermediate.mp4"
        sidecar = video.with_suffix(".srt")
        bundle = self._resolve_output_bundle((video, sidecar), OutputConflict.NEW_VERSION)
        assert bundle is not None
        video, sidecar = bundle
        try:
            self._raise_if_cancelled(job.id)
            self._apply_track_state(
                job,
                VersionId.V1,
                expected_project_id,
                expected_timeline_id,
            )
            rendered_path = Path(
                self.bridge.render(
                    PRESETS[VersionId.V1],
                    str(cache),
                    video.name,
                    self._progress_callback(job.id, job),
                    expected_timeline_id,
                    expected_project_id,
                )
            )
            if not rendered_path.is_absolute() or rendered_path != video:
                raise RuntimeError(
                    "内部纯净版渲染返回了非预期视频路径: "
                    f"expected={video}, observed={rendered_path}"
                )
            self._remember_owned_intermediates(owned_files, (video, sidecar))
            if not video.is_file() or not sidecar.is_file():
                raise RuntimeError("内部纯净版渲染未产生完整的视频 + SRT 输出组")
            self._add_artifact(
                job,
                "clean_intermediate",
                video,
                StageStatus.SUCCEEDED,
                role=ArtifactRole.INTERMEDIATE,
            )
            self._add_artifact(
                job,
                "clean_intermediate",
                sidecar,
                StageStatus.SUCCEEDED,
                role=ArtifactRole.INTERMEDIATE,
            )
            self._log(job, f"已生成回导所需内部纯净版素材: {video}")
            return RenderedVersion(video=video, sidecar=sidecar)
        except InterruptedError:
            raise
        except Exception as exc:
            self._add_artifact(
                job,
                "clean_intermediate",
                video,
                StageStatus.FAILED,
                str(exc),
                role=ArtifactRole.INTERMEDIATE,
            )
            self._add_artifact(
                job,
                "clean_intermediate",
                sidecar,
                StageStatus.FAILED,
                str(exc),
                role=ArtifactRole.INTERMEDIATE,
            )
            raise

    @classmethod
    def _remember_owned_intermediates(
        cls,
        owned_files: dict[Path, OwnedIntermediateFile],
        paths: tuple[Path, ...],
    ) -> None:
        for path in paths:
            if not path.is_absolute():
                raise RuntimeError(f"内部中间文件路径不是绝对路径: {path}")
            signature = cls._intermediate_file_signature(path)
            if signature is None:
                continue
            previous = owned_files.get(path)
            if previous is not None and previous.signature != signature:
                raise RuntimeError(
                    "中间文件在任务执行期间发生身份变化: "
                    f"path={path}, expected={previous.signature!r}, observed={signature!r}"
                )
            owned_files[path] = OwnedIntermediateFile(path, signature)

    @staticmethod
    def _intermediate_file_signature(path: Path) -> tuple[int, int, int, int] | None:
        try:
            file_stat = path.lstat()
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(file_stat.st_mode):
            raise RuntimeError(f"内部中间文件不是普通文件，拒绝登记或删除: {path}")
        return (
            file_stat.st_dev,
            file_stat.st_ino,
            file_stat.st_size,
            file_stat.st_mtime_ns,
        )

    def _progress_callback(self, job_id: str, job: JobInfo):
        def update(value: float) -> None:
            self._raise_if_cancelled(job_id)
            job.progress = value

        return update

    @staticmethod
    def _atomic_copy(source: Path, destination: Path) -> None:
        partial = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.partial")
        try:
            shutil.copy2(source, partial)
            try:
                os.link(partial, destination)
            except FileExistsError as exc:
                raise RuntimeError(f"复制期间目标被其他进程创建，拒绝覆盖: {destination}") from exc
            partial.unlink()
        finally:
            partial.unlink(missing_ok=True)

    @staticmethod
    def _file_signature(path: Path) -> tuple[int, int, int, int] | None:
        if not path.exists():
            return None
        if not path.is_file():
            raise RuntimeError(f"覆盖目标不是普通文件: {path}")
        stat = path.stat()
        return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns

    @classmethod
    def _prepare_output_write_plan(
        cls,
        destinations: tuple[Path, ...],
        conflict: OutputConflict,
    ) -> OutputWritePlan:
        if not destinations or len(set(destinations)) != len(destinations):
            raise RuntimeError("输出写入计划必须包含唯一目标路径")
        signatures = tuple(cls._file_signature(path) for path in destinations)
        if conflict != OutputConflict.OVERWRITE or all(value is None for value in signatures):
            return OutputWritePlan(destinations, destinations, signatures)
        parents = {path.parent for path in destinations}
        if len(parents) != 1:
            raise RuntimeError("覆盖输出组必须位于同一目录")
        parent = next(iter(parents))
        staging_dir = parent / f".rvm-overwrite-{uuid.uuid4().hex}"
        try:
            staging_dir.mkdir(exist_ok=False)
        except OSError as exc:
            raise RuntimeError(f"无法创建独占覆盖暂存目录: {staging_dir} ({exc})") from exc
        work_paths = tuple(staging_dir / path.name for path in destinations)
        return OutputWritePlan(destinations, work_paths, signatures, staging_dir)

    @classmethod
    def _commit_output_write_plan(cls, plan: OutputWritePlan) -> None:
        if plan.staging_dir is None:
            return
        missing = [path for path in plan.work_paths if not path.is_file()]
        if missing:
            raise RuntimeError(f"覆盖暂存输出组不完整: {missing}")
        observed = tuple(cls._file_signature(path) for path in plan.destinations)
        if observed != plan.original_signatures:
            raise RuntimeError(
                "覆盖目标在生成暂存输出期间发生变化，拒绝替换: "
                f"expected={plan.original_signatures!r}, observed={observed!r}"
            )

        backups = tuple(
            plan.staging_dir / f".backup-{index:02d}-{destination.name}"
            for index, destination in enumerate(plan.destinations)
        )
        backed_up: list[tuple[Path, Path]] = []
        published: list[tuple[Path, Path]] = []
        try:
            for destination, backup, signature in zip(
                plan.destinations, backups, plan.original_signatures, strict=True
            ):
                if signature is not None:
                    destination.replace(backup)
                    backed_up.append((destination, backup))
                    backup_signature = cls._file_signature(backup)
                    if backup_signature != signature:
                        raise RuntimeError(
                            "覆盖目标在提交窗口内发生变化，拒绝发布新输出: "
                            f"path={destination}, expected={signature!r}, observed={backup_signature!r}"
                        )
            for work_path, destination in zip(plan.work_paths, plan.destinations, strict=True):
                os.link(work_path, destination)
                published.append((work_path, destination))
                work_path.unlink()
        except Exception as exc:
            rollback_errors: list[str] = []
            for work_path, destination in reversed(published):
                try:
                    if destination.exists():
                        if work_path.exists():
                            destination.unlink()
                        else:
                            destination.replace(work_path)
                except OSError as rollback_exc:
                    rollback_errors.append(f"无法撤回新输出 {destination}: {rollback_exc}")
            for destination, backup in reversed(backed_up):
                try:
                    if backup.exists():
                        if destination.exists():
                            rollback_errors.append(f"恢复旧输出时目标已存在: {destination}")
                        else:
                            backup.replace(destination)
                except OSError as rollback_exc:
                    rollback_errors.append(f"无法恢复旧输出 {destination}: {rollback_exc}")
            detail = f"提交覆盖输出组失败: {exc}"
            if rollback_errors:
                detail += f"；回滚不完整: {'；'.join(rollback_errors)}"
            raise RuntimeError(detail) from exc

        cleanup_errors: list[str] = []
        for backup in backups:
            if not backup.exists():
                continue
            try:
                backup.unlink()
            except OSError as exc:
                cleanup_errors.append(f"无法删除旧输出备份 {backup}: {exc}")
        try:
            plan.staging_dir.rmdir()
        except OSError as exc:
            cleanup_errors.append(f"无法删除覆盖暂存目录 {plan.staging_dir}: {exc}")
        if cleanup_errors:
            raise RuntimeError(f"覆盖已提交但备份清理失败: {'；'.join(cleanup_errors)}")

    @staticmethod
    def _discard_output_write_plan(plan: OutputWritePlan) -> None:
        if plan.staging_dir is None:
            return
        cleanup_errors: list[str] = []
        for work_path in plan.work_paths:
            if not work_path.exists():
                continue
            try:
                if not work_path.is_file():
                    raise OSError("暂存输出不是普通文件")
                work_path.unlink()
            except OSError as exc:
                cleanup_errors.append(f"无法删除暂存输出 {work_path}: {exc}")
        try:
            plan.staging_dir.rmdir()
        except OSError as exc:
            cleanup_errors.append(
                f"暂存目录包含未识别或无法删除的内容，已保留 {plan.staging_dir}: {exc}"
            )
        if cleanup_errors:
            raise RuntimeError("；".join(cleanup_errors))

    @staticmethod
    def _resolve_output_path(path: Path, conflict: OutputConflict) -> Path | None:
        resolved = JobManager._resolve_output_bundle((path,), conflict)
        return resolved[0] if resolved is not None else None

    @staticmethod
    def _resolve_output_bundle(paths: tuple[Path, ...], conflict: OutputConflict) -> tuple[Path, ...] | None:
        if not paths:
            raise RuntimeError("输出文件组不能为空")
        if not any(path.exists() for path in paths) or conflict == OutputConflict.OVERWRITE:
            return paths
        if conflict == OutputConflict.SKIP:
            return None
        if conflict == OutputConflict.NEW_VERSION:
            for index in range(1, 1000):
                candidates = tuple(
                    path.with_name(f"{path.stem}_v{index:03d}{path.suffix}")
                    for path in paths
                )
                if not any(candidate.exists() for candidate in candidates):
                    return candidates
        joined = ", ".join(str(path) for path in paths)
        raise RuntimeError(f"无法解析输出文件冲突: {joined}")

    def _apply_track_state(
        self,
        job: JobInfo,
        version: VersionId,
        expected_project_id: str | None = None,
        expected_timeline_id: str | None = None,
    ) -> None:
        if version == VersionId.V5:
            self._log(job, "SRT 导出不调整轨道状态")
            return
        context = self.context()
        if expected_project_id is not None and expected_timeline_id is not None:
            self._assert_active_context(
                context,
                expected_project_id,
                expected_timeline_id,
                f"应用 {version.value} 轨道状态",
            )
        audio_names = tuple(track.name for track in context.tracks if track.kind == "audio")
        states = expected_monitoring_state(version.value, audio_names)
        self.bridge.set_monitoring_state(
            states,
            expected_timeline_id,
            expected_project_id,
        )
        solo_tracks = ", ".join(name for name, controls in states.items() if controls["solo"]) or "无"
        muted_tracks = ", ".join(name for name, controls in states.items() if controls["muted"]) or "无"
        self._log(job, f"{version.value} 监听状态已应用: S={solo_tracks}; M={muted_tracks}")

    def _add_artifact(
        self,
        job: JobInfo,
        version: VersionId | str,
        path: Path,
        status: StageStatus,
        error: str | None = None,
        role: ArtifactRole = ArtifactRole.DELIVERY,
    ) -> None:
        job.artifacts.append(
            ArtifactInfo(
                version=version.value if isinstance(version, VersionId) else version,
                path=str(path),
                status=status,
                role=role,
                size=path.stat().st_size if path.exists() else None,
                error=error,
            )
        )
        self._touch(job)

    def _write_manifest(
        self,
        job: JobInfo,
        final_status: JobStatus,
        final_stage: str,
    ) -> None:
        path = Path(job.output_dir) / f"{job.id}_manifest.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = job.model_copy(
            update={
                "status": final_status,
                "stage": final_stage,
                "manifest_path": str(path),
            }
        ).model_dump(mode="json")
        encoded = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        if len(encoded) > MAX_MANIFEST_BYTES:
            raise RuntimeError(
                f"任务清单超过 {MAX_MANIFEST_BYTES} 字节限制: {len(encoded)}"
            )

        partial = path.with_name(
            f".{job.id}_manifest.{uuid.uuid4().hex}.partial"
        )
        partial_created = False
        partial_identity: tuple[int, int] | None = None
        signature: tuple[int, int, int, int] | None = None
        link_created = False
        linked_signature: tuple[int, int, int, int] | None = None
        published = False
        primary_error: Exception | None = None
        try:
            with partial.open("xb") as handle:
                partial_created = True
                opened_stat = os.fstat(handle.fileno())
                partial_identity = (opened_stat.st_dev, opened_stat.st_ino)
                written = handle.write(encoded)
                if written != len(encoded):
                    raise OSError(
                        f"任务清单临时文件写入不完整: expected={len(encoded)}, observed={written}"
                    )
                handle.flush()
                os.fsync(handle.fileno())
                file_stat = os.fstat(handle.fileno())
                signature = (
                    file_stat.st_dev,
                    file_stat.st_ino,
                    file_stat.st_size,
                    file_stat.st_mtime_ns,
                )
            observed = self._manifest_file_signature(partial)
            if observed != signature:
                raise RuntimeError(
                    "任务清单临时文件落盘后身份不一致: "
                    f"expected={signature!r}, observed={observed!r}"
                )
            try:
                os.link(partial, path)
            except FileExistsError as exc:
                raise RuntimeError(f"任务清单目标已存在，拒绝覆盖: {path}") from exc
            link_created = True
            linked_signature = self._manifest_file_signature(path)
            partial_observed = self._manifest_file_signature(partial)
            if linked_signature != signature or partial_observed != signature:
                raise RuntimeError(
                    "任务清单发布后身份不一致: "
                    f"expected={signature!r}, final={linked_signature!r}, "
                    f"partial={partial_observed!r}"
                )
            published = True
            job.manifest_path = str(path)
        except Exception as exc:
            primary_error = exc
        finally:
            cleanup_errors: list[str] = []
            if link_created and not published and os.path.lexists(path):
                try:
                    observed_final = self._manifest_file_signature(path)
                    observed_partial = self._manifest_file_signature(partial)
                    linked_from_expected = linked_signature == signature
                    linked_from_current_partial = linked_signature == observed_partial
                    if (
                        linked_signature is None
                        or observed_final != linked_signature
                        or not (linked_from_expected or linked_from_current_partial)
                    ):
                        raise RuntimeError(
                            "任务清单失败发布目标身份不明确，拒绝删除: "
                            f"expected={signature!r}, linked={linked_signature!r}, "
                            f"final={observed_final!r}, partial={observed_partial!r}"
                        )
                    path.unlink()
                    if os.path.lexists(path):
                        raise RuntimeError(f"任务清单失败发布目标删除后仍存在: {path}")
                except Exception as cleanup_exc:
                    cleanup_errors.append(f"任务清单失败发布目标清理失败: {cleanup_exc}")
            if partial_created and os.path.lexists(partial):
                try:
                    observed = self._manifest_file_signature(partial)
                    if signature is not None:
                        identity_matches = observed == signature
                    elif partial_identity is not None and observed is not None:
                        identity_matches = observed[:2] == partial_identity
                    else:
                        identity_matches = False
                    if not identity_matches:
                        raise RuntimeError(
                            "任务清单临时文件身份已变化，拒绝删除: "
                            f"expected_signature={signature!r}, "
                            f"expected_identity={partial_identity!r}, observed={observed!r}"
                        )
                    partial.unlink()
                    if os.path.lexists(partial):
                        raise RuntimeError(f"任务清单临时文件删除后仍存在: {partial}")
                except Exception as cleanup_exc:
                    if published:
                        self._log(
                            job,
                            f"任务清单已发布，但临时文件清理失败并已保留: {partial} ({cleanup_exc})",
                        )
                    else:
                        cleanup_errors.append(f"任务清单临时文件清理失败: {cleanup_exc}")
            if cleanup_errors:
                cleanup_detail = "；".join(cleanup_errors)
                primary_error = RuntimeError(
                    f"{primary_error}；{cleanup_detail}"
                    if primary_error is not None
                    else cleanup_detail
                )
        if primary_error is not None:
            raise primary_error

    @staticmethod
    def _manifest_file_signature(path: Path) -> tuple[int, int, int, int] | None:
        try:
            file_stat = path.lstat()
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(file_stat.st_mode):
            raise RuntimeError(f"任务清单路径不是普通文件: {path}")
        return (
            file_stat.st_dev,
            file_stat.st_ino,
            file_stat.st_size,
            file_stat.st_mtime_ns,
        )

    @staticmethod
    def _read_manifest_file(path: Path) -> ManifestEntry:
        try:
            expected = JobManager._manifest_file_signature(path)
            if expected is None:
                raise FileNotFoundError(f"Manifest disappeared before reading: {path}")
            if expected[2] > MAX_MANIFEST_BYTES:
                raise ValueError(f"Manifest exceeds {MAX_MANIFEST_BYTES} byte limit")
            with path.open("rb") as handle:
                opened_stat = os.fstat(handle.fileno())
                opened = (
                    opened_stat.st_dev,
                    opened_stat.st_ino,
                    opened_stat.st_size,
                    opened_stat.st_mtime_ns,
                )
                if opened != expected:
                    raise RuntimeError(
                        "Manifest identity changed before reading: "
                        f"expected={expected!r}, observed={opened!r}"
                    )
                encoded = handle.read(MAX_MANIFEST_BYTES + 1)
                if len(encoded) > MAX_MANIFEST_BYTES:
                    raise ValueError(f"Manifest exceeds {MAX_MANIFEST_BYTES} byte limit")
                final_stat = os.fstat(handle.fileno())
                final = (
                    final_stat.st_dev,
                    final_stat.st_ino,
                    final_stat.st_size,
                    final_stat.st_mtime_ns,
                )
                if final != opened or len(encoded) != final[2]:
                    raise RuntimeError(
                        "Manifest changed while reading: "
                        f"opened={opened!r}, final={final!r}, bytes={len(encoded)}"
                    )
            payload = json.loads(encoded.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Manifest root must be a JSON object")
            updated_at = JobManager._parse_manifest_datetime(payload.get("updated_at"))
            artifacts = payload.get("artifacts")
            return ManifestEntry(
                path=str(path),
                filename=path.name,
                ok=True,
                job_id=payload.get("id") if isinstance(payload.get("id"), str) else None,
                status=payload.get("status") if isinstance(payload.get("status"), str) else None,
                updated_at=updated_at,
                artifact_count=len(artifacts) if isinstance(artifacts, list) else None,
            )
        except Exception as exc:
            return ManifestEntry(
                path=str(path),
                filename=path.name,
                ok=False,
                error=str(exc),
            )

    @staticmethod
    def _manifest_sort_key(entry: ManifestEntry) -> tuple[datetime, str]:
        return (entry.updated_at or datetime.min.replace(tzinfo=timezone.utc), entry.filename)

    @staticmethod
    def _parse_manifest_datetime(value: object) -> datetime | None:
        if not isinstance(value, str):
            return None
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _validate_output_dir(output_dir: str) -> tuple[str, ...]:
        path = Path(output_dir).expanduser()
        if path.exists() and not path.is_dir():
            return (f"输出路径不是目录: {path}",)
        try:
            path.mkdir(parents=True, exist_ok=True)
            probe = path / f".resolve_mv_write_test_{uuid.uuid4().hex}"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
        except OSError as exc:
            return (f"输出目录不可写: {path} ({exc})",)
        present_layout = {
            folder_name
            for folder_name in OUTPUT_LAYOUT_NAMES
            if (path / folder_name).is_dir()
        }
        if present_layout and present_layout != OUTPUT_LAYOUT_NAMES:
            missing = sorted(OUTPUT_LAYOUT_NAMES - present_layout)
            return (f"版本输出目录结构不完整，缺少: {', '.join(missing)}",)
        for folder_name in OUTPUT_LAYOUT_NAMES:
            folder = path / folder_name
            if folder.exists() and not folder.is_dir():
                return (f"版本输出路径不是目录: {folder}",)
        return ()

    @staticmethod
    def _version_output_dir(output_dir: str, version: VersionId) -> str:
        root = Path(output_dir).expanduser()
        folder_names = {
            folder_name
            for folder_name in OUTPUT_LAYOUT_NAMES
            if (root / folder_name).is_dir()
        }
        if not (folder_names & OUTPUT_LAYOUT_NAMES):
            return str(root)
        if folder_names & OUTPUT_LAYOUT_NAMES != OUTPUT_LAYOUT_NAMES:
            missing = sorted(OUTPUT_LAYOUT_NAMES - folder_names)
            raise RuntimeError(f"版本输出目录结构不完整，缺少: {', '.join(missing)}")
        return str((root / VERSION_OUTPUT_FOLDERS[version]).resolve())

    @staticmethod
    def delivery_entry_output_paths(entry: DeliveryEntry, basename: str) -> tuple[Path, ...]:
        """Return the artifact paths for a profile-defined delivery entry.

        Built-in V0-V5 jobs keep their historical planner. This additive helper
        gives the batch planner one canonical extension rule for custom video,
        video+SRT, and SRT-only entries.
        """
        directory = Path(entry.directory)
        if entry.artifact == "video_srt":
            return (directory / f"{basename}.mp4", directory / f"{basename}.srt")
        if entry.artifact == "srt":
            return (directory / f"{basename}.srt",)
        return (directory / f"{basename}.mp4",)

    @classmethod
    def _execution_output_dir(
        cls,
        legacy_output_dir: str,
        version: VersionId,
        execution: JobExecutionConfig | None,
    ) -> str:
        if execution is None:
            return cls._version_output_dir(legacy_output_dir, version)
        try:
            return execution.version_directories[version]
        except KeyError as exc:
            raise RuntimeError(f"Missing output directory for {version.value}") from exc

from __future__ import annotations

import atexit
from contextlib import asynccontextmanager
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZIP_DEFLATED, ZipFile

import uvicorn
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .batch_manager import BatchManager, ExecutionResult, StalePreflightError, WarningAcknowledgementRequired
from .audio_roles import AudioRoleError, mapping_preview, renamed_tracks
from .bridge import ResolveBridgeError
from .diagnostics import DiagnosticsService
from .job_manager import JobManager, VERSION_OUTPUT_FOLDERS
from .maintenance import InvalidQuiesceToken, MaintenanceController, MaintenanceSnapshot
from .models import (
    BatchConflictResponse,
    BatchCreateRequest,
    BatchEvent,
    BatchExecutionRequest,
    BatchInfo,
    BatchItemStatus,
    BatchPreflightRequest,
    BatchPreflightResult,
    BatchRetryFailedRequest,
    DeliveryProfile,
    DeliveryProfileCreate,
    DeliveryProfileUpdate,
    DirectoryLayoutResult,
    DirectoryOpenResult,
    DirectoryPickResult,
    InitializationStatus,
    JobCreateRequest,
    JobInfo,
    JobPreflightResult,
    JobStatus,
    ManifestListResult,
    MaintenanceConflictResponse,
    MaintenanceQuiesceRequest,
    MaintenanceQuiesceResult,
    MaintenanceResumeRequest,
    MaintenanceStatus,
    ApplyAudioRoleMappingRequest,
    ApplyAudioRoleMappingsRequest,
    AudioRoleMappingApplication,
    OutputConflict,
    RenderPresetCatalog,
    ResolveContext,
    TimelineListResult,
    TimelineSummary,
    VersionContract,
    VersionId,
)
from .profile_store import ProfileStore, ProfileStoreError
from .runtime_registry import register_runtime, unregister_runtime
from .compress_service import (
    CompressBatchManager,
    CompressJobCreateRequest,
    ScanMediaRequest,
    detect_ffmpeg_capabilities,
    scan_media_paths,
)
from .startup_diagnostics import STARTUP_DIAGNOSTIC_FILE
from .timeline_service import TimelineService


class DirectoryPickRequest(BaseModel):
    initial_directory: str | None = None


class DirectoryLayoutRequest(BaseModel):
    root_directory: str = Field(min_length=1)


class DirectoryOpenRequest(BaseModel):
    path: str = Field(min_length=1)


class SupportLogExportRequest(BaseModel):
    console_log: str = Field(max_length=1_000_000)


class ApiState:
    def __init__(self, runtime_root: str | Path | None = None) -> None:
        configured_root = runtime_root or os.environ.get("RESOLVE_MV_RUNTIME_ROOT") or ".resolve-mv"
        self.runtime_root = Path(configured_root).expanduser().resolve()
        self.operation_lock = threading.RLock()
        self.maintenance = MaintenanceController()
        self.instance_id = secrets.token_urlsafe(32)
        self.process_id = os.getpid()
        self.jobs = JobManager(operation_lock=self.operation_lock)
        self.timelines = TimelineService(self.jobs.bridge)
        self.diagnostics = DiagnosticsService(self.jobs.bridge)
        delivery_root = Path(os.environ.get("RESOLVE_MV_DELIVERY_ROOT", r"D:\codex\定稿"))
        default_directories = {
            version: str((delivery_root / VERSION_OUTPUT_FOLDERS[version]).resolve(strict=False))
            for version in VersionId
        }
        self.profiles = ProfileStore(self.runtime_root, default_directories=default_directories)
        self.batches = BatchManager(
            self.jobs.bridge,
            self._execute_batch_item,
            self.operation_lock,
            self.runtime_root,
            reserve_batch=self.jobs.reserve_batch,
            release_batch=self.jobs.release_batch,
        )
        self.compress = CompressBatchManager()

    def _execute_batch_item(self, request: BatchExecutionRequest) -> ExecutionResult:
        work_dir = self.runtime_root / "work" / request.batch_id / request.item_id
        work_dir.mkdir(parents=True, exist_ok=True)
        job = self.jobs.run_batch_item(
            request.batch_id,
            JobCreateRequest(
                output_dir=str(work_dir),
                versions=request.delivery_versions,
                conflict=OutputConflict.SKIP,
            ),
            request.basename,
            request.directories,
            str(work_dir),
            cancel_requested=lambda: self.batches.cancel_requested(request.batch_id),
        )
        status_map = {
            JobStatus.COMPLETED: BatchItemStatus.COMPLETED,
            JobStatus.CANCELLED: BatchItemStatus.CANCELLED,
            JobStatus.FAILED: BatchItemStatus.FAILED,
        }
        status = status_map.get(job.status, BatchItemStatus.FAILED)
        error = job.error
        if job.status not in status_map:
            error = error or f"single-timeline job ended in non-terminal status: {job.status.value}"
        return ExecutionResult(
            status=status,
            error=error,
            recovery_verified=job.recovery_verified is True,
            safe_to_continue=job.safe_to_continue is True,
            artifacts=tuple(item.model_copy(deep=True) for item in job.artifacts),
            logs=tuple(job.logs),
        )

    def refresh_bridge(self):
        if self.jobs.is_busy() or self.batches.is_busy():
            raise RuntimeError("Resolve is busy; initialization refresh is unavailable")
        with self.operation_lock:
            if self.jobs.is_busy() or self.batches.is_busy():
                raise RuntimeError("Resolve is busy; initialization refresh is unavailable")
            # A healthy bridge can refresh connection/project status without
            # discarding the stable-ID object cache built by the workbench list.
            current_diagnostics = DiagnosticsService(self.jobs.bridge)
            current_status = current_diagnostics.get()
            if current_status.connected:
                self.diagnostics = current_diagnostics
                return current_status
            bridge = JobManager._make_bridge()
            self.jobs.bridge = bridge
            self.timelines = TimelineService(bridge)
            self.diagnostics = DiagnosticsService(bridge)
            self.batches.bridge = bridge
            self.batches.timeline_service = TimelineService(bridge)
            return self.diagnostics.get()

    def maintenance_blockers(self, *, include_operation_lock: bool = True) -> tuple[str, ...]:
        blockers: list[str] = []
        if self.jobs.is_busy():
            blockers.append("job_manager")
        if self.batches.is_busy():
            blockers.append("batch_manager")
        if include_operation_lock:
            acquired = self.operation_lock.acquire(blocking=False)
            if acquired:
                self.operation_lock.release()
            else:
                blockers.append("operation_lock")
        return tuple(blockers)


WEB_ROOT = Path(__file__).with_name("web")
state = ApiState()
manager = state.jobs  # Backward-compatible import used by existing integrations.


def _configured_runtime_port() -> int | None:
    raw = os.environ.get("RESOLVE_MV_PORT", "").strip()
    if not raw:
        return None
    try:
        port = int(raw)
    except ValueError:
        return None
    return port if 1 <= port <= 65535 else None


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    port = _configured_runtime_port()
    registered = False
    if port is not None and os.environ.get("RESOLVE_MV_DISABLE_RUNTIME_REGISTRY") != "1":
        try:
            register_runtime(
                port=port,
                instance_id=state.instance_id,
                build_id=os.environ.get("RESOLVE_MV_BUILD_ID"),
            )
            registered = True
            atexit.register(unregister_runtime, instance_id=state.instance_id)
        except OSError:
            registered = False
    try:
        yield
    finally:
        if registered:
            unregister_runtime(instance_id=state.instance_id)


app = FastAPI(title="Resolve Multi-Version Export", lifespan=_lifespan)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["127.0.0.1", "localhost", "[::1]", "testserver"],
)
MUTATION_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
MAINTENANCE_CONTROL_PATHS = {"/api/maintenance/quiesce", "/api/maintenance/resume"}


def _maintenance_status(snapshot: MaintenanceSnapshot | None = None) -> MaintenanceStatus:
    observed = snapshot or state.maintenance.snapshot(state.maintenance_blockers())
    return MaintenanceStatus(
        instance_id=state.instance_id,
        process_id=state.process_id,
        accepting_mutations=observed.accepting_mutations,
        inflight_mutations=observed.inflight_mutations,
        quiesce_id_present=observed.quiesce_id_present,
        quiesced=observed.quiesced,
        ready_for_restart=observed.ready_for_restart,
        blockers=list(observed.blockers),
    )


@app.middleware("http")
async def enforce_local_browser_origin(request: Request, call_next):
    is_mutation = request.method in MUTATION_METHODS
    if is_mutation:
        source = request.headers.get("origin") or request.headers.get("referer")
        if source:
            parsed = urlsplit(source)
            request_host = request.headers.get("host", "").lower()
            if (
                parsed.scheme not in {"http", "https"}
                or parsed.scheme != request.url.scheme
                or parsed.netloc.lower() != request_host
            ):
                return JSONResponse(
                    status_code=403,
                    content={"detail": "cross-origin mutation requests are not allowed"},
                )
    admitted = False
    if is_mutation and request.url.path not in MAINTENANCE_CONTROL_PATHS:
        admitted = state.maintenance.admit_mutation()
        if not admitted:
            status = _maintenance_status()
            return JSONResponse(
                status_code=503,
                content=jsonable_encoder(
                    MaintenanceConflictResponse(
                        detail="mutation admission is closed for maintenance",
                        code="maintenance_quiesced",
                        maintenance=status,
                    )
                ),
            )
    try:
        response = await call_next(request)
    finally:
        if admitted:
            state.maintenance.release_mutation()
    path = request.url.path
    is_gui = path == "/" or path == "/ui" or path.startswith("/ui/")
    if is_gui:
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Content-Security-Policy"] = "; ".join(
            (
                "default-src 'self'",
                "script-src 'self'",
                "style-src 'self' 'unsafe-inline'",
                "img-src 'self' data:",
                "font-src 'self'",
                "connect-src 'self' http://127.0.0.1:4317 http://localhost:4317",
                "media-src 'self' blob: http://127.0.0.1:4317 http://localhost:4317",
                "object-src 'none'",
                "base-uri 'none'",
                "frame-ancestors 'none'",
                "form-action 'self'",
            )
        )
        if path.startswith("/ui/assets/") and response.status_code == 200:
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "no-store"
    return response


def _not_found(label: str, identifier: str) -> HTTPException:
    return HTTPException(status_code=404, detail=f"{label} not found: {identifier}")


@app.get("/", include_in_schema=False)
def index():
    return vue_index()


@app.get("/ui", include_in_schema=False)
def vue_redirect():
    return RedirectResponse(url="/ui/", status_code=307)


@app.get("/ui/", response_class=FileResponse, include_in_schema=False)
def vue_index():
    path = WEB_ROOT / "index.html"
    if not path.is_file():
        raise HTTPException(status_code=503, detail="GUI assets are unavailable")
    return FileResponse(path)


app.mount("/ui/assets", StaticFiles(directory=WEB_ROOT / "assets", check_dir=False), name="ui-assets")


@app.get("/api/initialization", response_model=InitializationStatus)
def initialization():
    with state.operation_lock:
        return state.diagnostics.get()


@app.get("/api/maintenance/status", response_model=MaintenanceStatus)
def maintenance_status():
    return _maintenance_status()


@app.post(
    "/api/maintenance/quiesce",
    response_model=MaintenanceQuiesceResult,
    responses={409: {"model": MaintenanceQuiesceResult}},
)
def quiesce_maintenance(request: MaintenanceQuiesceRequest):
    quiesce_id, snapshot = state.maintenance.quiesce(
        lambda: state.maintenance_blockers(include_operation_lock=False),
        state.operation_lock,
        request.timeout_seconds,
    )
    result = MaintenanceQuiesceResult(
        **_maintenance_status(snapshot).model_dump(),
        quiesce_id=quiesce_id,
    )
    if not result.ready_for_restart:
        return JSONResponse(status_code=409, content=jsonable_encoder(result))
    return result


@app.post(
    "/api/maintenance/resume",
    response_model=MaintenanceStatus,
    responses={409: {"model": MaintenanceConflictResponse}},
)
def resume_maintenance(request: MaintenanceResumeRequest):
    try:
        snapshot = state.maintenance.resume(request.quiesce_id, state.maintenance_blockers())
    except InvalidQuiesceToken as exc:
        return JSONResponse(
            status_code=409,
            content=jsonable_encoder(
                MaintenanceConflictResponse(
                    detail=str(exc),
                    code="maintenance_token_mismatch",
                    maintenance=_maintenance_status(),
                )
            ),
        )
    return _maintenance_status(snapshot)


@app.post("/api/initialization/refresh", response_model=InitializationStatus)
def refresh_initialization():
    try:
        return state.refresh_bridge()
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/timelines", response_model=TimelineListResult)
def timelines(
    include_internal: bool = Query(default=True),
    authoritative: bool = Query(default=False),
    timeline_ids: list[str] | None = Query(default=None),
):
    with state.operation_lock:
        if timeline_ids:
            context = state.jobs.bridge.get_context()
            if not context.connected:
                return TimelineListResult(
                    connected=False,
                    project=context.project,
                    project_id=context.project_id,
                    errors=list(context.errors) or ["Resolve is not connected"],
                    warnings=list(context.warnings),
                )
            if not context.project_id:
                return TimelineListResult(
                    connected=True,
                    project=context.project,
                    project_id=None,
                    errors=["current project has no stable ID"],
                    warnings=list(context.warnings),
                )
            return state.timelines.inspect_selected(
                context.project_id,
                tuple(dict.fromkeys(timeline_ids)),
                include_internal=include_internal,
            )
        return state.timelines.list(
            include_internal=include_internal,
            authoritative=authoritative,
        )


def _apply_audio_role_mappings(
    project_id: str,
    applications: list[AudioRoleMappingApplication],
    api_state: ApiState | None = None,
) -> list[TimelineSummary]:
    target = api_state or state
    if target.jobs.is_busy() or target.batches.is_busy():
        raise HTTPException(status_code=409, detail="Resolve is busy; audio role naming is unavailable")
    with target.operation_lock:
        if target.jobs.is_busy() or target.batches.is_busy():
            raise HTTPException(status_code=409, detail="Resolve is busy; audio role naming is unavailable")
        timeline_ids = tuple(dict.fromkeys(application.timeline_id for application in applications))
        inventory = target.timelines.inspect_selected(
            project_id,
            timeline_ids,
            include_internal=True,
        )
        if not inventory.connected or inventory.project_id != project_id:
            raise HTTPException(status_code=409, detail="current project changed before audio role naming")
        if len(timeline_ids) != len(applications):
            raise HTTPException(status_code=422, detail="audio role naming contains duplicate timeline IDs")
        sources = {item.timeline_id: item for item in inventory.timelines}
        original_names: dict[str, dict[int, str]] = {}
        try:
            for application in applications:
                source = sources.get(application.timeline_id)
                if source is None:
                    raise LookupError("source timeline stable ID is not present")
                if source.is_internal:
                    raise RuntimeError("internal task timelines may not be renamed from the workbench")
                names_by_index = renamed_tracks(application.role_mapping)
                mapping_preview(application.role_mapping, source.tracks)
                original_names[application.timeline_id] = {
                    index: track.name
                    for track in source.tracks
                    if track.kind == "audio" and track.index in names_by_index
                }
        except AudioRoleError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        navigation = target.jobs.bridge.snapshot_navigation_state()
        completed: list[AudioRoleMappingApplication] = []
        rename_error: Exception | None = None
        try:
            for application in applications:
                target.jobs.bridge.activate_timeline(project_id, application.timeline_id)
                target.jobs.bridge.rename_audio_tracks(
                    renamed_tracks(application.role_mapping), application.timeline_id, project_id
                )
                completed.append(application)
        except (ResolveBridgeError, RuntimeError) as exc:
            rename_error = exc
        rollback_errors: list[str] = []
        if rename_error is not None:
            for application in reversed(completed):
                try:
                    target.jobs.bridge.activate_timeline(project_id, application.timeline_id)
                    target.jobs.bridge.rename_audio_tracks(
                        original_names[application.timeline_id], application.timeline_id, project_id
                    )
                except (ResolveBridgeError, RuntimeError) as exc:
                    rollback_errors.append(f"{application.timeline_id}: {exc}")
        try:
            target.jobs.bridge.restore_navigation_state(navigation, expected_current_project_id=project_id)
        except (ResolveBridgeError, RuntimeError) as exc:
            detail = f"audio role naming restore failed: {exc}"
            if rename_error is not None:
                detail = f"audio role naming failed: {rename_error}; {detail}"
            raise HTTPException(status_code=409, detail=detail) from exc
        if isinstance(rename_error, AudioRoleError):
            raise HTTPException(status_code=422, detail=str(rename_error)) from rename_error
        if rename_error is not None:
            detail = str(rename_error)
            if rollback_errors:
                detail += "; rollback failed: " + "; ".join(rollback_errors)
            raise HTTPException(status_code=409, detail=detail) from rename_error
        refreshed = target.timelines.inspect_selected(
            project_id,
            timeline_ids,
            include_internal=True,
        )
        if refreshed.errors:
            raise HTTPException(
                status_code=409,
                detail="renamed timeline could not be read back: " + "; ".join(refreshed.errors),
            )
        updated_by_id = {item.timeline_id: item for item in refreshed.timelines}
        updated = [updated_by_id.get(application.timeline_id) for application in applications]
        if any(item is None for item in updated):
            raise HTTPException(status_code=409, detail="renamed timeline could not be read back")
        return [item for item in updated if item is not None]


@app.post("/api/timelines/{timeline_id}/audio-role-mapping", response_model=TimelineSummary)
def apply_audio_role_mapping(timeline_id: str, request: ApplyAudioRoleMappingRequest):
    """Explicitly rename one source timeline from its operator-supplied DIA/BGM ranges."""
    return _apply_audio_role_mappings(
        request.project_id,
        [AudioRoleMappingApplication(timeline_id=timeline_id, role_mapping=request.role_mapping)],
    )[0]


@app.post("/api/audio-role-mappings/apply", response_model=list[TimelineSummary])
def apply_audio_role_mappings(request: ApplyAudioRoleMappingsRequest):
    """Atomically apply the visible workbench's pending DIA/BGM naming plan."""
    return _apply_audio_role_mappings(request.project_id, request.applications)


@app.get("/api/delivery-profiles", response_model=list[DeliveryProfile])
def list_delivery_profiles():
    return state.profiles.list()


@app.get("/api/delivery-profiles/{profile_id}", response_model=DeliveryProfile)
def get_delivery_profile(profile_id: str):
    try:
        return state.profiles.get(profile_id)
    except KeyError as exc:
        raise _not_found("delivery profile", profile_id) from exc


@app.post("/api/delivery-profiles", status_code=201, response_model=DeliveryProfile)
def create_delivery_profile(request: DeliveryProfileCreate):
    try:
        return state.profiles.create(request)
    except ProfileStoreError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.put("/api/delivery-profiles/{profile_id}", response_model=DeliveryProfile)
def update_delivery_profile(profile_id: str, request: DeliveryProfileUpdate):
    try:
        return state.profiles.update(profile_id, request)
    except KeyError as exc:
        raise _not_found("delivery profile", profile_id) from exc
    except ProfileStoreError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.delete("/api/delivery-profiles/{profile_id}", response_model=DeliveryProfile)
def delete_delivery_profile(profile_id: str):
    try:
        return state.profiles.delete(profile_id)
    except KeyError as exc:
        raise _not_found("delivery profile", profile_id) from exc
    except ProfileStoreError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/directories/pick", response_model=DirectoryPickResult)
def pick_directory(request: Request, payload: DirectoryPickRequest):
    client_host = request.client.host if request.client else None
    if client_host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
        raise HTTPException(status_code=403, detail="directory picker is available only to local clients")
    if os.name != "nt":
        raise HTTPException(status_code=501, detail="directory picker is available only on Windows")
    if state.jobs.is_busy() or state.batches.is_busy():
        raise HTTPException(status_code=409, detail="Resolve is busy; directory picker is unavailable")
    with state.operation_lock:
        if state.jobs.is_busy() or state.batches.is_busy():
            raise HTTPException(status_code=409, detail="Resolve is busy; directory picker is unavailable")
        try:
            import tkinter as tk
            from tkinter import filedialog

            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            try:
                selected = filedialog.askdirectory(
                    initialdir=payload.initial_directory or None,
                    mustexist=False,
                    parent=root,
                )
            finally:
                root.destroy()
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"failed to open the directory picker: {exc}") from exc
    return {"path": selected or None, "cancelled": not bool(selected)}


@app.post("/api/directories/open", response_model=DirectoryOpenResult)
def open_directory(request: Request, payload: DirectoryOpenRequest):
    client_host = request.client.host if request.client else None
    if client_host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
        raise HTTPException(status_code=403, detail="directory opener is available only to local clients")
    if os.name != "nt":
        raise HTTPException(status_code=501, detail="directory opener is available only on Windows")
    directory = Path(payload.path).expanduser().resolve(strict=False)
    if not directory.is_dir():
        raise HTTPException(status_code=404, detail="directory does not exist")
    try:
        os.startfile(str(directory))
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"failed to open directory: {exc}") from exc
    return {"opened": True}


@app.post("/api/directories/expand", response_model=DirectoryLayoutResult)
def expand_directory_layout(request: Request, payload: DirectoryLayoutRequest):
    client_host = request.client.host if request.client else None
    if client_host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
        raise HTTPException(status_code=403, detail="directory layout is available only to local clients")
    if os.name != "nt":
        raise HTTPException(status_code=501, detail="directory layout is available only on Windows")
    root = Path(payload.root_directory).expanduser()
    if not root.is_absolute():
        raise HTTPException(status_code=422, detail="root directory must be an absolute path")
    root = root.resolve(strict=False)
    directories = {
        version: str((root / folder).resolve(strict=False))
        for version, folder in VERSION_OUTPUT_FOLDERS.items()
    }
    missing = [version for version, directory in directories.items() if not Path(directory).is_dir()]
    return {
        "root_directory": str(root),
        "directories": directories,
        "missing": missing,
    }


@app.post("/api/batches/preflight", response_model=BatchPreflightResult)
def batch_preflight(request: BatchPreflightRequest):
    return state.batches.preflight(request)


@app.get("/api/batches", response_model=list[BatchInfo])
def list_batches():
    return state.batches.list()


@app.post(
    "/api/batches",
    status_code=202,
    response_model=BatchInfo,
    responses={409: {"model": BatchConflictResponse}},
)
def create_batch(request: BatchCreateRequest):
    try:
        return state.batches.create(request)
    except (KeyError, StalePreflightError) as exc:
        return JSONResponse(
            status_code=409,
            content={
                "detail": str(exc) if isinstance(exc, StalePreflightError) else "preflight is missing or stale",
                "code": "preflight_stale",
            },
        )
    except WarningAcknowledgementRequired as exc:
        return JSONResponse(
            status_code=409,
            content={
                "detail": str(exc),
                "code": "warning_acknowledgement_required",
                "preflight": jsonable_encoder(exc.preflight),
            },
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/batches/{batch_id}", response_model=BatchInfo)
def get_batch(batch_id: str):
    batch = state.batches.get(batch_id)
    if batch is None:
        raise _not_found("batch", batch_id)
    return batch


@app.post("/api/batches/{batch_id}/cancel", response_model=BatchInfo)
def cancel_batch(batch_id: str):
    try:
        return state.batches.cancel(batch_id)
    except KeyError as exc:
        raise _not_found("batch", batch_id) from exc


@app.post(
    "/api/batches/{batch_id}/retry-failed",
    status_code=202,
    response_model=BatchInfo,
    responses={409: {"model": BatchConflictResponse}},
)
def retry_failed_batch(batch_id: str, request: BatchRetryFailedRequest):
    try:
        return state.batches.retry_failed(batch_id, request)
    except KeyError as exc:
        raise _not_found("batch", batch_id) from exc
    except WarningAcknowledgementRequired as exc:
        return JSONResponse(
            status_code=409,
            content={
                "detail": str(exc),
                "code": "warning_acknowledgement_required",
                "preflight": jsonable_encoder(exc.preflight),
            },
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/batches/{batch_id}/events", response_model=list[BatchEvent])
def batch_events(
    batch_id: str,
    after_seq: int = Query(default=0, ge=0),
    limit: int = Query(default=200, ge=1, le=1000),
):
    try:
        return state.batches.events(batch_id, after_seq=after_seq, limit=limit)
    except KeyError as exc:
        raise _not_found("batch", batch_id) from exc


@app.get("/api/batches/{batch_id}/logs/download")
def download_batch_log(batch_id: str):
    try:
        path = state.batches.log_path(batch_id)
    except KeyError as exc:
        raise _not_found("batch", batch_id) from exc
    if not path.is_file():
        raise _not_found("batch log", batch_id)
    return FileResponse(path, media_type="application/x-ndjson", filename=f"{batch_id}.jsonl")


@app.post("/api/support/logs/download")
def download_support_logs(payload: SupportLogExportRequest):
    """Export browser Console data together with persisted startup diagnostics."""
    output = BytesIO()
    logs_root = (state.runtime_root / "logs").resolve()
    diagnostic_names = (
        STARTUP_DIAGNOSTIC_FILE,
        f"{Path(STARTUP_DIAGNOSTIC_FILE).stem}.1{Path(STARTUP_DIAGNOSTIC_FILE).suffix}",
    )
    included = ["console.log"]
    with ZipFile(output, mode="w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("console.log", payload.console_log)
        for name in diagnostic_names:
            candidate = (logs_root / name).resolve()
            if candidate.parent != logs_root or not candidate.is_file():
                continue
            archive.write(candidate, arcname=name)
            included.append(name)
        archive.writestr(
            "manifest.json",
            json.dumps({"format": "resolve-support-log-v1", "files": included}, ensure_ascii=False),
        )
    return Response(
        content=output.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="resolve-support-logs.zip"'},
    )


# Legacy single-timeline API. These routes share the same operation reservation.
@app.get("/api/status", response_model=ResolveContext)
def status():
    return state.jobs.context()


@app.get("/api/versions", response_model=list[VersionContract])
def versions():
    return state.jobs.version_contract()


@app.get("/api/render-presets", response_model=RenderPresetCatalog)
def render_presets():
    return state.jobs.render_preset_catalog()


@app.post("/api/preflight", response_model=JobPreflightResult)
def preflight(request: JobCreateRequest):
    return state.jobs.preflight(request)


@app.get("/api/jobs", response_model=list[JobInfo])
def list_jobs():
    return state.jobs.list()


@app.get("/api/manifests", response_model=ManifestListResult)
def list_manifests(output_dir: str = Query(min_length=1)):
    return state.jobs.list_manifests(output_dir)


@app.post("/api/jobs", response_model=JobInfo)
def create_job(request: JobCreateRequest):
    try:
        return state.jobs.create(request)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/jobs/{job_id}", response_model=JobInfo)
def get_job(job_id: str):
    job = state.jobs.get(job_id)
    if job is None:
        raise _not_found("job", job_id)
    return job


@app.post("/api/jobs/{job_id}/cancel", response_model=JobInfo)
def cancel_job(job_id: str):
    try:
        return state.jobs.cancel(job_id)
    except KeyError as exc:
        raise _not_found("job", job_id) from exc


class ResolveDirUpdateRequest(BaseModel):
    resolve_install_dir: str = ""


class PythonRuntimeUpdateRequest(BaseModel):
    python_executable: str = ""


def _toolbox_settings_path() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home())
    return Path(appdata) / "DreamX-Toolbox" / "settings.json"


def _read_toolbox_settings() -> dict[str, Any]:
    path = _toolbox_settings_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_toolbox_settings(data: dict[str, Any]) -> None:
    path = _toolbox_settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _detect_resolve_loaded_python() -> dict[str, str] | None:
    """Inspect a running Resolve.exe process to see which python3XX.dll it loaded."""
    if os.name != "nt":
        return None
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    cmd = (
        "Get-Process -Name 'Resolve' -ErrorAction SilentlyContinue "
        "| ForEach-Object { $_.Modules } "
        "| Where-Object { $_.ModuleName -match '^python3\\d+\\.dll$' } "
        "| Select-Object -First 1 -ExpandProperty FileName"
    )
    try:
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4,
            creationflags=creation_flags,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    dll_path = (res.stdout or "").strip()
    if not dll_path:
        return None
    dll_file = Path(dll_path)
    exe_file = dll_file.parent / "python.exe"
    stem = dll_file.stem.lower()  # e.g. python314
    ver_hint = f"3.{stem[7:]}" if stem.startswith("python3") and stem[7:].isdigit() else "3.x"
    return {
        "dll": str(dll_file),
        "executable": str(exe_file) if exe_file.is_file() else "",
        "version": ver_hint,
    }


def _probe_python_version(exe: Path) -> tuple[int, str] | None:
    if not exe.is_file():
        return None
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        res = subprocess.run(
            [str(exe), "-c", "import sys; print(f'{sys.version_info.major}|{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=4,
            creationflags=creation_flags,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode != 0:
        return None
    parts = (res.stdout or "").strip().split("|")
    if len(parts) != 2 or not parts[0].isdigit():
        return None
    return int(parts[0]), parts[1]


def _discover_python3_installations(resolve_loaded: dict[str, str] | None) -> list[dict[str, Any]]:
    candidates: list[Path] = []
    seen: set[str] = set()

    def add_candidate(raw: str | Path | None) -> None:
        if not raw:
            return
        p = Path(raw)
        if not p.is_file():
            return
        key = os.path.normcase(str(p.resolve()))
        if key not in seen:
            seen.add(key)
            candidates.append(p.resolve())

    add_candidate(sys.executable)
    if resolve_loaded and resolve_loaded.get("executable"):
        add_candidate(resolve_loaded["executable"])
    add_candidate(shutil.which("python"))
    add_candidate(shutil.which("python3"))

    local_py_root = Path(os.environ.get("LOCALAPPDATA") or "") / "Programs" / "Python"
    if local_py_root.is_dir():
        for child in sorted(local_py_root.iterdir(), reverse=True):
            add_candidate(child / "python.exe")

    if os.name == "nt":
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            res = subprocess.run(
                ["py", "-0p"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=3,
                creationflags=creation_flags,
            )
            for line in (res.stdout or "").splitlines():
                idx = line.find(":\\")
                if idx > 0:
                    add_candidate(line[idx - 1:].strip())
        except (OSError, subprocess.SubprocessError):
            pass

    current_key = os.path.normcase(str(Path(sys.executable).resolve()))
    resolve_exe_key = (
        os.path.normcase(str(Path(resolve_loaded["executable"]).resolve()))
        if resolve_loaded and resolve_loaded.get("executable") and Path(resolve_loaded["executable"]).is_file()
        else ""
    )

    items: list[dict[str, Any]] = []
    for exe in candidates:
        probed = _probe_python_version(exe)
        if not probed:
            continue
        major, version = probed
        if major < 3:
            continue
        key = os.path.normcase(str(exe))
        is_current = key == current_key
        is_resolve_match = bool(resolve_exe_key and key == resolve_exe_key) or bool(
            resolve_loaded and version.startswith(f"{resolve_loaded['version']}.")
        )
        items.append({
            "path": str(exe),
            "version": version,
            "is_current": is_current,
            "is_resolve_match": is_resolve_match,
        })
    return items


def _detect_resolve_install(custom_dir: str | None) -> tuple[str | None, bool, str | None]:
    candidates: list[str] = []
    if custom_dir and custom_dir.strip():
        candidates.append(custom_dir.strip())
    configured_lib = os.environ.get("RESOLVE_SCRIPT_LIB", "").strip()
    if configured_lib:
        candidates.append(str(Path(configured_lib).parent))
    configured_dir = os.environ.get("RESOLVE_INSTALL_DIR", "").strip()
    if configured_dir:
        candidates.append(configured_dir)
    candidates.extend([
        r"C:\Tools\DaVinci Resolve",
        r"C:\Program Files\Blackmagic Design\DaVinci Resolve",
        r"D:\Davinci",
        r"D:\Program Files\Blackmagic Design\DaVinci Resolve",
    ])
    for candidate in candidates:
        folder = Path(candidate)
        dll = folder / "fusionscript.dll"
        if dll.is_file():
            return str(folder), True, str(dll)
    fallback = custom_dir.strip() if custom_dir and custom_dir.strip() else None
    return fallback, False, None


def _build_environment_snapshot(api_state: ApiState | None = None) -> dict[str, Any]:
    target = api_state or state
    saved = _read_toolbox_settings()
    custom_dir = str(saved.get("resolve_install_dir") or "").strip()
    custom_python = str(saved.get("python_executable") or "").strip()
    detected_dir, dll_found, dll_path = _detect_resolve_install(custom_dir)
    resolve_loaded_py = _detect_resolve_loaded_python()
    available_pythons = _discover_python3_installations(resolve_loaded_py)
    ffmpeg_path = shutil.which("ffmpeg")
    diag = target.diagnostics.get()
    return {
        "python_version": sys.version.split()[0],
        "python_executable": sys.executable,
        "python_mode": "custom" if custom_python else "auto",
        "python_custom_executable": custom_python,
        "resolve_loaded_python": resolve_loaded_py,
        "available_pythons": available_pythons,
        "resolve_mode": diag.mode,
        "resolve_connected": diag.connected,
        "resolve_version": diag.resolve_version,
        "resolve_project": diag.project,
        "resolve_install_dir": detected_dir,
        "resolve_custom_dir": custom_dir,
        "resolve_dll_found": dll_found,
        "resolve_dll_path": dll_path,
        "ffmpeg_available": bool(ffmpeg_path),
        "ffmpeg_path": ffmpeg_path,
    }


@app.get("/api/system/environment")
def get_system_environment():
    return _build_environment_snapshot()


@app.post("/api/system/python-runtime")
def update_python_runtime(request: PythonRuntimeUpdateRequest):
    raw_exe = request.python_executable.strip()
    if raw_exe:
        exe = Path(raw_exe)
        if not exe.is_file():
            raise HTTPException(status_code=422, detail=f"未找到所选 Python 可执行文件：{raw_exe}")
        probed = _probe_python_version(exe)
        if not probed:
            raise HTTPException(status_code=422, detail="所选文件不是有效的 Python 解释器")
        major, version = probed
        if major < 3:
            raise HTTPException(status_code=422, detail=f"不支持 Python {version}，请选择 Python 3.x")

    saved = _read_toolbox_settings()
    if raw_exe:
        saved["python_executable"] = raw_exe
    else:
        saved.pop("python_executable", None)
    _write_toolbox_settings(saved)
    snapshot = _build_environment_snapshot()
    snapshot["restart_required"] = True
    return snapshot


@app.post("/api/system/repair-python")
def repair_python_service():
    from .bridge.resolve import clear_fusionscript_probe_cache
    from .resolve_paths import _running_resolve_install_dirs

    actions: list[str] = []
    warnings: list[str] = []
    needs_restart = False

    saved = _read_toolbox_settings()
    settings_dirty = False

    # 1. Verify or auto-fix Resolve install directory from running Resolve.exe
    running_dirs = _running_resolve_install_dirs() if os.name == "nt" else ()
    custom_dir = str(saved.get("resolve_install_dir") or "").strip()
    custom_dll_ok = bool(custom_dir and (Path(custom_dir) / "fusionscript.dll").is_file())
    if running_dirs:
        live_dir = running_dirs[0]
        live_dll = live_dir / "fusionscript.dll"
        if live_dll.is_file():
            os.environ["RESOLVE_INSTALL_DIR"] = str(live_dir)
            os.environ["RESOLVE_SCRIPT_LIB"] = str(live_dll)
            if not custom_dll_ok and os.path.normcase(custom_dir) != os.path.normcase(str(live_dir)):
                saved["resolve_install_dir"] = str(live_dir)
                settings_dirty = True
                actions.append(f"已自动校准 Resolve 安装目录：{live_dir}")
    else:
        warnings.append("未检测到运行中的 DaVinci Resolve 进程，请先启动 Resolve")

    # 2. Validate saved custom Python (reset if missing or Python 2)
    custom_py = str(saved.get("python_executable") or "").strip()
    if custom_py:
        exe = Path(custom_py)
        probed = _probe_python_version(exe) if exe.is_file() else None
        if not probed or probed[0] < 3:
            saved.pop("python_executable", None)
            settings_dirty = True
            custom_py = ""
            actions.append("检测到失效或不兼容的自定义 Python 配置，已重置为自动适配")

    # 3. Check if running backend Python matches Resolve's loaded Python or saved target
    current_exe_key = os.path.normcase(str(Path(sys.executable).resolve()))
    resolve_loaded = _detect_resolve_loaded_python()
    if custom_py and Path(custom_py).is_file():
        target_key = os.path.normcase(str(Path(custom_py).resolve()))
        if target_key != current_exe_key:
            needs_restart = True
            actions.append(f"已确认目标 Python 配置，需要重启 Python 服务以切换生效")
    elif resolve_loaded and resolve_loaded.get("executable"):
        loaded_exe = Path(resolve_loaded["executable"])
        if loaded_exe.is_file():
            loaded_key = os.path.normcase(str(loaded_exe.resolve()))
            if loaded_key != current_exe_key:
                needs_restart = True
                actions.append(
                    f"检测到 Resolve 已加载 Python {resolve_loaded['version']}，当前后端为 {sys.version.split()[0]}，需重启后端自动切换"
                )

    if settings_dirty:
        _write_toolbox_settings(saved)

    # 4. Clear cached fusionscript probe and force fresh Resolve bridge handshake
    clear_fusionscript_probe_cache()
    actions.append("已重置脚本环境探测缓存")

    if state.jobs.is_busy() or state.batches.is_busy():
        warnings.append("当前有正在执行的渲染任务，暂跳过桥接重置")
    else:
        try:
            state.refresh_bridge()
        except Exception as exc:
            warnings.append(f"桥接重连返回异常：{exc}")

    snapshot = _build_environment_snapshot()
    if snapshot.get("resolve_connected"):
        actions.append(
            f"Python 服务与 DaVinci Resolve {snapshot.get('resolve_version') or ''} 连接正常"
        )
    elif running_dirs and not needs_restart:
        warnings.append("Resolve 正在运行但未能建立脚本连接，请检查 Resolve 偏好设置中是否开启「本地外部脚本」")

    return {
        "ok": bool(snapshot.get("resolve_connected")) or (len(warnings) == 0),
        "repaired": len(actions) > 0,
        "needs_restart": needs_restart,
        "actions": actions,
        "warnings": warnings,
        "environment": snapshot,
    }


@app.post("/api/system/resolve-dir")
def update_resolve_dir(request: ResolveDirUpdateRequest):
    raw_dir = request.resolve_install_dir.strip()
    if raw_dir and not Path(raw_dir).is_dir():
        raise HTTPException(status_code=422, detail=f"所选目录不存在：{raw_dir}")

    saved = _read_toolbox_settings()
    if raw_dir:
        saved["resolve_install_dir"] = raw_dir
        os.environ["RESOLVE_INSTALL_DIR"] = raw_dir
        dll = Path(raw_dir) / "fusionscript.dll"
        if dll.is_file():
            os.environ["RESOLVE_SCRIPT_LIB"] = str(dll)
    else:
        saved.pop("resolve_install_dir", None)
        os.environ.pop("RESOLVE_INSTALL_DIR", None)
        os.environ.pop("RESOLVE_SCRIPT_LIB", None)
    _write_toolbox_settings(saved)

    if not state.jobs.is_busy() and not state.batches.is_busy():
        try:
            state.refresh_bridge()
        except Exception:
            pass

    return _build_environment_snapshot()


@app.post("/api/camera/preview")
def preview_camera_tags(request: dict[str, Any] | None = None):
    from resolve_multiversion.camera_service import CameraRequest, run_camera_operation

    try:
        parsed = CameraRequest.model_validate(request or {})
        with state.operation_lock:
            return run_camera_operation(state.jobs.bridge, parsed, apply=False)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/camera/apply")
def apply_camera_tags(request: dict[str, Any] | None = None):
    from resolve_multiversion.camera_service import CameraRequest, run_camera_operation

    try:
        parsed = CameraRequest.model_validate(request or {})
        with state.operation_lock:
            return run_camera_operation(state.jobs.bridge, parsed, apply=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/compress/capabilities")
def get_compress_capabilities():
    return detect_ffmpeg_capabilities()


@app.post("/api/compress/scan")
def scan_compress_media(request: ScanMediaRequest):
    try:
        return scan_media_paths(request.paths, recursive=request.recursive)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/compress/jobs")
def create_compress_job(request: CompressJobCreateRequest):
    try:
        return state.compress.start_job(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/api/compress/jobs/{job_id}")
def get_compress_job(job_id: str):
    try:
        return state.compress.get_job(job_id)
    except KeyError as exc:
        raise _not_found("compress job", job_id) from exc


@app.post("/api/compress/jobs/{job_id}/cancel")
def cancel_compress_job(job_id: str):
    try:
        return state.compress.cancel_job(job_id)
    except KeyError as exc:
        raise _not_found("compress job", job_id) from exc


@app.post("/api/compress/pick-files")
def pick_compress_video_files(request: Request):
    client_host = request.client.host if request.client else None
    if client_host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
        raise HTTPException(status_code=403, detail="file picker is available only to local clients")
    if os.name != "nt":
        raise HTTPException(status_code=501, detail="file picker is available only on Windows")

    ps_script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$d = New-Object System.Windows.Forms.OpenFileDialog; "
        "$d.Multiselect = $true; "
        "$d.Title = '选择要压制的视频文件'; "
        "$d.Filter = '视频文件 (*.mp4;*.mov;*.mkv;*.mxf;*.avi;*.webm)|*.mp4;*.mov;*.mkv;*.mxf;*.avi;*.webm|所有文件 (*.*)|*.*'; "
        "if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { "
        "$d.FileNames | ConvertTo-Json -Compress "
        "}"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    raw = (proc.stdout or "").strip()
    if not raw:
        return {"cancelled": True, "paths": []}
    try:
        parsed = json.loads(raw)
        paths = [parsed] if isinstance(parsed, str) else list(parsed)
    except json.JSONDecodeError:
        paths = [line.strip() for line in raw.splitlines() if line.strip()]
    return {"cancelled": len(paths) == 0, "paths": paths}


@app.post("/api/jobs/{job_id}/retry", response_model=JobInfo)
def retry_job(job_id: str):
    try:
        return state.jobs.retry(job_id)
    except KeyError as exc:
        raise _not_found("job", job_id) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def run() -> None:
    raw_port = os.environ.get("RESOLVE_MV_PORT", "8765")
    try:
        port = int(raw_port)
    except ValueError as exc:
        raise RuntimeError("RESOLVE_MV_PORT must be an integer from 1 to 65535") from exc
    if port < 1 or port > 65535:
        raise RuntimeError("RESOLVE_MV_PORT must be an integer from 1 to 65535")
    os.environ["RESOLVE_MV_PORT"] = str(port)
    uvicorn.run("resolve_multiversion.api:app", host="127.0.0.1", port=port, reload=False, workers=1)

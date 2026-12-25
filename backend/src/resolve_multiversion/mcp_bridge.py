from __future__ import annotations

import os
import threading
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import ValidationError

from .batch_manager import StalePreflightError, WarningAcknowledgementRequired
from .camera_service import CameraRequest, run_camera_operation
from .compress_service import (
    CompressJobCreateRequest,
    CompressJobItemRequest,
    CompressOptions,
    MediaItemMeta,
    detect_ffmpeg_capabilities,
    resolve_effective_plan,
    scan_media_paths,
)
from .models import (
    ApplyAudioRoleMappingsRequest,
    BatchCreateRequest,
    BatchPreflightRequest,
    BatchRetryFailedRequest,
    default_render_presets,
)
from .runtime_registry import read_runtime

COMPRESS_PRESETS: dict[str, dict[str, Any]] = {
    "720p_light": {
        "encoder": "libx264",
        "max_short_edge": 720,
        "max_fps": None,
        "crf": 23,
        "maxrate_mbps": 3.5,
        "speed_preset": "balanced",
        "audio_mode": "aac_192",
        "skip_bitrate_kbps": 4200.0,
    },
    "1080p_hd": {
        "encoder": "libx264",
        "max_short_edge": 1080,
        "max_fps": None,
        "crf": 21,
        "maxrate_mbps": 6.0,
        "speed_preset": "balanced",
        "audio_mode": "aac_192",
        "skip_bitrate_kbps": 6500.0,
    },
    "master_slim": {
        "encoder": "libx264",
        "max_short_edge": None,
        "max_fps": None,
        "crf": 18,
        "maxrate_mbps": 14.0,
        "speed_preset": "balanced",
        "audio_mode": "aac_256",
        "skip_bitrate_kbps": 15000.0,
    },
    "nvenc_fast": {
        "encoder": "h264_nvenc",
        "max_short_edge": 1080,
        "max_fps": None,
        "crf": 24,
        "maxrate_mbps": 5.0,
        "speed_preset": "quality",
        "audio_mode": "aac_192",
        "skip_bitrate_kbps": 6000.0,
    },
}

_PRESET_ALIASES: dict[str, str] = {
    "light-720p": "720p_light",
    "hd-1080p": "1080p_hd",
    "master-slim": "master_slim",
    "nvenc-fast": "nvenc_fast",
}

TERMINAL_COMPRESS_STATUSES = {"completed", "partial_failed", "cancelled"}
TERMINAL_DELIVER_STATUSES = {"completed", "completed_with_errors", "failed", "cancelled"}


class McpToolError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        hint: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.details = details


def normalize_preset_name(preset: str | None) -> str | None:
    if preset is None:
        return None
    cleaned = preset.strip().lower()
    if not cleaned:
        return None
    canonical = _PRESET_ALIASES.get(cleaned, cleaned)
    if canonical not in COMPRESS_PRESETS:
        allowed = ", ".join(sorted(COMPRESS_PRESETS))
        raise McpToolError(
            "INVALID_PRESET",
            f"未知压缩预设：{preset}",
            hint=f"可选预设：{allowed}。",
        )
    return canonical


def build_compress_options(
    preset: str | None = None,
    overrides: dict[str, Any] | None = None,
) -> CompressOptions:
    merged = CompressOptions().model_dump()
    canonical = normalize_preset_name(preset)
    if canonical:
        merged.update(COMPRESS_PRESETS[canonical])
    if overrides:
        for key, value in overrides.items():
            merged[key] = value
    try:
        return CompressOptions.model_validate(merged)
    except ValidationError as exc:
        raise McpToolError(
            "INVALID_COMPRESS_OPTIONS",
            f"视频压制参数校验失败：{exc}",
            hint="请检查 encoder、max_short_edge、max_fps、crf、output_mode 等字段取值范围。",
        ) from exc


def format_bytes_human(num_bytes: int | float | None) -> str:
    if num_bytes is None:
        return "0 B"
    val = float(num_bytes)
    sign = "-" if val < 0 else ""
    val = abs(val)
    if val >= 1024**3:
        return f"{sign}{val / (1024**3):.2f} GB"
    if val >= 1024**2:
        return f"{sign}{val / (1024**2):.1f} MB"
    if val >= 1024:
        return f"{sign}{val / 1024:.0f} KB"
    return f"{sign}{int(val)} B"


def ok_response(
    *,
    backend_mode: str,
    summary: str,
    data: Any,
    truncated: bool = False,
    total_items: int | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "ok": True,
        "backend_mode": backend_mode,
        "summary": summary,
        "data": data,
    }
    if total_items is not None:
        payload["truncated"] = truncated
        payload["total_items"] = total_items
    elif truncated:
        payload["truncated"] = True
    return payload


def _infer_error_code_and_hint(message: str, status_code: int | None = None) -> tuple[str, str | None]:
    lowered = message.lower()
    if "confirm_replace" in lowered or "安全原地替换必须先勾选确认" in message:
        return (
            "CONFIRM_REPLACE_REQUIRED",
            "原地替换会覆盖原视频文件，请先征得用户明确同意后，在 options 中传入 confirm_replace=true。",
        )
    if "ffmpeg" in lowered or "ffprobe" in lowered:
        return (
            "FFMPEG_UNAVAILABLE",
            "请确认系统已安装 FFmpeg/ffprobe 并加入 PATH，或先调用 dreamx_environment 检查可用编码器。",
        )
    if (
        "resolve" in lowered
        and ("not connected" in lowered or "无法连接" in message or "未连接到真实" in message or "没有打开工程" in message)
    ):
        return (
            "RESOLVE_NOT_CONNECTED",
            "请确认 DaVinci Resolve 已启动、已打开工程，且偏好设置中开启「本地外部脚本」，然后调用 dreamx_environment(refresh=true) 重试。",
        )
    if "busy" in lowered:
        return (
            "RESOLVE_BUSY",
            "当前有正在执行的渲染任务，请等待完成或先取消后再试。",
        )
    if status_code == 404:
        return ("NOT_FOUND", "请检查传入的 job_id / batch_id / profile_id / timeline_id 是否存在。")
    if status_code == 422:
        return ("VALIDATION_ERROR", "请核对入参格式与取值范围。")
    return ("OPERATION_FAILED", None)


def format_error(exc: Exception, *, backend_mode: str = "unknown") -> dict[str, Any]:
    if isinstance(exc, McpToolError):
        payload: dict[str, Any] = {
            "ok": False,
            "backend_mode": backend_mode,
            "error_code": exc.code,
            "message": exc.message,
        }
        if exc.hint:
            payload["hint"] = exc.hint
        if exc.details:
            payload["details"] = exc.details
        return payload

    if isinstance(exc, WarningAcknowledgementRequired):
        pf = jsonable_encoder(exc.preflight)
        return {
            "ok": False,
            "backend_mode": backend_mode,
            "error_code": "WARNING_ACKNOWLEDGEMENT_REQUIRED",
            "message": str(exc),
            "hint": "预检存在警告项。请先向用户展示这些警告，获得同意后把 warning_codes 传入 acknowledged_warning_codes 再调用 dreamx_deliver_start。",
            "details": {
                "warning_codes": pf.get("warning_codes", []),
                "warnings": pf.get("warnings", []),
            },
        }

    if isinstance(exc, StalePreflightError):
        return {
            "ok": False,
            "backend_mode": backend_mode,
            "error_code": "PREFLIGHT_STALE",
            "message": str(exc),
            "hint": "预检结果已过期或时间线状态已变化，请重新调用 dreamx_deliver_preflight。",
        }

    if isinstance(exc, ValidationError):
        return {
            "ok": False,
            "backend_mode": backend_mode,
            "error_code": "VALIDATION_ERROR",
            "message": str(exc),
            "hint": "请检查工具参数类型与必填字段。",
        }

    if isinstance(exc, HTTPException):
        detail = str(exc.detail)
        code, hint = _infer_error_code_and_hint(detail, exc.status_code)
        res: dict[str, Any] = {
            "ok": False,
            "backend_mode": backend_mode,
            "error_code": code,
            "message": detail,
        }
        if hint:
            res["hint"] = hint
        return res

    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        body: Any = None
        try:
            body = exc.response.json()
        except Exception:
            body = None
        if isinstance(body, dict):
            code_raw = str(body.get("code") or "")
            detail = str(body.get("detail") or exc)
            if code_raw == "warning_acknowledgement_required":
                pf = body.get("preflight") or {}
                return {
                    "ok": False,
                    "backend_mode": backend_mode,
                    "error_code": "WARNING_ACKNOWLEDGEMENT_REQUIRED",
                    "message": detail,
                    "hint": "预检存在警告项。请先向用户确认，再把 warning_codes 传入 acknowledged_warning_codes。",
                    "details": {
                        "warning_codes": pf.get("warning_codes", []),
                        "warnings": pf.get("warnings", []),
                    },
                }
            if code_raw == "preflight_stale":
                return {
                    "ok": False,
                    "backend_mode": backend_mode,
                    "error_code": "PREFLIGHT_STALE",
                    "message": detail,
                    "hint": "请重新调用 dreamx_deliver_preflight 获取最新 preflight_id。",
                }
            code, hint = _infer_error_code_and_hint(detail, status)
            res = {
                "ok": False,
                "backend_mode": backend_mode,
                "error_code": code,
                "message": detail,
            }
            if hint:
                res["hint"] = hint
            return res
        code, hint = _infer_error_code_and_hint(str(exc), status)
        res = {
            "ok": False,
            "backend_mode": backend_mode,
            "error_code": code,
            "message": str(exc),
        }
        if hint:
            res["hint"] = hint
        return res

    if isinstance(exc, KeyError):
        return {
            "ok": False,
            "backend_mode": backend_mode,
            "error_code": "NOT_FOUND",
            "message": f"未找到指定资源：{exc.args[0] if exc.args else exc}",
            "hint": "请核对传入的 ID 是否正确。",
        }

    message = str(exc)
    code, hint = _infer_error_code_and_hint(message)
    res = {
        "ok": False,
        "backend_mode": backend_mode,
        "error_code": code,
        "message": message,
    }
    if hint:
        res["hint"] = hint
    return res


class BackendRouter:
    """Routes MCP calls to a live desktop FastAPI backend when available,
    otherwise falls back to an in-process standalone ApiState.
    """

    def __init__(
        self,
        *,
        explicit_url: str | None = None,
        registry_path: Path | None = None,
        probe_timeout: float = 1.5,
        request_timeout: float = 180.0,
        standalone_state_factory: Callable[[], Any] | None = None,
    ) -> None:
        self._explicit_url = explicit_url
        self._registry_path = registry_path
        self._probe_timeout = probe_timeout
        self._request_timeout = request_timeout
        self._standalone_state_factory = standalone_state_factory
        self._state_lock = threading.RLock()
        self._standalone_state: Any | None = None
        self._local_compress_jobs: set[str] = set()
        self._local_deliver_batches: set[str] = set()
        self._local_preflights: set[str] = set()

    def _get_explicit_url(self) -> str | None:
        raw = self._explicit_url
        if raw is None:
            raw = os.environ.get("DREAMX_BACKEND_URL", "")
        cleaned = (raw or "").strip().rstrip("/")
        return cleaned or None

    def resolve_proxy_url(self) -> str | None:
        explicit = self._get_explicit_url()
        if explicit:
            return explicit

        record = read_runtime(self._registry_path)
        if record is None:
            return None

        try:
            with httpx.Client(timeout=self._probe_timeout, trust_env=False) as client:
                resp = client.get(f"{record.url}/api/maintenance/status")
                if resp.status_code == 200:
                    data = resp.json()
                    if isinstance(data, dict) and data.get("instance_id") == record.instance_id:
                        return record.url
        except Exception:
            return None
        return None

    def _get_standalone_state(self) -> Any:
        with self._state_lock:
            if self._standalone_state is None:
                if self._standalone_state_factory is not None:
                    self._standalone_state = self._standalone_state_factory()
                else:
                    from . import api as api_module

                    self._standalone_state = api_module.state
            return self._standalone_state

    def _http_request(
        self,
        base_url: str,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any | None = None,
    ) -> Any:
        with httpx.Client(base_url=base_url, timeout=self._request_timeout, trust_env=False) as client:
            resp = client.request(method, path, params=params, json=json_body)
            resp.raise_for_status()
            return resp.json()

    # ── System & Environment ─────────────────────────────────────────
    def get_environment(self, *, refresh: bool = False) -> tuple[str, dict[str, Any]]:
        proxy_url = self.resolve_proxy_url()
        if proxy_url:
            if refresh:
                self._http_request(proxy_url, "POST", "/api/initialization/refresh")
            env_data = self._http_request(proxy_url, "GET", "/api/system/environment")
            caps = self._http_request(proxy_url, "GET", "/api/compress/capabilities")
            env_data["compress_capabilities"] = caps
            env_data["backend_url"] = proxy_url
            return "proxy", env_data

        from . import api as api_module

        st = self._get_standalone_state()
        if refresh:
            st.refresh_bridge()
        env_data = api_module._build_environment_snapshot(st)
        env_data["compress_capabilities"] = detect_ffmpeg_capabilities()
        return "standalone", env_data

    # ── SetCamera ────────────────────────────────────────────────────
    def camera_operation(self, req: CameraRequest, *, apply: bool) -> tuple[str, dict[str, Any]]:
        proxy_url = self.resolve_proxy_url()
        if proxy_url:
            endpoint = "/api/camera/apply" if apply else "/api/camera/preview"
            data = self._http_request(proxy_url, "POST", endpoint, json_body=req.model_dump())
            return "proxy", data

        st = self._get_standalone_state()
        with st.operation_lock:
            result = run_camera_operation(st.jobs.bridge, req, apply=apply)
        return "standalone", jsonable_encoder(result)

    # ── Video Compress ───────────────────────────────────────────────
    def compress_capabilities(self) -> tuple[str, dict[str, Any]]:
        proxy_url = self.resolve_proxy_url()
        if proxy_url:
            return "proxy", self._http_request(proxy_url, "GET", "/api/compress/capabilities")
        return "standalone", detect_ffmpeg_capabilities()

    def compress_scan(self, paths: list[str], *, recursive: bool = True) -> tuple[str, dict[str, Any]]:
        proxy_url = self.resolve_proxy_url()
        if proxy_url:
            data = self._http_request(
                proxy_url,
                "POST",
                "/api/compress/scan",
                json_body={"paths": paths, "recursive": recursive},
            )
            return "proxy", data
        return "standalone", scan_media_paths(paths, recursive=recursive)

    def compress_start(self, req: CompressJobCreateRequest) -> tuple[str, dict[str, Any]]:
        proxy_url = self.resolve_proxy_url()
        if proxy_url:
            data = self._http_request(
                proxy_url,
                "POST",
                "/api/compress/jobs",
                json_body=req.model_dump(),
            )
            return "proxy", data

        st = self._get_standalone_state()
        data = st.compress.start_job(req)
        self._local_compress_jobs.add(str(data.get("job_id") or ""))
        return "standalone", data

    def compress_get_job(self, job_id: str) -> tuple[str, dict[str, Any]]:
        if job_id in self._local_compress_jobs and self._standalone_state is not None:
            return "standalone", self._standalone_state.compress.get_job(job_id)

        proxy_url = self.resolve_proxy_url()
        if proxy_url:
            try:
                return "proxy", self._http_request(proxy_url, "GET", f"/api/compress/jobs/{job_id}")
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404 and self._standalone_state is not None:
                    return "standalone", self._standalone_state.compress.get_job(job_id)
                raise

        st = self._get_standalone_state()
        return "standalone", st.compress.get_job(job_id)

    def compress_cancel_job(self, job_id: str) -> tuple[str, dict[str, Any]]:
        if job_id in self._local_compress_jobs and self._standalone_state is not None:
            return "standalone", self._standalone_state.compress.cancel_job(job_id)

        proxy_url = self.resolve_proxy_url()
        if proxy_url:
            try:
                return "proxy", self._http_request(proxy_url, "POST", f"/api/compress/jobs/{job_id}/cancel")
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404 and self._standalone_state is not None:
                    return "standalone", self._standalone_state.compress.cancel_job(job_id)
                raise

        st = self._get_standalone_state()
        return "standalone", st.compress.cancel_job(job_id)

    # ── Deliver ──────────────────────────────────────────────────────
    def deliver_timelines(
        self,
        *,
        include_internal: bool = False,
        authoritative: bool = False,
    ) -> tuple[str, dict[str, Any]]:
        proxy_url = self.resolve_proxy_url()
        if proxy_url:
            data = self._http_request(
                proxy_url,
                "GET",
                "/api/timelines",
                params={"include_internal": include_internal, "authoritative": authoritative},
            )
            return "proxy", data

        st = self._get_standalone_state()
        with st.operation_lock:
            result = st.timelines.list(include_internal=include_internal, authoritative=authoritative)
        return "standalone", jsonable_encoder(result)

    def deliver_profiles(self) -> tuple[str, list[dict[str, Any]]]:
        proxy_url = self.resolve_proxy_url()
        if proxy_url:
            return "proxy", self._http_request(proxy_url, "GET", "/api/delivery-profiles")

        st = self._get_standalone_state()
        return "standalone", jsonable_encoder(st.profiles.list())

    def deliver_render_presets(self) -> tuple[str, dict[str, Any]]:
        proxy_url = self.resolve_proxy_url()
        if proxy_url:
            return "proxy", self._http_request(proxy_url, "GET", "/api/render-presets")

        st = self._get_standalone_state()
        return "standalone", jsonable_encoder(st.jobs.render_preset_catalog())

    def deliver_apply_audio_roles(
        self,
        req: ApplyAudioRoleMappingsRequest,
    ) -> tuple[str, list[dict[str, Any]]]:
        proxy_url = self.resolve_proxy_url()
        if proxy_url:
            data = self._http_request(
                proxy_url,
                "POST",
                "/api/audio-role-mappings/apply",
                json_body=req.model_dump(mode="json"),
            )
            return "proxy", data

        from . import api as api_module

        st = self._get_standalone_state()
        updated = api_module._apply_audio_role_mappings(req.project_id, req.applications, api_state=st)
        return "standalone", jsonable_encoder(updated)

    def deliver_preflight(self, req: BatchPreflightRequest) -> tuple[str, dict[str, Any]]:
        proxy_url = self.resolve_proxy_url()
        if proxy_url:
            data = self._http_request(
                proxy_url,
                "POST",
                "/api/batches/preflight",
                json_body=req.model_dump(mode="json"),
            )
            return "proxy", data

        st = self._get_standalone_state()
        result = st.batches.preflight(req)
        encoded = jsonable_encoder(result)
        self._local_preflights.add(str(encoded.get("preflight_id") or ""))
        return "standalone", encoded

    def deliver_start_batch(self, req: BatchCreateRequest) -> tuple[str, dict[str, Any]]:
        if req.preflight_id in self._local_preflights and self._standalone_state is not None:
            result = self._standalone_state.batches.create(req)
            encoded = jsonable_encoder(result)
            self._local_deliver_batches.add(str(encoded.get("id") or ""))
            return "standalone", encoded

        proxy_url = self.resolve_proxy_url()
        if proxy_url:
            data = self._http_request(
                proxy_url,
                "POST",
                "/api/batches",
                json_body=req.model_dump(mode="json"),
            )
            return "proxy", data

        st = self._get_standalone_state()
        result = st.batches.create(req)
        encoded = jsonable_encoder(result)
        self._local_deliver_batches.add(str(encoded.get("id") or ""))
        return "standalone", encoded

    def deliver_list_batches(self) -> tuple[str, list[dict[str, Any]]]:
        proxy_url = self.resolve_proxy_url()
        if proxy_url:
            return "proxy", self._http_request(proxy_url, "GET", "/api/batches")

        st = self._get_standalone_state()
        return "standalone", jsonable_encoder(st.batches.list())

    def deliver_get_batch(self, batch_id: str) -> tuple[str, dict[str, Any]]:
        if batch_id in self._local_deliver_batches and self._standalone_state is not None:
            batch = self._standalone_state.batches.get(batch_id)
            if batch is None:
                raise KeyError(batch_id)
            return "standalone", jsonable_encoder(batch)

        proxy_url = self.resolve_proxy_url()
        if proxy_url:
            try:
                return "proxy", self._http_request(proxy_url, "GET", f"/api/batches/{batch_id}")
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 404 and self._standalone_state is not None:
                    batch = self._standalone_state.batches.get(batch_id)
                    if batch is not None:
                        return "standalone", jsonable_encoder(batch)
                raise

        st = self._get_standalone_state()
        batch = st.batches.get(batch_id)
        if batch is None:
            raise KeyError(batch_id)
        return "standalone", jsonable_encoder(batch)

    def deliver_batch_events(
        self,
        batch_id: str,
        *,
        after_seq: int = 0,
        limit: int = 200,
    ) -> tuple[str, list[dict[str, Any]]]:
        if batch_id in self._local_deliver_batches and self._standalone_state is not None:
            return "standalone", jsonable_encoder(
                self._standalone_state.batches.events(batch_id, after_seq=after_seq, limit=limit)
            )

        proxy_url = self.resolve_proxy_url()
        if proxy_url:
            return "proxy", self._http_request(
                proxy_url,
                "GET",
                f"/api/batches/{batch_id}/events",
                params={"after_seq": after_seq, "limit": limit},
            )

        st = self._get_standalone_state()
        return "standalone", jsonable_encoder(st.batches.events(batch_id, after_seq=after_seq, limit=limit))

    def deliver_cancel_batch(self, batch_id: str) -> tuple[str, dict[str, Any]]:
        if batch_id in self._local_deliver_batches and self._standalone_state is not None:
            return "standalone", jsonable_encoder(self._standalone_state.batches.cancel(batch_id))

        proxy_url = self.resolve_proxy_url()
        if proxy_url:
            return "proxy", self._http_request(proxy_url, "POST", f"/api/batches/{batch_id}/cancel")

        st = self._get_standalone_state()
        return "standalone", jsonable_encoder(st.batches.cancel(batch_id))

    def deliver_retry_failed(
        self,
        batch_id: str,
        req: BatchRetryFailedRequest,
    ) -> tuple[str, dict[str, Any]]:
        if batch_id in self._local_deliver_batches and self._standalone_state is not None:
            result = self._standalone_state.batches.retry_failed(batch_id, req)
            encoded = jsonable_encoder(result)
            self._local_deliver_batches.add(str(encoded.get("id") or ""))
            return "standalone", encoded

        proxy_url = self.resolve_proxy_url()
        if proxy_url:
            return "proxy", self._http_request(
                proxy_url,
                "POST",
                f"/api/batches/{batch_id}/retry-failed",
                json_body=req.model_dump(mode="json"),
            )

        st = self._get_standalone_state()
        result = st.batches.retry_failed(batch_id, req)
        encoded = jsonable_encoder(result)
        self._local_deliver_batches.add(str(encoded.get("id") or ""))
        return "standalone", encoded


def poll_until_terminal(
    fetch_fn: Callable[[], tuple[str, dict[str, Any]]],
    *,
    terminal_statuses: set[str],
    wait_seconds: int,
    poll_interval: float = 0.5,
) -> tuple[str, dict[str, Any]]:
    clamped = max(0, min(30, int(wait_seconds or 0)))
    mode, snapshot = fetch_fn()
    if clamped <= 0 or snapshot.get("status") in terminal_statuses:
        return mode, snapshot

    deadline = time.monotonic() + clamped
    while time.monotonic() < deadline:
        time.sleep(min(poll_interval, max(0.05, deadline - time.monotonic())))
        mode, snapshot = fetch_fn()
        if snapshot.get("status") in terminal_statuses:
            break
    return mode, snapshot


def resolve_deliver_profile_defaults(
    router: BackendRouter,
    *,
    profile_id: str | None,
    directories: dict[str, str] | None,
    render_presets: dict[str, str] | None,
    delivery_entries: list[dict[str, Any]] | None,
) -> tuple[dict[str, str], dict[str, str], list[dict[str, Any]], str | None]:
    """Resolve directories, render presets, and delivery entries from an optional profile."""
    selected_profile: dict[str, Any] | None = None
    if profile_id or directories is None:
        _, profiles = router.deliver_profiles()
        if profile_id:
            needle = profile_id.strip().casefold()
            for prof in profiles:
                if str(prof.get("id", "")).casefold() == needle or str(prof.get("name", "")).casefold() == needle:
                    selected_profile = prof
                    break
            if selected_profile is None:
                available = [f"{p.get('id')} ({p.get('name')})" for p in profiles]
                raise McpToolError(
                    "PROFILE_NOT_FOUND",
                    f"未找到交付配置：{profile_id}",
                    hint=f"可用配置：{', '.join(available) or '无'}。可先调用 dreamx_deliver_inspect 查看。",
                )
        elif profiles:
            selected_profile = next((p for p in profiles if p.get("built_in")), profiles[0])

    resolved_dirs = dict(selected_profile.get("directories") or {}) if selected_profile else {}
    if directories:
        resolved_dirs.update(directories)
    if not resolved_dirs:
        raise McpToolError(
            "DIRECTORIES_REQUIRED",
            "未提供输出目录，且未找到可用的默认交付配置。",
            hint="请传入 profile_id 或显式提供 directories 映射。",
        )

    resolved_presets: dict[str, str] = {
        str(k): str(v) for k, v in default_render_presets().items()
    }
    if selected_profile and isinstance(selected_profile.get("render_presets"), dict):
        resolved_presets.update({str(k): str(v) for k, v in selected_profile["render_presets"].items()})
    if render_presets:
        resolved_presets.update({str(k): str(v) for k, v in render_presets.items()})

    resolved_entries = (
        list(delivery_entries)
        if delivery_entries is not None
        else list(selected_profile.get("entries") or []) if selected_profile else []
    )
    return resolved_dirs, resolved_presets, resolved_entries, (
        str(selected_profile.get("id")) if selected_profile else None
    )


def generate_client_request_id() -> str:
    return f"mcp-{uuid.uuid4().hex[:12]}"


def slice_prioritized_items(
    items: list[dict[str, Any]],
    *,
    max_items: int,
    priority_fn: Callable[[dict[str, Any]], Any],
) -> tuple[list[dict[str, Any]], bool]:
    cap = max(1, min(500, int(max_items or 50)))
    if len(items) <= cap:
        return items, False
    ordered = sorted(items, key=priority_fn)
    return ordered[:cap], True


def build_compress_job_items(
    scan_items: list[dict[str, Any]],
    *,
    force_compress: bool = False,
) -> list[CompressJobItemRequest]:
    return [
        CompressJobItemRequest(
            path=str(item["path"]),
            root_dir=str(item.get("root_dir") or ""),
            relative_path=str(item.get("relative_path") or ""),
            force_compress=force_compress,
        )
        for item in scan_items
    ]


def compute_compress_plan_rows(
    scan_items: list[dict[str, Any]],
    options: CompressOptions,
    *,
    force_compress: bool = False,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for raw in scan_items:
        meta = MediaItemMeta.model_validate(raw)
        plan = resolve_effective_plan(meta, options, force_compress=force_compress)
        rows.append(
            {
                "path": meta.path,
                "file_name": meta.file_name,
                "relative_path": meta.relative_path,
                "size_bytes": meta.size_bytes,
                "source_spec": f"{meta.width}×{meta.height} · {meta.fps}fps · {meta.video_codec} · {meta.total_bitrate_kbps / 1000:.2f} Mbps",
                "duration_sec": meta.duration_sec,
                "action": plan.action,
                "target_spec": f"{plan.target_width}×{plan.target_height} · {plan.target_fps}fps",
                "will_scale": plan.will_scale,
                "will_change_fps": plan.will_change_fps,
                "clamped_resolution": plan.clamped_resolution,
                "clamped_fps": plan.clamped_fps,
                "skip_reason": plan.skip_reason,
                "warnings": plan.warnings,
            }
        )
    return rows

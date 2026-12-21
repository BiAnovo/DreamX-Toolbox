from __future__ import annotations

import copy
import time
from collections.abc import Callable
from typing import Any


SUCCESS_STATUSES = {
    "complete",
    "completed",
    "success",
    "succeeded",
    "完成",
    "已完成",
    "成功",
}
FAILURE_STATUSES = {
    "cancelled",
    "canceled",
    "failed",
    "error",
    "取消",
    "已取消",
    "中止",
    "已中止",
    "失败",
    "錯誤",
    "失敗",
}


class RenderContractError(RuntimeError):
    pass


class RenderWaitError(RenderContractError):
    def __init__(self, message: str, status_result: dict[str, Any]):
        super().__init__(message)
        self.status_result = status_result


def require_bool(value: Any, label: str) -> bool:
    if not isinstance(value, bool):
        raise RenderContractError(f"{label} 返回值不是布尔值: {value!r}")
    return value


def render_job_id(job: dict[str, Any]) -> str:
    for key in ("JobId", "JobID", "jobId", "Id", "id"):
        value = job.get(key)
        if isinstance(value, str) and value:
            return value
    raise RenderContractError(f"渲染队列项缺少字符串唯一 ID: {job!r}")


def validate_render_jobs(value: Any) -> list[dict[str, Any]]:
    jobs = [] if value is None else value
    if not isinstance(jobs, list) or any(not isinstance(job, dict) for job in jobs):
        raise RenderContractError(f"GetRenderJobList 返回值无效: {jobs!r}")
    ids = [render_job_id(job) for job in jobs]
    if len(ids) != len(set(ids)):
        raise RenderContractError("渲染队列 job ID 不唯一")
    return jobs


def render_job_snapshot(jobs: list[dict[str, Any]]) -> tuple[tuple[str, dict[str, Any]], ...]:
    """Copy the complete ordered queue so field and ordering changes are detectable."""
    return tuple((render_job_id(job), copy.deepcopy(job)) for job in jobs)


def wait_for_render(
    get_status: Callable[[str], Any],
    is_rendering: Callable[[], Any],
    job_id: str,
    timeout: float,
    poll_interval: float,
    progress: Callable[[float], None] | None = None,
) -> dict[str, Any]:
    if timeout < 0 or poll_interval <= 0:
        raise RenderContractError("timeout 必须大于等于 0，poll_interval 必须大于 0")
    deadline = time.monotonic() + timeout
    samples: list[dict[str, Any]] = []
    while True:
        status = get_status(job_id)
        if not isinstance(status, dict):
            raise RenderContractError(f"GetRenderJobStatus 返回值不是字典: {status!r}")
        status_text = str(status.get("JobStatus") or "").strip()
        if not status_text:
            raise RenderContractError(f"渲染状态缺少 JobStatus: {status!r}")
        completion = status.get("CompletionPercentage")
        sample = {
            "status": status_text,
            "completion_percentage": completion,
        }
        if not samples or sample != samples[-1]:
            samples.append(sample)
        normalized = status_text.casefold()
        result = {"final": status, "samples": samples}
        if normalized in FAILURE_STATUSES:
            raise RenderWaitError(f"Resolve 渲染失败: {status!r}", result)

        completion_value = None
        if not isinstance(completion, bool):
            try:
                candidate = float(completion)
            except (TypeError, ValueError, OverflowError):
                pass
            else:
                if 0.0 <= candidate <= 100.0:
                    completion_value = candidate / 100.0
        if progress is not None and completion_value is not None:
            progress(completion_value)

        if normalized in SUCCESS_STATUSES:
            if not require_bool(is_rendering(), "IsRenderingInProgress"):
                result["completion_evidence"] = "known_terminal_status_and_rendering_stopped"
                return result
        elif completion_value == 1.0 and not require_bool(
            is_rendering(), "IsRenderingInProgress"
        ):
            result["completion_evidence"] = "100_percent_and_rendering_stopped"
            return result

        if time.monotonic() >= deadline:
            raise RenderWaitError(
                f"Resolve 渲染超过 {timeout:g} 秒，最后状态: {status!r}",
                result,
            )
        time.sleep(poll_interval)

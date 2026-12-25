from __future__ import annotations

import logging
import sys
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from .camera_service import CameraRequest
from .compress_service import CompressJobCreateRequest
from .mcp_bridge import (
    COMPRESS_PRESETS,
    TERMINAL_COMPRESS_STATUSES,
    TERMINAL_DELIVER_STATUSES,
    BackendRouter,
    McpToolError,
    build_compress_job_items,
    build_compress_options,
    compute_compress_plan_rows,
    format_bytes_human,
    format_error,
    generate_client_request_id,
    ok_response,
    poll_until_terminal,
    resolve_deliver_profile_defaults,
    slice_prioritized_items,
)
from .models import (
    ApplyAudioRoleMappingsRequest,
    BatchCreateRequest,
    BatchPreflightRequest,
    BatchRetryFailedRequest,
    OutputConflict,
)

READ_ONLY_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)
WRITE_IDEMPOTENT_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)
WRITE_ACTION_ANNOTATIONS = ToolAnnotations(
    readOnlyHint=False,
    destructiveHint=True,
    idempotentHint=False,
    openWorldHint=False,
)

SERVER_INSTRUCTIONS = (
    "DreamX Toolbox 本地影视后期 MCP 工具集，覆盖环境诊断、DaVinci Resolve 摄像机编号（SetCamera）、"
    "FFmpeg 批量视频压制（Compress，严格遵守只降不升铁律）以及 DaVinci Resolve 多版本交付（Deliver）。"
    "安全准则："
    "1) SetCamera 写入前务必先调用 dreamx_camera_preview 向用户展示命中分布；"
    "2) Compress 批量压制前建议先调用 dreamx_compress_plan 预览目标规格与跳过项；"
    "   使用 output_mode='replace' 原地替换前必须获得用户明确同意并传 confirm_replace=true；"
    "3) Deliver 发起渲染前必须先调用 dreamx_deliver_preflight，存在 warning_codes 时需向用户确认后再传入 acknowledged_warning_codes。"
)


def create_mcp_server(router: BackendRouter | None = None) -> FastMCP:
    active_router = router or BackendRouter()
    mcp = FastMCP(
        name="dreamx-toolbox",
        instructions=SERVER_INSTRUCTIONS,
        log_level="WARNING",
    )

    # ── 1. System & Environment ──────────────────────────────────────
    @mcp.tool(
        name="dreamx_environment",
        description=(
            "检查 DreamX Toolbox 运行环境：后端连接模式（proxy 挂载桌面端 / standalone 独立模式）、"
            "DaVinci Resolve 连接状态与当前工程、Python 版本、FFmpeg/ffprobe 及可用视频编码器（含 NVENC）。"
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def dreamx_environment(refresh: bool = False) -> dict[str, Any]:
        mode = "unknown"
        try:
            mode, env_data = active_router.get_environment(refresh=refresh)
            resolve_state = (
                f"已连接 Resolve {env_data.get('resolve_version') or ''}（工程：{env_data.get('resolve_project') or '无'}）"
                if env_data.get("resolve_connected")
                else "未连接 DaVinci Resolve"
            )
            caps = env_data.get("compress_capabilities") or {}
            encoders = ", ".join(caps.get("available_encoders") or []) or "无"
            summary = f"[{mode}] {resolve_state}；FFmpeg 可用编码器：{encoders}。"
            return ok_response(backend_mode=mode, summary=summary, data=env_data)
        except Exception as exc:
            return format_error(exc, backend_mode=mode)

    # ── 2. SetCamera Preview & Apply ─────────────────────────────────
    @mcp.tool(
        name="dreamx_camera_preview",
        description=(
            "只读预览 DaVinci Resolve 媒体池素材的摄像机编号提取结果（不会修改工程）。"
            "返回机位分布统计与抽样明细；写入前请务必先调用此工具确认命中情况。"
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def dreamx_camera_preview(
        scope: Literal["root", "current"] = "root",
        pattern: str = r"^(?P<camera>[A-Za-z])\d{3}",
        target_property: str = "Camera #",
        dedupe_by_path: bool = True,
        status_filter: list[str] | None = None,
        max_items: int = 50,
    ) -> dict[str, Any]:
        mode = "unknown"
        try:
            req = CameraRequest(
                scope=scope,
                pattern=pattern,
                target_property=target_property,
                dedupe_by_path=dedupe_by_path,
                save_project=False,
            )
            mode, result = active_router.camera_operation(req, apply=False)
            items = list(result.get("items") or [])
            if status_filter:
                allowed = set(status_filter)
                items = [item for item in items if item.get("status") in allowed]
            total_items = len(items)
            priority_map = {
                "failed": 0,
                "will_change": 1,
                "unmatched": 2,
                "unchanged": 3,
                "duplicate": 4,
                "audio_skipped": 5,
            }
            sliced, truncated = slice_prioritized_items(
                items,
                max_items=max_items,
                priority_fn=lambda item: priority_map.get(str(item.get("status")), 9),
            )
            result["items"] = sliced
            summary = (
                f"工程「{result.get('project')}」扫描 {result.get('total_scanned', 0)} 条素材："
                f"待写入 {result.get('will_change', 0)}，已一致 {result.get('unchanged', 0)}，"
                f"未匹配 {result.get('unmatched', 0)}，机位分布 {result.get('camera_distribution', {})}。"
            )
            return ok_response(
                backend_mode=mode,
                summary=summary,
                data=result,
                truncated=truncated,
                total_items=total_items,
            )
        except Exception as exc:
            return format_error(exc, backend_mode=mode)

    @mcp.tool(
        name="dreamx_camera_apply",
        description=(
            "将正则提取的机位号批量写入 DaVinci Resolve 媒体池元数据（默认写入 Camera # 字段）并可选保存工程。"
            "调用前应先执行 dreamx_camera_preview 确认规则命中无误。"
        ),
        annotations=WRITE_IDEMPOTENT_ANNOTATIONS,
    )
    def dreamx_camera_apply(
        scope: Literal["root", "current"] = "root",
        pattern: str = r"^(?P<camera>[A-Za-z])\d{3}",
        target_property: str = "Camera #",
        dedupe_by_path: bool = True,
        save_project: bool = True,
        max_items: int = 50,
    ) -> dict[str, Any]:
        mode = "unknown"
        try:
            req = CameraRequest(
                scope=scope,
                pattern=pattern,
                target_property=target_property,
                dedupe_by_path=dedupe_by_path,
                save_project=save_project,
            )
            mode, result = active_router.camera_operation(req, apply=True)
            items = list(result.get("items") or [])
            total_items = len(items)
            priority_map = {"failed": 0, "changed": 1, "unmatched": 2, "unchanged": 3}
            sliced, truncated = slice_prioritized_items(
                items,
                max_items=max_items,
                priority_fn=lambda item: priority_map.get(str(item.get("status")), 9),
            )
            result["items"] = sliced
            saved_text = "已保存工程" if result.get("saved") else "未保存工程"
            summary = (
                f"工程「{result.get('project')}」机位写入完成：成功写入 {result.get('will_change', 0)}，"
                f"失败 {result.get('failed', 0)}，未匹配 {result.get('unmatched', 0)}（{saved_text}）。"
            )
            return ok_response(
                backend_mode=mode,
                summary=summary,
                data=result,
                truncated=truncated,
                total_items=total_items,
            )
        except Exception as exc:
            return format_error(exc, backend_mode=mode)

    # ── 3. Video Compress (Plan / Start / Status / Cancel) ───────────
    @mcp.tool(
        name="dreamx_compress_plan",
        description=(
            "只读扫描视频文件或文件夹并计算每条素材的有效压制方案（严格遵守只降不升：绝不超分、绝不升帧）。"
            "支持 preset 快捷预设（720p_light / 1080p_hd / master_slim / nvenc_fast）和 options 局部覆盖。"
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def dreamx_compress_plan(
        paths: list[str],
        recursive: bool = True,
        preset: Literal["720p_light", "1080p_hd", "master_slim", "nvenc_fast"] | None = None,
        options: dict[str, Any] | None = None,
        force_compress: bool = False,
        max_items: int = 50,
    ) -> dict[str, Any]:
        mode = "unknown"
        try:
            if not paths:
                raise McpToolError("PATHS_REQUIRED", "paths 不能为空，请至少提供一个视频文件或目录路径。")
            resolved_opts = build_compress_options(preset, options)
            mode, scan_data = active_router.compress_scan(paths, recursive=recursive)
            _, caps = active_router.compress_capabilities()

            scan_items = list(scan_data.get("items") or [])
            rows = compute_compress_plan_rows(scan_items, resolved_opts, force_compress=force_compress)
            total_items = len(rows)
            will_compress = sum(1 for row in rows if row["action"] == "compress")
            will_skip = sum(1 for row in rows if row["action"] == "skip")
            all_warnings = [w for row in rows for w in row.get("warnings") or []]
            total_bytes = int(scan_data.get("total_size_bytes") or 0)

            sliced, truncated = slice_prioritized_items(
                rows,
                max_items=max_items,
                priority_fn=lambda row: (0 if row.get("warnings") else 1, 0 if row["action"] == "compress" else 1),
            )
            data = {
                "preset": preset,
                "effective_options": resolved_opts.model_dump(),
                "available_encoders": caps.get("available_encoders", []),
                "encoder_supported": resolved_opts.encoder in set(caps.get("available_encoders") or []),
                "stats": {
                    "total_files": total_items,
                    "will_compress": will_compress,
                    "will_skip": will_skip,
                    "total_source_bytes": total_bytes,
                    "total_source_human": format_bytes_human(total_bytes),
                    "warning_count": len(all_warnings),
                    "scan_error_count": len(scan_data.get("errors") or []),
                },
                "items": sliced,
                "scan_errors": scan_data.get("errors") or [],
            }
            summary = (
                f"共扫描 {total_items} 条视频（{format_bytes_human(total_bytes)}）："
                f"待压制 {will_compress} 条，已达标跳过 {will_skip} 条"
                f"{f'，告警 {len(all_warnings)} 条' if all_warnings else ''}。"
            )
            return ok_response(
                backend_mode=mode,
                summary=summary,
                data=data,
                truncated=truncated,
                total_items=total_items,
            )
        except Exception as exc:
            return format_error(exc, backend_mode=mode)

    @mcp.tool(
        name="dreamx_compress_start",
        description=(
            "启动 FFmpeg 批量视频压制或单条试压（test_single=true）。"
            "当 output_mode='directory' 时必须提供 output_dir；"
            "当 output_mode='replace' 时必须征得用户明确同意并在 options 中设置 confirm_replace=true。"
            "可传 wait_seconds（0~30）等待短任务完成，长批量建议传 0 并用 dreamx_compress_status 追踪。"
        ),
        annotations=WRITE_ACTION_ANNOTATIONS,
    )
    def dreamx_compress_start(
        paths: list[str],
        recursive: bool = True,
        preset: Literal["720p_light", "1080p_hd", "master_slim", "nvenc_fast"] | None = None,
        options: dict[str, Any] | None = None,
        test_single: bool = False,
        force_compress: bool = False,
        wait_seconds: int = 0,
    ) -> dict[str, Any]:
        mode = "unknown"
        try:
            if not paths:
                raise McpToolError("PATHS_REQUIRED", "paths 不能为空，请提供要压制的视频文件或目录路径。")
            resolved_opts = build_compress_options(preset, options)
            if resolved_opts.output_mode == "directory" and not resolved_opts.output_dir.strip():
                raise McpToolError(
                    "OUTPUT_DIR_REQUIRED",
                    "output_mode='directory' 时必须提供 options.output_dir。",
                    hint="请传入目标输出目录，或改用 output_mode='sibling' 输出到原文件同级目录。",
                )
            if resolved_opts.output_mode == "replace" and not resolved_opts.confirm_replace:
                raise McpToolError(
                    "CONFIRM_REPLACE_REQUIRED",
                    "安全原地替换必须在 options 中显式设置 confirm_replace=true。",
                    hint="原地替换会覆盖原视频文件（虽有临时文件校验与原子替换保护），请先获得用户明确确认后再开启。",
                )

            mode, scan_data = active_router.compress_scan(paths, recursive=recursive)
            scan_items = list(scan_data.get("items") or [])
            if not scan_items:
                raise McpToolError(
                    "NO_VIDEO_FILES_FOUND",
                    "指定路径下未找到可压制的视频文件。",
                    details={"scan_errors": scan_data.get("errors") or []},
                )

            req = CompressJobCreateRequest(
                items=build_compress_job_items(scan_items, force_compress=force_compress),
                options=resolved_opts,
                test_single=test_single,
            )
            mode, job = active_router.compress_start(req)
            job_id = str(job.get("job_id") or "")
            if wait_seconds > 0 and job_id:
                mode, job = poll_until_terminal(
                    lambda: active_router.compress_get_job(job_id),
                    terminal_statuses=TERMINAL_COMPRESS_STATUSES,
                    wait_seconds=wait_seconds,
                )
            scope_label = "单条试压" if test_single else f"共 {job.get('total', 0)} 条"
            summary = (
                f"压制任务 {job_id}（{scope_label}）"
                f"当前状态：{job.get('status')}，进度 {job.get('overall_progress_pct', 0)}%。"
            )
            return ok_response(backend_mode=mode, summary=summary, data=job)
        except Exception as exc:
            return format_error(exc, backend_mode=mode)

    @mcp.tool(
        name="dreamx_compress_status",
        description=(
            "查询视频压制任务进度、逐条状态、压缩前后体积与节省比例。"
            "支持 wait_seconds（0~30）短阻塞等待，任务结束自动提前返回。"
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def dreamx_compress_status(job_id: str, wait_seconds: int = 0) -> dict[str, Any]:
        mode = "unknown"
        try:
            mode, job = poll_until_terminal(
                lambda: active_router.compress_get_job(job_id),
                terminal_statuses=TERMINAL_COMPRESS_STATUSES,
                wait_seconds=wait_seconds,
            )
            saved_str = ""
            if job.get("before_bytes"):
                saved_str = (
                    f"，体积 {format_bytes_human(job.get('before_bytes'))} → "
                    f"{format_bytes_human(job.get('after_bytes'))}（节省 {job.get('saved_pct', 0)}%）"
                )
            summary = (
                f"压制任务 {job_id} 状态：{job.get('status')}（{job.get('overall_progress_pct', 0)}%），"
                f"完成 {job.get('completed', 0)} / 跳过 {job.get('skipped', 0)} / 失败 {job.get('failed', 0)}{saved_str}。"
            )
            return ok_response(backend_mode=mode, summary=summary, data=job)
        except Exception as exc:
            return format_error(exc, backend_mode=mode)

    @mcp.tool(
        name="dreamx_compress_cancel",
        description="立即中止正在运行的视频压制任务并清理临时文件。",
        annotations=WRITE_ACTION_ANNOTATIONS,
    )
    def dreamx_compress_cancel(job_id: str) -> dict[str, Any]:
        mode = "unknown"
        try:
            mode, job = active_router.compress_cancel_job(job_id)
            summary = f"已向压制任务 {job_id} 发送取消指令，当前状态：{job.get('status')}。"
            return ok_response(backend_mode=mode, summary=summary, data=job)
        except Exception as exc:
            return format_error(exc, backend_mode=mode)

    # ── 4. Multi-Version Deliver ─────────────────────────────────────
    @mcp.tool(
        name="dreamx_deliver_inspect",
        description=(
            "一次性获取 DaVinci Resolve 多版本交付上下文：当前工程时间线列表（含 project_id、fingerprint、"
            "音轨/字幕轨结构与合规状态）、已保存的交付配置（profiles）及可用渲染预设（render_presets）。"
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def dreamx_deliver_inspect(
        include_internal: bool = False,
        include_profiles: bool = True,
        include_presets: bool = True,
        suffix_filter: str | None = None,
    ) -> dict[str, Any]:
        mode = "unknown"
        try:
            mode, tl_data = active_router.deliver_timelines(include_internal=include_internal)
            timelines = list(tl_data.get("timelines") or [])
            if suffix_filter:
                timelines = [tl for tl in timelines if str(tl.get("name") or "").endswith(suffix_filter)]
                tl_data["timelines"] = timelines

            data: dict[str, Any] = {"inventory": tl_data}
            if include_profiles:
                _, profiles = active_router.deliver_profiles()
                data["profiles"] = profiles
            if include_presets:
                _, presets = active_router.deliver_render_presets()
                data["render_presets"] = presets

            if not tl_data.get("connected"):
                summary = "DaVinci Resolve 未连接，无法列出时间线。"
            else:
                compliant_count = sum(1 for tl in timelines if tl.get("compliant"))
                summary = (
                    f"工程「{tl_data.get('project')}」共 {len(timelines)} 条时间线"
                    f"（合规 {compliant_count} 条），已附带配置与渲染预设目录。"
                )
            return ok_response(backend_mode=mode, summary=summary, data=data)
        except Exception as exc:
            return format_error(exc, backend_mode=mode)

    @mcp.tool(
        name="dreamx_deliver_apply_audio_roles",
        description=(
            "按 DIA / BGM / RAW 轨道范围表达式（如 dia='A1~A5', bgm='A6~A8'）原子重命名 DaVinci Resolve "
            "源时间线音轨名称（失败时自动回滚并恢复导航状态）。会直接修改源时间线轨道名，请谨慎使用。"
        ),
        annotations=WRITE_ACTION_ANNOTATIONS,
    )
    def dreamx_deliver_apply_audio_roles(
        project_id: str,
        applications: list[dict[str, Any]],
    ) -> dict[str, Any]:
        mode = "unknown"
        try:
            req = ApplyAudioRoleMappingsRequest.model_validate(
                {"project_id": project_id, "applications": applications}
            )
            mode, updated = active_router.deliver_apply_audio_roles(req)
            summary = f"已成功更新 {len(updated)} 条时间线的音轨角色命名。"
            return ok_response(backend_mode=mode, summary=summary, data={"timelines": updated})
        except Exception as exc:
            return format_error(exc, backend_mode=mode)

    @mcp.tool(
        name="dreamx_deliver_preflight",
        description=(
            "多版本交付批导预检（只读）：校验时间线合规性、渲染预设与输出路径冲突，返回 preflight_id、"
            "预计输出文件列表、errors 与 warnings/warning_codes。"
            "支持传 profile_id 自动展开输出目录与渲染预设；省略 project_id/timeline_fingerprint 时自动读取当前工程。"
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def dreamx_deliver_preflight(
        items: list[dict[str, Any]],
        profile_id: str | None = None,
        directories: dict[str, str] | None = None,
        render_presets: dict[str, str] | None = None,
        delivery_entries: list[dict[str, Any]] | None = None,
        project_id: str | None = None,
        timeline_fingerprint: str | None = None,
        conflict: Literal["skip", "overwrite", "new_version"] = "skip",
    ) -> dict[str, Any]:
        mode = "unknown"
        try:
            if not items:
                raise McpToolError("ITEMS_REQUIRED", "items 不能为空，请至少指定一条要交付的时间线。")

            resolved_project_id = (project_id or "").strip()
            resolved_fingerprint = (timeline_fingerprint or "").strip()
            if not resolved_project_id or not resolved_fingerprint:
                mode, inv = active_router.deliver_timelines(include_internal=True)
                if not inv.get("connected") or not inv.get("project_id"):
                    raise McpToolError(
                        "RESOLVE_NOT_CONNECTED",
                        "当前未连接 DaVinci Resolve 或无法获取工程 ID。",
                        hint="请先调用 dreamx_environment 检查连接状态。",
                    )
                resolved_project_id = resolved_project_id or str(inv["project_id"])
                resolved_fingerprint = resolved_fingerprint or str(inv.get("fingerprint") or "")

            resolved_dirs, resolved_presets, resolved_entries, used_profile_id = resolve_deliver_profile_defaults(
                active_router,
                profile_id=profile_id,
                directories=directories,
                render_presets=render_presets,
                delivery_entries=delivery_entries,
            )

            req = BatchPreflightRequest.model_validate(
                {
                    "project_id": resolved_project_id,
                    "timeline_fingerprint": resolved_fingerprint,
                    "directories": resolved_dirs,
                    "render_presets": resolved_presets,
                    "delivery_entries": resolved_entries,
                    "items": items,
                    "conflict": OutputConflict(conflict),
                }
            )
            mode, result = active_router.deliver_preflight(req)
            if used_profile_id:
                result["used_profile_id"] = used_profile_id
            status_label = "通过" if result.get("ok") else "存在阻塞错误"
            summary = (
                f"批导预检{status_label}（preflight_id={result.get('preflight_id')}）："
                f"预计产出 {len(result.get('planned_outputs') or [])} 个文件，"
                f"错误 {len(result.get('errors') or [])}，警告 {len(result.get('warnings') or [])}。"
            )
            return ok_response(backend_mode=mode, summary=summary, data=result)
        except Exception as exc:
            return format_error(exc, backend_mode=mode)

    @mcp.tool(
        name="dreamx_deliver_start",
        description=(
            "基于有效 preflight_id 启动 DaVinci Resolve 多版本批量渲染任务。"
            "若预检返回了 warning_codes，必须先向用户确认并在 acknowledged_warning_codes 中传入全部告警码。"
        ),
        annotations=WRITE_ACTION_ANNOTATIONS,
    )
    def dreamx_deliver_start(
        preflight_id: str,
        acknowledged_warning_codes: list[str] | None = None,
        client_request_id: str | None = None,
    ) -> dict[str, Any]:
        mode = "unknown"
        try:
            req = BatchCreateRequest(
                preflight_id=preflight_id,
                client_request_id=(client_request_id or "").strip() or generate_client_request_id(),
                acknowledged_warning_codes=list(acknowledged_warning_codes or []),
            )
            mode, batch = active_router.deliver_start_batch(req)
            summary = (
                f"已启动批导任务 {batch.get('id')}（共 {len(batch.get('items') or [])} 条时间线），"
                f"当前状态：{batch.get('status')}。"
            )
            return ok_response(backend_mode=mode, summary=summary, data=batch)
        except Exception as exc:
            return format_error(exc, backend_mode=mode)

    @mcp.tool(
        name="dreamx_deliver_status",
        description=(
            "查询多版本交付批次进度、产物与事件日志；省略 batch_id 时列出历史批次摘要。"
            "传入 batch_id 时支持 wait_seconds（0~30）短阻塞等待。"
        ),
        annotations=READ_ONLY_ANNOTATIONS,
    )
    def dreamx_deliver_status(
        batch_id: str | None = None,
        wait_seconds: int = 0,
        include_events: bool = False,
        after_seq: int = 0,
        limit: int = 200,
    ) -> dict[str, Any]:
        mode = "unknown"
        try:
            if not batch_id:
                mode, batches = active_router.deliver_list_batches()
                summaries = [
                    {
                        "id": b.get("id"),
                        "status": b.get("status"),
                        "stage": b.get("stage"),
                        "progress": b.get("progress"),
                        "item_count": len(b.get("items") or []),
                        "created_at": b.get("created_at"),
                        "updated_at": b.get("updated_at"),
                        "error": b.get("error"),
                    }
                    for b in batches
                ]
                summary = f"共有 {len(summaries)} 条批导历史记录。"
                return ok_response(backend_mode=mode, summary=summary, data={"batches": summaries})

            mode, batch = poll_until_terminal(
                lambda: active_router.deliver_get_batch(batch_id),
                terminal_statuses=TERMINAL_DELIVER_STATUSES,
                wait_seconds=wait_seconds,
            )
            data: dict[str, Any] = {"batch": batch}
            if include_events:
                _, events = active_router.deliver_batch_events(batch_id, after_seq=after_seq, limit=limit)
                data["events"] = events
            pct = round(float(batch.get("progress") or 0.0) * 100.0, 1)
            summary = f"批导任务 {batch_id} 状态：{batch.get('status')}（{pct}%，阶段：{batch.get('stage')}）。"
            return ok_response(backend_mode=mode, summary=summary, data=data)
        except Exception as exc:
            return format_error(exc, backend_mode=mode)

    @mcp.tool(
        name="dreamx_deliver_control",
        description="控制多版本交付批次：action='cancel' 取消运行中的批次，或 action='retry_failed' 对失败条目发起断点重试。",
        annotations=WRITE_ACTION_ANNOTATIONS,
    )
    def dreamx_deliver_control(
        batch_id: str,
        action: Literal["cancel", "retry_failed"],
        client_request_id: str | None = None,
    ) -> dict[str, Any]:
        mode = "unknown"
        try:
            if action == "cancel":
                mode, batch = active_router.deliver_cancel_batch(batch_id)
                summary = f"已向批导任务 {batch_id} 发送取消指令，当前状态：{batch.get('status')}。"
                return ok_response(backend_mode=mode, summary=summary, data=batch)
            if action == "retry_failed":
                req = BatchRetryFailedRequest(
                    client_request_id=(client_request_id or "").strip() or generate_client_request_id()
                )
                mode, new_batch = active_router.deliver_retry_failed(batch_id, req)
                summary = f"已针对失败项创建重试批次 {new_batch.get('id')}，当前状态：{new_batch.get('status')}。"
                return ok_response(backend_mode=mode, summary=summary, data=new_batch)
            raise McpToolError("INVALID_ACTION", f"不支持的控制动作：{action}")
        except Exception as exc:
            return format_error(exc, backend_mode=mode)

    return mcp


def _configure_stdio_logging() -> None:
    """Route all Python logging to stderr so stdout remains pure JSON-RPC."""
    logging.basicConfig(
        level=logging.WARNING,
        stream=sys.stderr,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        force=True,
    )


def main() -> int:
    _configure_stdio_logging()
    server = create_mcp_server()
    server.run(transport="stdio")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

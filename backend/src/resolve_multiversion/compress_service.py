from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".mxf", ".avi", ".webm", ".m4v", ".ts"}
TMP_MARKER = ".__dxtmp__."

EncoderId = Literal["libx264", "h264_nvenc", "libx265", "hevc_nvenc"]
SpeedPreset = Literal["fast", "balanced", "quality"]
AudioMode = Literal["aac_192", "aac_128", "aac_256", "copy", "mute"]
OutputMode = Literal["directory", "sibling", "replace"]
ConflictMode = Literal["rename", "overwrite", "skip"]


class CompressOptions(BaseModel):
    encoder: EncoderId = "libx264"
    max_short_edge: int | None = Field(default=720, ge=144, le=4320)
    max_fps: float | None = Field(default=None, gt=0, le=240)
    crf: int = Field(default=23, ge=14, le=34)
    maxrate_mbps: float | None = Field(default=3.5, gt=0, le=100)
    speed_preset: SpeedPreset = "balanced"
    audio_mode: AudioMode = "aac_192"
    faststart: bool = True
    strip_data_streams: bool = True
    skip_if_compliant: bool = True
    skip_bitrate_kbps: float = Field(default=4200.0, gt=0, le=100000)
    concurrency: int = Field(default=2, ge=1, le=4)
    output_mode: OutputMode = "directory"
    output_dir: str = ""
    preserve_structure: bool = True
    sibling_suffix: str = "_compressed"
    conflict_mode: ConflictMode = "rename"
    confirm_replace: bool = False


class MediaItemMeta(BaseModel):
    path: str
    file_name: str
    relative_path: str
    root_dir: str
    size_bytes: int
    width: int
    height: int
    short_edge: int
    fps: float
    fps_raw: str
    video_codec: str
    audio_codec: str | None = None
    has_audio: bool = False
    has_data_streams: bool = False
    duration_sec: float = 0.0
    video_bitrate_kbps: float = 0.0
    total_bitrate_kbps: float = 0.0


class EffectivePlan(BaseModel):
    action: Literal["compress", "skip"]
    target_width: int
    target_height: int
    target_fps: float
    will_scale: bool
    will_change_fps: bool
    clamped_resolution: bool = False
    clamped_fps: bool = False
    skip_reason: str | None = None
    warnings: list[str] = Field(default_factory=list)


class ScanMediaRequest(BaseModel):
    paths: list[str] = Field(min_length=1)
    recursive: bool = True


class CompressJobItemRequest(BaseModel):
    path: str
    root_dir: str = ""
    relative_path: str = ""
    force_compress: bool = False


class CompressJobCreateRequest(BaseModel):
    items: list[CompressJobItemRequest] = Field(min_length=1)
    options: CompressOptions = Field(default_factory=CompressOptions)
    test_single: bool = False


def _subprocess_kwargs() -> dict[str, Any]:
    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return kwargs


def resolve_ffmpeg_binaries() -> tuple[str | None, str | None]:
    ffmpeg_path = shutil.which("ffmpeg")
    ffprobe_path = shutil.which("ffprobe")
    if ffmpeg_path and not ffprobe_path:
        sibling = Path(ffmpeg_path).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
        if sibling.is_file():
            ffprobe_path = str(sibling)
    return ffmpeg_path, ffprobe_path


def detect_ffmpeg_capabilities() -> dict[str, Any]:
    ffmpeg_path, ffprobe_path = resolve_ffmpeg_binaries()
    available_encoders: list[str] = []
    version_line = ""
    if ffmpeg_path:
        try:
            ver = subprocess.run(
                [ffmpeg_path, "-version"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=6,
                **_subprocess_kwargs(),
            )
            if ver.stdout:
                version_line = ver.stdout.splitlines()[0].strip()
        except Exception:
            pass
        try:
            enc = subprocess.run(
                [ffmpeg_path, "-hide_banner", "-encoders"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=8,
                **_subprocess_kwargs(),
            )
            text_out = enc.stdout or ""
            for candidate in ("libx264", "h264_nvenc", "libx265", "hevc_nvenc"):
                if re.search(rf"\b{re.escape(candidate)}\b", text_out):
                    available_encoders.append(candidate)
        except Exception:
            pass

    return {
        "ffmpeg_available": bool(ffmpeg_path),
        "ffprobe_available": bool(ffprobe_path),
        "ffmpeg_path": ffmpeg_path,
        "ffprobe_path": ffprobe_path,
        "ffmpeg_version": version_line,
        "available_encoders": available_encoders,
        "nvenc_available": "h264_nvenc" in available_encoders,
    }


def parse_fps(raw: str | None) -> float:
    if not raw:
        return 0.0
    raw = raw.strip()
    if "/" in raw:
        num_s, den_s = raw.split("/", 1)
        try:
            num = float(num_s)
            den = float(den_s)
            if den > 0:
                return round(num / den, 3)
        except ValueError:
            return 0.0
    try:
        return round(float(raw), 3)
    except ValueError:
        return 0.0


def format_fps(fps: float) -> str:
    if abs(fps - round(fps)) < 0.005:
        return str(int(round(fps)))
    return f"{fps:.3f}".rstrip("0").rstrip(".")


def _even_floor(value: float) -> int:
    iv = int(round(value))
    even = iv - (iv % 2)
    return max(2, even)


def resolve_effective_plan(
    meta: MediaItemMeta,
    options: CompressOptions,
    *,
    force_compress: bool = False,
) -> EffectivePlan:
    """Compute effective compression targets under strict Downscale/Cap-Only rules.

    Never upscales resolution and never interpolates/raises frame rate.
    """
    warnings: list[str] = []

    # 1. Resolution cap (short edge, never upscale)
    orig_w, orig_h = meta.width, meta.height
    orig_short = min(orig_w, orig_h)
    will_scale = False
    clamped_resolution = False
    target_w, target_h = orig_w, orig_h

    if options.max_short_edge is not None and orig_short > 0:
        cap = max(144, (int(options.max_short_edge) // 2) * 2)
        if orig_short > cap:
            ratio = cap / float(orig_short)
            if orig_w <= orig_h:
                target_w = cap
                target_h = _even_floor(orig_h * ratio)
            else:
                target_h = cap
                target_w = _even_floor(orig_w * ratio)
            will_scale = (target_w != orig_w) or (target_h != orig_h)
        else:
            clamped_resolution = True

    # 2. Frame rate cap (never raise FPS)
    orig_fps = meta.fps
    will_change_fps = False
    clamped_fps = False
    target_fps = orig_fps

    if options.max_fps is not None and orig_fps > 0:
        cap_fps = round(float(options.max_fps), 3)
        if orig_fps > cap_fps + 0.05:
            target_fps = cap_fps
            will_change_fps = True
            div_ratio = orig_fps / cap_fps
            if abs(div_ratio - round(div_ratio)) > 0.08:
                warnings.append(
                    f"非整数倍降帧（{format_fps(orig_fps)}fps → {format_fps(cap_fps)}fps），快速运动可能略有抽帧感"
                )
        else:
            clamped_fps = True

    # 3. Skip already compliant low-bitrate files unless forced
    if (
        options.skip_if_compliant
        and not force_compress
        and not will_scale
        and not will_change_fps
        and meta.total_bitrate_kbps > 0
        and meta.total_bitrate_kbps <= options.skip_bitrate_kbps
    ):
        return EffectivePlan(
            action="skip",
            target_width=target_w,
            target_height=target_h,
            target_fps=target_fps,
            will_scale=False,
            will_change_fps=False,
            clamped_resolution=clamped_resolution,
            clamped_fps=clamped_fps,
            skip_reason=f"已达标（{orig_w}×{orig_h} · {format_fps(orig_fps)}fps · {meta.total_bitrate_kbps / 1000:.2f} Mbps）",
            warnings=warnings,
        )

    return EffectivePlan(
        action="compress",
        target_width=target_w,
        target_height=target_h,
        target_fps=target_fps,
        will_scale=will_scale,
        will_change_fps=will_change_fps,
        clamped_resolution=clamped_resolution,
        clamped_fps=clamped_fps,
        warnings=warnings,
    )


def probe_video_file(
    file_path: Path,
    root_dir: Path,
    ffprobe_path: str,
) -> MediaItemMeta:
    cmd = [
        ffprobe_path,
        "-v",
        "error",
        "-show_entries",
        "format=duration,size,bit_rate:stream=codec_type,codec_name,width,height,r_frame_rate,avg_frame_rate,bit_rate",
        "-of",
        "json",
        str(file_path),
    ]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=15,
        **_subprocess_kwargs(),
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"ffprobe 解析失败：{file_path.name}")

    payload = json.loads(proc.stdout or "{}")
    streams = payload.get("streams") or []
    fmt = payload.get("format") or {}

    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not v_stream:
        raise RuntimeError(f"未检测到视频流：{file_path.name}")

    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    has_data = any(s.get("codec_type") not in ("video", "audio") for s in streams)

    width = int(v_stream.get("width") or 0)
    height = int(v_stream.get("height") or 0)
    if width <= 0 or height <= 0:
        raise RuntimeError(f"无效的视频分辨率：{file_path.name}")

    fps_raw = str(v_stream.get("r_frame_rate") or v_stream.get("avg_frame_rate") or "0/1")
    fps = parse_fps(fps_raw)
    if fps <= 0 or fps > 240:
        alt_raw = str(v_stream.get("avg_frame_rate") or "0/1")
        alt_fps = parse_fps(alt_raw)
        if 0 < alt_fps <= 240:
            fps = alt_fps
            fps_raw = alt_raw

    size_bytes = int(fmt.get("size") or file_path.stat().st_size)
    duration_sec = float(fmt.get("duration") or 0.0)
    v_bps = float(v_stream.get("bit_rate") or 0.0)
    total_bps = float(fmt.get("bit_rate") or 0.0)
    if total_bps <= 0 and duration_sec > 0:
        total_bps = (size_bytes * 8.0) / duration_sec

    try:
        rel_path = str(file_path.resolve().relative_to(root_dir.resolve()))
    except ValueError:
        rel_path = file_path.name

    return MediaItemMeta(
        path=str(file_path.resolve()),
        file_name=file_path.name,
        relative_path=rel_path,
        root_dir=str(root_dir.resolve()),
        size_bytes=size_bytes,
        width=width,
        height=height,
        short_edge=min(width, height),
        fps=fps,
        fps_raw=fps_raw,
        video_codec=str(v_stream.get("codec_name") or "unknown"),
        audio_codec=str(a_stream.get("codec_name")) if a_stream else None,
        has_audio=bool(a_stream),
        has_data_streams=has_data,
        duration_sec=round(duration_sec, 3),
        video_bitrate_kbps=round(v_bps / 1000.0, 1),
        total_bitrate_kbps=round(total_bps / 1000.0, 1),
    )


def scan_media_paths(paths: list[str], recursive: bool = True) -> dict[str, Any]:
    _, ffprobe_path = resolve_ffmpeg_binaries()
    if not ffprobe_path:
        raise RuntimeError("未检测到 ffprobe，请先安装 FFmpeg 并加入系统 PATH")

    candidates: list[tuple[Path, Path]] = []
    seen: set[str] = set()
    errors: list[dict[str, str]] = []

    for raw in paths:
        cleaned = raw.strip()
        if not cleaned:
            continue
        p = Path(cleaned)
        if not p.exists():
            errors.append({"path": cleaned, "error": "路径不存在"})
            continue
        if p.is_file():
            if p.suffix.lower() in VIDEO_EXTENSIONS and TMP_MARKER not in p.name:
                key = os.path.normcase(str(p.resolve()))
                if key not in seen:
                    seen.add(key)
                    candidates.append((p.resolve(), p.resolve().parent))
            continue
        if p.is_dir():
            iterator = p.rglob("*") if recursive else p.glob("*")
            for child in sorted(iterator):
                if (
                    child.is_file()
                    and child.suffix.lower() in VIDEO_EXTENSIONS
                    and TMP_MARKER not in child.name
                ):
                    key = os.path.normcase(str(child.resolve()))
                    if key not in seen:
                        seen.add(key)
                        candidates.append((child.resolve(), p.resolve()))

    items: list[MediaItemMeta] = []
    if candidates:
        with ThreadPoolExecutor(max_workers=min(6, len(candidates))) as pool:
            futures = [
                (file_path, pool.submit(probe_video_file, file_path, root_dir, ffprobe_path))
                for file_path, root_dir in candidates
            ]
            for file_path, fut in futures:
                try:
                    items.append(fut.result())
                except Exception as exc:
                    errors.append({"path": str(file_path), "error": str(exc)})

    return {
        "items": [item.model_dump() for item in items],
        "errors": errors,
        "total_size_bytes": sum(i.size_bytes for i in items),
    }


def _dedupe_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    parent = path.parent
    for idx in range(1, 1000):
        candidate = parent / f"{stem}_{idx}{suffix}"
        if not candidate.exists():
            return candidate
    return parent / f"{stem}_{uuid.uuid4().hex[:6]}{suffix}"


def resolve_output_path(
    src_path: Path,
    relative_path: str,
    options: CompressOptions,
) -> tuple[Path, bool]:
    """Return (final_output_path, should_skip_due_to_conflict)."""
    if options.output_mode == "replace":
        return src_path, False

    if options.output_mode == "sibling":
        suffix_tag = options.sibling_suffix.strip() or "_compressed"
        target = src_path.with_name(f"{src_path.stem}{suffix_tag}.mp4")
    else:
        out_root = Path(options.output_dir.strip())
        if options.preserve_structure and relative_path:
            rel = Path(relative_path)
            target = (out_root / rel).with_suffix(".mp4")
        else:
            target = out_root / f"{src_path.stem}.mp4"

    # Guard against accidental overwrite of source in directory/sibling mode
    if os.path.normcase(str(target.resolve(strict=False))) == os.path.normcase(str(src_path.resolve())):
        target = target.with_name(f"{target.stem}_compressed.mp4")

    if target.exists():
        if options.conflict_mode == "skip":
            return target, True
        if options.conflict_mode == "rename":
            target = _dedupe_path(target)

    return target, False


def build_ffmpeg_command(
    ffmpeg_path: str,
    src_path: Path,
    dst_path: Path,
    meta: MediaItemMeta,
    plan: EffectivePlan,
    options: CompressOptions,
) -> list[str]:
    cmd: list[str] = [ffmpeg_path, "-y", "-hide_banner", "-v", "error", "-i", str(src_path)]

    if options.strip_data_streams:
        cmd.extend(["-map", "0:v:0"])
        if meta.has_audio and options.audio_mode != "mute":
            cmd.extend(["-map", "0:a:0?"])
    else:
        cmd.extend(["-map", "0"])

    if plan.will_scale:
        cmd.extend(["-vf", f"scale={plan.target_width}:{plan.target_height}:flags=lanczos"])

    if plan.will_change_fps:
        cmd.extend(["-r", format_fps(plan.target_fps)])

    speed_x264 = {"fast": "fast", "balanced": "medium", "quality": "slow"}[options.speed_preset]
    speed_nvenc = {"fast": "p4", "balanced": "p6", "quality": "p7"}[options.speed_preset]

    cpu_count = os.cpu_count() or 8
    per_worker_threads = max(2, min(6, cpu_count // max(1, options.concurrency)))

    if options.encoder == "libx264":
        cmd.extend([
            "-c:v", "libx264",
            "-preset", speed_x264,
            "-crf", str(options.crf),
            "-threads", str(per_worker_threads),
            "-pix_fmt", "yuv420p",
            "-profile:v", "high",
        ])
    elif options.encoder == "h264_nvenc":
        cmd.extend([
            "-c:v", "h264_nvenc",
            "-preset", speed_nvenc,
            "-tune", "hq",
            "-rc", "vbr",
            "-cq", str(options.crf),
            "-b:v", "0",
            "-spatial_aq", "1",
            "-temporal_aq", "1",
            "-pix_fmt", "yuv420p",
            "-profile:v", "high",
        ])
    elif options.encoder == "libx265":
        cmd.extend([
            "-c:v", "libx265",
            "-preset", speed_x264,
            "-crf", str(options.crf),
            "-pix_fmt", "yuv420p",
            "-tag:v", "hvc1",
        ])
    elif options.encoder == "hevc_nvenc":
        cmd.extend([
            "-c:v", "hevc_nvenc",
            "-preset", speed_nvenc,
            "-tune", "hq",
            "-rc", "vbr",
            "-cq", str(options.crf),
            "-b:v", "0",
            "-pix_fmt", "yuv420p",
            "-tag:v", "hvc1",
        ])

    if options.maxrate_mbps is not None:
        mr = f"{options.maxrate_mbps:g}M"
        bs = f"{options.maxrate_mbps * 2.0:g}M"
        cmd.extend(["-maxrate", mr, "-bufsize", bs])

    if options.audio_mode == "mute" or not meta.has_audio:
        cmd.append("-an")
    elif options.audio_mode == "copy":
        cmd.extend(["-c:a", "copy"])
    else:
        bitrate_map = {"aac_128": "128k", "aac_192": "192k", "aac_256": "256k"}
        cmd.extend(["-c:a", "aac", "-b:a", bitrate_map[options.audio_mode]])

    if options.faststart and dst_path.suffix.lower() in {".mp4", ".mov", ".m4v"}:
        cmd.extend(["-movflags", "+faststart"])

    cmd.extend(["-progress", "pipe:1", "-nostats", str(dst_path)])
    return cmd


@dataclass
class CompressItemState:
    item_id: str
    source_path: str
    file_name: str
    relative_path: str
    source_size_bytes: int = 0
    output_path: str | None = None
    output_size_bytes: int | None = None
    status: str = "queued"  # queued | running | completed | skipped | failed | cancelled
    progress_pct: float = 0.0
    speed: str = ""
    elapsed_sec: float = 0.0
    source_spec: str = ""
    target_spec: str = ""
    warnings: list[str] = field(default_factory=list)
    message: str = ""
    command_preview: str = ""

    def to_dict(self) -> dict[str, Any]:
        saved_bytes = None
        saved_pct = None
        if self.output_size_bytes is not None and self.source_size_bytes > 0:
            saved_bytes = self.source_size_bytes - self.output_size_bytes
            saved_pct = round((saved_bytes / self.source_size_bytes) * 100.0, 1)
        return {
            "item_id": self.item_id,
            "source_path": self.source_path,
            "file_name": self.file_name,
            "relative_path": self.relative_path,
            "source_size_bytes": self.source_size_bytes,
            "output_path": self.output_path,
            "output_size_bytes": self.output_size_bytes,
            "saved_bytes": saved_bytes,
            "saved_pct": saved_pct,
            "status": self.status,
            "progress_pct": round(self.progress_pct, 1),
            "speed": self.speed,
            "elapsed_sec": round(self.elapsed_sec, 1),
            "source_spec": self.source_spec,
            "target_spec": self.target_spec,
            "warnings": self.warnings,
            "message": self.message,
            "command_preview": self.command_preview,
        }


@dataclass
class CompressJobState:
    job_id: str
    test_single: bool
    options: CompressOptions
    items: list[CompressItemState]
    status: str = "running"  # running | completed | partial_failed | cancelled
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)
    active_procs: dict[str, subprocess.Popen[str]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        total = len(self.items)
        completed = sum(1 for i in self.items if i.status == "completed")
        skipped = sum(1 for i in self.items if i.status == "skipped")
        failed = sum(1 for i in self.items if i.status == "failed")
        cancelled = sum(1 for i in self.items if i.status == "cancelled")
        running = sum(1 for i in self.items if i.status == "running")

        done_progress = sum(
            100.0 if i.status in ("completed", "skipped", "failed", "cancelled") else i.progress_pct
            for i in self.items
        )
        overall_pct = round(done_progress / total, 1) if total > 0 else 100.0

        before_bytes = sum(
            i.source_size_bytes for i in self.items if i.status == "completed" and i.output_size_bytes is not None
        )
        after_bytes = sum(
            i.output_size_bytes or 0 for i in self.items if i.status == "completed" and i.output_size_bytes is not None
        )
        saved_bytes = before_bytes - after_bytes
        saved_pct = round((saved_bytes / before_bytes) * 100.0, 1) if before_bytes > 0 else 0.0

        return {
            "job_id": self.job_id,
            "test_single": self.test_single,
            "status": self.status,
            "overall_progress_pct": overall_pct,
            "total": total,
            "completed": completed,
            "skipped": skipped,
            "failed": failed,
            "cancelled": cancelled,
            "running": running,
            "before_bytes": before_bytes,
            "after_bytes": after_bytes,
            "saved_bytes": saved_bytes,
            "saved_pct": saved_pct,
            "elapsed_sec": round((self.finished_at or time.time()) - self.created_at, 1),
            "items": [i.to_dict() for i in self.items],
        }


class CompressBatchManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._jobs: dict[str, CompressJobState] = {}

    def start_job(self, req: CompressJobCreateRequest) -> dict[str, Any]:
        caps = detect_ffmpeg_capabilities()
        if not caps["ffmpeg_available"] or not caps["ffprobe_available"]:
            raise RuntimeError("未检测到 FFmpeg / ffprobe，请先安装并确保已在 PATH 中")
        if req.options.encoder not in caps["available_encoders"]:
            raise ValueError(f"当前系统 FFmpeg 不支持所选编码器：{req.options.encoder}")

        if req.options.output_mode == "directory" and not req.options.output_dir.strip():
            raise ValueError("请选择输出目录")
        if req.options.output_mode == "replace" and not req.options.confirm_replace:
            raise ValueError("安全原地替换必须先勾选确认选项")

        source_items = req.items[:1] if req.test_single else req.items
        job_id = f"cmp-{uuid.uuid4().hex[:10]}"
        item_states = [
            CompressItemState(
                item_id=f"{job_id}-{idx + 1}",
                source_path=item.path,
                file_name=Path(item.path).name,
                relative_path=item.relative_path or Path(item.path).name,
            )
            for idx, item in enumerate(source_items)
        ]

        job = CompressJobState(
            job_id=job_id,
            test_single=req.test_single,
            options=req.options,
            items=item_states,
        )
        with self._lock:
            # Keep last 20 jobs in memory
            if len(self._jobs) > 20:
                oldest = sorted(self._jobs.values(), key=lambda j: j.created_at)[0]
                if oldest.status != "running":
                    self._jobs.pop(oldest.job_id, None)
            self._jobs[job_id] = job

        worker_thread = threading.Thread(
            target=self._run_job,
            args=(job, source_items, str(caps["ffmpeg_path"]), str(caps["ffprobe_path"])),
            daemon=True,
        )
        worker_thread.start()
        return job.to_dict()

    def get_job(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                raise KeyError(job_id)
            return job.to_dict()

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                raise KeyError(job_id)
            job.cancel_event.set()
            procs = list(job.active_procs.values())
        for proc in procs:
            try:
                proc.terminate()
            except Exception:
                pass
        return self.get_job(job_id)

    def _run_job(
        self,
        job: CompressJobState,
        req_items: list[CompressJobItemRequest],
        ffmpeg_path: str,
        ffprobe_path: str,
    ) -> None:
        max_workers = 1 if job.test_single else job.options.concurrency
        # NVENC sessions on consumer GPUs should stay modest
        if job.options.encoder.endswith("_nvenc"):
            max_workers = min(max_workers, 2)

        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = [
                pool.submit(
                    self._process_item,
                    job,
                    job.items[idx],
                    req_items[idx],
                    ffmpeg_path,
                    ffprobe_path,
                )
                for idx in range(len(req_items))
            ]
            for fut in futures:
                try:
                    fut.result()
                except Exception:
                    pass

        with self._lock:
            job.finished_at = time.time()
            if job.cancel_event.is_set():
                for item in job.items:
                    if item.status in ("queued", "running"):
                        item.status = "cancelled"
                job.status = "cancelled"
            elif any(item.status == "failed" for item in job.items):
                job.status = "partial_failed"
            else:
                job.status = "completed"

    def _process_item(
        self,
        job: CompressJobState,
        item_state: CompressItemState,
        req_item: CompressJobItemRequest,
        ffmpeg_path: str,
        ffprobe_path: str,
    ) -> None:
        if job.cancel_event.is_set():
            item_state.status = "cancelled"
            return

        started = time.time()
        tmp_path: Path | None = None
        try:
            src_path = Path(req_item.path).resolve()
            if not src_path.is_file():
                raise FileNotFoundError(f"源文件不存在：{src_path}")

            root_dir = Path(req_item.root_dir).resolve() if req_item.root_dir else src_path.parent
            meta = probe_video_file(src_path, root_dir, ffprobe_path)
            item_state.source_size_bytes = meta.size_bytes
            item_state.source_spec = f"{meta.width}×{meta.height} · {format_fps(meta.fps)}fps"

            plan = resolve_effective_plan(
                meta,
                job.options,
                force_compress=req_item.force_compress or job.test_single,
            )
            item_state.warnings = list(plan.warnings)
            item_state.target_spec = f"{plan.target_width}×{plan.target_height} · {format_fps(plan.target_fps)}fps"

            if plan.action == "skip":
                item_state.status = "skipped"
                item_state.progress_pct = 100.0
                item_state.message = plan.skip_reason or "已达标，自动跳过"
                item_state.elapsed_sec = time.time() - started
                return

            final_out, conflict_skip = resolve_output_path(
                src_path,
                req_item.relative_path or meta.relative_path,
                job.options,
            )
            if conflict_skip:
                item_state.status = "skipped"
                item_state.output_path = str(final_out)
                item_state.progress_pct = 100.0
                item_state.message = "目标文件已存在，按规则跳过"
                item_state.elapsed_sec = time.time() - started
                return

            final_out.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = final_out.with_name(f"{final_out.stem}{TMP_MARKER}{uuid.uuid4().hex[:6]}.mp4")

            cmd = build_ffmpeg_command(ffmpeg_path, src_path, tmp_path, meta, plan, job.options)
            item_state.command_preview = " ".join(cmd)
            item_state.status = "running"

            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                **_subprocess_kwargs(),
            )
            with self._lock:
                job.active_procs[item_state.item_id] = proc

            duration_us = max(1.0, meta.duration_sec * 1_000_000.0)
            if proc.stdout is not None:
                for raw_line in proc.stdout:
                    line = raw_line.strip()
                    if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                        val = line.split("=", 1)[1].strip()
                        if val.isdigit():
                            pct = min(99.5, (float(val) / duration_us) * 100.0)
                            item_state.progress_pct = pct
                    elif line.startswith("speed="):
                        item_state.speed = line.split("=", 1)[1].strip()
                    item_state.elapsed_sec = time.time() - started

            stderr_text = proc.stderr.read() if proc.stderr is not None else ""
            ret = proc.wait()

            with self._lock:
                job.active_procs.pop(item_state.item_id, None)

            if job.cancel_event.is_set():
                raise InterruptedError("任务已取消")
            if ret != 0:
                raise RuntimeError(stderr_text.strip() or f"FFmpeg 退出码 {ret}")

            # Verify output integrity before finalizing / atomic replace
            if not tmp_path.is_file() or tmp_path.stat().st_size <= 0:
                raise RuntimeError("压制输出文件为空")
            out_meta = probe_video_file(tmp_path, final_out.parent, ffprobe_path)
            if out_meta.width != plan.target_width or out_meta.height != plan.target_height:
                raise RuntimeError(
                    f"输出分辨率校验不符：期望 {plan.target_width}×{plan.target_height}，实际 {out_meta.width}×{out_meta.height}"
                )
            if meta.duration_sec > 0 and abs(out_meta.duration_sec - meta.duration_sec) > 2.0:
                raise RuntimeError(
                    f"输出时长校验不符：原片 {meta.duration_sec:.1f}s，输出 {out_meta.duration_sec:.1f}s"
                )

            os.replace(tmp_path, final_out)
            tmp_path = None

            item_state.output_path = str(final_out)
            item_state.output_size_bytes = final_out.stat().st_size
            item_state.progress_pct = 100.0
            item_state.status = "completed"
            item_state.message = "压制完成"
            item_state.elapsed_sec = time.time() - started
        except InterruptedError:
            item_state.status = "cancelled"
            item_state.message = "已取消"
            item_state.elapsed_sec = time.time() - started
        except Exception as exc:
            item_state.status = "failed"
            item_state.message = str(exc)
            item_state.elapsed_sec = time.time() - started
        finally:
            with self._lock:
                job.active_procs.pop(item_state.item_id, None)
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

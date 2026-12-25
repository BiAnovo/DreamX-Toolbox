export type EncoderId = "libx264" | "h264_nvenc" | "libx265" | "hevc_nvenc";
export type SpeedPreset = "fast" | "balanced" | "quality";
export type AudioMode = "aac_192" | "aac_128" | "aac_256" | "copy" | "mute";
export type OutputMode = "directory" | "sibling" | "replace";
export type ConflictMode = "rename" | "overwrite" | "skip";

export interface CompressCapabilities {
  ffmpeg_available: boolean;
  ffprobe_available: boolean;
  ffmpeg_path: string | null;
  ffprobe_path: string | null;
  ffmpeg_version: string;
  available_encoders: EncoderId[];
  nvenc_available: boolean;
}

export interface CompressOptions {
  encoder: EncoderId;
  max_short_edge: number | null;
  max_fps: number | null;
  crf: number;
  maxrate_mbps: number | null;
  speed_preset: SpeedPreset;
  audio_mode: AudioMode;
  faststart: boolean;
  strip_data_streams: boolean;
  skip_if_compliant: boolean;
  skip_bitrate_kbps: number;
  concurrency: number;
  output_mode: OutputMode;
  output_dir: string;
  preserve_structure: boolean;
  sibling_suffix: string;
  conflict_mode: ConflictMode;
  confirm_replace: boolean;
}

export interface MediaItemMeta {
  path: string;
  file_name: string;
  relative_path: string;
  root_dir: string;
  size_bytes: number;
  width: number;
  height: number;
  short_edge: number;
  fps: number;
  fps_raw: string;
  video_codec: string;
  audio_codec: string | null;
  has_audio: boolean;
  has_data_streams: boolean;
  duration_sec: number;
  video_bitrate_kbps: number;
  total_bitrate_kbps: number;
}

export interface PreviewPlan {
  action: "compress" | "skip";
  target_width: number;
  target_height: number;
  target_fps: number;
  will_scale: boolean;
  will_change_fps: boolean;
  clamped_resolution: boolean;
  clamped_fps: boolean;
  skip_reason: string | null;
  warnings: string[];
}

export interface CompressJobItemResult {
  item_id: string;
  source_path: string;
  file_name: string;
  relative_path: string;
  source_size_bytes: number;
  output_path: string | null;
  output_size_bytes: number | null;
  saved_bytes: number | null;
  saved_pct: number | null;
  status: "queued" | "running" | "completed" | "skipped" | "failed" | "cancelled";
  progress_pct: number;
  speed: string;
  elapsed_sec: number;
  source_spec: string;
  target_spec: string;
  warnings: string[];
  message: string;
  command_preview: string;
}

export interface CompressJobSnapshot {
  job_id: string;
  test_single: boolean;
  status: "running" | "completed" | "partial_failed" | "cancelled";
  overall_progress_pct: number;
  total: number;
  completed: number;
  skipped: number;
  failed: number;
  cancelled: number;
  running: number;
  before_bytes: number;
  after_bytes: number;
  saved_bytes: number;
  saved_pct: number;
  elapsed_sec: number;
  items: CompressJobItemResult[];
}

export interface CompressPresetDef {
  id: string;
  labelZh: string;
  labelEn: string;
  descZh: string;
  descEn: string;
  requiresNvenc?: boolean;
  patch: Partial<CompressOptions>;
}

export const BUILTIN_PRESETS: CompressPresetDef[] = [
  {
    id: "light-720p",
    labelZh: "720p 轻量 · 原帧率",
    labelEn: "720p Light · Native FPS",
    descZh: "x264 CRF 23 · 峰值 3.5M · AAC 192k",
    descEn: "x264 CRF 23 · 3.5M cap · AAC 192k",
    patch: {
      encoder: "libx264",
      max_short_edge: 720,
      max_fps: null,
      crf: 23,
      maxrate_mbps: 3.5,
      speed_preset: "balanced",
      audio_mode: "aac_192",
      skip_bitrate_kbps: 4200,
    },
  },
  {
    id: "hd-1080p",
    labelZh: "1080p 高清 · 原帧率",
    labelEn: "1080p HD · Native FPS",
    descZh: "x264 CRF 21 · 峰值 6M · AAC 192k",
    descEn: "x264 CRF 21 · 6M cap · AAC 192k",
    patch: {
      encoder: "libx264",
      max_short_edge: 1080,
      max_fps: null,
      crf: 21,
      maxrate_mbps: 6,
      speed_preset: "balanced",
      audio_mode: "aac_192",
      skip_bitrate_kbps: 6500,
    },
  },
  {
    id: "master-slim",
    labelZh: "高码母带瘦身",
    labelEn: "Master Slim",
    descZh: "保持原分辨率/帧率 · CRF 18 · 峰值 14M",
    descEn: "Native Res/FPS · CRF 18 · 14M cap",
    patch: {
      encoder: "libx264",
      max_short_edge: null,
      max_fps: null,
      crf: 18,
      maxrate_mbps: 14,
      speed_preset: "balanced",
      audio_mode: "aac_256",
      skip_bitrate_kbps: 15000,
    },
  },
  {
    id: "nvenc-fast",
    labelZh: "N 卡极速（NVENC）",
    labelEn: "GPU Fast (NVENC)",
    descZh: "最高 1080p · 原帧率 · 硬编 CQ 24",
    descEn: "Max 1080p · Native FPS · NVENC CQ 24",
    requiresNvenc: true,
    patch: {
      encoder: "h264_nvenc",
      max_short_edge: 1080,
      max_fps: null,
      crf: 24,
      maxrate_mbps: 5,
      speed_preset: "quality",
      audio_mode: "aac_192",
      skip_bitrate_kbps: 6000,
    },
  },
];

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || Number.isNaN(bytes)) return "—";
  const abs = Math.abs(bytes);
  const sign = bytes < 0 ? "-" : "";
  if (abs >= 1024 ** 3) return `${sign}${(abs / 1024 ** 3).toFixed(2)} GB`;
  if (abs >= 1024 ** 2) return `${sign}${(abs / 1024 ** 2).toFixed(1)} MB`;
  if (abs >= 1024) return `${sign}${(abs / 1024).toFixed(0)} KB`;
  return `${sign}${abs} B`;
}

export function formatFps(fps: number): string {
  if (!fps || Number.isNaN(fps)) return "--";
  if (Math.abs(fps - Math.round(fps)) < 0.005) return String(Math.round(fps));
  return fps.toFixed(3).replace(/0+$/u, "").replace(/\.$/u, "");
}

export function formatDuration(seconds: number): string {
  if (!seconds || Number.isNaN(seconds)) return "--:--";
  const total = Math.max(0, Math.round(seconds));
  const hrs = Math.floor(total / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (hrs > 0) {
    return `${hrs}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
  }
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

function evenFloor(value: number): number {
  const iv = Math.round(value);
  return Math.max(2, iv - (iv % 2));
}

export function computePreviewPlan(
  meta: MediaItemMeta,
  options: CompressOptions,
  forceCompress = false,
): PreviewPlan {
  const warnings: string[] = [];
  const origW = meta.width;
  const origH = meta.height;
  const origShort = Math.min(origW, origH);

  let targetW = origW;
  let targetH = origH;
  let willScale = false;
  let clampedRes = false;

  if (options.max_short_edge !== null && options.max_short_edge > 0 && origShort > 0) {
    const cap = Math.max(144, Math.floor(options.max_short_edge / 2) * 2);
    if (origShort > cap) {
      const ratio = cap / origShort;
      if (origW <= origH) {
        targetW = cap;
        targetH = evenFloor(origH * ratio);
      } else {
        targetH = cap;
        targetW = evenFloor(origW * ratio);
      }
      willScale = targetW !== origW || targetH !== origH;
    } else {
      clampedRes = true;
    }
  }

  let targetFps = meta.fps;
  let willChangeFps = false;
  let clampedFps = false;

  if (options.max_fps !== null && options.max_fps > 0 && meta.fps > 0) {
    const capFps = Math.round(options.max_fps * 1000) / 1000;
    if (meta.fps > capFps + 0.05) {
      targetFps = capFps;
      willChangeFps = true;
      const divRatio = meta.fps / capFps;
      if (Math.abs(divRatio - Math.round(divRatio)) > 0.08) {
        warnings.push(
          `非整数倍降帧（${formatFps(meta.fps)}fps → ${formatFps(capFps)}fps），快速运动可能略有抽帧感`,
        );
      }
    } else {
      clampedFps = true;
    }
  }

  if (
    options.skip_if_compliant &&
    !forceCompress &&
    !willScale &&
    !willChangeFps &&
    meta.total_bitrate_kbps > 0 &&
    meta.total_bitrate_kbps <= options.skip_bitrate_kbps
  ) {
    return {
      action: "skip",
      target_width: targetW,
      target_height: targetH,
      target_fps: targetFps,
      will_scale: false,
      will_change_fps: false,
      clamped_resolution: clampedRes,
      clamped_fps: clampedFps,
      skip_reason: `已达标（${(meta.total_bitrate_kbps / 1000).toFixed(2)} Mbps）`,
      warnings,
    };
  }

  return {
    action: "compress",
    target_width: targetW,
    target_height: targetH,
    target_fps: targetFps,
    will_scale: willScale,
    will_change_fps: willChangeFps,
    clamped_resolution: clampedRes,
    clamped_fps: clampedFps,
    skip_reason: null,
    warnings,
  };
}

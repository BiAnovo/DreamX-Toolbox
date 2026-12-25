<script setup lang="ts">
import {
  AlertTriangle,
  ArrowRight,
  ChevronDown,
  ChevronRight,
  FileVideo,
  FlaskConical,
  FolderOpen,
  FolderPlus,
  Play,
  RotateCcw,
  ShieldAlert,
  Square,
  Trash2,
} from "@lucide/vue";
import { NCheckbox, NSelect, NTooltip } from "naive-ui";
import { computed, onBeforeUnmount, onMounted, reactive, ref } from "vue";

import { useAppFeedback } from "@/composables/useAppFeedback";
import { useI18n } from "@/i18n";
import { pushGlobalLog } from "@/shell/useGlobalLogs";

import {
  cancelCompressJob,
  fetchCompressCapabilities,
  fetchCompressJob,
  openPathInExplorer,
  pickFolderDialog,
  pickVideoFilesDialog,
  scanCompressPaths,
  startCompressJob,
} from "./api";
import {
  BUILTIN_PRESETS,
  type CompressCapabilities,
  type CompressJobItemResult,
  type CompressJobSnapshot,
  type CompressOptions,
  type CompressPresetDef,
  computePreviewPlan,
  type EncoderId,
  formatBytes,
  formatDuration,
  formatFps,
  type MediaItemMeta,
  type PreviewPlan,
} from "./types";

interface QueueRow {
  meta: MediaItemMeta;
  selected: boolean;
  forceCompress: boolean;
}

const feedback = useAppFeedback();
const { bi } = useI18n();

const capabilities = ref<CompressCapabilities | null>(null);
const scanning = ref(false);
const advancedOpen = ref(false);
const activePresetId = ref<string>("light-720p");
const queue = ref<QueueRow[]>([]);
const activeJob = ref<CompressJobSnapshot | null>(null);
const filterMode = ref<"all" | "compress" | "skip" | "done">("all");
const isDragging = ref(false);
const focusedPath = ref<string>("");

// Resolution & FPS cap selectors: quick preset values OR custom numeric input
const resSelectMode = ref<string>("720");
const customResEdge = ref<number>(720);
const fpsSelectMode = ref<string>("native");
const customFpsValue = ref<string>("25");

const options = reactive<CompressOptions>({
  encoder: "libx264",
  max_short_edge: 720,
  max_fps: null,
  crf: 23,
  maxrate_mbps: 3.5,
  speed_preset: "balanced",
  audio_mode: "aac_192",
  faststart: true,
  strip_data_streams: true,
  skip_if_compliant: true,
  skip_bitrate_kbps: 4200,
  concurrency: 2,
  output_mode: "directory",
  output_dir: "",
  preserve_structure: true,
  sibling_suffix: "_compressed",
  conflict_mode: "rename",
  confirm_replace: false,
});

let pollTimer: ReturnType<typeof setInterval> | null = null;
const loggedItems = new Set<string>();

const isRunning = computed(() => activeJob.value?.status === "running");

const jobResultByPath = computed(() => {
  const map = new Map<string, CompressJobItemResult>();
  for (const item of activeJob.value?.items ?? []) {
    map.set(item.source_path, item);
  }
  return map;
});

const plannedRows = computed<
  Array<{ row: QueueRow; plan: PreviewPlan; jobItem: CompressJobItemResult | undefined }>
>(() =>
  queue.value.map((row) => ({
    row,
    plan: computePreviewPlan(row.meta, options, row.forceCompress),
    jobItem: jobResultByPath.value.get(row.meta.path),
  })),
);

const filteredRows = computed(() => {
  if (filterMode.value === "compress") {
    return plannedRows.value.filter((entry) => entry.plan.action === "compress");
  }
  if (filterMode.value === "skip") {
    return plannedRows.value.filter((entry) => entry.plan.action === "skip");
  }
  if (filterMode.value === "done") {
    return plannedRows.value.filter(
      (entry) => entry.jobItem && ["completed", "skipped", "failed"].includes(entry.jobItem.status),
    );
  }
  return plannedRows.value;
});

const summaryCounts = computed(() => {
  const all = plannedRows.value;
  const selected = all.filter((e) => e.row.selected);
  const toCompress = selected.filter((e) => e.plan.action === "compress").length;
  const toSkip = selected.filter((e) => e.plan.action === "skip").length;
  const totalBytes = selected.reduce((acc, e) => acc + e.row.meta.size_bytes, 0);
  return {
    total: all.length,
    selected: selected.length,
    toCompress,
    toSkip,
    totalBytes,
  };
});

const allSelected = computed(
  () => queue.value.length > 0 && queue.value.every((row) => row.selected),
);

const testCandidateRow = computed(() => {
  if (focusedPath.value) {
    const found = queue.value.find((row) => row.meta.path === focusedPath.value);
    if (found) return found;
  }
  return queue.value.find((row) => row.selected) ?? queue.value[0] ?? null;
});

const resolutionOptions = computed(() => [
  { label: bi("保持原分辨率（不缩放）", "Native Resolution"), value: "native" },
  { label: bi("最高 2160p (4K)", "Max 2160p (4K)"), value: "2160" },
  { label: bi("最高 1440p (2K)", "Max 1440p (2K)"), value: "1440" },
  { label: bi("最高 1080p", "Max 1080p"), value: "1080" },
  { label: bi("最高 720p", "Max 720p"), value: "720" },
  { label: bi("最高 540p", "Max 540p"), value: "540" },
  { label: bi("最高 480p", "Max 480p"), value: "480" },
  { label: bi("自定义短边像素…", "Custom Short Edge…"), value: "custom" },
]);

const fpsOptions = computed(() => [
  { label: bi("保持原帧率（推荐）", "Native FPS (Recommended)"), value: "native" },
  { label: bi("最高 60 fps", "Max 60 fps"), value: "60" },
  { label: bi("最高 50 fps", "Max 50 fps"), value: "50" },
  { label: bi("最高 30 fps", "Max 30 fps"), value: "30" },
  { label: bi("最高 25 fps", "Max 25 fps"), value: "25" },
  { label: bi("最高 24 fps", "Max 24 fps"), value: "24" },
  { label: bi("自定义帧率上限…", "Custom Max FPS…"), value: "custom" },
]);

const encoderOptions = computed(() => {
  const avail = new Set<EncoderId>(capabilities.value?.available_encoders ?? ["libx264"]);
  return [
    {
      label: bi("H.264 · libx264（CPU 软编 · 体积最小）", "H.264 · libx264 (CPU · Best Ratio)"),
      value: "libx264",
      disabled: !avail.has("libx264"),
    },
    {
      label: avail.has("h264_nvenc")
        ? bi("H.264 · NVENC（N 卡硬编 · 极速）", "H.264 · NVENC (GPU · Fast)")
        : bi("H.264 · NVENC（当前不可用）", "H.264 · NVENC (Unavailable)"),
      value: "h264_nvenc",
      disabled: !avail.has("h264_nvenc"),
    },
    {
      label: bi("H.265 / HEVC · libx265（高压缩）", "H.265 / HEVC · libx265"),
      value: "libx265",
      disabled: !avail.has("libx265"),
    },
    {
      label: avail.has("hevc_nvenc")
        ? bi("H.265 / HEVC · NVENC（N 卡硬编）", "H.265 / HEVC · NVENC (GPU)")
        : bi("H.265 / HEVC · NVENC（当前不可用）", "H.265 / HEVC · NVENC (Unavailable)"),
      value: "hevc_nvenc",
      disabled: !avail.has("hevc_nvenc"),
    },
  ];
});

const speedOptions = computed(() => [
  { label: bi("极速（Fast）", "Fast"), value: "fast" },
  { label: bi("均衡（Medium · 推荐）", "Balanced (Medium)"), value: "balanced" },
  { label: bi("高质量（Slow）", "High Quality (Slow)"), value: "quality" },
]);

const audioOptions = computed(() => [
  { label: "AAC 192 kbps", value: "aac_192" },
  { label: "AAC 128 kbps", value: "aac_128" },
  { label: "AAC 256 kbps", value: "aac_256" },
  { label: bi("音频直通（Copy）", "Audio Copy"), value: "copy" },
  { label: bi("静音移除音频", "Mute / Strip Audio"), value: "mute" },
]);

const conflictOptions = computed(() => [
  { label: bi("自动重命名", "Auto Rename"), value: "rename" },
  { label: bi("覆盖已有文件", "Overwrite"), value: "overwrite" },
  { label: bi("跳过已有文件", "Skip Existing"), value: "skip" },
]);

function syncResolutionFromSelect(val: string): void {
  resSelectMode.value = val;
  activePresetId.value = "";
  if (val === "native") {
    options.max_short_edge = null;
  } else if (val === "custom") {
    const parsed = Math.max(144, Math.min(4320, Number(customResEdge.value) || 720));
    customResEdge.value = parsed;
    options.max_short_edge = parsed;
  } else {
    options.max_short_edge = Number(val);
    customResEdge.value = Number(val);
  }
}

function onCustomResInput(event: Event): void {
  const raw = Number((event.target as HTMLInputElement).value);
  if (!Number.isNaN(raw) && raw >= 144 && raw <= 4320) {
    customResEdge.value = raw;
    options.max_short_edge = raw;
    activePresetId.value = "";
  }
}

function syncFpsFromSelect(val: string): void {
  fpsSelectMode.value = val;
  activePresetId.value = "";
  if (val === "native") {
    options.max_fps = null;
  } else if (val === "custom") {
    const parsed = Number(customFpsValue.value);
    options.max_fps = !Number.isNaN(parsed) && parsed > 0 && parsed <= 240 ? parsed : 25;
  } else {
    options.max_fps = Number(val);
    customFpsValue.value = val;
  }
}

function onCustomFpsInput(event: Event): void {
  const str = (event.target as HTMLInputElement).value;
  customFpsValue.value = str;
  const parsed = Number(str);
  if (!Number.isNaN(parsed) && parsed > 0 && parsed <= 240) {
    options.max_fps = parsed;
    activePresetId.value = "";
  }
}

function applyPreset(preset: CompressPresetDef): void {
  if (preset.requiresNvenc && !capabilities.value?.nvenc_available) {
    feedback.message.warning(bi("当前机器未检测到可用的 NVENC 硬编器", "NVENC GPU encoder unavailable on this machine"));
    return;
  }
  activePresetId.value = preset.id;
  Object.assign(options, preset.patch);

  if (options.max_short_edge === null) {
    resSelectMode.value = "native";
  } else if (["2160", "1440", "1080", "720", "540", "480"].includes(String(options.max_short_edge))) {
    resSelectMode.value = String(options.max_short_edge);
    customResEdge.value = options.max_short_edge;
  } else {
    resSelectMode.value = "custom";
    customResEdge.value = options.max_short_edge;
  }

  if (options.max_fps === null) {
    fpsSelectMode.value = "native";
  } else if (["60", "50", "30", "25", "24"].includes(String(options.max_fps))) {
    fpsSelectMode.value = String(options.max_fps);
    customFpsValue.value = String(options.max_fps);
  } else {
    fpsSelectMode.value = "custom";
    customFpsValue.value = String(options.max_fps);
  }
}

async function loadCapabilities(): Promise<void> {
  try {
    capabilities.value = await fetchCompressCapabilities();
    if (
      capabilities.value &&
      !capabilities.value.available_encoders.includes(options.encoder) &&
      capabilities.value.available_encoders.length > 0
    ) {
      options.encoder = capabilities.value.available_encoders[0];
    }
  } catch (error) {
    const msg = error instanceof Error ? error.message : "检测 FFmpeg 能力失败";
    pushGlobalLog({ module: "compress", level: "error", tag: "ENV", message: msg });
  }
}

async function ingestPaths(paths: string[]): Promise<void> {
  if (paths.length === 0 || scanning.value) return;
  scanning.value = true;
  try {
    const data = await scanCompressPaths(paths, true);
    const existing = new Set(queue.value.map((row) => row.meta.path.toLowerCase()));
    let added = 0;
    for (const meta of data.items) {
      const key = meta.path.toLowerCase();
      if (!existing.has(key)) {
        existing.add(key);
        queue.value.push({ meta, selected: true, forceCompress: false });
        added += 1;
      }
    }
    if (!focusedPath.value && queue.value.length > 0) {
      focusedPath.value = queue.value[0].meta.path;
    }
    if (!options.output_dir && queue.value.length > 0) {
      const firstRoot = queue.value[0].meta.root_dir;
      options.output_dir = `${firstRoot}_compressed`;
    }
    pushGlobalLog({
      module: "compress",
      level: added > 0 ? "info" : "warn",
      tag: "SCAN",
      message: bi(
        `导入扫描完成：新增 ${added} 条视频（队列共 ${queue.value.length} 条，总计 ${formatBytes(summaryCounts.value.totalBytes)}）`,
        `Scan finished: added ${added} video(s) (${queue.value.length} in queue, ${formatBytes(summaryCounts.value.totalBytes)})`,
      ),
    });
    if (data.errors.length > 0) {
      feedback.message.warning(
        bi(`有 ${data.errors.length} 个文件未能解析，请查看底部日志`, `${data.errors.length} file(s) failed to probe`),
      );
      for (const err of data.errors.slice(0, 5)) {
        pushGlobalLog({
          module: "compress",
          level: "warn",
          tag: "PROBE",
          message: `${err.path}: ${err.error}`,
        });
      }
    }
  } catch (error) {
    const msg = error instanceof Error ? error.message : "扫描视频文件失败";
    feedback.message.error(msg);
    pushGlobalLog({ module: "compress", level: "error", tag: "SCAN", message: msg });
  } finally {
    scanning.value = false;
  }
}

async function handlePickFiles(): Promise<void> {
  if (isRunning.value || scanning.value) return;
  try {
    const res = await pickVideoFilesDialog();
    if (!res.cancelled && res.paths.length > 0) {
      await ingestPaths(res.paths);
    }
  } catch (error) {
    const msg = error instanceof Error ? error.message : "打开文件选择器失败";
    feedback.message.error(msg);
  }
}

async function handlePickFolder(): Promise<void> {
  if (isRunning.value || scanning.value) return;
  try {
    const res = await pickFolderDialog();
    if (!res.cancelled && res.path) {
      await ingestPaths([res.path]);
    }
  } catch (error) {
    const msg = error instanceof Error ? error.message : "打开目录选择器失败";
    feedback.message.error(msg);
  }
}

async function handlePickOutputDir(): Promise<void> {
  try {
    const res = await pickFolderDialog(options.output_dir || undefined);
    if (!res.cancelled && res.path) {
      options.output_dir = res.path;
    }
  } catch (error) {
    const msg = error instanceof Error ? error.message : "选择输出目录失败";
    feedback.message.error(msg);
  }
}

function handleDrop(event: DragEvent): void {
  isDragging.value = false;
  if (isRunning.value || scanning.value) return;
  const files = Array.from(event.dataTransfer?.files ?? []);
  const paths = files
    .map((f) => (f as File & { path?: string }).path || "")
    .filter((p) => p.length > 0);
  if (paths.length > 0) {
    void ingestPaths(paths);
  } else if (files.length > 0) {
    feedback.message.info(
      bi("浏览器安全限制无法读取拖拽本地路径，请点击上方「选择文件 / 文件夹」", "Browser blocks dragged local paths; please use Pick Files / Folder"),
    );
  }
}

function toggleSelectAll(): void {
  const next = !allSelected.value;
  for (const row of queue.value) {
    row.selected = next;
  }
}

function removeRow(path: string): void {
  queue.value = queue.value.filter((row) => row.meta.path !== path);
  if (focusedPath.value === path) {
    focusedPath.value = queue.value[0]?.meta.path ?? "";
  }
}

function clearQueue(): void {
  if (isRunning.value) return;
  queue.value = [];
  activeJob.value = null;
  focusedPath.value = "";
}

function stopPolling(): void {
  if (pollTimer) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

function syncJobLogs(snap: CompressJobSnapshot): void {
  for (const item of snap.items) {
    if (
      ["completed", "failed", "skipped"].includes(item.status) &&
      !loggedItems.has(`${snap.job_id}:${item.item_id}`)
    ) {
      loggedItems.add(`${snap.job_id}:${item.item_id}`);
      if (item.status === "completed") {
        pushGlobalLog({
          module: "compress",
          level: "success",
          tag: "DONE",
          message: `${item.file_name} | ${formatBytes(item.source_size_bytes)} → ${formatBytes(item.output_size_bytes)} (-${item.saved_pct ?? 0}%) | ${item.target_spec}`,
        });
      } else if (item.status === "failed") {
        pushGlobalLog({
          module: "compress",
          level: "error",
          tag: "FAIL",
          message: `${item.file_name}：${item.message}`,
        });
      }
    }
  }
}

function startPolling(jobId: string): void {
  stopPolling();
  pollTimer = setInterval(async () => {
    try {
      const snap = await fetchCompressJob(jobId);
      activeJob.value = snap;
      syncJobLogs(snap);
      if (snap.status !== "running") {
        stopPolling();
        if (snap.status === "completed") {
          const msg = bi(
            `压制完成：成功 ${snap.completed} 条，跳过 ${snap.skipped} 条，节省 ${formatBytes(snap.saved_bytes)}（-${snap.saved_pct}%）`,
            `Compression complete: ${snap.completed} done, ${snap.skipped} skipped, saved ${formatBytes(snap.saved_bytes)} (-${snap.saved_pct}%)`,
          );
          feedback.message.success(msg);
          pushGlobalLog({ module: "compress", level: "success", tag: "BATCH", message: msg });
        } else if (snap.status === "partial_failed") {
          const msg = bi(
            `压制结束：成功 ${snap.completed} 条，失败 ${snap.failed} 条，请查看日志`,
            `Finished with errors: ${snap.completed} done, ${snap.failed} failed`,
          );
          feedback.message.warning(msg);
          pushGlobalLog({ module: "compress", level: "warn", tag: "BATCH", message: msg });
        } else if (snap.status === "cancelled") {
          const msg = bi("已中止当前压制队列", "Compression queue cancelled");
          feedback.message.info(msg);
          pushGlobalLog({ module: "compress", level: "warn", tag: "CANCEL", message: msg });
        }
      }
    } catch {
      stopPolling();
    }
  }, 500);
}

async function runCompression(testSingle: boolean): Promise<void> {
  if (isRunning.value || scanning.value) return;

  if (!capabilities.value?.ffmpeg_available) {
    feedback.message.error(bi("未检测到 FFmpeg，请先安装并加入系统 PATH", "FFmpeg not found in PATH"));
    return;
  }

  const targetRows = testSingle
    ? testCandidateRow.value
      ? [testCandidateRow.value]
      : []
    : queue.value.filter((row) => row.selected);

  if (targetRows.length === 0) {
    feedback.message.warning(bi("请先导入并勾选至少一条视频", "Please import and select at least one video"));
    return;
  }

  if (options.output_mode === "directory" && !options.output_dir.trim()) {
    feedback.message.warning(bi("请先选择输出目录", "Please choose an output directory"));
    return;
  }

  if (options.output_mode === "replace") {
    if (!options.confirm_replace) {
      feedback.message.warning(bi("请先勾选确认安全原地替换选项", "Please confirm safe in-place replacement first"));
      return;
    }
    const ok = await feedback.confirm({
      title: bi("确认安全原地替换原文件", "Confirm Safe In-Place Replacement"),
      content: bi(
        `即将原地压制替换 ${targetRows.length} 条视频。程序会先压制到临时文件并通过 ffprobe 校验分辨率与时长后才原子覆盖，但仍建议确认已有原片备份。是否继续？`,
        `Replace ${targetRows.length} video(s) in-place? Output is verified via ffprobe before atomic swap. Make sure originals are backed up.`,
      ),
      positiveText: bi("确认替换", "Replace"),
      negativeText: bi("取消", "Cancel"),
    });
    if (!ok) return;
  }

  try {
    loggedItems.clear();
    const snap = await startCompressJob({
      items: targetRows.map((row) => ({
        path: row.meta.path,
        root_dir: row.meta.root_dir,
        relative_path: row.meta.relative_path,
        force_compress: row.forceCompress,
      })),
      options: { ...options },
      test_single: testSingle,
    });
    activeJob.value = snap;
    pushGlobalLog({
      module: "compress",
      level: "info",
      tag: testSingle ? "TEST" : "START",
      message: bi(
        testSingle
          ? `开始试压单条：${targetRows[0].meta.file_name}`
          : `开始批量压制：共 ${targetRows.length} 条（并发 ${options.concurrency} 路，编码器 ${options.encoder}）`,
        testSingle
          ? `Test compressing: ${targetRows[0].meta.file_name}`
          : `Started batch compression: ${targetRows.length} item(s), concurrency ${options.concurrency}, ${options.encoder}`,
      ),
    });
    startPolling(snap.job_id);
  } catch (error) {
    const msg = error instanceof Error ? error.message : "启动压制任务失败";
    feedback.message.error(msg);
    pushGlobalLog({ module: "compress", level: "error", tag: "START", message: msg });
  }
}

async function handleCancelJob(): Promise<void> {
  if (!activeJob.value || !isRunning.value) return;
  try {
    await cancelCompressJob(activeJob.value.job_id);
  } catch (error) {
    const msg = error instanceof Error ? error.message : "取消任务失败";
    feedback.message.error(msg);
  }
}

async function retryFailed(): Promise<void> {
  if (!activeJob.value || isRunning.value) return;
  const failedSet = new Set(
    activeJob.value.items.filter((i) => i.status === "failed").map((i) => i.source_path),
  );
  if (failedSet.size === 0) return;
  for (const row of queue.value) {
    row.selected = failedSet.has(row.meta.path);
  }
  await runCompression(false);
}

async function revealOutput(path: string | null): Promise<void> {
  if (!path) return;
  const folder = path.replace(/[\\/][^\\/]+$/u, "");
  try {
    await openPathInExplorer(folder);
  } catch (error) {
    const msg = error instanceof Error ? error.message : "打开目录失败";
    feedback.message.error(msg);
  }
}

function statusBadgeText(item: CompressJobItemResult | undefined, plan: PreviewPlan): string {
  if (item) {
    const map: Record<CompressJobItemResult["status"], string> = {
      queued: bi("排队中", "Queued"),
      running: `${item.progress_pct.toFixed(0)}%${item.speed ? ` · ${item.speed}` : ""}`,
      completed: bi("已完成", "Done"),
      skipped: bi("已跳过", "Skipped"),
      failed: bi("失败", "Failed"),
      cancelled: bi("已取消", "Cancelled"),
    };
    return map[item.status];
  }
  return plan.action === "skip" ? bi("将跳过", "Skip") : bi("待压制", "Ready");
}

onMounted(() => {
  void loadCapabilities();
});

onBeforeUnmount(() => {
  stopPolling();
});
</script>

<template>
  <div
    class="compress-page"
    :class="{ 'is-dragging': isDragging }"
    @dragover.prevent="isDragging = true"
    @dragleave.self="isDragging = false"
    @drop.prevent="handleDrop"
  >
    <!-- Module Action Header (48px — Aligned with Deliver / Audio / Camera) -->
    <header class="module-head">
      <div class="module-head__left">
        <span class="module-head__title">{{ bi("视频压制", "Video Compress") }}</span>
        <span
          class="env-chip mono"
          :class="{ 'is-ok': capabilities?.ffmpeg_available, 'is-err': capabilities && !capabilities.ffmpeg_available }"
        >
          <span class="env-dot" />
          <template v-if="!capabilities">FFmpeg …</template>
          <template v-else-if="capabilities.ffmpeg_available">
            FFmpeg{{ capabilities.nvenc_available ? " · NVENC" : "" }}
          </template>
          <template v-else>{{ bi("未检测到 FFmpeg", "FFmpeg Missing") }}</template>
        </span>
        <span class="policy-hint">
          {{ bi("只向下压制 · 绝不超分与升帧", "Downscale cap only · No upscale or frame interpolation") }}
        </span>
      </div>

      <div class="module-head__actions">
        <button
          type="button"
          class="studio-btn studio-btn--subtle"
          :disabled="isRunning || scanning"
          @click="handlePickFiles"
        >
          <FileVideo :size="13" />
          <span>{{ bi("添加视频", "Add Files") }}</span>
        </button>

        <button
          type="button"
          class="studio-btn studio-btn--subtle"
          :disabled="isRunning || scanning"
          @click="handlePickFolder"
        >
          <FolderPlus :size="13" />
          <span>{{ bi("导入文件夹", "Add Folder") }}</span>
        </button>

        <NTooltip placement="bottom">
          <template #trigger>
            <button
              type="button"
              class="studio-btn studio-btn--subtle"
              :disabled="isRunning || scanning || !testCandidateRow"
              @click="runCompression(true)"
            >
              <FlaskConical :size="13" />
              <span>{{ bi("试压 1 条", "Test 1 Clip") }}</span>
            </button>
          </template>
          {{
            testCandidateRow
              ? bi(`试压：${testCandidateRow.meta.file_name}`, `Test: ${testCandidateRow.meta.file_name}`)
              : bi("请先添加视频", "Add videos first")
          }}
        </NTooltip>

        <button
          v-if="isRunning"
          type="button"
          class="studio-btn studio-btn--danger"
          @click="handleCancelJob"
        >
          <Square :size="12" fill="currentColor" />
          <span>{{ bi("停止压制", "Stop") }}</span>
        </button>

        <button
          v-else
          type="button"
          class="studio-btn studio-btn--cta"
          :disabled="scanning || summaryCounts.selected === 0"
          @click="runCompression(false)"
        >
          <Play :size="13" fill="currentColor" />
          <span>{{ bi("开始压制", "Start Compress") }}</span>
          <span v-if="summaryCounts.toCompress > 0" class="cta-badge mono">{{ summaryCounts.toCompress }}</span>
        </button>
      </div>
    </header>

    <!-- Active Job Progress Banner -->
    <section v-if="activeJob" class="job-strip">
      <div class="job-strip__info">
        <strong class="job-strip__title">
          <template v-if="activeJob.status === 'running'">
            {{ activeJob.test_single ? bi("正在试压单条…", "Test compressing…") : bi("批量压制进行中…", "Batch compressing…") }}
          </template>
          <template v-else-if="activeJob.status === 'completed'">
            {{ bi("压制完成", "Compression Complete") }}
          </template>
          <template v-else-if="activeJob.status === 'cancelled'">
            {{ bi("任务已取消", "Job Cancelled") }}
          </template>
          <template v-else>
            {{ bi("部分失败", "Completed with Errors") }}
          </template>
        </strong>
        <span class="job-strip__sub mono">
          {{ activeJob.completed }}/{{ activeJob.total }}
          <template v-if="activeJob.skipped > 0"> · {{ bi(`跳过 ${activeJob.skipped}`, `${activeJob.skipped} skipped`) }}</template>
          <template v-if="activeJob.failed > 0"> · {{ bi(`失败 ${activeJob.failed}`, `${activeJob.failed} failed`) }}</template>
          <template v-if="activeJob.before_bytes > 0">
            · {{ formatBytes(activeJob.before_bytes) }} → {{ formatBytes(activeJob.after_bytes) }} (-{{ activeJob.saved_pct }}%)
          </template>
          · {{ activeJob.elapsed_sec }}s
        </span>
      </div>

      <div class="job-strip__bar">
        <div class="progress-track">
          <div
            class="progress-fill"
            :class="`is-${activeJob.status}`"
            :style="{ width: `${activeJob.overall_progress_pct}%` }"
          />
        </div>
        <span class="progress-pct mono">{{ activeJob.overall_progress_pct.toFixed(0) }}%</span>
      </div>

      <button
        v-if="!isRunning && activeJob.failed > 0"
        type="button"
        class="studio-btn studio-btn--subtle studio-btn--sm"
        @click="retryFailed"
      >
        <RotateCcw :size="12" />
        <span>{{ bi("重试失败项", "Retry Failed") }}</span>
      </button>
    </section>

    <!-- Top Configuration Ribbon (Aligned with Deliver & Camera # top-down ergonomics) -->
    <section class="config-ribbon">
      <!-- Row 1: Quick Presets + Advanced Toggle -->
      <div class="ribbon-presets">
        <span class="ribbon-label">{{ bi("常用预设", "Presets") }}</span>
        <div class="preset-strip">
          <NTooltip
            v-for="preset in BUILTIN_PRESETS"
            :key="preset.id"
            placement="bottom"
          >
            <template #trigger>
              <button
                type="button"
                class="preset-chip"
                :class="{
                  'is-active': activePresetId === preset.id,
                  'is-disabled': preset.requiresNvenc && !capabilities?.nvenc_available,
                }"
                :disabled="isRunning"
                @click="applyPreset(preset)"
              >
                <span>{{ bi(preset.labelZh, preset.labelEn) }}</span>
              </button>
            </template>
            {{ bi(preset.descZh, preset.descEn) }}
          </NTooltip>
        </div>

        <button
          type="button"
          class="advanced-toggle-btn"
          :class="{ 'is-open': advancedOpen }"
          @click="advancedOpen = !advancedOpen"
        >
          <ChevronDown v-if="advancedOpen" :size="13" />
          <ChevronRight v-else :size="13" />
          <span>{{ bi("高级参数", "Advanced") }}</span>
          <span class="advanced-toggle-meta mono">
            {{ options.encoder.endsWith("_nvenc") ? "CQ" : "CRF" }} {{ options.crf }} · {{ options.concurrency }}x
          </span>
        </button>
      </div>

      <!-- Row 2: Core Downscale Caps + Encoder + Output Strategy -->
      <div class="ribbon-controls">
        <div class="rule-field rule-field--res">
          <label>{{ bi("分辨率上限（只降不升）", "Max Resolution") }}</label>
          <div class="inline-pair">
            <NSelect
              size="small"
              :value="resSelectMode"
              :options="resolutionOptions"
              :disabled="isRunning"
              @update:value="syncResolutionFromSelect"
            />
            <div v-if="resSelectMode === 'custom'" class="custom-inline">
              <input
                type="number"
                class="studio-input studio-input--mono studio-input--compact"
                :value="customResEdge"
                min="144"
                max="4320"
                step="2"
                :disabled="isRunning"
                @input="onCustomResInput"
              >
              <span class="custom-unit mono">px</span>
            </div>
          </div>
        </div>

        <div class="rule-field rule-field--fps">
          <label>{{ bi("帧率上限（只降不升）", "Max FPS") }}</label>
          <div class="inline-pair">
            <NSelect
              size="small"
              :value="fpsSelectMode"
              :options="fpsOptions"
              :disabled="isRunning"
              @update:value="syncFpsFromSelect"
            />
            <div v-if="fpsSelectMode === 'custom'" class="custom-inline">
              <input
                type="number"
                class="studio-input studio-input--mono studio-input--compact"
                :value="customFpsValue"
                min="1"
                max="240"
                step="0.001"
                :disabled="isRunning"
                @input="onCustomFpsInput"
              >
              <span class="custom-unit mono">fps</span>
            </div>
          </div>
        </div>

        <div class="rule-field rule-field--encoder">
          <label>{{ bi("视频编码器", "Encoder") }}</label>
          <NSelect
            size="small"
            :value="options.encoder"
            :options="encoderOptions"
            :disabled="isRunning"
            @update:value="(v) => { options.encoder = v; activePresetId = ''; }"
          />
        </div>

        <span class="ribbon-divider" aria-hidden="true" />

        <div class="rule-field rule-field--output-mode">
          <label>{{ bi("输出方式", "Output Mode") }}</label>
          <div class="output-mode-tabs">
            <button
              type="button"
              class="mode-pill"
              :class="{ 'is-active': options.output_mode === 'directory' }"
              :disabled="isRunning"
              @click="options.output_mode = 'directory'"
            >
              {{ bi("指定目录", "Folder") }}
            </button>
            <button
              type="button"
              class="mode-pill"
              :class="{ 'is-active': options.output_mode === 'sibling' }"
              :disabled="isRunning"
              @click="options.output_mode = 'sibling'"
            >
              {{ bi("同级后缀", "Sibling") }}
            </button>
            <button
              type="button"
              class="mode-pill mode-pill--danger"
              :class="{ 'is-active': options.output_mode === 'replace' }"
              :disabled="isRunning"
              @click="options.output_mode = 'replace'"
            >
              {{ bi("原地替换", "Replace") }}
            </button>
          </div>
        </div>

        <div v-if="options.output_mode === 'directory'" class="rule-field rule-field--output-target">
          <label>{{ bi("输出目录", "Output Directory") }}</label>
          <div class="dir-row">
            <input
              v-model="options.output_dir"
              type="text"
              class="studio-input studio-input--mono"
              :placeholder="bi('选择压制输出目录…', 'Select output folder…')"
              :disabled="isRunning"
            >
            <button
              type="button"
              class="studio-btn studio-btn--subtle studio-btn--sm"
              :disabled="isRunning"
              @click="handlePickOutputDir"
            >
              <FolderOpen :size="12" />
            </button>
            <NCheckbox v-model:checked="options.preserve_structure" :disabled="isRunning" class="inline-check">
              {{ bi("保层级", "Keep Tree") }}
            </NCheckbox>
          </div>
        </div>

        <div v-else-if="options.output_mode === 'sibling'" class="rule-field rule-field--suffix">
          <label>{{ bi("输出文件名后缀", "Filename Suffix") }}</label>
          <input
            v-model="options.sibling_suffix"
            type="text"
            class="studio-input studio-input--mono"
            :disabled="isRunning"
          >
        </div>

        <div v-else class="replace-inline-bar">
          <ShieldAlert :size="14" class="replace-warning__icon" />
          <span>{{ bi("先压临时文件并经 ffprobe 校验通过后原子覆盖原片", "Verified via ffprobe before atomic overwrite") }}</span>
          <NCheckbox v-model:checked="options.confirm_replace" :disabled="isRunning">
            {{ bi("已确认有备份，允许原地替换", "Confirm backup & replace") }}
          </NCheckbox>
        </div>
      </div>

      <!-- Row 3 (Collapsible): Advanced Parameters -->
      <div v-if="advancedOpen" class="ribbon-advanced">
        <div class="rule-field rule-field--xs">
          <label>{{ options.encoder.endsWith("_nvenc") ? "CQ (14-34)" : "CRF (14-34)" }}</label>
          <input
            v-model.number="options.crf"
            type="number"
            min="14"
            max="34"
            class="studio-input studio-input--mono"
            :disabled="isRunning"
            @input="activePresetId = ''"
          >
        </div>

        <div class="rule-field rule-field--sm">
          <label>{{ bi("峰值上限 (Mbps)", "Maxrate (Mbps)") }}</label>
          <input
            :value="options.maxrate_mbps ?? ''"
            type="number"
            min="0.5"
            max="100"
            step="0.5"
            :placeholder="bi('不限', 'None')"
            class="studio-input studio-input--mono"
            :disabled="isRunning"
            @input="(e) => { const v = (e.target as HTMLInputElement).value; options.maxrate_mbps = v ? Number(v) : null; activePresetId = ''; }"
          >
        </div>

        <div class="rule-field rule-field--md">
          <label>{{ bi("编码速度", "Speed") }}</label>
          <NSelect
            size="small"
            :value="options.speed_preset"
            :options="speedOptions"
            :disabled="isRunning"
            @update:value="(v) => { options.speed_preset = v; activePresetId = ''; }"
          />
        </div>

        <div class="rule-field rule-field--xs">
          <label>{{ bi("并发 (1-4)", "Workers") }}</label>
          <input
            v-model.number="options.concurrency"
            type="number"
            min="1"
            max="4"
            class="studio-input studio-input--mono"
            :disabled="isRunning"
          >
        </div>

        <div class="rule-field rule-field--md">
          <label>{{ bi("音频处理", "Audio") }}</label>
          <NSelect
            size="small"
            :value="options.audio_mode"
            :options="audioOptions"
            :disabled="isRunning"
            @update:value="(v) => { options.audio_mode = v; activePresetId = ''; }"
          />
        </div>

        <div v-if="options.output_mode !== 'replace'" class="rule-field rule-field--sm">
          <label>{{ bi("同名冲突", "Conflict") }}</label>
          <NSelect
            size="small"
            :value="options.conflict_mode"
            :options="conflictOptions"
            :disabled="isRunning"
            @update:value="(v) => { options.conflict_mode = v; }"
          />
        </div>

        <div class="advanced-checks">
          <NCheckbox v-model:checked="options.skip_if_compliant" :disabled="isRunning">
            {{ bi("已达标低码自动跳过", "Skip compliant") }}
          </NCheckbox>
          <NCheckbox v-model:checked="options.faststart" :disabled="isRunning">
            {{ bi("MP4 FastStart", "FastStart") }}
          </NCheckbox>
          <NCheckbox v-model:checked="options.strip_data_streams" :disabled="isRunning">
            {{ bi("剔除无用轨道", "Strip data tracks") }}
          </NCheckbox>
        </div>
      </div>
    </section>

    <!-- Full-Width Queue & Preview Table -->
    <section class="queue-pane">
      <div class="queue-toolbar">
        <div class="segmented">
          <button
            type="button"
            class="seg-btn"
            :class="{ 'is-active': filterMode === 'all' }"
            @click="filterMode = 'all'"
          >
            {{ bi("全部", "All") }} <span class="mono">{{ summaryCounts.total }}</span>
          </button>
          <button
            type="button"
            class="seg-btn"
            :class="{ 'is-active': filterMode === 'compress' }"
            @click="filterMode = 'compress'"
          >
            {{ bi("待压制", "Compress") }} <span class="mono">{{ summaryCounts.toCompress }}</span>
          </button>
          <button
            type="button"
            class="seg-btn"
            :class="{ 'is-active': filterMode === 'skip' }"
            @click="filterMode = 'skip'"
          >
            {{ bi("将跳过", "Skip") }} <span class="mono">{{ summaryCounts.toSkip }}</span>
          </button>
          <button
            v-if="activeJob"
            type="button"
            class="seg-btn"
            :class="{ 'is-active': filterMode === 'done' }"
            @click="filterMode = 'done'"
          >
            {{ bi("结果", "Results") }} <span class="mono">{{ activeJob.completed + activeJob.failed }}</span>
          </button>
        </div>

        <div class="queue-toolbar__right">
          <span v-if="summaryCounts.total > 0" class="queue-size mono">
            {{ bi("已选", "Selected") }} {{ summaryCounts.selected }} · {{ formatBytes(summaryCounts.totalBytes) }}
          </span>
          <button
            v-if="queue.length > 0"
            type="button"
            class="icon-text-btn"
            :disabled="isRunning"
            @click="clearQueue"
          >
            <Trash2 :size="12" />
            <span>{{ bi("清空", "Clear") }}</span>
          </button>
        </div>
      </div>

      <div class="queue-header">
        <div class="col-check">
          <NCheckbox :checked="allSelected" :disabled="queue.length === 0 || isRunning" @update:checked="toggleSelectAll" />
        </div>
        <div>{{ bi("视频素材", "Video Clip") }}</div>
        <div>{{ bi("规格变化预判（原 → 压后）", "Spec Plan (Source → Target)") }}</div>
        <div>{{ bi("体积 / 收益", "Size / Saved") }}</div>
        <div>{{ bi("状态", "Status") }}</div>
        <div class="col-ops" />
      </div>

      <div class="queue-scroll">
        <div v-if="queue.length === 0" class="queue-empty">
          <FileVideo :size="28" class="queue-empty__icon" />
          <p class="queue-empty__title">{{ bi("导入母带或成片开始批量压制", "Import videos or folders to compress") }}</p>
          <p class="queue-empty__sub">
            {{
              bi(
                "支持 MP4 / MOV / MKV / MXF，入队即自动检测分辨率、帧率与码率；严格只降不升，绝不超分放大或插帧。",
                "Supports MP4 / MOV / MKV / MXF with automatic ffprobe inspection. Strictly downscale-only.",
              )
            }}
          </p>
          <div class="queue-empty__actions">
            <button type="button" class="studio-btn studio-btn--subtle" @click="handlePickFiles">
              <FileVideo :size="13" />
              <span>{{ bi("选择视频文件", "Pick Video Files") }}</span>
            </button>
            <button type="button" class="studio-btn studio-btn--subtle" @click="handlePickFolder">
              <FolderPlus :size="13" />
              <span>{{ bi("递归导入文件夹", "Import Folder") }}</span>
            </button>
          </div>
        </div>

        <div
          v-for="{ row, plan, jobItem } in filteredRows"
          :key="row.meta.path"
          class="queue-row"
          :class="{
            'is-focused': focusedPath === row.meta.path,
            'is-skip': !jobItem && plan.action === 'skip',
            'is-completed': jobItem?.status === 'completed',
            'is-failed': jobItem?.status === 'failed',
          }"
          @click="focusedPath = row.meta.path"
        >
          <div class="col-check" @click.stop>
            <NCheckbox v-model:checked="row.selected" :disabled="isRunning" />
          </div>

          <div class="col-name">
            <div class="clip-title mono" :title="row.meta.path">{{ row.meta.file_name }}</div>
            <div class="clip-sub mono">
              <span>{{ formatDuration(row.meta.duration_sec) }}</span>
              <span>·</span>
              <span>{{ (row.meta.total_bitrate_kbps / 1000).toFixed(1) }} Mbps</span>
              <span>·</span>
              <span>{{ row.meta.video_codec.toUpperCase() }}</span>
              <span v-if="row.meta.relative_path !== row.meta.file_name" class="clip-rel" :title="row.meta.relative_path">
                · {{ row.meta.relative_path }}
              </span>
            </div>
          </div>

          <div class="col-spec mono">
            <div class="spec-line">
              <span class="spec-src">{{ row.meta.width }}×{{ row.meta.height }} · {{ formatFps(row.meta.fps) }}fps</span>
              <ArrowRight :size="11" class="spec-arrow" />
              <span
                class="spec-dst"
                :class="{ 'is-changed': plan.will_scale || plan.will_change_fps, 'is-skip': plan.action === 'skip' }"
              >
                {{ plan.target_width }}×{{ plan.target_height }} · {{ formatFps(plan.target_fps) }}fps
              </span>
            </div>
            <div v-if="plan.clamped_resolution || plan.clamped_fps || plan.warnings.length > 0" class="spec-notes">
              <span v-if="plan.clamped_resolution" class="note-tag">
                {{ bi("不放大", "No upscale") }}
              </span>
              <span v-if="plan.clamped_fps" class="note-tag">
                {{ bi("不升帧", "No FPS up") }}
              </span>
              <span v-for="(warn, wi) in plan.warnings" :key="wi" class="note-tag note-tag--warn" :title="warn">
                <AlertTriangle :size="10" />
                {{ bi("非整数倍降帧", "Non-integer FPS") }}
              </span>
            </div>
          </div>

          <div class="col-size mono">
            <span>{{ formatBytes(row.meta.size_bytes) }}</span>
            <template v-if="jobItem?.output_size_bytes !== null && jobItem?.output_size_bytes !== undefined">
              <span class="size-after">
                → {{ formatBytes(jobItem.output_size_bytes) }}
                <strong class="size-saved">(-{{ jobItem.saved_pct }}%)</strong>
              </span>
            </template>
            <span v-else-if="plan.action === 'skip'" class="size-hint">
              {{ bi("已低码", "Low bitrate") }}
            </span>
          </div>

          <div class="col-status">
            <span
              class="status-pill mono"
              :class="`is-${jobItem ? jobItem.status : plan.action}`"
              :title="jobItem?.message || plan.skip_reason || ''"
            >
              {{ statusBadgeText(jobItem, plan) }}
            </span>
            <div v-if="jobItem?.status === 'running'" class="mini-progress">
              <div class="mini-progress__fill" :style="{ width: `${jobItem.progress_pct}%` }" />
            </div>
          </div>

          <div class="col-ops" @click.stop>
            <NTooltip v-if="jobItem?.output_path" placement="left">
              <template #trigger>
                <button type="button" class="row-icon-btn" @click="revealOutput(jobItem.output_path)">
                  <FolderOpen :size="13" />
                </button>
              </template>
              {{ bi("打开输出目录", "Open Output Folder") }}
            </NTooltip>
            <button
              v-if="!isRunning"
              type="button"
              class="row-icon-btn"
              :title="bi('从队列移除', 'Remove')"
              @click="removeRow(row.meta.path)"
            >
              <Trash2 :size="13" />
            </button>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped lang="scss">
.compress-page {
  display: flex;
  flex: 1 1 auto;
  min-height: 0;
  flex-direction: column;
  background: var(--bg-canvas);
}

.compress-page.is-dragging {
  outline: 2px dashed var(--accent);
  outline-offset: -6px;
}

.module-head {
  display: flex;
  height: 48px;
  flex: 0 0 48px;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 0 20px;
  border-bottom: 1px solid var(--border-hairline);
  background: var(--bg-canvas);
}

.module-head__left {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 10px;
}

.module-head__title {
  color: var(--text-primary);
  font-size: 14px;
  font-weight: 600;
  white-space: nowrap;
}

.env-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 9px;
  border: 1px solid var(--border-hairline);
  border-radius: 6px;
  background: var(--bg-input);
  color: var(--text-secondary);
  font-size: 11.5px;
  white-space: nowrap;
}

.env-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--text-muted);
}

.env-chip.is-ok .env-dot {
  background: var(--tone-success);
}

.env-chip.is-err {
  border-color: var(--tone-danger-border);
  background: var(--tone-danger-soft);
  color: var(--tone-danger);
}

.env-chip.is-err .env-dot {
  background: var(--tone-danger);
}

.policy-hint {
  overflow: hidden;
  color: var(--text-muted);
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.module-head__actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.job-strip {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 16px;
  padding: 9px 20px;
  border-bottom: 1px solid var(--border-hairline);
  background: var(--bg-surface);
}

.job-strip__info {
  display: flex;
  min-width: 220px;
  flex-direction: column;
  gap: 2px;
}

.job-strip__title {
  color: var(--text-primary);
  font-size: 12.5px;
  font-weight: 600;
}

.job-strip__sub {
  color: var(--text-secondary);
  font-size: 11.5px;
}

.job-strip__bar {
  display: flex;
  flex: 1 1 auto;
  align-items: center;
  gap: 10px;
}

.progress-track {
  height: 6px;
  flex: 1 1 auto;
  overflow: hidden;
  border-radius: 999px;
  background: var(--border-subtle);
}

.progress-fill {
  height: 100%;
  border-radius: 999px;
  background: var(--accent);
  transition: width 0.2s ease;
}

.progress-fill.is-completed {
  background: var(--tone-success);
}

.progress-fill.is-partial_failed {
  background: var(--tone-warning);
}

.progress-fill.is-cancelled {
  background: var(--text-muted);
}

.progress-pct {
  min-width: 36px;
  color: var(--text-secondary);
  font-size: 12px;
  text-align: right;
}

/* Top Configuration Ribbon (L0 Canvas — clearly separated from L2 48px Header) */
.config-ribbon {
  display: flex;
  flex: 0 0 auto;
  flex-direction: column;
  border-bottom: 1px solid var(--border-hairline);
  background: transparent;
}

.ribbon-presets {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 9px 20px;
  border-bottom: 1px solid var(--border-hairline);
}

.ribbon-label {
  color: var(--text-muted);
  font-size: 11.5px;
  font-weight: 500;
  white-space: nowrap;
}

.preset-strip {
  display: flex;
  flex: 1 1 auto;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
}

.preset-chip {
  display: inline-flex;
  height: 26px;
  align-items: center;
  padding: 0 11px;
  border: 1px solid var(--border-subtle);
  border-radius: 6px;
  background: var(--bg-input);
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
  transition: border-color 0.14s ease, background-color 0.14s ease, color 0.14s ease;
}

.preset-chip:hover:not(:disabled) {
  border-color: var(--border-strong);
  background: var(--bg-hover);
  color: var(--text-primary);
}

.preset-chip.is-active {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}

.preset-chip.is-disabled {
  opacity: 0.45;
}

.advanced-toggle-btn {
  display: inline-flex;
  height: 26px;
  align-items: center;
  gap: 5px;
  margin-left: auto;
  padding: 0 9px;
  border: 1px solid var(--border-hairline);
  border-radius: 6px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 11.5px;
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
  transition: border-color 0.14s ease, background-color 0.14s ease, color 0.14s ease;
}

.advanced-toggle-btn:hover,
.advanced-toggle-btn.is-open {
  border-color: var(--border-subtle);
  background: var(--bg-hover);
  color: var(--text-primary);
}

.advanced-toggle-meta {
  color: var(--text-muted);
  font-size: 10.5px;
}

.ribbon-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 12px;
  padding: 10px 20px 12px;
}

.ribbon-divider {
  width: 1px;
  height: 28px;
  align-self: flex-end;
  margin: 0 2px;
  background: var(--border-subtle);
}

.rule-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.rule-field label {
  color: var(--text-muted);
  font-size: 11px;
  white-space: nowrap;
}

.rule-field--res {
  min-width: 168px;
}

.rule-field--fps {
  min-width: 168px;
}

.rule-field--encoder {
  width: 224px;
}

.rule-field--output-mode {
  width: 204px;
}

.rule-field--output-target {
  flex: 1 1 280px;
  min-width: 240px;
}

.rule-field--suffix {
  width: 170px;
}

.rule-field--xs {
  width: 96px;
}

.rule-field--sm {
  width: 126px;
}

.rule-field--md {
  width: 158px;
}

.inline-pair {
  display: flex;
  align-items: center;
  gap: 6px;
}

.inline-pair > :first-child {
  width: 168px;
}

.studio-input {
  width: 100%;
  height: 28px;
  padding: 0 9px;
  border: 1px solid var(--border-subtle);
  border-radius: 6px;
  background: var(--bg-input);
  color: var(--text-primary);
  font-size: 12px;
  outline: none;
  transition: border-color 0.14s ease, background-color 0.14s ease;
}

.studio-input:focus {
  border-color: var(--accent-border);
  background: var(--bg-input-focus);
}

.studio-input--mono {
  font-family: var(--font-mono);
}

.studio-input--compact {
  width: 78px;
}

.custom-inline {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}

.custom-unit {
  color: var(--text-muted);
  font-size: 11px;
}

.output-mode-tabs {
  display: grid;
  height: 28px;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 2px;
  padding: 2px;
  border: 1px solid var(--border-hairline);
  border-radius: 6px;
  background: var(--bg-track);
}

.mode-pill {
  height: 22px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 11.5px;
  font-weight: 500;
  cursor: pointer;
  transition: background-color 0.14s ease, color 0.14s ease;
}

.mode-pill.is-active {
  background: var(--bg-track-active);
  color: var(--text-primary);
  box-shadow: var(--shadow-track-active);
}

.mode-pill--danger.is-active {
  background: var(--tone-danger-soft);
  color: var(--tone-danger);
}

.dir-row {
  display: flex;
  align-items: center;
  gap: 6px;
}

.inline-check {
  flex: 0 0 auto;
  margin-left: 4px;
}

.replace-inline-bar {
  display: flex;
  flex: 1 1 320px;
  min-height: 28px;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  padding: 4px 10px;
  border: 1px solid var(--tone-danger-border);
  border-radius: 6px;
  background: var(--tone-danger-soft);
  color: var(--text-primary);
  font-size: 11.5px;
}

.replace-warning__icon {
  flex: 0 0 auto;
  color: var(--tone-danger);
}

.ribbon-advanced {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 12px;
  padding: 10px 20px 12px;
  border-top: 1px solid var(--border-hairline);
  background: var(--bg-surface);
}

.advanced-checks {
  display: flex;
  height: 28px;
  flex-wrap: wrap;
  align-items: center;
  gap: 14px;
  margin-left: 4px;
}

/* Full-width Queue Area */
.queue-pane {
  display: flex;
  flex: 1 1 auto;
  min-width: 0;
  min-height: 0;
  flex-direction: column;
}

.queue-toolbar {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 9px 20px;
  border-bottom: 1px solid var(--border-hairline);
}

.segmented {
  display: inline-flex;
  padding: 2px;
  border: 1px solid var(--border-hairline);
  border-radius: 7px;
  background: var(--bg-track);
  gap: 2px;
}

.seg-btn {
  display: inline-flex;
  height: 26px;
  align-items: center;
  gap: 5px;
  padding: 0 10px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  cursor: pointer;
  transition: background-color 0.14s ease, color 0.14s ease;
}

.seg-btn:hover {
  color: var(--text-primary);
}

.seg-btn.is-active {
  background: var(--bg-track-active);
  color: var(--text-primary);
  font-weight: 500;
  box-shadow: var(--shadow-track-active);
}

.queue-toolbar__right {
  display: flex;
  align-items: center;
  gap: 12px;
}

.queue-size {
  color: var(--text-muted);
  font-size: 11.5px;
}

.icon-text-btn {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 4px 8px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--text-muted);
  font-size: 12px;
  cursor: pointer;
}

.icon-text-btn:hover:not(:disabled) {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.icon-text-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.queue-header {
  display: grid;
  flex: 0 0 auto;
  grid-template-columns: 32px minmax(220px, 1.45fr) minmax(260px, 1.4fr) 170px 130px 58px;
  align-items: center;
  gap: 12px;
  padding: 8px 20px;
  border-bottom: 1px solid var(--border-hairline);
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 500;
}

.queue-scroll {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
}

.queue-empty {
  display: flex;
  height: 100%;
  min-height: 240px;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 32px 24px;
  text-align: center;
}

.queue-empty__icon {
  color: var(--text-muted);
  opacity: 0.7;
}

.queue-empty__title {
  margin: 0;
  color: var(--text-primary);
  font-size: 14px;
  font-weight: 600;
}

.queue-empty__sub {
  max-width: 480px;
  margin: 0;
  color: var(--text-muted);
  font-size: 12.5px;
  line-height: 1.6;
}

.queue-empty__actions {
  display: flex;
  gap: 10px;
  margin-top: 8px;
}

.queue-row {
  display: grid;
  grid-template-columns: 32px minmax(220px, 1.45fr) minmax(260px, 1.4fr) 170px 130px 58px;
  align-items: center;
  gap: 12px;
  min-height: 50px;
  padding: 8px 20px;
  border-bottom: 1px solid var(--border-hairline);
  cursor: pointer;
  transition: background-color 0.12s ease;
}

.queue-row:hover {
  background: var(--bg-hover);
}

.queue-row.is-focused {
  background: var(--bg-nav-active);
}

.queue-row.is-skip {
  opacity: 0.72;
}

.col-check {
  display: flex;
  align-items: center;
  justify-content: center;
}

.col-name {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 3px;
}

.clip-title {
  overflow: hidden;
  color: var(--text-primary);
  font-size: 12.5px;
  font-weight: 500;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.clip-sub {
  display: flex;
  align-items: center;
  gap: 5px;
  overflow: hidden;
  color: var(--text-muted);
  font-size: 11px;
  white-space: nowrap;
}

.clip-rel {
  overflow: hidden;
  text-overflow: ellipsis;
}

.col-spec {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 4px;
}

.spec-line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  font-size: 11.5px;
}

.spec-src {
  color: var(--text-secondary);
}

.spec-arrow {
  color: var(--text-muted);
}

.spec-dst {
  color: var(--text-primary);
}

.spec-dst.is-changed {
  color: var(--accent);
  font-weight: 600;
}

.spec-dst.is-skip {
  color: var(--text-muted);
}

.spec-notes {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}

.note-tag {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 1px 6px;
  border: 1px solid var(--border-hairline);
  border-radius: 4px;
  background: var(--bg-input);
  color: var(--text-muted);
  font-size: 10.5px;
}

.note-tag--warn {
  border-color: var(--tone-warning-border);
  background: var(--tone-warning-soft);
  color: var(--tone-warning);
}

.col-size {
  display: flex;
  flex-direction: column;
  gap: 2px;
  color: var(--text-secondary);
  font-size: 11.5px;
}

.size-after {
  color: var(--text-primary);
  font-size: 11px;
}

.size-saved {
  color: var(--tone-success);
  font-weight: 600;
}

.size-hint {
  color: var(--text-muted);
  font-size: 10.5px;
}

.col-status {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.status-pill {
  display: inline-flex;
  width: fit-content;
  align-items: center;
  padding: 2px 8px;
  border: 1px solid var(--border-hairline);
  border-radius: 999px;
  background: var(--bg-input);
  color: var(--text-secondary);
  font-size: 11px;
}

.status-pill.is-compress,
.status-pill.is-running {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent);
}

.status-pill.is-completed {
  border-color: var(--tone-success-border);
  background: var(--tone-success-soft);
  color: var(--tone-success);
}

.status-pill.is-failed {
  border-color: var(--tone-danger-border);
  background: var(--tone-danger-soft);
  color: var(--tone-danger);
}

.mini-progress {
  width: 96px;
  height: 3px;
  overflow: hidden;
  border-radius: 999px;
  background: var(--border-subtle);
}

.mini-progress__fill {
  height: 100%;
  background: var(--accent);
  transition: width 0.2s ease;
}

.col-ops {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 4px;
}

.row-icon-btn {
  display: inline-flex;
  width: 24px;
  height: 24px;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
}

.row-icon-btn:hover {
  background: var(--bg-active);
  color: var(--text-primary);
}
</style>

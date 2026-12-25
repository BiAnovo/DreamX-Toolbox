<script setup lang="ts">
import {
  Disc3,
  Download,
  ExternalLink,
  FolderOpen,
  FolderPlus,
  Music,
  Pause,
  Play,
  RefreshCw,
  Trash2,
  Upload,
  X,
} from "@lucide/vue";
import { NSelect, NTooltip } from "naive-ui";
import { computed, onBeforeUnmount, ref, watch } from "vue";

import { useAppFeedback } from "@/composables/useAppFeedback";
import { useI18n } from "@/i18n";
import { pushGlobalLog } from "@/shell/useGlobalLogs";
import DxBadge from "@/ui/DxBadge.vue";
import DxEmptyDropzone from "@/ui/DxEmptyDropzone.vue";
import DxModuleHeader from "@/ui/DxModuleHeader.vue";
import DxSegmented from "@/ui/DxSegmented.vue";

import {
  buildOutputFileName,
  decodeAudioFile,
  extractArtistText,
  formatBytes,
  isSupportedAudioFileName,
  type NcmMetadata,
  type NcmNamingMode,
  SUPPORTED_AUDIO_ACCEPT,
} from "./ncm";

interface NcmJobItem {
  id: string;
  inputName: string;
  outputName: string;
  inputSize: number;
  outputSize: number;
  format: string;
  status: "working" | "done" | "error";
  message: string;
  downloadUrl: string;
  coverUrl: string;
  metadata: NcmMetadata | null;
  audioData: Uint8Array | null;
  exportedPath: string;
}

interface SaveFilesResult {
  cancelled?: boolean;
  directory?: string;
  savedCount: number;
  savedPaths: string[];
  errors: Array<{ name: string; error: string }>;
}

interface DreamXDesktopNcmBridge {
  pickDirectory?: (initialDir?: string) => Promise<{ cancelled: boolean; path: string | null }>;
  saveFilesToDirectory?: (payload: {
    directory: string;
    files: Array<{ name: string; bytes: Uint8Array }>;
  }) => Promise<SaveFilesResult>;
  openPath?: (targetPath: string) => Promise<{ ok: boolean; error?: string }>;
}

interface FsWritableStream {
  write: (data: Uint8Array) => Promise<void>;
  close: () => Promise<void>;
}

interface FsFileHandle {
  createWritable: () => Promise<FsWritableStream>;
}

interface FsDirectoryHandle {
  name: string;
  getFileHandle: (name: string, options?: { create?: boolean }) => Promise<FsFileHandle>;
}

interface FileSystemEntryLike {
  isFile: boolean;
  isDirectory: boolean;
  file?: (success: (file: File) => void, error?: (err: unknown) => void) => void;
  createReader?: () => {
    readEntries: (
      success: (entries: FileSystemEntryLike[]) => void,
      error?: (err: unknown) => void,
    ) => void;
  };
}

const feedback = useAppFeedback();
const { bi } = useI18n();

const fileInput = ref<HTMLInputElement | null>(null);
const jobs = ref<NcmJobItem[]>([]);
const isWorking = ref(false);
const isExporting = ref(false);
const isDragging = ref(false);
const filterMode = ref<"all" | "done" | "error">("all");
const namingMode = ref<NcmNamingMode>("source");
const outputDir = ref<string>("");
const lastExportedDir = ref<string>("");
const playingJobId = ref<string>("");
const isAudioPaused = ref(false);
const playingCurrentSec = ref(0);
const playingDurationSec = ref(0);
const playingProgress = ref(0);

let previewAudio: HTMLAudioElement | null = null;
let dragDepth = 0;

const activePlayingJob = computed<NcmJobItem | null>(() =>
  jobs.value.find((job) => job.id === playingJobId.value) ?? null,
);

function formatClock(sec: number): string {
  if (!Number.isFinite(sec) || sec <= 0) return "00:00";
  const total = Math.floor(sec);
  const mins = Math.floor(total / 60);
  const rem = total % 60;
  return `${String(mins).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
}

function getDesktopBridge(): DreamXDesktopNcmBridge | undefined {
  return (window as Window & { dreamxDesktop?: DreamXDesktopNcmBridge }).dreamxDesktop;
}

const hasDesktopSave = computed(() => {
  const bridge = getDesktopBridge();
  return Boolean(bridge?.pickDirectory && bridge?.saveFilesToDirectory);
});

const namingOptions = computed(() => [
  { label: bi("保留原文件名", "Keep Original Filename"), value: "source" },
  { label: bi("歌手 - 歌名（按元数据）", "Artist - Title (Metadata)"), value: "metadata" },
]);

const doneJobs = computed(() => jobs.value.filter((job) => job.status === "done"));
const errorJobs = computed(() => jobs.value.filter((job) => job.status === "error"));

const filteredJobs = computed(() => {
  if (filterMode.value === "done") return doneJobs.value;
  if (filterMode.value === "error") return errorJobs.value;
  return jobs.value;
});

const formatCounts = computed(() => {
  const counts: Record<string, number> = {};
  for (const job of doneJobs.value) {
    counts[job.format] = (counts[job.format] ?? 0) + 1;
  }
  return counts;
});

const filterOptions = computed(() => [
  { id: "all" as const, label: bi("全部", "All"), count: jobs.value.length },
  { id: "done" as const, label: bi("已解锁", "Unlocked"), count: doneJobs.value.length },
  { id: "error" as const, label: bi("失败", "Failed"), count: errorJobs.value.length },
]);

const dropzonePills = computed(() => [
  "NCM · QMC · MFLAC · MGG",
  "FLAC / MP3 / OGG",
  bi("零上传纯本地", "Offline & Local"),
]);

function formatTone(fmt: string): "success" | "accent" | "warning" | "danger" | "neutral" {
  const lower = fmt.toLowerCase();
  if (lower === "flac") return "success";
  if (lower === "mp3") return "accent";
  if (lower === "ogg" || lower === "wav" || lower === "m4a") return "warning";
  if (lower === "err" || lower === "bin") return "danger";
  return "neutral";
}

const totalOutputBytes = computed(() =>
  doneJobs.value.reduce((sum, job) => sum + job.outputSize, 0),
);

watch(namingMode, (mode) => {
  for (const job of jobs.value) {
    if (job.status === "done") {
      job.outputName = buildOutputFileName(
        job.inputName,
        job.format.toLowerCase(),
        job.metadata,
        mode,
      );
    }
  }
});

function stopPreview(): void {
  if (previewAudio) {
    previewAudio.pause();
    previewAudio.removeAttribute("src");
    previewAudio.load();
    previewAudio = null;
  }
  playingJobId.value = "";
  isAudioPaused.value = false;
  playingCurrentSec.value = 0;
  playingDurationSec.value = 0;
  playingProgress.value = 0;
}

function togglePreview(job: NcmJobItem): void {
  if (job.status !== "done" || !job.downloadUrl) return;

  if (playingJobId.value === job.id && previewAudio) {
    if (previewAudio.paused) {
      void previewAudio.play().catch(() => {
        stopPreview();
        feedback.message.error(bi("音频试听启动失败", "Failed to start audio preview"));
      });
    } else {
      previewAudio.pause();
    }
    return;
  }

  stopPreview();
  const audio = new Audio(job.downloadUrl);

  const syncProgress = () => {
    if (playingJobId.value !== job.id) return;
    const duration = Number.isFinite(audio.duration) ? audio.duration : 0;
    playingDurationSec.value = duration;
    playingCurrentSec.value = Number.isFinite(audio.currentTime) ? audio.currentTime : 0;
    playingProgress.value = duration > 0
      ? Math.min(100, Math.max(0, (playingCurrentSec.value / duration) * 100))
      : 0;
  };

  audio.addEventListener("loadedmetadata", syncProgress);
  audio.addEventListener("timeupdate", syncProgress);
  audio.addEventListener("play", () => {
    if (playingJobId.value === job.id) {
      isAudioPaused.value = false;
    }
  });
  audio.addEventListener("pause", () => {
    if (playingJobId.value === job.id && !audio.ended) {
      isAudioPaused.value = true;
    }
  });
  audio.addEventListener("ended", () => {
    if (playingJobId.value === job.id) {
      stopPreview();
    }
  });
  audio.addEventListener("error", () => {
    if (playingJobId.value === job.id) {
      stopPreview();
    }
    feedback.message.error(bi("当前浏览器无法直接试听该音频格式", "Cannot preview this audio format in browser"));
  });

  previewAudio = audio;
  playingJobId.value = job.id;
  isAudioPaused.value = false;
  void audio.play().catch(() => {
    stopPreview();
    feedback.message.error(bi("音频试听启动失败", "Failed to start audio preview"));
  });
}

function handleSeekInput(event: Event): void {
  if (!previewAudio) return;
  const pct = Number((event.target as HTMLInputElement).value);
  const duration = Number.isFinite(previewAudio.duration) ? previewAudio.duration : 0;
  if (!Number.isFinite(pct) || duration <= 0) return;
  const nextTime = (Math.min(100, Math.max(0, pct)) / 100) * duration;
  previewAudio.currentTime = nextTime;
  playingCurrentSec.value = nextTime;
  playingProgress.value = Math.min(100, Math.max(0, pct));
}

function revokeJobUrls(job: NcmJobItem): void {
  if (job.downloadUrl) {
    URL.revokeObjectURL(job.downloadUrl);
    job.downloadUrl = "";
  }
  if (job.coverUrl) {
    URL.revokeObjectURL(job.coverUrl);
    job.coverUrl = "";
  }
  job.audioData = null;
}

function removeJob(jobId: string): void {
  if (isWorking.value || isExporting.value) return;
  const idx = jobs.value.findIndex((item) => item.id === jobId);
  if (idx === -1) return;
  if (playingJobId.value === jobId) {
    stopPreview();
  }
  revokeJobUrls(jobs.value[idx]);
  jobs.value.splice(idx, 1);
}

function resetJobs(): void {
  if (isWorking.value || isExporting.value) return;
  stopPreview();
  for (const job of jobs.value) {
    revokeJobUrls(job);
  }
  jobs.value = [];
  lastExportedDir.value = "";
}

function triggerPicker(): void {
  if (isWorking.value || isExporting.value) return;
  fileInput.value?.click();
}

function jobTitle(job: NcmJobItem): string {
  const musicName = typeof job.metadata?.musicName === "string" ? job.metadata.musicName.trim() : "";
  return musicName || job.inputName.replace(/\.[^.]+$/, "");
}

function jobSubline(job: NcmJobItem): string {
  const artist = extractArtistText(job.metadata);
  const album = typeof job.metadata?.album === "string" ? job.metadata.album.trim() : "";
  if (artist && album) return `${artist} · ${album}`;
  if (artist) return artist;
  if (album) return album;
  return job.inputName;
}

async function processAudioFiles(incoming: File[]): Promise<void> {
  const supportedFiles = incoming.filter((file) => isSupportedAudioFileName(file.name));
  const skippedCount = incoming.length - supportedFiles.length;

  if (!supportedFiles.length) {
    if (incoming.length > 0) {
      const msg = bi(
        "未检测到支持的加密音频文件（支持 .ncm / .qmc* / .mflac* / .mgg*）",
        "No supported files found (.ncm / .qmc* / .mflac* / .mgg*)",
      );
      feedback.message.warning(msg);
    }
    return;
  }

  isWorking.value = true;
  let successCount = 0;
  let failCount = 0;

  for (const file of supportedFiles) {
    const job: NcmJobItem = {
      id: `${file.name}-${file.lastModified}-${Math.random().toString(16).slice(2)}`,
      inputName: file.name,
      outputName: bi("解析中…", "Decoding…"),
      inputSize: file.size,
      outputSize: 0,
      format: "…",
      status: "working",
      message: bi("正在还原音频内容…", "Decrypting audio stream…"),
      downloadUrl: "",
      coverUrl: "",
      metadata: null,
      audioData: null,
      exportedPath: "",
    };

    jobs.value.push(job);
    const reactiveJob = jobs.value[jobs.value.length - 1];

    try {
      const result = await decodeAudioFile(file);
      const blobBuffer = new ArrayBuffer(result.audioData.byteLength);
      new Uint8Array(blobBuffer).set(result.audioData);
      const blob = new Blob([blobBuffer], { type: result.mimeType });

      reactiveJob.metadata = result.metadata;
      reactiveJob.outputName = buildOutputFileName(
        file.name,
        result.format,
        result.metadata,
        namingMode.value,
      );
      reactiveJob.format = result.format.toUpperCase();
      reactiveJob.outputSize = result.audioData.byteLength;

      if (result.coverData && result.coverMimeType) {
        const coverBuffer = new ArrayBuffer(result.coverData.byteLength);
        new Uint8Array(coverBuffer).set(result.coverData);
        reactiveJob.coverUrl = URL.createObjectURL(new Blob([coverBuffer], { type: result.coverMimeType }));
      }

      if (result.format === "bin") {
        reactiveJob.status = "error";
        reactiveJob.message = bi(
          "已解密，但未识别出支持的音频头部。",
          "Decrypted, but failed to identify a supported audio header.",
        );
        failCount += 1;
      } else {
        reactiveJob.status = "done";
        reactiveJob.message = bi("已无损解锁，可试听或导出。", "Losslessly unlocked; ready to preview or export.");
        reactiveJob.downloadUrl = URL.createObjectURL(blob);
        reactiveJob.audioData = result.audioData;
        successCount += 1;
      }
    } catch (error) {
      reactiveJob.outputName = bi("转换失败", "Failed");
      reactiveJob.format = "ERR";
      reactiveJob.status = "error";
      reactiveJob.message = error instanceof Error ? error.message : bi("处理时发生未知错误。", "Unknown error during decode.");
      failCount += 1;
    }
  }

  isWorking.value = false;

  const summary = failCount > 0
    ? `音频解锁完成：成功 ${successCount} 首，失败 ${failCount} 首${skippedCount > 0 ? `，已忽略 ${skippedCount} 个不支持的文件` : ""}`
    : `音频解锁完成：成功 ${successCount} 首${skippedCount > 0 ? `，已忽略 ${skippedCount} 个不支持的文件` : ""}`;

  pushGlobalLog({
    module: "ncm",
    level: failCount > 0 ? "warn" : "success",
    tag: "DECODE",
    message: summary,
  });

  if (failCount > 0) {
    feedback.message.warning(
      bi(
        `已完成解锁：成功 ${successCount} 首，失败 ${failCount} 首`,
        `Decoded ${successCount} track(s), ${failCount} failed`,
      ),
    );
  } else {
    feedback.message.success(
      bi(`已无损解锁 ${successCount} 首音频`, `Unlocked ${successCount} track(s)`),
    );
  }
}

async function handleFileInputChange(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement;
  const files = Array.from(input.files ?? []);
  input.value = "";
  await processAudioFiles(files);
}

async function readEntryFiles(entry: FileSystemEntryLike): Promise<File[]> {
  if (entry.isFile && entry.file) {
    return new Promise((resolve) => {
      entry.file!(
        (file) => resolve([file]),
        () => resolve([]),
      );
    });
  }

  if (entry.isDirectory && entry.createReader) {
    const reader = entry.createReader();
    const collected: File[] = [];
    const readBatch = (): Promise<FileSystemEntryLike[]> =>
      new Promise((resolve) => {
        reader.readEntries(
          (entries) => resolve(entries),
          () => resolve([]),
        );
      });

    let batch = await readBatch();
    while (batch.length > 0) {
      for (const child of batch) {
        const childFiles = await readEntryFiles(child);
        collected.push(...childFiles);
      }
      batch = await readBatch();
    }
    return collected;
  }

  return [];
}

function handleDragEnter(event: DragEvent): void {
  if (!event.dataTransfer?.types.includes("Files")) return;
  dragDepth += 1;
  isDragging.value = true;
}

function handleDragLeave(): void {
  dragDepth = Math.max(0, dragDepth - 1);
  if (dragDepth === 0) {
    isDragging.value = false;
  }
}

async function handleDrop(event: DragEvent): Promise<void> {
  dragDepth = 0;
  isDragging.value = false;
  if (isWorking.value || isExporting.value) return;

  const items = Array.from(event.dataTransfer?.items ?? []);
  const files: File[] = [];

  for (const item of items) {
    const entryGetter = (item as DataTransferItem & { webkitGetAsEntry?: () => FileSystemEntryLike | null }).webkitGetAsEntry;
    const entry = entryGetter ? entryGetter.call(item) : null;
    if (entry) {
      const nested = await readEntryFiles(entry);
      files.push(...nested);
    } else {
      const file = item.getAsFile();
      if (file) files.push(file);
    }
  }

  if (!files.length && event.dataTransfer?.files.length) {
    files.push(...Array.from(event.dataTransfer.files));
  }

  await processAudioFiles(files);
}

function downloadSingleJob(job: NcmJobItem): void {
  if (!job.downloadUrl || job.status !== "done") return;
  const link = document.createElement("a");
  link.href = job.downloadUrl;
  link.download = job.outputName;
  link.click();
}

async function pickOutputDirectory(): Promise<string | null> {
  const bridge = getDesktopBridge();
  if (bridge?.pickDirectory) {
    const res = await bridge.pickDirectory(outputDir.value || undefined);
    if (!res.cancelled && res.path) {
      outputDir.value = res.path;
      return res.path;
    }
    return null;
  }

  try {
    const res = await fetch("/api/directories/pick", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ initial_directory: outputDir.value || null }),
    });
    if (res.ok) {
      const data = (await res.json()) as { cancelled?: boolean; path?: string | null };
      if (!data.cancelled && data.path) {
        outputDir.value = data.path;
        return data.path;
      }
    }
  } catch {
    // Fallback to browser download mode when backend dialog is unavailable.
  }
  return null;
}

async function openExportedDirectory(): Promise<void> {
  const target = lastExportedDir.value || outputDir.value;
  if (!target) return;

  const bridge = getDesktopBridge();
  if (bridge?.openPath) {
    const res = await bridge.openPath(target);
    if (!res.ok) {
      feedback.message.error(res.error || bi("无法打开目录", "Unable to open folder"));
    }
    return;
  }

  try {
    await fetch("/api/directories/open", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ path: target }),
    });
  } catch {
    feedback.message.warning(bi("当前环境不支持自动打开系统目录", "Cannot open folder automatically in browser"));
  }
}

async function exportAll(): Promise<void> {
  const ready = doneJobs.value;
  if (!ready.length || isWorking.value || isExporting.value) return;

  const bridge = getDesktopBridge();
  if (bridge?.saveFilesToDirectory && bridge.pickDirectory) {
    let targetDir = outputDir.value.trim();
    if (!targetDir) {
      const picked = await pickOutputDirectory();
      if (!picked) return;
      targetDir = picked;
    }

    isExporting.value = true;
    try {
      const payloadFiles = ready
        .filter((job) => job.audioData !== null)
        .map((job) => ({
          name: job.outputName,
          bytes: job.audioData!,
        }));

      const res = await bridge.saveFilesToDirectory({
        directory: targetDir,
        files: payloadFiles,
      });

      if (res.cancelled) return;
      lastExportedDir.value = res.directory || targetDir;

      ready.forEach((job, idx) => {
        if (res.savedPaths[idx]) {
          job.exportedPath = res.savedPaths[idx];
        }
      });

      if (res.errors.length > 0) {
        const msg = `音频批量导出完成：成功 ${res.savedCount} 首，失败 ${res.errors.length} 首（${lastExportedDir.value}）`;
        pushGlobalLog({ module: "ncm", level: "warn", tag: "EXPORT", message: msg });
        feedback.message.warning(
          bi(
            `已导出 ${res.savedCount} 首，${res.errors.length} 首写入失败`,
            `Exported ${res.savedCount} file(s), ${res.errors.length} failed`,
          ),
        );
      } else {
        const msg = `音频批量导出完成：已保存 ${res.savedCount} 首至 ${lastExportedDir.value}`;
        pushGlobalLog({ module: "ncm", level: "success", tag: "EXPORT", message: msg });
        feedback.message.success(
          bi(`已导出 ${res.savedCount} 首音频到目标目录`, `Exported ${res.savedCount} audio file(s)`),
        );
      }
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      pushGlobalLog({ module: "ncm", level: "error", tag: "EXPORT", message: `音频导出失败：${detail}` });
      feedback.message.error(bi(`导出失败：${detail}`, `Export failed: ${detail}`));
    } finally {
      isExporting.value = false;
    }
    return;
  }

  // Browser File System Access API fallback (Chromium)
  const picker = (window as Window & { showDirectoryPicker?: (opts?: { mode?: string }) => Promise<FsDirectoryHandle> })
    .showDirectoryPicker;
  if (typeof picker === "function") {
    isExporting.value = true;
    try {
      const dirHandle = await picker({ mode: "readwrite" });
      let savedCount = 0;
      const usedNames = new Set<string>();

      for (const job of ready) {
        if (!job.audioData) continue;
        let finalName = job.outputName;
        let suffix = 1;
        while (usedNames.has(finalName.toLowerCase())) {
          const dot = job.outputName.lastIndexOf(".");
          const stem = dot > 0 ? job.outputName.slice(0, dot) : job.outputName;
          const ext = dot > 0 ? job.outputName.slice(dot) : "";
          finalName = `${stem} (${suffix})${ext}`;
          suffix += 1;
        }
        usedNames.add(finalName.toLowerCase());

        const fileHandle = await dirHandle.getFileHandle(finalName, { create: true });
        const writable = await fileHandle.createWritable();
        await writable.write(job.audioData);
        await writable.close();
        savedCount += 1;
      }

      const msg = `音频批量导出完成：已保存 ${savedCount} 首至 ${dirHandle.name}`;
      pushGlobalLog({ module: "ncm", level: "success", tag: "EXPORT", message: msg });
      feedback.message.success(bi(`已导出 ${savedCount} 首音频`, `Exported ${savedCount} audio file(s)`));
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") {
        return;
      }
      // Fallback to sequential browser downloads if directory write fails
      ready.forEach((job, index) => {
        window.setTimeout(() => downloadSingleJob(job), index * 120);
      });
    } finally {
      isExporting.value = false;
    }
    return;
  }

  // Universal browser fallback
  ready.forEach((job, index) => {
    window.setTimeout(() => downloadSingleJob(job), index * 120);
  });
  pushGlobalLog({
    module: "ncm",
    level: "success",
    tag: "EXPORT",
    message: `音频批量下载已触发：共 ${ready.length} 首`,
  });
}

onBeforeUnmount(() => {
  stopPreview();
  for (const job of jobs.value) {
    revokeJobUrls(job);
  }
});
</script>

<template>
  <div
    class="ncm-page"
    @dragenter.prevent="handleDragEnter"
    @dragover.prevent
    @dragleave.prevent="handleDragLeave"
    @drop.prevent="handleDrop"
  >
    <input
      ref="fileInput"
      class="sr-only"
      type="file"
      :accept="SUPPORTED_AUDIO_ACCEPT"
      multiple
      @change="handleFileInputChange"
    >

    <!-- Full-page drag overlay -->
    <div v-if="isDragging" class="ncm-drop-overlay" aria-hidden="true">
      <div class="ncm-drop-overlay__card">
        <Upload :size="24" />
        <strong>{{ bi("松开以导入加密音频文件或文件夹", "Drop encrypted audio files or folders to unlock") }}</strong>
        <span>{{ bi("支持 NCM / QMC / MFLAC / MGG，自动递归扫描文件夹并纯本地无损还原", "Supports NCM / QMC / MFLAC / MGG · Recursive folder scan · Local lossless unlock") }}</span>
      </div>
    </div>

    <!-- Module Action Header (48px — Unified DxModuleHeader) -->
    <DxModuleHeader :title="bi('音频格式转换', 'Audio Format Converter')">
      <template #meta>
        <DxBadge variant="outline">
          <Disc3 :size="12" />
          <span>{{ bi("NCM / QMC / MFLAC / MGG · 纯本地无损", "NCM / QMC / MFLAC / MGG · Local Lossless") }}</span>
        </DxBadge>
      </template>

      <template #actions>
        <button
          type="button"
          class="studio-btn studio-btn--subtle"
          :disabled="isWorking || isExporting"
          @click="triggerPicker"
        >
          <FolderPlus :size="13" />
          <span>{{ bi("添加音频文件", "Add Audio Files") }}</span>
        </button>

        <button
          v-if="lastExportedDir"
          type="button"
          class="studio-btn studio-btn--subtle"
          @click="openExportedDirectory"
        >
          <ExternalLink :size="13" />
          <span>{{ bi("打开导出目录", "Open Folder") }}</span>
        </button>

        <button
          type="button"
          class="studio-btn studio-btn--ghost"
          :disabled="isWorking || isExporting || jobs.length === 0"
          @click="resetJobs"
        >
          <Trash2 :size="13" />
          <span>{{ bi("清空", "Clear") }}</span>
        </button>

        <button
          type="button"
          class="studio-btn studio-btn--cta"
          :disabled="isWorking || isExporting || doneJobs.length === 0"
          @click="exportAll"
        >
          <RefreshCw v-if="isExporting || isWorking" :size="13" class="is-spin" />
          <Download v-else :size="13" />
          <span>{{ hasDesktopSave ? bi("批量导出到目录", "Export to Folder") : bi("全部导出", "Export All") }}</span>
          <span v-if="doneJobs.length > 0" class="cta-badge mono">{{ doneJobs.length }}</span>
        </button>
      </template>
    </DxModuleHeader>

    <!-- Config Ribbon -->
    <section class="rule-ribbon">
      <div class="rule-field rule-field--naming">
        <label>{{ bi("导出命名方式", "Output Naming") }}</label>
        <NSelect
          size="small"
          :value="namingMode"
          :options="namingOptions"
          :disabled="isExporting"
          @update:value="(v) => { namingMode = v; }"
        />
      </div>

      <div v-if="hasDesktopSave" class="rule-field rule-field--dir">
        <label>{{ bi("默认导出目录（留空则在导出时弹窗选择）", "Default Export Folder (optional)") }}</label>
        <div class="dir-input-group">
          <input
            :value="outputDir"
            type="text"
            readonly
            class="studio-input studio-input--mono"
            :placeholder="bi('点击「选择目录」或导出时现选…', 'Choose a folder or pick on export…')"
          >
          <button
            type="button"
            class="studio-btn studio-btn--subtle"
            :disabled="isExporting"
            @click="pickOutputDirectory"
          >
            <FolderOpen :size="13" />
            <span>{{ bi("选择目录", "Browse") }}</span>
          </button>
          <button
            v-if="outputDir"
            type="button"
            class="studio-btn studio-btn--ghost icon-only-btn"
            :title="bi('清除预设目录', 'Clear folder')"
            @click="outputDir = ''"
          >
            <X :size="13" />
          </button>
        </div>
      </div>

      <div class="ribbon-hint">
        <span>{{ bi("支持 NCM / QMC / MFLAC / MGG，自动识别 FLAC / MP3 / OGG / WAV / M4A 原始音轨，不做二次转码。", "Supports NCM / QMC / MFLAC / MGG. Restores original FLAC / MP3 / OGG / WAV / M4A without re-encoding.") }}</span>
      </div>
    </section>

    <!-- Filter & Stats Bar -->
    <div v-if="jobs.length > 0" class="ncm-toolbar">
      <DxSegmented v-model="filterMode" :options="filterOptions" />

      <div class="dist-chips">
        <span
          v-for="(count, fmt) in formatCounts"
          :key="fmt"
          class="dist-chip mono"
        >
          <strong>{{ fmt }}</strong> {{ count }}
        </span>
        <span v-if="totalOutputBytes > 0" class="dist-chip mono">
          {{ bi("总计", "Total") }} <strong>{{ formatBytes(totalOutputBytes) }}</strong>
        </span>
      </div>
    </div>

    <!-- Main Scroll Area: Empty Dropzone OR Gridless Track Table -->
    <div class="ncm-list-scroll">
      <DxEmptyDropzone
        v-if="jobs.length === 0"
        clickable
        :title="bi('拖入 NCM / QMC / MFLAC / MGG 文件或文件夹，或点击选择', 'Drop NCM / QMC / MFLAC / MGG files or folders, or click to select')"
        :description="bi('解密全部在本地完成，按原始音轨直接还原为 FLAC / MP3 / OGG / WAV / M4A，支持试听与一键批量导出。', 'Decrypted 100% locally into original FLAC / MP3 / OGG / WAV / M4A without quality loss. Supports preview and batch export.')"
        :pills="dropzonePills"
        @click="triggerPicker"
      >
        <template #icon>
          <Disc3 :size="26" />
        </template>
      </DxEmptyDropzone>

      <template v-else>
        <div class="ncm-header">
          <div>{{ bi("曲目信息", "Track") }}</div>
          <div>{{ bi("导出文件名", "Output Filename") }}</div>
          <div>{{ bi("格式 / 体积", "Format / Size") }}</div>
          <div>{{ bi("状态", "Status") }}</div>
          <div class="align-right">{{ bi("操作", "Actions") }}</div>
        </div>

        <div v-if="filteredJobs.length === 0" class="ncm-empty-filter">
          {{ bi("当前筛选下暂无曲目记录", "No tracks match the current filter") }}
        </div>

        <div v-else>
          <div
            v-for="job in filteredJobs"
            :key="job.id"
            class="ncm-row"
            :class="[`is-${job.status}`, { 'is-playing': playingJobId === job.id }]"
          >
            <div class="ncm-track-cell">
              <div class="ncm-cover">
                <img v-if="job.coverUrl" :src="job.coverUrl" :alt="jobTitle(job)">
                <Music v-else :size="14" />
              </div>
              <div class="ncm-track-text">
                <span class="ncm-track-title" :title="jobTitle(job)">{{ jobTitle(job) }}</span>
                <span class="ncm-track-sub" :title="jobSubline(job)">{{ jobSubline(job) }}</span>
              </div>
            </div>

            <div class="ncm-output-cell">
              <span class="ncm-output-name mono" :title="job.outputName">{{ job.outputName }}</span>
              <span v-if="job.status === 'error'" class="ncm-error-note" :title="job.message">
                {{ job.message }}
              </span>
              <span v-else-if="job.exportedPath" class="ncm-exported-note mono" :title="job.exportedPath">
                {{ job.exportedPath }}
              </span>
            </div>

            <div class="ncm-format-cell mono">
              <DxBadge :tone="formatTone(job.format)" mono>
                {{ job.format }}
              </DxBadge>
              <span class="size-text">{{ formatBytes(job.outputSize || job.inputSize) }}</span>
            </div>

            <div>
              <DxBadge
                :tone="job.status === 'done' ? 'success' : job.status === 'working' ? 'accent' : 'danger'"
              >
                <RefreshCw v-if="job.status === 'working'" :size="11" class="is-spin" />
                <span>
                  {{
                    job.status === "done"
                      ? bi("已解锁", "Unlocked")
                      : job.status === "working"
                        ? bi("解码中", "Decoding")
                        : bi("失败", "Failed")
                  }}
                </span>
              </DxBadge>
            </div>

            <div class="ncm-row-actions">
              <NTooltip placement="top">
                <template #trigger>
                  <button
                    type="button"
                    class="row-icon-btn"
                    :class="{ 'is-active': playingJobId === job.id }"
                    :disabled="job.status !== 'done'"
                    :aria-label="playingJobId === job.id && !isAudioPaused ? bi('暂停试听', 'Pause preview') : bi('本地试听', 'Preview audio')"
                    @click="togglePreview(job)"
                  >
                    <Pause v-if="playingJobId === job.id && !isAudioPaused" :size="13" />
                    <Play v-else :size="13" />
                  </button>
                </template>
                {{ playingJobId === job.id && !isAudioPaused ? bi("暂停试听", "Pause") : bi("试听音频", "Preview") }}
              </NTooltip>

              <NTooltip placement="top">
                <template #trigger>
                  <button
                    type="button"
                    class="row-icon-btn"
                    :disabled="job.status !== 'done'"
                    :aria-label="bi('下载此曲目', 'Download track')"
                    @click="downloadSingleJob(job)"
                  >
                    <Download :size="13" />
                  </button>
                </template>
                {{ bi("单独下载", "Download") }}
              </NTooltip>

              <NTooltip placement="top">
                <template #trigger>
                  <button
                    type="button"
                    class="row-icon-btn row-icon-btn--danger"
                    :disabled="isWorking || isExporting"
                    :aria-label="bi('移除', 'Remove')"
                    @click="removeJob(job.id)"
                  >
                    <X :size="13" />
                  </button>
                </template>
                {{ bi("从列表移除", "Remove") }}
              </NTooltip>
            </div>

            <div
              v-if="playingJobId === job.id"
              class="ncm-row-progress"
              :style="{ width: `${playingProgress}%` }"
            />
          </div>
        </div>
      </template>
    </div>

    <!-- On-Demand Mini Playback Progress Bar -->
    <section
      v-if="activePlayingJob"
      class="ncm-player-bar"
      :aria-label="bi('音频试听进度条', 'Audio preview progress bar')"
    >
      <div class="ncm-player-bar__meta">
        <div class="ncm-cover ncm-cover--sm">
          <img v-if="activePlayingJob.coverUrl" :src="activePlayingJob.coverUrl" :alt="jobTitle(activePlayingJob)">
          <Music v-else :size="12" />
        </div>
        <button
          type="button"
          class="row-icon-btn is-active"
          :aria-label="isAudioPaused ? bi('继续播放', 'Resume playback') : bi('暂停播放', 'Pause playback')"
          @click="togglePreview(activePlayingJob)"
        >
          <Play v-if="isAudioPaused" :size="13" />
          <Pause v-else :size="13" />
        </button>
        <span class="ncm-player-bar__title" :title="jobTitle(activePlayingJob)">
          {{ jobTitle(activePlayingJob) }}
        </span>
      </div>

      <div class="ncm-player-bar__scrub">
        <span class="ncm-player-time mono">{{ formatClock(playingCurrentSec) }}</span>
        <div class="ncm-scrub-track">
          <div class="ncm-scrub-fill" :style="{ width: `${playingProgress}%` }" />
          <input
            class="ncm-scrub-input"
            type="range"
            min="0"
            max="100"
            step="0.2"
            :value="playingProgress"
            :disabled="playingDurationSec <= 0"
            :aria-label="bi('拖动调整播放进度', 'Seek playback position')"
            @input="handleSeekInput"
          >
        </div>
        <span class="ncm-player-time mono">{{ formatClock(playingDurationSec) }}</span>
      </div>

      <button
        type="button"
        class="row-icon-btn"
        :title="bi('停止并关闭试听条', 'Stop and close player')"
        :aria-label="bi('停止并关闭试听条', 'Stop and close player')"
        @click="stopPreview"
      >
        <X :size="13" />
      </button>
    </section>
  </div>
</template>

<style scoped lang="scss">
.ncm-page {
  position: relative;
  display: flex;
  flex: 1 1 auto;
  min-height: 0;
  flex-direction: column;
  background: var(--bg-canvas);
}

.ncm-drop-overlay {
  position: absolute;
  inset: 0;
  z-index: 40;
  display: grid;
  place-items: center;
  background: var(--bg-backdrop);
  backdrop-filter: blur(4px);
}

.ncm-drop-overlay__card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 28px 40px;
  border: 1.5px dashed var(--accent);
  border-radius: var(--radius-lg);
  background: var(--bg-elevated);
  color: var(--text-primary);
  text-align: center;
}

.ncm-drop-overlay__card span {
  color: var(--text-secondary);
  font-size: 12px;
}

.rule-ribbon {
  display: flex;
  flex: 0 0 auto;
  align-items: flex-end;
  gap: 14px;
  flex-wrap: wrap;
  padding: 12px var(--page-px);
  border-bottom: 1px solid var(--border-hairline);
}

.rule-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.rule-field label {
  color: var(--text-muted);
  font-size: 11px;
}

.rule-field--naming {
  width: 220px;
}

.rule-field--dir {
  flex: 1 1 320px;
  max-width: 520px;
}

.dir-input-group {
  display: flex;
  align-items: center;
  gap: 6px;
}

.icon-only-btn {
  width: 30px;
  padding: 0;
}

.ribbon-hint {
  display: flex;
  min-height: 30px;
  align-items: center;
  margin-left: auto;
  color: var(--text-muted);
  font-size: 11.5px;
}

.ncm-toolbar {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px var(--page-px);
  border-bottom: 1px solid var(--border-hairline);
}

.dist-chips {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.dist-chip {
  padding: 2px 8px;
  border: 1px solid var(--border-hairline);
  border-radius: 5px;
  background: var(--bg-input);
  color: var(--text-secondary);
  font-size: 11px;
}

.dist-chip strong {
  color: var(--accent);
  font-weight: 600;
}

.ncm-list-scroll {
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  padding: 0 var(--page-px) 24px;
}

.ncm-header,
.ncm-row {
  display: grid;
  grid-template-columns: minmax(220px, 1.3fr) minmax(200px, 1.2fr) 136px 86px 104px;
  align-items: center;
  gap: 14px;
}

.ncm-header {
  position: sticky;
  top: 0;
  z-index: 2;
  height: 36px;
  border-bottom: 1px solid var(--border-subtle);
  background: var(--bg-canvas);
  color: var(--text-muted);
  font-size: 11px;
}

.align-right {
  text-align: right;
}

.ncm-row {
  position: relative;
  min-height: 52px;
  padding: 7px 0;
  border-bottom: 1px solid var(--border-hairline);
  font-size: 12px;
  transition: background-color 110ms ease;
}

.ncm-row:hover {
  background: var(--bg-hover);
}

.ncm-row.is-playing {
  background: var(--accent-soft);
}

.ncm-row-progress {
  position: absolute;
  left: 0;
  bottom: 0;
  height: 2px;
  background: var(--brand-gradient);
  pointer-events: none;
  transition: width 90ms linear;
}

.ncm-cover--sm {
  width: 24px;
  height: 24px;
  flex: 0 0 24px;
  border-radius: 5px;
}

.ncm-player-bar {
  display: flex;
  height: 42px;
  flex: 0 0 42px;
  align-items: center;
  gap: 14px;
  padding: 0 20px;
  border-top: 1px solid var(--border-hairline);
  background: var(--bg-elevated);
}

.ncm-player-bar__meta {
  display: flex;
  min-width: 0;
  max-width: 280px;
  align-items: center;
  gap: 8px;
}

.ncm-player-bar__title {
  overflow: hidden;
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 500;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ncm-player-bar__scrub {
  display: flex;
  min-width: 0;
  flex: 1 1 auto;
  align-items: center;
  gap: 10px;
}

.ncm-player-time {
  flex: 0 0 auto;
  color: var(--text-muted);
  font-size: 11px;
}

.ncm-scrub-track {
  position: relative;
  display: flex;
  height: 16px;
  flex: 1 1 auto;
  align-items: center;
}

.ncm-scrub-track::before {
  content: "";
  position: absolute;
  left: 0;
  right: 0;
  height: 3px;
  border-radius: 99px;
  background: var(--bg-track);
}

.ncm-scrub-fill {
  position: absolute;
  left: 0;
  height: 3px;
  border-radius: 99px;
  background: var(--brand-gradient);
  pointer-events: none;
  transition: width 80ms linear;
}

.ncm-scrub-input {
  position: relative;
  z-index: 1;
  width: 100%;
  height: 16px;
  margin: 0;
  appearance: none;
  background: transparent;
  cursor: pointer;
}

.ncm-scrub-input::-webkit-slider-thumb {
  width: 10px;
  height: 10px;
  border: 0;
  border-radius: 50%;
  appearance: none;
  background: var(--accent);
  box-shadow: 0 0 0 2px var(--bg-elevated);
  transition: transform 110ms ease;
}

.ncm-scrub-input:hover::-webkit-slider-thumb {
  transform: scale(1.2);
}

.ncm-track-cell {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 10px;
}

.ncm-cover {
  display: inline-flex;
  width: 34px;
  height: 34px;
  flex: 0 0 34px;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  border: 1px solid var(--border-hairline);
  border-radius: 6px;
  background: var(--bg-surface);
  color: var(--text-muted);
}

.ncm-cover img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.ncm-track-text {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 2px;
}

.ncm-track-title {
  overflow: hidden;
  color: var(--text-primary);
  font-weight: 500;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ncm-track-sub {
  overflow: hidden;
  color: var(--text-muted);
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ncm-output-cell {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 2px;
}

.ncm-output-name {
  overflow: hidden;
  color: var(--text-secondary);
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ncm-error-note {
  overflow: hidden;
  color: var(--tone-danger);
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ncm-exported-note {
  overflow: hidden;
  color: var(--tone-success);
  font-size: 10.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ncm-format-cell {
  display: flex;
  align-items: center;
  gap: 7px;
}

.size-text {
  color: var(--text-muted);
  font-size: 11.5px;
}

.ncm-row-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 4px;
}

.row-icon-btn {
  display: inline-flex;
  width: 26px;
  height: 26px;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 1px solid transparent;
  border-radius: 5px;
  background: transparent;
  color: var(--text-secondary);
  transition: background-color 110ms ease, color 110ms ease, border-color 110ms ease;
}

.row-icon-btn:hover:not(:disabled) {
  border-color: var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-primary);
}

.row-icon-btn.is-active {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent);
}

.row-icon-btn--danger:hover:not(:disabled) {
  border-color: var(--tone-danger-border);
  background: var(--tone-danger-soft);
  color: var(--tone-danger);
}

.row-icon-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}

.ncm-empty-filter {
  display: grid;
  min-height: 180px;
  place-items: center;
  color: var(--text-muted);
}

.is-spin {
  animation: ncm-spin 750ms linear infinite;
}

@keyframes ncm-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>

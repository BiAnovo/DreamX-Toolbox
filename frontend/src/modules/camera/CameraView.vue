<script setup lang="ts">
import {
  ArrowRight,
  Camera,
  Check,
  Code2,
  Play,
  RefreshCw,
  Sparkles,
  Upload,
} from "@lucide/vue";
import { NCheckbox, NSelect } from "naive-ui";
import { computed, onMounted, reactive, ref } from "vue";

import { useAppFeedback } from "@/composables/useAppFeedback";
import { useI18n } from "@/i18n";
import { pushGlobalLog } from "@/shell/useGlobalLogs";
import DxBadge, { type BadgeTone } from "@/ui/DxBadge.vue";
import DxModuleHeader from "@/ui/DxModuleHeader.vue";
import DxSegmented from "@/ui/DxSegmented.vue";

import {
  autoInferCameraRule,
  buildRuleFromTokenClick,
  CAMERA_RULE_PRESETS,
  DEFAULT_CAMERA_PATTERN,
  extractFileNameOnly,
  type FileNameToken,
  testCameraPattern,
  tokenizeFileName,
} from "./patternBuilder";

interface CameraClipItem {
  file_name: string;
  file_path: string;
  current_value: string;
  target_value?: string | null;
  status: "will_change" | "unchanged" | "unmatched" | "audio_skipped" | "duplicate" | "changed" | "failed";
  detail?: string | null;
}

interface CameraScanResult {
  mode: "resolve";
  project: string;
  scope: "root" | "current";
  pattern: string;
  target_property: string;
  applied: boolean;
  saved: boolean | null;
  total_scanned: number;
  will_change: number;
  unchanged: number;
  unmatched: number;
  audio_skipped: number;
  duplicate_skipped: number;
  failed: number;
  camera_distribution: Record<string, number>;
  items: CameraClipItem[];
}

const feedback = useAppFeedback();
const { bi } = useI18n();
const loading = ref(false);
const applying = ref(false);
const result = ref<CameraScanResult | null>(null);
const scanError = ref("");
const filterMode = ref<"all" | "changes" | "unmatched">("all");

const sampleInput = ref("A003_C012_0628.mov");
const ruleSummary = ref({
  zh: "提取文件名开头、后跟 3 位数字的机位字母（ARRI / RED / Sony 常用）",
  en: "Leading camera letter followed by 3 digits (ARRI / RED / Sony)",
});
const activePresetId = ref<string | null>("reel-letter");
const showAdvancedRegex = ref(false);
const isSampleDragging = ref(false);

const config = reactive({
  scope: "root" as "root" | "current",
  pattern: DEFAULT_CAMERA_PATTERN,
  target_property: "Camera #",
  dedupe_by_path: true,
  save_project: true,
});

const scopeOptions = computed(() => [
  { label: bi("整个媒体池根目录", "Entire Media Pool Root"), value: "root" },
  { label: bi("当前选中媒体池文件夹", "Current Media Pool Bin"), value: "current" },
]);

const presetOptions = computed(() =>
  CAMERA_RULE_PRESETS.map((preset) => ({
    label: bi(preset.labelZh, preset.labelEn),
    value: preset.id,
  })),
);

const cleanSampleName = computed(() => extractFileNameOnly(sampleInput.value));
const sampleTokens = computed<FileNameToken[]>(() => tokenizeFileName(cleanSampleName.value));
const liveTest = computed(() => testCameraPattern(config.pattern, cleanSampleName.value));

const canSampleFromPool = computed(() =>
  Boolean(result.value?.items.some((item) => item.status !== "audio_skipped" && item.file_name)),
);

const filteredItems = computed(() => {
  const items = result.value?.items ?? [];
  if (filterMode.value === "changes") {
    return items.filter((item) => item.status === "will_change" || item.status === "changed");
  }
  if (filterMode.value === "unmatched") {
    return items.filter((item) => item.status === "unmatched" || item.status === "failed");
  }
  return items;
});

const statusToneMap: Record<CameraClipItem["status"], BadgeTone> = {
  will_change: "accent",
  changed: "success",
  unchanged: "success",
  unmatched: "warning",
  audio_skipped: "neutral",
  duplicate: "neutral",
  failed: "danger",
};

const filterOptions = computed(() => [
  { id: "all" as const, label: bi("全部", "All"), count: result.value?.total_scanned ?? 0 },
  {
    id: "changes" as const,
    label: result.value?.applied ? bi("已写入", "Updated") : bi("待写入", "Pending"),
    count: result.value?.will_change ?? 0,
  },
  { id: "unmatched" as const, label: bi("未匹配", "Unmatched"), count: result.value?.unmatched ?? 0 },
]);

const statusLabelMap = computed<Record<CameraClipItem["status"], string>>(() => ({
  will_change: bi("待写入", "Pending"),
  changed: bi("已写入", "Updated"),
  unchanged: bi("已正确", "Matched"),
  unmatched: bi("未匹配", "Unmatched"),
  audio_skipped: bi("忽略音频", "Audio"),
  duplicate: bi("路径重复", "Duplicate"),
  failed: bi("失败", "Failed"),
}));

function isTokenMatched(token: FileNameToken): boolean {
  if (!liveTest.value.matched || liveTest.value.start < 0) return false;
  return token.start < liveTest.value.end && token.end > liveTest.value.start;
}

function applyInferredRule(fileName: string, shouldRescan = false): void {
  const clean = extractFileNameOnly(fileName);
  sampleInput.value = clean;
  if (!clean) return;

  const inferred = autoInferCameraRule(clean);
  if (inferred) {
    config.pattern = inferred.pattern;
    ruleSummary.value = { zh: inferred.summaryZh, en: inferred.summaryEn };
    const matchedPreset = CAMERA_RULE_PRESETS.find((p) => p.pattern === inferred.pattern);
    activePresetId.value = matchedPreset?.id ?? null;
    if (shouldRescan && result.value) {
      void scanPreview();
    }
  } else {
    activePresetId.value = null;
    ruleSummary.value = {
      zh: "未能自动识别，请点击下方文件名中代表机位的片段",
      en: "Could not auto-detect; click the camera segment below",
    };
  }
}

function handleSampleInput(event: Event): void {
  const value = (event.target as HTMLInputElement).value;
  sampleInput.value = value;
  const clean = extractFileNameOnly(value);
  if (!clean) return;
  const inferred = autoInferCameraRule(clean);
  if (inferred) {
    config.pattern = inferred.pattern;
    ruleSummary.value = { zh: inferred.summaryZh, en: inferred.summaryEn };
    const matchedPreset = CAMERA_RULE_PRESETS.find((p) => p.pattern === inferred.pattern);
    activePresetId.value = matchedPreset?.id ?? null;
  }
}

function handleSampleDrop(event: DragEvent): void {
  isSampleDragging.value = false;
  const droppedFile = event.dataTransfer?.files?.[0];
  if (droppedFile?.name) {
    applyInferredRule(droppedFile.name, true);
    feedback.message.success(
      bi(`已解析示例文件：${droppedFile.name}`, `Parsed sample: ${droppedFile.name}`),
    );
    return;
  }
  const droppedText = event.dataTransfer?.getData("text/plain");
  if (droppedText?.trim()) {
    applyInferredRule(droppedText, true);
  }
}

function handleTokenClick(token: FileNameToken): void {
  if (!token.clickable || !cleanSampleName.value) return;
  const built = buildRuleFromTokenClick(cleanSampleName.value, token.index);
  if (!built) return;
  config.pattern = built.pattern;
  ruleSummary.value = { zh: built.summaryZh, en: built.summaryEn };
  const matchedPreset = CAMERA_RULE_PRESETS.find((p) => p.pattern === built.pattern);
  activePresetId.value = matchedPreset?.id ?? null;
  if (result.value) {
    void scanPreview();
  }
}

function applyPreset(presetId: string): void {
  const preset = CAMERA_RULE_PRESETS.find((p) => p.id === presetId);
  if (!preset) return;
  activePresetId.value = preset.id;
  config.pattern = preset.pattern;
  sampleInput.value = preset.example;
  ruleSummary.value = { zh: preset.summaryZh, en: preset.summaryEn };
  if (result.value) {
    void scanPreview();
  }
}

function sampleFromMediaPool(): void {
  const items = result.value?.items ?? [];
  const candidate =
    items.find((item) => item.status === "unmatched") ??
    items.find((item) => item.status !== "audio_skipped" && item.file_name);
  if (!candidate) return;
  applyInferredRule(candidate.file_name, true);
}

function useClipAsSample(fileName: string): void {
  applyInferredRule(fileName, true);
  feedback.message.info(
    bi(`已载入「${fileName}」，可点击上方片段微调机位位置`, `Loaded "${fileName}" — click any token above to adjust`),
  );
}

function handleManualPatternInput(): void {
  activePresetId.value = null;
  ruleSummary.value = {
    zh: "自定义正则表达式",
    en: "Custom regular expression",
  };
}

async function requestCamera(endpoint: "/api/camera/preview" | "/api/camera/apply"): Promise<CameraScanResult> {
  const res = await fetch(endpoint, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(config),
  });
  const payload = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(payload?.detail || `无法连接后端服务（HTTP ${res.status}）`);
  }
  return payload as CameraScanResult;
}

async function scanPreview(): Promise<void> {
  if (loading.value || applying.value) return;
  loading.value = true;
  scanError.value = "";
  try {
    const data = await requestCamera("/api/camera/preview");
    result.value = data;
    pushGlobalLog({
      module: "camera",
      level: "info",
      tag: "SCAN",
      message: `扫描媒体池「${data.project}」完成：共 ${data.total_scanned} 条，待写入 ${data.will_change} 条，未匹配 ${data.unmatched} 条`,
    });
  } catch (error) {
    const msg = error instanceof Error ? error.message : "扫描媒体池失败";
    scanError.value = msg;
    result.value = null;
    pushGlobalLog({ module: "camera", level: "error", tag: "SCAN", message: msg });
    feedback.message.error(msg);
  } finally {
    loading.value = false;
  }
}

async function applyChanges(): Promise<void> {
  if (!result.value || result.value.will_change === 0 || applying.value) return;
  const confirmed = await feedback.confirm({
    title: "确认写入摄像机编号",
    content: `即将把 ${result.value.will_change} 条素材写入 ${config.target_property}${config.save_project ? " 并自动保存当前工程" : ""}，是否继续？`,
    positiveText: `写入 ${result.value.will_change} 条`,
    negativeText: "取消",
  });
  if (!confirmed) return;

  applying.value = true;
  try {
    const data = await requestCamera("/api/camera/apply");
    result.value = data;
    const msg = `已写入 ${data.will_change} 条素材的 ${config.target_property}${data.saved ? "，工程已保存" : ""}`;
    pushGlobalLog({ module: "camera", level: "success", tag: "APPLY", message: msg });
    feedback.message.success(msg);
  } catch (error) {
    const msg = error instanceof Error ? error.message : "写入摄像机编号失败";
    pushGlobalLog({ module: "camera", level: "error", tag: "APPLY", message: msg });
    feedback.message.error(msg);
  } finally {
    applying.value = false;
  }
}

onMounted(() => {
  void scanPreview();
});
</script>

<template>
  <div class="camera-page">
    <!-- Module Action Header (48px — Unified DxModuleHeader) -->
    <DxModuleHeader :title="bi('摄像机编号', 'Camera #')">
      <template #meta>
        <DxBadge v-if="result" variant="outline">
          <Camera :size="12" />
          <span>{{ result.project }}</span>
        </DxBadge>
      </template>

      <template #actions>
        <button
          type="button"
          class="studio-btn studio-btn--subtle"
          :disabled="loading || applying"
          @click="scanPreview"
        >
          <RefreshCw :size="13" :class="{ 'is-spin': loading }" />
          <span>{{ bi("重新扫描预览", "Rescan Preview") }}</span>
        </button>

        <button
          type="button"
          class="studio-btn studio-btn--cta"
          :disabled="loading || applying || !result || result.will_change === 0 || result.applied"
          @click="applyChanges"
        >
          <Check v-if="result?.applied" :size="13" />
          <Play v-else :size="13" fill="currentColor" />
          <span>{{ result?.applied ? bi("已写入完成", "Applied") : bi("写入 Camera #", "Apply Camera #") }}</span>
          <span v-if="result && !result.applied" class="cta-badge mono">{{ result.will_change }}</span>
        </button>
      </template>
    </DxModuleHeader>

    <!-- Foolproof Smart Rule Builder Ribbon -->
    <section class="rule-ribbon">
      <div class="rule-row">
        <div class="rule-field rule-field--scope">
          <label>{{ bi("扫描范围", "Scan Scope") }}</label>
          <NSelect
            size="small"
            :value="config.scope"
            :options="scopeOptions"
            @update:value="(v) => { config.scope = v; void scanPreview(); }"
          />
        </div>

        <div
          class="rule-field rule-field--sample"
          :class="{ 'is-dragging': isSampleDragging }"
          @dragenter.prevent="isSampleDragging = true"
          @dragover.prevent="isSampleDragging = true"
          @dragleave.prevent="isSampleDragging = false"
          @drop.prevent="handleSampleDrop"
        >
          <label>
            <Sparkles :size="11" class="inline-icon" />
            <span>{{ bi("示例文件名（粘贴或拖入视频文件，自动生成规则）", "Sample Filename (paste or drop a clip to auto-generate rule)") }}</span>
          </label>
          <div class="sample-input-wrap">
            <input
              :value="sampleInput"
              type="text"
              class="studio-input studio-input--mono"
              :placeholder="bi('拖入素材或输入如 A003_C012.mov、CAM_B_01.mp4、1号机_01.mov…', 'Drop a file or type e.g. A003_C012.mov, CAM_B_01.mp4…')"
              @input="handleSampleInput"
              @keydown.enter="scanPreview"
            >
            <button
              v-if="canSampleFromPool"
              type="button"
              class="studio-btn studio-btn--subtle sample-pick-btn"
              :title="bi('从媒体池读取一条素材作为示例', 'Pick a clip from the Media Pool as sample')"
              @click="sampleFromMediaPool"
            >
              <Upload :size="12" />
              <span>{{ bi("媒体池取样", "From Pool") }}</span>
            </button>
          </div>
        </div>

        <div class="rule-field rule-field--preset">
          <label>{{ bi("常用模板", "Quick Preset") }}</label>
          <NSelect
            size="small"
            :value="activePresetId"
            :options="presetOptions"
            :placeholder="bi('自定义规则', 'Custom Rule')"
            @update:value="applyPreset"
          />
        </div>

        <div class="rule-checks">
          <NCheckbox v-model:checked="config.dedupe_by_path" @update:checked="scanPreview">
            {{ bi("按路径去重", "Dedupe") }}
          </NCheckbox>
          <NCheckbox v-model:checked="config.save_project">
            {{ bi("自动保存工程", "Auto-save") }}
          </NCheckbox>
          <button
            type="button"
            class="studio-btn studio-btn--ghost adv-toggle-btn"
            :class="{ 'is-active': showAdvancedRegex }"
            @click="showAdvancedRegex = !showAdvancedRegex"
          >
            <Code2 :size="13" />
            <span>{{ bi("高级正则", "Regex") }}</span>
          </button>
        </div>
      </div>

      <!-- Visual Point-and-Click Token Picker -->
      <div v-if="sampleTokens.length > 0" class="token-builder">
        <span class="token-builder__hint">
          {{ bi("点选机位片段", "Click camera part") }}
        </span>

        <div class="token-strip mono" role="group" :aria-label="bi('点击示例文件名中的机位片段', 'Click camera token in sample filename')">
          <template v-for="token in sampleTokens" :key="token.index">
            <button
              v-if="token.clickable"
              type="button"
              class="token-chip"
              :class="{ 'is-selected': isTokenMatched(token) }"
              :title="bi(`点击将「${token.text}」所在位置设为机位`, `Use '${token.text}' position as camera ID`)"
              @click="handleTokenClick(token)"
            >
              {{ token.text }}
            </button>
            <span
              v-else
              class="token-static"
              :class="{ 'is-ext': token.kind === 'ext' }"
            >{{ token.text }}</span>
          </template>
        </div>

        <div class="token-preview">
          <ArrowRight :size="12" class="cam-arrow" />
          <span
            v-if="liveTest.matched && liveTest.value"
            class="preview-pill preview-pill--ok mono"
          >
            {{ bi("提取机位", "Camera") }} <strong>{{ liveTest.value }}</strong>
          </span>
          <span
            v-else-if="!liveTest.valid"
            class="preview-pill preview-pill--err"
          >
            {{ bi("正则语法错误", "Invalid regex") }}
          </span>
          <span
            v-else
            class="preview-pill preview-pill--miss"
          >
            {{ bi("未命中 · 请点选上方片段", "No match · Click a token") }}
          </span>
          <span class="rule-summary-text">
            {{ bi(ruleSummary.zh, ruleSummary.en) }}
          </span>
        </div>
      </div>

      <!-- Collapsible Advanced Regex Controls -->
      <div v-if="showAdvancedRegex" class="advanced-row">
        <div class="rule-field rule-field--pattern">
          <label>{{ bi("生成的 Python 正则表达式（可直接微调）", "Generated Python Regex (editable)") }}</label>
          <input
            v-model="config.pattern"
            type="text"
            class="studio-input studio-input--mono"
            :class="{ 'is-error': !liveTest.valid }"
            @input="handleManualPatternInput"
            @keydown.enter="scanPreview"
          >
        </div>

        <div class="rule-field rule-field--prop">
          <label>{{ bi("目标元数据字段", "Target Metadata") }}</label>
          <input
            v-model="config.target_property"
            type="text"
            class="studio-input studio-input--mono"
            @keydown.enter="scanPreview"
          >
        </div>
      </div>
    </section>

    <!-- Distribution & Filter Bar -->
    <div v-if="result" class="camera-toolbar">
      <DxSegmented v-model="filterMode" :options="filterOptions" />

      <div class="dist-chips">
        <span
          v-for="(count, cam) in result.camera_distribution"
          :key="cam"
          class="dist-chip mono"
        >
          <strong>{{ bi(`${cam} 机位`, `Cam ${cam}`) }}</strong> {{ count }}
        </span>
      </div>
    </div>

    <!-- Gridless Preview List -->
    <div class="camera-list-scroll">
      <div class="cam-header">
        <div>{{ bi("素材文件名", "Clip Filename") }}</div>
        <div>{{ bi("机位变更预览", "Camera # Diff") }}</div>
        <div>{{ bi("状态", "Status") }}</div>
        <div>{{ bi("文件路径", "File Path") }}</div>
      </div>

      <div v-if="!result && loading" class="cam-empty">
        {{ bi("正在扫描 DaVinci Resolve 媒体池…", "Scanning DaVinci Resolve Media Pool…") }}
      </div>
      <div v-else-if="scanError" class="cam-empty">
        {{ scanError }}
      </div>
      <div v-else-if="filteredItems.length === 0" class="cam-empty">
        {{ bi("当前筛选下暂无素材记录", "No clips match the current filter") }}
      </div>
      <div v-else>
        <div
          v-for="(item, index) in filteredItems"
          :key="`${item.file_name}-${index}`"
          class="cam-row"
          :class="`is-${item.status}`"
        >
          <div class="cam-name-cell">
            <span class="cam-name mono" :title="item.file_name">
              {{ item.file_name }}
            </span>
            <button
              v-if="item.status !== 'audio_skipped'"
              type="button"
              class="row-sample-btn"
              :title="bi('用此文件名自动解析规则', 'Use this filename as sample')"
              @click="useClipAsSample(item.file_name)"
            >
              {{ bi("设为样本", "Sample") }}
            </button>
          </div>
          <div class="cam-diff mono">
            <template v-if="item.target_value">
              <span class="cam-slot cam-slot--old" :class="{ 'is-empty': !item.current_value }">
                {{ item.current_value || "—" }}
              </span>
              <ArrowRight :size="12" class="cam-arrow" />
              <span
                class="cam-slot cam-slot--new"
                :class="{ 'is-same': item.current_value === item.target_value }"
              >
                {{ item.target_value }}
              </span>
            </template>
            <template v-else>
              <span class="cam-slot cam-slot--old is-empty">—</span>
              <span class="cam-arrow cam-arrow--muted" aria-hidden="true">·</span>
              <span class="cam-slot cam-slot--none">—</span>
            </template>
          </div>
          <div>
            <DxBadge :tone="statusToneMap[item.status]">
              {{ statusLabelMap[item.status] }}
            </DxBadge>
          </div>
          <div class="cam-path mono" :title="item.file_path || item.detail || ''">
            {{ item.file_path || item.detail || "—" }}
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped lang="scss">
.camera-page {
  display: flex;
  flex: 1 1 auto;
  min-height: 0;
  flex-direction: column;
  background: var(--bg-canvas);
}

.rule-ribbon {
  display: flex;
  flex: 0 0 auto;
  flex-direction: column;
  gap: 10px;
  padding: 12px var(--page-px);
  border-bottom: 1px solid var(--border-hairline);
}

.rule-row {
  display: flex;
  align-items: flex-end;
  gap: 12px;
  flex-wrap: wrap;
}

.rule-field {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.rule-field label {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--text-muted);
  font-size: 11px;
}

.inline-icon {
  color: var(--accent);
  stroke: var(--brand-icon-stroke);
}

.rule-field--scope {
  width: 190px;
}

.rule-field--sample {
  flex: 1 1 300px;
  min-width: 260px;
  max-width: 480px;
}

.rule-field--sample.is-dragging .studio-input {
  border-color: var(--accent);
  background: var(--accent-soft);
}

.sample-input-wrap {
  display: flex;
  align-items: center;
  gap: 6px;
}

.sample-pick-btn {
  flex-shrink: 0;
}

.rule-field--preset {
  width: 200px;
}

.rule-field--pattern {
  flex: 1 1 340px;
  max-width: 540px;
}

.rule-field--prop {
  width: 150px;
}

.rule-checks {
  display: flex;
  height: 30px;
  align-items: center;
  gap: 12px;
  margin-left: auto;
}

.adv-toggle-btn.is-active {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent);
}

.token-builder {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 8px 12px;
  border: 1px solid var(--border-hairline);
  border-radius: var(--radius-md);
  background: var(--bg-elevated);
}

.token-builder__hint {
  color: var(--text-muted);
  font-size: 11px;
  white-space: nowrap;
}

.token-strip {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 2px;
}

.token-chip {
  display: inline-flex;
  height: 24px;
  align-items: center;
  padding: 0 7px;
  border: 1px solid var(--border-subtle);
  border-radius: 5px;
  background: var(--bg-surface);
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 500;
  transition: background-color 110ms ease, border-color 110ms ease, color 110ms ease;
}

.token-chip:hover {
  border-color: var(--accent-border);
  background: var(--bg-hover);
}

.token-chip.is-selected {
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}

.token-static {
  padding: 0 2px;
  color: var(--text-muted);
  font-size: 12px;
  user-select: none;
}

.token-static.is-ext {
  opacity: 0.65;
}

.token-preview {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-left: auto;
}

.preview-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 5px;
  font-size: 11.5px;
}

.preview-pill--ok {
  border: 1px solid var(--tone-success-border);
  background: var(--tone-success-soft);
  color: var(--tone-success);
}

.preview-pill--ok strong {
  font-weight: 700;
}

.preview-pill--miss {
  border: 1px solid var(--tone-warning-border);
  background: var(--tone-warning-soft);
  color: var(--tone-warning);
}

.preview-pill--err {
  border: 1px solid var(--tone-danger-border);
  background: var(--tone-danger-soft);
  color: var(--tone-danger);
}

.rule-summary-text {
  color: var(--text-muted);
  font-size: 11px;
}

.advanced-row {
  display: flex;
  align-items: flex-end;
  gap: 12px;
  flex-wrap: wrap;
  padding-top: 8px;
  border-top: 1px dashed var(--border-hairline);
}

.camera-toolbar {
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

.camera-list-scroll {
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  padding: 0 var(--page-px) 24px;
}

.cam-header,
.cam-row {
  display: grid;
  grid-template-columns: minmax(210px, 1.1fr) 140px 92px minmax(240px, 1.5fr);
  align-items: center;
  gap: 14px;
}

.cam-header {
  position: sticky;
  top: 0;
  height: 36px;
  border-bottom: 1px solid var(--border-subtle);
  background: var(--bg-canvas);
  color: var(--text-muted);
  font-size: 11px;
}

.cam-row {
  min-height: 44px;
  padding: 6px 0;
  border-bottom: 1px solid var(--border-hairline);
  font-size: 12px;
}

.cam-row:hover {
  background: var(--bg-hover);
}

.cam-name-cell {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 8px;
}

.cam-name {
  overflow: hidden;
  color: var(--text-primary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.row-sample-btn {
  flex: 0 0 auto;
  padding: 1px 6px;
  border: 1px solid var(--border-subtle);
  border-radius: 4px;
  background: var(--bg-surface);
  color: var(--text-secondary);
  font-size: 10.5px;
  opacity: 0;
  transition: opacity 110ms ease, border-color 110ms ease, color 110ms ease;
}

.cam-row:hover .row-sample-btn,
.row-sample-btn:focus-visible {
  opacity: 1;
}

.row-sample-btn:hover {
  border-color: var(--accent-border);
  color: var(--accent);
}

/* Razor-straight fixed 3-column diff alignment */
.cam-diff {
  display: grid;
  width: 96px;
  grid-template-columns: 32px 14px 32px;
  align-items: center;
  justify-items: center;
  gap: 8px;
}

.cam-slot {
  display: inline-flex;
  width: 32px;
  height: 22px;
  align-items: center;
  justify-content: center;
  border: 1px solid transparent;
  border-radius: 5px;
  font-size: 11.5px;
  line-height: 1;
}

.cam-slot--old {
  border-color: var(--border-hairline);
  background: var(--bg-input);
  color: var(--text-secondary);
}

.cam-slot--old.is-empty {
  border-style: dashed;
  border-color: var(--border-hairline);
  background: transparent;
  color: var(--text-muted);
}

.cam-arrow {
  color: var(--text-muted);
}

.cam-arrow--muted {
  opacity: 0.4;
  font-size: 12px;
}

.cam-slot--new {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}

.cam-slot--new.is-same {
  border-color: var(--border-subtle);
  background: var(--bg-surface);
  color: var(--text-secondary);
  font-weight: 500;
}

.cam-slot--none {
  border-color: transparent;
  background: transparent;
  color: var(--text-muted);
  opacity: 0.45;
}

.cam-path {
  overflow: hidden;
  color: var(--text-muted);
  font-size: 11.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.cam-empty {
  display: grid;
  min-height: 200px;
  place-items: center;
  color: var(--text-muted);
}

.is-spin {
  animation: cam-spin 750ms linear infinite;
}

@keyframes cam-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>

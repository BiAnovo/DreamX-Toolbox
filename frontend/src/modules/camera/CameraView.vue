<script setup lang="ts">
import { ArrowRight, Camera, Check, Play, RefreshCw } from "@lucide/vue";
import { NCheckbox, NSelect } from "naive-ui";
import { computed, onMounted, reactive, ref } from "vue";

import { useAppFeedback } from "@/composables/useAppFeedback";
import { useI18n } from "@/i18n";
import { pushGlobalLog } from "@/shell/useGlobalLogs";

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

const config = reactive({
  scope: "root" as "root" | "current",
  pattern: "^(?P<camera>[A-Za-z])\\d{3}",
  target_property: "Camera #",
  dedupe_by_path: true,
  save_project: true,
});

const scopeOptions = computed(() => [
  { label: bi("整个媒体池根目录", "Entire Media Pool Root"), value: "root" },
  { label: bi("当前选中媒体池文件夹", "Current Media Pool Bin"), value: "current" },
]);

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

const statusLabelMap = computed<Record<CameraClipItem["status"], string>>(() => ({
  will_change: bi("待写入", "Pending"),
  changed: bi("已写入", "Updated"),
  unchanged: bi("已正确", "Matched"),
  unmatched: bi("未匹配", "Unmatched"),
  audio_skipped: bi("忽略音频", "Audio"),
  duplicate: bi("路径重复", "Duplicate"),
  failed: bi("失败", "Failed"),
}));

async function requestCamera(endpoint: "/api/camera/preview" | "/api/camera/apply"): Promise<CameraScanResult> {
  const res = await fetch(endpoint, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(config),
  });
  const payload = await res.json();
  if (!res.ok) {
    throw new Error(payload?.detail || `请求失败（HTTP ${res.status}）`);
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
    <!-- Module Action Header (48px — Aligned with Deliver & Audio) -->
    <header class="module-head">
      <div class="module-head__left">
        <span class="module-head__title">{{ bi("摄像机编号", "Camera #") }}</span>
        <span v-if="result" class="project-chip">
          <Camera :size="12" />
          <span>{{ result.project }}</span>
        </span>
      </div>

      <div class="module-head__actions">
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
      </div>
    </header>

    <!-- Rule Config Ribbon -->
    <section class="rule-ribbon">
      <div class="rule-field rule-field--scope">
        <label>{{ bi("扫描范围", "Scan Scope") }}</label>
        <NSelect
          size="small"
          :value="config.scope"
          :options="scopeOptions"
          @update:value="(v) => { config.scope = v; void scanPreview(); }"
        />
      </div>

      <div class="rule-field rule-field--pattern">
        <label>{{ bi("机位提取正则（默认取首字母如 A003 → A）", "Camera Regex (e.g. A003 → A)") }}</label>
        <input
          v-model="config.pattern"
          type="text"
          class="studio-input studio-input--mono"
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

      <div class="rule-checks">
        <NCheckbox v-model:checked="config.dedupe_by_path" @update:checked="scanPreview">
          {{ bi("按路径去重", "Dedupe by path") }}
        </NCheckbox>
        <NCheckbox v-model:checked="config.save_project">
          {{ bi("写入后自动保存工程", "Auto-save project") }}
        </NCheckbox>
      </div>
    </section>

    <!-- Distribution & Filter Bar -->
    <div v-if="result" class="camera-toolbar">
      <div class="segmented">
        <button
          type="button"
          class="seg-btn"
          :class="{ 'is-active': filterMode === 'all' }"
          @click="filterMode = 'all'"
        >
          {{ bi("全部", "All") }} <span class="mono">{{ result.total_scanned }}</span>
        </button>
        <button
          type="button"
          class="seg-btn"
          :class="{ 'is-active': filterMode === 'changes' }"
          @click="filterMode = 'changes'"
        >
          {{ result.applied ? bi("已写入", "Updated") : bi("待写入", "Pending") }}
          <span class="mono">{{ result.will_change }}</span>
        </button>
        <button
          type="button"
          class="seg-btn"
          :class="{ 'is-active': filterMode === 'unmatched' }"
          @click="filterMode = 'unmatched'"
        >
          {{ bi("未匹配", "Unmatched") }} <span class="mono">{{ result.unmatched }}</span>
        </button>
      </div>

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
          <div class="cam-name mono" :title="item.file_name">
            {{ item.file_name }}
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
            <span class="cam-status-pill" :class="`is-${item.status}`">
              {{ statusLabelMap[item.status] }}
            </span>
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

.module-head {
  display: flex;
  height: 48px;
  flex: 0 0 48px;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 0 20px;
  border-bottom: 1px solid var(--border-hairline);
  background: var(--bg-elevated);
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

.project-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 3px 9px;
  border: 1px solid var(--border-hairline);
  border-radius: 6px;
  background: var(--bg-input);
  color: var(--text-secondary);
  font-size: 12px;
}

.module-head__actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.cta-badge {
  padding: 1px 6px;
  border-radius: 4px;
  background: rgb(12 13 16 / 14%);
  font-size: 11px;
}

.rule-ribbon {
  display: flex;
  flex: 0 0 auto;
  align-items: flex-end;
  gap: 14px;
  flex-wrap: wrap;
  padding: 12px 22px;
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

.rule-field--scope {
  width: 210px;
}

.rule-field--pattern {
  width: 260px;
}

.rule-field--prop {
  width: 140px;
}

.rule-checks {
  display: flex;
  height: 30px;
  align-items: center;
  gap: 14px;
}

.camera-toolbar {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 22px;
  border-bottom: 1px solid var(--border-hairline);
}

.segmented {
  display: inline-flex;
  padding: 2px;
  border: 1px solid var(--border-hairline);
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
}

.seg-btn {
  display: inline-flex;
  height: 24px;
  align-items: center;
  gap: 5px;
  padding: 0 10px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--text-muted);
  font-size: 11.5px;
}

.seg-btn.is-active {
  background: var(--bg-active);
  color: var(--text-primary);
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
  padding: 0 22px 24px;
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

.cam-name {
  overflow: hidden;
  color: var(--text-primary);
  text-overflow: ellipsis;
  white-space: nowrap;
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

.cam-status-pill {
  display: inline-flex;
  padding: 2px 7px;
  border-radius: 5px;
  background: var(--bg-surface);
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 500;
}

.cam-status-pill.is-will_change {
  background: var(--accent-soft);
  color: var(--accent);
}

.cam-status-pill.is-changed,
.cam-status-pill.is-unchanged {
  background: var(--tone-success-soft);
  color: var(--tone-success);
}

.cam-status-pill.is-unmatched {
  background: var(--tone-warning-soft);
  color: var(--tone-warning);
}

.cam-status-pill.is-failed {
  background: var(--tone-danger-soft);
  color: var(--tone-danger);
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

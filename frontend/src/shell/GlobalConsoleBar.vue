<script setup lang="ts">
import { Check, ChevronDown, ChevronUp, Download, RefreshCw, Trash2 } from "@lucide/vue";
import { NDropdown, type DropdownOption } from "naive-ui";
import { computed, h, onBeforeUnmount, ref } from "vue";

import { useI18n } from "@/i18n";
import { useWorkspaceStore as useAudioWorkspaceStore } from "@/modules/audio/stores/workspace";
import {
  type GlobalLogModule,
  type UnifiedLogEntry,
  useGlobalLogs,
} from "@/shell/useGlobalLogs";
import type { ToolboxRouteId } from "@/shell/ToolboxShell.vue";

const props = defineProps<{
  activeRoute: ToolboxRouteId;
  audioEngineOnline: boolean;
}>();

const audioWorkspace = useAudioWorkspaceStore();
const { entries, clearAll } = useGlobalLogs();
const { bi } = useI18n();

type FilterId = "all" | GlobalLogModule | "issues";

const drawerOpen = ref(false);
const drawerHeight = ref(236);
const isResizing = ref(false);
const activeFilter = ref<FilterId>("all");

const MIN_HEIGHT = 140;
const CLOSE_THRESHOLD = 80;
let dragStartY = 0;
let dragStartHeight = 236;

const issueCount = computed(() =>
  entries.value.filter((item) => item.level === "error" || item.level === "warn").length,
);

const filteredEntries = computed<UnifiedLogEntry[]>(() => {
  if (activeFilter.value === "all") return entries.value;
  if (activeFilter.value === "issues") {
    return entries.value.filter((item) => item.level === "error" || item.level === "warn");
  }
  return entries.value.filter((item) => item.module === activeFilter.value);
});

const latestEntry = computed(() => entries.value[0] ?? null);

const moduleLabelMap = computed<Record<GlobalLogModule, string>>(() => ({
  deliver: bi("交付", "Deliver"),
  audio: bi("音频", "Audio"),
  ncm: bi("转码", "Convert"),
  camera: bi("机位", "Cam"),
  compress: bi("压制", "Compress"),
  system: bi("系统", "Sys"),
}));

type ModuleStatusTone = "error" | "warn" | "active" | "idle";

const moduleFilterTabs = computed<Array<{ id: "all" | GlobalLogModule; label: string }>>(() => [
  { id: "all", label: bi("全部模块", "All Modules") },
  { id: "deliver", label: bi("多版本交付", "Deliver") },
  { id: "audio", label: bi("音频命名", "Audio") },
  { id: "ncm", label: bi("音频格式转换", "Convert") },
  { id: "camera", label: bi("摄像机编号", "Camera #") },
  { id: "compress", label: bi("视频压制", "Compress") },
  { id: "system", label: bi("系统", "System") },
]);

function statusToneForModule(id: "all" | GlobalLogModule): ModuleStatusTone {
  const list =
    id === "all" ? entries.value : entries.value.filter((item) => item.module === id);
  if (list.length === 0) return "idle";
  if (list.some((item) => item.level === "error")) return "error";
  if (list.some((item) => item.level === "warn")) return "warn";
  return "active";
}

function statusDotStyle(tone: ModuleStatusTone): Record<string, string> {
  const base: Record<string, string> = {
    display: "inline-block",
    width: "6px",
    height: "6px",
    borderRadius: "50%",
    flexShrink: "0",
  };
  if (tone === "error") {
    return {
      ...base,
      background: "var(--tone-danger)",
      boxShadow: "0 0 0 2px var(--tone-danger-soft)",
    };
  }
  if (tone === "warn") {
    return {
      ...base,
      background: "var(--tone-warning)",
      boxShadow: "0 0 0 2px var(--tone-warning-soft)",
    };
  }
  if (tone === "active") {
    return {
      ...base,
      background: "var(--tone-success)",
      boxShadow: "0 0 0 2px var(--tone-success-soft)",
    };
  }
  return {
    ...base,
    background: "var(--text-muted)",
    opacity: "0.35",
  };
}

const activeModuleId = computed<"all" | GlobalLogModule>(() =>
  activeFilter.value === "issues" ? "all" : activeFilter.value,
);

const activeModuleLabel = computed(() => {
  return (
    moduleFilterTabs.value.find((tab) => tab.id === activeModuleId.value)?.label ??
    bi("全部模块", "All Modules")
  );
});

const activeModuleTone = computed<ModuleStatusTone>(() =>
  statusToneForModule(activeModuleId.value),
);

const moduleDropdownOptions = computed<DropdownOption[]>(() => {
  const options: DropdownOption[] = [];
  for (const tab of moduleFilterTabs.value) {
    options.push({
      key: tab.id,
      label: tab.label,
    });
    if (tab.id === "all") {
      options.push({
        type: "divider",
        key: "divider-global",
      });
    }
  }
  return options;
});

function renderModuleDropdownLabel(option: DropdownOption) {
  if (option.type === "divider") return null;
  const id = String(option.key) as "all" | GlobalLogModule;
  const tone = statusToneForModule(id);
  const selected = activeFilter.value === id;
  const isIdle = tone === "idle";

  return h(
    "div",
    {
      style: {
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        gap: "12px",
        minWidth: "148px",
        padding: "1px 2px",
      },
    },
    [
      h(
        "span",
        {
          style: {
            display: "inline-flex",
            alignItems: "center",
            gap: "8px",
            minWidth: "0",
          },
        },
        [
          h("span", { style: statusDotStyle(tone), "aria-hidden": "true" }),
          h(
            "span",
            {
              style: {
                fontSize: "12px",
                fontWeight: selected ? "600" : id === "all" ? "500" : "400",
                color: selected
                  ? "var(--text-primary)"
                  : isIdle && id !== "all"
                    ? "var(--text-muted)"
                    : "var(--text-secondary)",
              },
            },
            String(option.label ?? ""),
          ),
        ],
      ),
      h(
        "span",
        {
          style: {
            display: "inline-flex",
            width: "14px",
            height: "14px",
            alignItems: "center",
            justifyContent: "center",
            flexShrink: "0",
            color: "var(--accent-text)",
          },
        },
        selected ? [h(Check, { size: 12, strokeWidth: 2.2 })] : [],
      ),
    ],
  );
}

function handleSelectModuleFilter(key: string | number): void {
  activeFilter.value = String(key) as FilterId;
}

function toggleIssuesFilter(): void {
  activeFilter.value = activeFilter.value === "issues" ? "all" : "issues";
}

function formatTime(timestamp: number): string {
  if (!timestamp || Number.isNaN(timestamp)) return "--:--:--";
  const d = new Date(timestamp);
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  const ss = String(d.getSeconds()).padStart(2, "0");
  return `${hh}:${mm}:${ss}`;
}

function toggleDrawer(): void {
  drawerOpen.value = !drawerOpen.value;
}

function maxHeight(): number {
  return Math.max(MIN_HEIGHT, Math.round(window.innerHeight * 0.52));
}

function onPointerMove(event: PointerEvent): void {
  const nextHeight = dragStartHeight + (dragStartY - event.clientY);
  if (nextHeight <= CLOSE_THRESHOLD) {
    drawerOpen.value = false;
    return;
  }
  drawerOpen.value = true;
  drawerHeight.value = Math.min(maxHeight(), Math.max(MIN_HEIGHT, Math.round(nextHeight)));
}

function stopResize(): void {
  isResizing.value = false;
  window.removeEventListener("pointermove", onPointerMove);
  window.removeEventListener("pointerup", stopResize);
  window.removeEventListener("pointercancel", stopResize);
}

function beginResize(event: PointerEvent): void {
  if (event.button !== 0) return;
  dragStartY = event.clientY;
  dragStartHeight = drawerHeight.value;
  isResizing.value = true;
  window.addEventListener("pointermove", onPointerMove);
  window.addEventListener("pointerup", stopResize);
  window.addEventListener("pointercancel", stopResize);
}

function runDiagnostics(): void {
  void audioWorkspace.runStartupChecks();
}

function exportUnifiedLogs(): void {
  const lines = filteredEntries.value
    .slice()
    .reverse()
    .map((entry) => {
      const code = entry.code ? ` [${entry.code}]` : "";
      return `[${formatTime(entry.timestamp)}] [${moduleLabelMap.value[entry.module]}] [${entry.tag}]${code} ${entry.message}`;
    });
  const blob = new Blob([lines.join("\n") || bi("暂无日志记录", "No logs available")], {
    type: "text/plain;charset=utf-8",
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `dreamx-toolbox-logs-${Date.now()}.txt`;
  a.click();
  URL.revokeObjectURL(url);
}

function handleClear(): void {
  clearAll(activeFilter.value);
}

onBeforeUnmount(() => {
  stopResize();
});
</script>

<template>
  <div class="global-console-host">
    <!-- Collapsible Global Console Drawer (Confined Inside Right Viewport) -->
    <section
      class="global-drawer"
      :class="{ 'is-open': drawerOpen, 'is-resizing': isResizing }"
      :style="{ height: drawerOpen ? `${drawerHeight}px` : '0px' }"
      :aria-hidden="!drawerOpen"
      aria-label="全局运行日志"
    >
      <div
        class="global-drawer__resize"
        title="拖动调整日志区高度"
        @pointerdown.prevent="beginResize"
      />

      <div class="global-drawer__head">
        <div class="global-drawer__head-left">
          <span class="global-drawer__title">{{ bi("全局日志", "Global Logs") }}</span>
          <NDropdown
            trigger="click"
            placement="top-start"
            size="small"
            :options="moduleDropdownOptions"
            :render-label="renderModuleDropdownLabel"
            @select="handleSelectModuleFilter"
          >
            <button
              type="button"
              class="console-filter-btn"
              :class="{ 'is-filtered': activeFilter !== 'all' && activeFilter !== 'issues' }"
              :aria-label="bi('按模块筛选日志', 'Filter logs by module')"
            >
              <span
                class="console-filter-btn__dot"
                :class="`is-${activeModuleTone}`"
                aria-hidden="true"
              />
              <span>{{ activeModuleLabel }}</span>
              <ChevronDown :size="12" class="console-filter-btn__caret" />
            </button>
          </NDropdown>

          <button
            type="button"
            class="filter-issues-btn"
            :class="{
              'is-active': activeFilter === 'issues',
              'is-warn': issueCount > 0,
            }"
            :aria-pressed="activeFilter === 'issues'"
            @click="toggleIssuesFilter"
          >
            <span>{{ bi("仅异常", "Issues") }}</span>
            <span v-if="issueCount > 0" class="tab-badge mono">
              {{ issueCount }}
            </span>
          </button>
        </div>

        <div class="global-drawer__actions">
          <button
            v-if="props.activeRoute === 'audio' || activeFilter === 'audio' || activeFilter === 'all'"
            type="button"
            class="console-btn"
            :title="bi('执行音频运行时自检', 'Run audio runtime diagnostics')"
            @click="runDiagnostics"
          >
            <RefreshCw :size="12" />
            <span>{{ bi("自检", "Check") }}</span>
          </button>
          <button
            type="button"
            class="console-btn"
            :disabled="!filteredEntries.length"
            :title="bi('导出当前日志', 'Export visible logs')"
            @click="exportUnifiedLogs"
          >
            <Download :size="12" />
            <span>{{ bi("导出", "Export") }}</span>
          </button>
          <button
            type="button"
            class="console-btn"
            :disabled="!filteredEntries.length"
            :title="bi('清空日志', 'Clear logs')"
            @click="handleClear"
          >
            <Trash2 :size="12" />
            <span>{{ bi("清空", "Clear") }}</span>
          </button>
          <button
            type="button"
            class="console-btn console-btn--icon"
            :title="bi('收起日志台', 'Collapse console')"
            :aria-label="bi('收起日志台', 'Collapse console')"
            @click="drawerOpen = false"
          >
            <ChevronDown :size="14" />
          </button>
        </div>
      </div>

      <div class="global-drawer__list">
        <div v-if="!filteredEntries.length" class="global-drawer__empty">
          {{ bi("当前筛选条件下暂无运行日志。", "No logs for the selected filter.") }}
        </div>
        <div
          v-for="entry in filteredEntries"
          :key="entry.id"
          class="glog-row"
          :class="`is-${entry.level}`"
        >
          <span class="glog-ts mono">[{{ formatTime(entry.timestamp) }}]</span>
          <span class="glog-mod" :class="`mod-${entry.module}`">
            {{ moduleLabelMap[entry.module] }}
          </span>
          <span class="glog-tag mono">{{ entry.tag }}</span>
          <span v-if="entry.code" class="glog-code mono">{{ entry.code }}</span>
          <span class="glog-msg">{{ entry.message }}</span>
          <span v-if="entry.hint" class="glog-hint">· {{ entry.hint }}</span>
        </div>
      </div>
    </section>

    <!-- Persistent 30px Global Status & Console Bar -->
    <footer class="global-status-bar">
      <div class="global-status-bar__left">
        <button
          v-if="latestEntry"
          type="button"
          class="latest-ticker"
          :title="latestEntry.message"
          @click="toggleDrawer"
        >
          <span class="glog-mod glog-mod--xs" :class="`mod-${latestEntry.module}`">
            {{ moduleLabelMap[latestEntry.module] }}
          </span>
          <span class="latest-ticker__msg">{{ latestEntry.message }}</span>
        </button>
        <button
          v-else
          type="button"
          class="latest-ticker latest-ticker--idle"
          @click="toggleDrawer"
        >
          <span>{{ bi("就绪 · 暂无新日志", "Ready · No recent logs") }}</span>
        </button>
      </div>

      <div class="global-status-bar__right">
        <button
          v-if="issueCount > 0"
          type="button"
          class="bar-trigger bar-trigger--warn"
          @click="activeFilter = 'issues'; drawerOpen = true"
        >
          {{ bi("异常", "Issues") }} <strong class="mono">{{ issueCount }}</strong>
        </button>

        <button
          type="button"
          class="bar-trigger"
          :class="{ 'is-open': drawerOpen }"
          @click="toggleDrawer"
        >
          <span>{{ bi("运行日志", "Console") }}</span>
          <span class="mono count-num">({{ entries.length }})</span>
          <ChevronUp :size="12" class="chevron" :class="{ 'is-rotated': drawerOpen }" />
        </button>
      </div>
    </footer>
  </div>
</template>

<style scoped lang="scss">
.global-console-host {
  position: relative;
  flex: 0 0 auto;
  z-index: 35;
}

/* Expandable Drawer */
.global-drawer {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 30px;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border-top: 1px solid transparent;
  background: var(--bg-elevated);
  box-shadow: 0 -14px 36px rgb(0 0 0 / 32%);
  transition: height 180ms cubic-bezier(0.2, 0.8, 0.2, 1);
}

.global-drawer.is-resizing {
  transition: none;
}

.global-drawer.is-open {
  border-top-color: var(--border-subtle);
}

.global-drawer__resize {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 5px;
  cursor: ns-resize;
  z-index: 4;
}

.global-drawer__resize:hover {
  background: var(--accent-soft);
}

.global-drawer__head {
  display: flex;
  height: 36px;
  flex: 0 0 36px;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 0 14px;
  border-bottom: 1px solid var(--border-hairline);
}

.global-drawer__head-left {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 12px;
}

.global-drawer__title {
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}

.console-filter-btn {
  display: inline-flex;
  height: 24px;
  align-items: center;
  gap: 6px;
  padding: 0 8px;
  border: 1px solid var(--border-subtle);
  border-radius: 6px;
  background: var(--bg-surface);
  color: var(--text-primary);
  font-size: 11.5px;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  transition: background-color 110ms ease, border-color 110ms ease, color 110ms ease;
}

.console-filter-btn:hover {
  border-color: var(--border-strong);
  background: var(--bg-hover);
}

.console-filter-btn.is-filtered {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent-text);
}

.console-filter-btn__dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex-shrink: 0;
}

.console-filter-btn__dot.is-error {
  background: var(--tone-danger);
  box-shadow: 0 0 0 2px var(--tone-danger-soft);
}

.console-filter-btn__dot.is-warn {
  background: var(--tone-warning);
  box-shadow: 0 0 0 2px var(--tone-warning-soft);
}

.console-filter-btn__dot.is-active {
  background: var(--tone-success);
  box-shadow: 0 0 0 2px var(--tone-success-soft);
}

.console-filter-btn__dot.is-idle {
  background: var(--text-muted);
  opacity: 0.35;
}

.console-filter-btn__caret {
  opacity: 0.65;
  flex-shrink: 0;
}

.filter-issues-btn {
  display: inline-flex;
  height: 24px;
  align-items: center;
  gap: 5px;
  padding: 0 8px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--text-muted);
  font-size: 11.5px;
  font-weight: 500;
  cursor: pointer;
  white-space: nowrap;
  transition: background-color 110ms ease, color 110ms ease, border-color 110ms ease;
}

.filter-issues-btn:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.filter-issues-btn.is-warn {
  color: var(--tone-warning);
}

.filter-issues-btn.is-active {
  border-color: var(--tone-danger-border);
  background: var(--tone-danger-soft);
  color: var(--tone-danger);
}

.tab-badge {
  padding: 0 4px;
  border-radius: 4px;
  background: var(--tone-danger-soft);
  font-size: 10px;
  font-weight: 600;
  color: var(--tone-danger);
}

.global-drawer__actions {
  display: flex;
  align-items: center;
  gap: 4px;
  flex-shrink: 0;
}

.console-btn {
  display: inline-flex;
  height: 24px;
  align-items: center;
  justify-content: center;
  gap: 5px;
  padding: 0 8px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 11.5px;
  cursor: pointer;
  transition: background-color 110ms ease, color 110ms ease;
}

.console-btn:hover:not(:disabled) {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.console-btn:disabled {
  opacity: 0.36;
  cursor: not-allowed;
}

.console-btn--icon {
  width: 24px;
  padding: 0;
}

.global-drawer__list {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  gap: 4px;
  overflow-y: auto;
  padding: 8px 14px 12px;
  font-size: 11.5px;
}

.global-drawer__empty {
  padding: 20px 0;
  color: var(--text-muted);
  text-align: center;
  font-size: 12px;
}

.glog-row {
  display: flex;
  align-items: baseline;
  gap: 7px;
  line-height: 1.5;
  color: var(--text-secondary);
}

.glog-ts {
  color: var(--text-muted);
  font-size: 11px;
  flex-shrink: 0;
}

.glog-mod {
  padding: 0 5px;
  border-radius: 4px;
  font-size: 10.5px;
  font-weight: 600;
  flex-shrink: 0;
}

.glog-mod--xs {
  font-size: 10px;
  padding: 0 4px;
}

.glog-mod.mod-deliver {
  background: var(--mod-deliver-soft);
  color: var(--mod-deliver);
}

.glog-mod.mod-audio {
  background: var(--mod-audio-soft);
  color: var(--mod-audio);
}

.glog-mod.mod-ncm {
  background: var(--mod-convert-soft);
  color: var(--mod-convert);
}

.glog-mod.mod-camera {
  background: var(--mod-camera-soft);
  color: var(--mod-camera);
}

.glog-mod.mod-compress {
  background: var(--mod-compress-soft);
  color: var(--mod-compress);
}

.glog-mod.mod-system {
  background: var(--mod-system-soft);
  color: var(--mod-system);
}

.glog-tag {
  padding: 0 5px;
  border-radius: 4px;
  background: var(--bg-surface);
  color: var(--text-muted);
  font-size: 10px;
  font-weight: 600;
  flex-shrink: 0;
}

.glog-row.is-success .glog-tag {
  background: var(--tone-success-soft);
  color: var(--tone-success);
}

.glog-row.is-warn .glog-tag {
  background: var(--tone-warning-soft);
  color: var(--tone-warning);
}

.glog-row.is-error .glog-tag {
  background: var(--tone-danger-soft);
  color: var(--tone-danger);
}

.glog-code {
  padding: 0 5px;
  border-radius: 4px;
  background: var(--tone-danger-soft);
  color: var(--tone-danger);
  font-size: 10px;
  flex-shrink: 0;
}

.glog-msg {
  color: var(--text-primary);
  word-break: break-word;
}

.glog-row.is-info .glog-msg {
  color: var(--text-secondary);
}

.glog-hint {
  color: var(--text-muted);
}

/* Persistent 30px Global Status Bar */
.global-status-bar {
  display: flex;
  height: 30px;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 0 14px;
  border-top: 1px solid var(--border-hairline);
  background: var(--bg-chrome);
  color: var(--text-muted);
  font-size: 11.5px;
  user-select: none;
}

.global-status-bar__left,
.global-status-bar__right {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 9px;
}

.global-status-bar__right {
  flex-shrink: 0;
}

.latest-ticker--idle {
  color: var(--text-muted);
}

.muted-port {
  opacity: 0.65;
}

.sep {
  opacity: 0.22;
}

.latest-ticker {
  display: inline-flex;
  min-width: 0;
  max-width: 420px;
  align-items: center;
  gap: 6px;
  padding: 1px 6px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--text-muted);
  font-size: 11.5px;
  text-align: left;
  cursor: pointer;
}

.latest-ticker:hover {
  background: var(--bg-hover);
  color: var(--text-secondary);
}

.latest-ticker__msg {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.bar-trigger {
  display: inline-flex;
  height: 22px;
  align-items: center;
  gap: 5px;
  padding: 0 7px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 11.5px;
  cursor: pointer;
  white-space: nowrap;
  transition: background-color 110ms ease, color 110ms ease;
}

.bar-trigger:hover,
.bar-trigger.is-open {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.bar-trigger--warn {
  color: var(--tone-danger);
}

.count-num {
  color: var(--text-muted);
}

.chevron {
  transition: transform 160ms ease;
}

.chevron.is-rotated {
  transform: rotate(180deg);
}

.mono {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}
</style>

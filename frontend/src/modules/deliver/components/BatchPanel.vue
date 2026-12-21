<script setup lang="ts">
import { ChevronUp } from "@lucide/vue";
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  watch,
} from "vue";

import type { BatchEvent } from "@/api/types";
import LogConsole from "@/components/LogConsole.vue";
import { useAppFeedback } from "@/composables/useAppFeedback";
import type { ConsoleLogEvent } from "@/domain/log-events";
import { localizeLogMessage, localizeUserMessage } from "@/domain/log-localization";
import { useBatchStore } from "@/stores/batch";
import { useDeliveryStore } from "@/stores/delivery";
import { useWorkspaceStore } from "@/stores/workspace";

const batch = useBatchStore();
const delivery = useDeliveryStore();
const workspace = useWorkspaceStore();
const feedback = useAppFeedback();
const emit = defineEmits<{ refresh: [] }>();
const logAnnouncement = ref("");
const drawerOpen = ref(false);
const drawerHeight = ref(240);
const isResizingDrawer = ref(false);
const restoreButton = ref<HTMLButtonElement | null>(null);
const LOG_ANNOUNCEMENT_INTERVAL_MS = 1_000;
const MIN_DRAWER_HEIGHT = 140;
const CLOSE_DRAWER_THRESHOLD = 84;
const DRAWER_MAX_VIEWPORT_RATIO = 0.52;
let announcementTimer: ReturnType<typeof setTimeout> | null = null;
let announcedEventSeq = 0;
let drawerDragStartY = 0;
let drawerDragStartHeight = 240;

const ERROR_CATALOG = [
  { code: "RVM-SOURCE-STATE-001", meaning: "源时间线状态在预检后发生变化", action: "点击同步 Resolve 并重新预检；不要在预检后修改源时间线。" },
  { code: "RVM-PROJECT-CONTEXT-001", meaning: "当前 Resolve 工程发生变化", action: "切回预检时的工程，同步并重新预检。" },
  { code: "RVM-TIMELINE-ACTIVATION-001", meaning: "源时间线切换确认失败", action: "保持 Resolve 前台并重试；持续出现时重启 Resolve。" },
  { code: "RVM-TIMELINE-PROVISION-001", meaning: "任务时间线创建失败", action: "检查 Resolve 工程可编辑，并清理残留 __RVM_ 时间线后重试。" },
  { code: "RVM-TRACK-MASK-001", meaning: "任务时间线轨道掩码失败", action: "确认轨道数量和名称未变化，同步并重新预检。" },
  { code: "RVM-AUDIO-MAPPING-001", meaning: "音轨角色映射无效", action: "检查 DIA/BGM 范围、轨道是否存在以及两者是否重叠。" },
  { code: "RVM-QUEUE-001", meaning: "渲染队列操作失败", action: "检查 Resolve 是否运行、队列是否有异常任务，同步后重试。" },
  { code: "RVM-RENDER-001", meaning: "渲染任务失败", action: "检查渲染预设、输出目录权限、磁盘空间和 Resolve 渲染队列。" },
  { code: "RVM-OUTPUT-001", meaning: "交付文件校验失败", action: "检查输出目录权限、文件占用和对应版本渲染预设。" },
  { code: "RVM-RECOVERY-001", meaning: "状态恢复失败", action: "先确认 Resolve 工程状态和残留 __RVM_ 时间线，不要直接继续批次。" },
  { code: "RVM-BATCH-001", meaning: "未归类的批次错误", action: "导出完整支持日志；确认 Resolve 状态后再重试。" },
] as const;

function errorCode(event: BatchEvent): string | null {
  if (event.level !== "error") return null;
  if (event.failure?.code) return event.failure.code;
  if (event.error_code) return event.error_code;
  const message = event.message.toLocaleLowerCase("zh-CN");
  if (message.includes("audio role mapping") || message.includes("track range")) return "RVM-AUDIO-MAPPING-001";
  if (message.includes("timeline activation") || message.includes("activate_timeline")) return "RVM-TIMELINE-ACTIVATION-001";
  if (message.includes("render")) return "RVM-RENDER-001";
  if (message.includes("restore") || message.includes("recovery") || message.includes("恢复")) return "RVM-RECOVERY-001";
  return "RVM-BATCH-001";
}

function errorHint(event: BatchEvent): string | undefined {
  if (event.failure?.solution) return event.failure.solution;
  switch (errorCode(event)) {
    case "RVM-AUDIO-MAPPING-001": return "检查该时间线 DIA/BGM 轨道范围、重叠和轨道是否存在。";
    case "RVM-TIMELINE-ACTIVATION-001": return "确认 Resolve 仍打开同一工程，且该源时间线未被删除。";
    case "RVM-RENDER-001": return "检查渲染预设、输出目录和 Resolve 渲染队列。";
    case "RVM-RECOVERY-001": return "已保留临时资源；请根据任务 ID 检查恢复状态后再重试。";
    default: return "查看本条错误及完整日志，确认任务状态后再重试。";
  }
}

function consoleTag(value: string | null | undefined, fallback: string): string {
  const tag = value?.trim().toUpperCase();
  return tag && /^[A-Z0-9_]{1,12}$/u.test(tag) ? tag : fallback;
}

const consoleEvents = computed<ConsoleLogEvent[]>(() =>
  [
    ...batch.logs.map((event): ConsoleLogEvent => {
      const code = errorCode(event);
      const hint = code ? errorHint(event) : undefined;
      const failureHint = event.failure?.solution;
      return {
        id: `batch-${event.seq}`,
        timestamp: event.timestamp ? Date.parse(event.timestamp) : 0,
        level: event.level as ConsoleLogEvent["level"],
        message: event.failure
          ? `${event.failure.title}：${event.failure.problem}`
          : event.level === "error"
            ? localizeUserMessage(event.message, "批次发生错误，请查看日志中的具体原因。")
            : localizeLogMessage(event.message),
        context: consoleTag(event.stage, "BATCH"),
        ...(code ? { code } : {}),
        ...(failureHint ? { hint: failureHint } : hint ? { hint } : {}),
        ...(event.failure?.technical_detail ? { technicalDetail: event.failure.technical_detail } : {}),
      };
    }),
    ...workspace.sourceNamingLogs.map(
      (entry): ConsoleLogEvent => ({
        id: `operation-${entry.id}`,
        timestamp: entry.timestamp,
        level: entry.level,
        message: `${entry.title}：${entry.detail}`,
        context: consoleTag(entry.context, "TRACK"),
      }),
    ),
  ].sort((left, right) => left.timestamp - right.timestamp),
);

const drawerStyle = computed(() => ({
  height: drawerOpen.value ? `${drawerHeight.value}px` : "0px",
}));

const statusSummary = computed(() => {
  if (!workspace.ready) return "Resolve 未就绪";
  return workspace.initialization?.mode === "mock"
    ? "Resolve Bridge · 模拟环境就绪"
    : `Resolve ${workspace.initialization?.resolve_version ?? ""} · 已连接`;
});

function maxDrawerHeight(): number {
  return Math.max(MIN_DRAWER_HEIGHT, Math.round(window.innerHeight * DRAWER_MAX_VIEWPORT_RATIO));
}

function normalizeDrawerHeight(height: number): number {
  return Math.min(maxDrawerHeight(), Math.max(MIN_DRAWER_HEIGHT, Math.round(height)));
}

function closeDrawer(): void {
  drawerOpen.value = false;
  void nextTick(() => restoreButton.value?.focus());
}

function openDrawer(): void {
  drawerHeight.value = normalizeDrawerHeight(drawerHeight.value);
  drawerOpen.value = true;
  void nextTick(() =>
    document.querySelector<HTMLElement>("#batch-log-drawer-panel #log-console")?.focus(),
  );
}

function resizeDrawer(event: PointerEvent): void {
  const nextHeight = drawerDragStartHeight + drawerDragStartY - event.clientY;
  if (nextHeight <= CLOSE_DRAWER_THRESHOLD) {
    closeDrawer();
    return;
  }
  drawerHeight.value = normalizeDrawerHeight(nextHeight);
  drawerOpen.value = true;
}

function stopDrawerResize(): void {
  isResizingDrawer.value = false;
  window.removeEventListener("pointermove", resizeDrawer);
  window.removeEventListener("pointerup", stopDrawerResize);
  window.removeEventListener("pointercancel", stopDrawerResize);
}

function resizeDrawerByKeyboard(event: KeyboardEvent): void {
  const step = event.shiftKey ? 48 : 16;
  if (event.key === "ArrowUp") {
    event.preventDefault();
    drawerHeight.value = normalizeDrawerHeight(drawerHeight.value + step);
  } else if (event.key === "ArrowDown") {
    event.preventDefault();
    drawerHeight.value = normalizeDrawerHeight(drawerHeight.value - step);
  } else if (event.key === "Home") {
    event.preventDefault();
    drawerHeight.value = MIN_DRAWER_HEIGHT;
  } else if (event.key === "End") {
    event.preventDefault();
    drawerHeight.value = maxDrawerHeight();
  }
}

function normalizeDrawerAfterViewportChange(): void {
  drawerHeight.value = normalizeDrawerHeight(drawerHeight.value);
}

function beginDrawerResize(event: PointerEvent): void {
  if (event.button !== 0) return;
  drawerDragStartY = event.clientY;
  drawerDragStartHeight = drawerHeight.value;
  isResizingDrawer.value = true;
  window.addEventListener("pointermove", resizeDrawer);
  window.addEventListener("pointerup", stopDrawerResize);
  window.addEventListener("pointercancel", stopDrawerResize);
}

function clearAnnouncementTimer(): void {
  if (announcementTimer !== null) clearTimeout(announcementTimer);
  announcementTimer = null;
}

function flushLogAnnouncement(): void {
  announcementTimer = null;
  const latest = batch.logs.at(-1);
  if (!latest || latest.seq <= announcedEventSeq) return;
  const added = latest.seq - announcedEventSeq;
  announcedEventSeq = latest.seq;
  logAnnouncement.value = `新增 ${added} 条日志：${localizeLogMessage(latest.message)}`;
}

watch(
  () => batch.lastEventSeq,
  (sequence) => {
    if (sequence <= announcedEventSeq || announcementTimer !== null) return;
    announcementTimer = setTimeout(flushLogAnnouncement, LOG_ANNOUNCEMENT_INTERVAL_MS);
  },
);

watch(
  () => batch.current?.id,
  () => {
    clearAnnouncementTimer();
    announcedEventSeq = batch.lastEventSeq;
    logAnnouncement.value = "";
  },
);

onMounted(() => window.addEventListener("resize", normalizeDrawerAfterViewportChange));
onBeforeUnmount(clearAnnouncementTimer);
onBeforeUnmount(stopDrawerResize);
onBeforeUnmount(() => window.removeEventListener("resize", normalizeDrawerAfterViewportChange));
</script>

<template>
  <footer class="batch-panel">
    <section
      id="batch-log-drawer-panel"
      class="log-drawer"
      :class="{ 'is-open': drawerOpen, 'is-resizing': isResizingDrawer }"
      :style="drawerStyle"
      :aria-hidden="!drawerOpen"
      :inert="!drawerOpen"
      aria-label="批次日志控制台"
    >
      <button
        class="log-drawer__resize-handle"
        type="button"
        role="separator"
        aria-orientation="horizontal"
        aria-label="调整日志区域高度"
        :aria-valuemin="MIN_DRAWER_HEIGHT"
        :aria-valuemax="maxDrawerHeight()"
        :aria-valuenow="drawerHeight"
        @pointerdown.prevent="beginDrawerResize"
        @keydown="resizeDrawerByKeyboard"
      />
      <div class="log-drawer__body">
        <LogConsole
          :events="consoleEvents"
          empty-message="当前会话暂无日志"
          :error-catalog="ERROR_CATALOG"
          :service-ready="workspace.ready"
          :resolve-ready="workspace.ready"
          :resolve-mode="workspace.initialization?.mode"
          :refreshing="workspace.refreshing"
          :refresh-disabled="delivery.createLocked"
          @close="closeDrawer"
          @copied="(label) => feedback.message.success(`${label}已复制`)"
          @copy-failed="feedback.message.error('浏览器未允许复制日志')"
          @exported="feedback.message.success('支持日志包已导出')"
          @export-failed="feedback.message.error('支持日志包导出失败')"
          @refresh="emit('refresh')"
        />
        <p class="sr-only" data-testid="log-announcement" role="status" aria-live="polite" aria-atomic="true">
          {{ logAnnouncement }}
        </p>
        <p v-if="batch.error" class="sr-only batch-error" role="alert">
          轮询异常：{{ batch.error }}
        </p>
      </div>
    </section>

    <button
      v-if="!drawerOpen"
      ref="restoreButton"
      class="log-status-bar"
      type="button"
      aria-controls="batch-log-drawer-panel"
      aria-expanded="false"
      @click="openDrawer"
    >
      <span class="log-status-bar__left">
        <span class="status-mini-dot" :class="{ 'is-offline': !workspace.ready }" />
        <span>{{ statusSummary }}</span>
      </span>
      <span class="log-status-bar__right">
        <span class="mono">运行日志 ({{ consoleEvents.length }})</span>
        <ChevronUp :size="13" aria-hidden="true" />
      </span>
    </button>
  </footer>
</template>

<style scoped lang="scss">
.batch-panel {
  display: flex;
  width: 100%;
  min-height: 0;
  flex: 0 0 auto;
  flex-direction: column;
}

.log-drawer {
  position: relative;
  display: flex;
  width: 100%;
  min-width: 0;
  min-height: 0;
  flex-direction: column;
  overflow: hidden;
  border-top: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  pointer-events: none;
  transition: height 180ms cubic-bezier(0.2, 0.8, 0.2, 1);
}

.log-drawer.is-open {
  pointer-events: auto;
}

.log-drawer.is-resizing {
  transition: none;
}

.log-drawer__resize-handle {
  position: absolute;
  top: 0;
  right: 0;
  left: 0;
  z-index: 2;
  width: 100%;
  height: 10px;
  padding: 0;
  border: 0;
  background: transparent;
  cursor: ns-resize;
  touch-action: none;
}

.log-drawer__resize-handle:hover::before,
.log-drawer.is-resizing .log-drawer__resize-handle::before {
  position: absolute;
  top: 0;
  right: 0;
  left: 0;
  height: 2px;
  background: var(--accent);
  content: "";
}

.log-drawer__body {
  display: flex;
  min-height: 0;
  flex: 1 1 auto;
  flex-direction: column;
  overflow: hidden;
}

.log-status-bar {
  display: flex;
  width: 100%;
  height: 30px;
  flex: 0 0 30px;
  align-items: center;
  justify-content: space-between;
  padding: 0 20px;
  border: 0;
  border-top: 1px solid var(--border-hairline);
  background: var(--bg-elevated);
  color: var(--text-muted);
  font-size: 11.5px;
  transition: background-color 120ms ease, color 120ms ease;
}

.log-status-bar:hover {
  background: var(--bg-surface);
  color: var(--text-secondary);
}

.log-status-bar__left,
.log-status-bar__right {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.status-mini-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--tone-success);
}

.status-mini-dot.is-offline {
  background: var(--tone-danger);
}
</style>

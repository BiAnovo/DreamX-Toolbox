<script setup lang="ts">
import { Check, CircleHelp, Copy, Download, RefreshCw, X } from "@lucide/vue";
import { NModal, NTooltip } from "naive-ui";
import { computed, ref } from "vue";

import { api } from "@/api/client";
import type { ConsoleErrorCatalogEntry, ConsoleLogEvent } from "@/domain/log-events";

const props = defineProps<{
  events: readonly ConsoleLogEvent[];
  emptyMessage: string;
  errorCatalog?: readonly ConsoleErrorCatalogEntry[];
  serviceReady?: boolean;
  resolveReady?: boolean;
  resolveMode?: "mock" | "resolve" | undefined;
  refreshing?: boolean;
  refreshDisabled?: boolean;
}>();

const emit = defineEmits<{
  close: [];
  copied: [label: string];
  copyFailed: [];
  exported: [];
  exportFailed: [];
  refresh: [];
}>();

const showErrorCatalog = ref(false);
const endpointCopied = ref(false);
const hasErrorCatalog = computed(() => (props.errorCatalog?.length ?? 0) > 0);
const visibleEvents = computed(() => props.events.slice(-300));
const localEndpoint = window.location.origin.replace(/\/$/u, "");

function formattedEvent(event: ConsoleLogEvent): string {
  return `[${new Date(event.timestamp).toISOString()}] [${event.level}]${event.code ? ` [${event.code}]` : ""} ${event.context ? `${event.context}: ` : ""}${event.message}`;
}

async function copyLogs(): Promise<void> {
  try {
    await navigator.clipboard.writeText(visibleEvents.value.map(formattedEvent).join("\n"));
    emit("copied", "日志");
  } catch {
    emit("copyFailed");
  }
}

async function copyLocalEndpoint(): Promise<void> {
  try {
    await navigator.clipboard.writeText(localEndpoint);
    endpointCopied.value = true;
    emit("copied", "本机地址");
    window.setTimeout(() => { endpointCopied.value = false; }, 1_500);
  } catch {
    emit("copyFailed");
  }
}

async function exportLogs(): Promise<void> {
  let blob: Blob;
  try {
    blob = await api.exportSupportLogs(props.events.map(formattedEvent).join("\n"));
  } catch {
    emit("exportFailed");
    return;
  }
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `resolve-support-logs-${new Date().toISOString().replaceAll(":", "-")}.zip`;
  anchor.style.display = "none";
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 0);
  emit("exported");
}
</script>

<template>
  <section class="console-shell" aria-label="控制台">
    <header class="console-head">
      <div class="console-head__left">
        <span class="console-dot" :class="{ 'is-offline': !serviceReady }" aria-hidden="true" />
        <span class="console-title">运行日志</span>
        <span class="console-count mono">{{ events.length }} 条</span>
        <span class="console-sep" aria-hidden="true">|</span>
        <code class="console-endpoint mono">{{ localEndpoint }}</code>
        <button
          class="console-icon-btn"
          type="button"
          :title="endpointCopied ? '已复制地址' : '复制本机地址'"
          @click="copyLocalEndpoint"
        >
          <Check v-if="endpointCopied" :size="12" />
          <Copy v-else :size="12" />
        </button>
      </div>

      <div class="console-head__actions" aria-label="日志工具">
        <NTooltip>
          <template #trigger>
            <button
              class="console-icon-btn"
              :class="{ 'is-spinning': refreshing }"
              type="button"
              :disabled="refreshDisabled || refreshing"
              aria-label="重新检测项目"
              @click="emit('refresh')"
            >
              <RefreshCw :size="13" />
            </button>
          </template>
          同步 Resolve
        </NTooltip>
        <NTooltip>
          <template #trigger>
            <button
              class="console-icon-btn"
              type="button"
              :disabled="visibleEvents.length === 0"
              aria-label="复制日志"
              @click="copyLogs"
            >
              <Copy :size="13" />
            </button>
          </template>
          复制日志
        </NTooltip>
        <NTooltip>
          <template #trigger>
            <button
              class="console-icon-btn"
              type="button"
              :disabled="events.length === 0"
              aria-label="导出诊断日志包"
              @click="exportLogs"
            >
              <Download :size="14" />
            </button>
          </template>
          导出支持日志包 (ZIP)
        </NTooltip>
        <NTooltip v-if="hasErrorCatalog">
          <template #trigger>
            <button
              class="console-icon-btn"
              type="button"
              aria-label="错误代码说明"
              @click="showErrorCatalog = true"
            >
              <CircleHelp :size="14" />
            </button>
          </template>
          错误代码说明
        </NTooltip>
        <NTooltip>
          <template #trigger>
            <button
              class="console-icon-btn console-icon-btn--close"
              type="button"
              aria-label="收起日志"
              @click="emit('close')"
            >
              <X :size="14" />
            </button>
          </template>
          收起日志
        </NTooltip>
      </div>
    </header>

    <div
      id="log-console"
      class="console-list"
      data-testid="log-console"
      role="region"
      aria-label="运行日志列表"
      tabindex="0"
    >
      <div
        v-for="entry in visibleEvents"
        :key="entry.id"
        class="log-entry"
        :class="`is-${entry.level}`"
      >
        <time class="log-ts mono">{{
          entry.timestamp
            ? new Date(entry.timestamp).toLocaleTimeString("zh-CN", { hour12: false })
            : "--:--:--"
        }}</time>
        <span v-if="entry.context" class="log-tag mono">{{ entry.context }}</span>
        <button
          v-if="entry.code"
          class="code-chip mono"
          type="button"
          @click="showErrorCatalog = true"
        >
          {{ entry.code }}
        </button>
        <span class="log-msg">{{ entry.message }}</span>
        <small v-if="entry.hint" class="log-hint">{{ entry.hint }}</small>
      </div>
      <p v-if="visibleEvents.length === 0" class="console-empty">
        {{ emptyMessage }}
      </p>
    </div>

    <NModal
      v-model:show="showErrorCatalog"
      preset="card"
      :style="{ width: 'min(720px, calc(100vw - 24px))' }"
      title="错误代码说明"
    >
      <div class="catalog-list">
        <div v-for="entry in errorCatalog" :key="entry.code" class="catalog-row">
          <code class="mono">{{ entry.code }}</code>
          <div>
            <strong>{{ entry.meaning }}</strong>
            <p>{{ entry.action }}</p>
          </div>
        </div>
      </div>
    </NModal>
  </section>
</template>

<style scoped lang="scss">
.console-shell {
  display: flex;
  min-height: 0;
  flex: 1 1 auto;
  flex-direction: column;
  background: var(--bg-canvas);
}

.console-head {
  display: flex;
  flex: 0 0 34px;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 0 14px 0 20px;
  border-bottom: 1px solid var(--border-hairline);
  background: var(--bg-elevated);
}

.console-head__left,
.console-head__actions {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.console-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--tone-success);
}

.console-dot.is-offline {
  background: var(--tone-danger);
}

.console-title {
  color: var(--text-primary);
  font-size: 11.5px;
  font-weight: 600;
}

.console-count {
  color: var(--text-muted);
  font-size: 11px;
}

.console-sep {
  color: var(--border-strong);
}

.console-endpoint {
  color: var(--text-muted);
  font-size: 11px;
}

.console-icon-btn {
  display: inline-flex;
  width: 24px;
  height: 24px;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 1px solid transparent;
  border-radius: 5px;
  background: transparent;
  color: var(--text-muted);
  transition: all 120ms ease;
}

.console-icon-btn:hover:not(:disabled) {
  background: rgb(255 255 255 / 6%);
  color: var(--text-primary);
}

.console-icon-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}

.console-icon-btn--close:hover {
  color: #ff949e;
}

.console-icon-btn.is-spinning svg {
  animation: c-spin 700ms linear infinite;
}

@keyframes c-spin {
  to {
    transform: rotate(360deg);
  }
}

.console-list {
  display: flex;
  min-height: 0;
  flex: 1 1 auto;
  flex-direction: column;
  gap: 5px;
  overflow: auto;
  padding: 10px 20px;
  font-size: 11.5px;
}

.log-entry {
  display: flex;
  min-width: 0;
  align-items: baseline;
  gap: 10px;
  color: var(--text-secondary);
  line-height: 1.45;
  white-space: nowrap;
}

.log-ts {
  flex: 0 0 58px;
  color: var(--text-muted);
  font-size: 11px;
}

.log-tag {
  flex: 0 0 50px;
  color: var(--accent);
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.is-success .log-tag {
  color: var(--tone-success);
}

.is-warning .log-tag {
  color: var(--tone-warning);
}

.is-error .log-tag {
  color: var(--tone-danger);
}

.log-msg {
  overflow: hidden;
  text-overflow: ellipsis;
}

.log-hint {
  overflow: hidden;
  color: var(--text-muted);
  text-overflow: ellipsis;
}

.code-chip {
  flex: 0 0 auto;
  padding: 0 6px;
  border: 1px solid var(--tone-danger-border);
  border-radius: 4px;
  background: var(--tone-danger-soft);
  color: #ffb3ba;
  font-size: 10px;
}

.console-empty {
  margin: 0;
  padding: 16px 0;
  color: var(--text-muted);
  text-align: center;
}

.catalog-list {
  display: flex;
  max-height: 55vh;
  flex-direction: column;
  overflow: auto;
}

.catalog-row {
  display: grid;
  grid-template-columns: 200px minmax(0, 1fr);
  gap: 12px;
  padding: 9px 0;
  border-bottom: 1px solid var(--border-hairline);
  font-size: 12px;
}

.catalog-row:last-child {
  border-bottom: 0;
}

.catalog-row code {
  color: var(--accent);
  font-size: 11.5px;
}

.catalog-row strong {
  color: var(--text-primary);
}

.catalog-row p {
  margin: 2px 0 0;
  color: var(--text-secondary);
}
</style>

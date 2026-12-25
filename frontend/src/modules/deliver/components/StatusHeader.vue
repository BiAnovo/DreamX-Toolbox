<script setup lang="ts">
import { AlertTriangle, CircleAlert } from "@lucide/vue";
import { computed } from "vue";

import { localizeUserMessage } from "@/domain/log-localization";
import { useI18n } from "@/i18n";
import { useWorkspaceStore } from "@/stores/workspace";

const workspace = useWorkspaceStore();
const { bi } = useI18n();

const initializationErrorMessages = computed(() => {
  const messages = workspace.error
    ? [workspace.error]
    : (workspace.initialization?.errors ?? []);
  return [...new Set(
    messages.map((message) => localizeUserMessage(message, "初始化未完成，请点击“同步 Resolve”查看最新状态。")),
  )];
});

const initializationBlocked = computed(() =>
  !workspace.ready && initializationErrorMessages.value.length > 0,
);

const initializationWarnings = computed(() =>
  (workspace.initialization?.warnings ?? [])
    .map((message) => localizeUserMessage(message, "环境存在需要注意的事项，请查看日志。"))
    .join("；"),
);

const isConnected = computed(() => Boolean(workspace.initialization?.connected || workspace.ready));
const projectLabel = computed(() => workspace.initialization?.project ?? bi("未检测到当前工程", "No active project"));
</script>

<template>
  <header class="module-bar-shell">
    <div class="module-bar">
      <div class="module-bar__left">
        <span class="module-bar__title">{{ bi("多版本交付", "Multi-Version Deliver") }}</span>
        <span
          class="project-pill"
          :class="{ 'is-offline': !isConnected }"
          :title="projectLabel"
        >
          <span class="status-dot" :class="{ 'is-offline': !isConnected }" aria-hidden="true" />
          <span class="project-pill__name">{{ projectLabel }}</span>
          <span v-if="workspace.initialization?.mode === 'mock'" class="project-pill__mode">Mock</span>
        </span>
      </div>

      <div class="module-bar__right">
        <slot name="summary" />
        <slot name="actions" />
      </div>
    </div>

    <div v-if="initializationBlocked" class="topbar-notice topbar-notice--error" role="alert">
      <CircleAlert :size="14" aria-hidden="true" />
      <strong>{{ bi("初始化受阻：", "Initialization Blocked: ") }}</strong>
      <span>{{ initializationErrorMessages.join("；") }}</span>
    </div>
    <div v-else-if="initializationWarnings" class="topbar-notice topbar-notice--warning" role="status">
      <AlertTriangle :size="14" aria-hidden="true" />
      <strong>{{ bi("环境提醒：", "Notice: ") }}</strong>
      <span>{{ initializationWarnings }}</span>
    </div>
  </header>
</template>

<style scoped lang="scss">
.module-bar-shell {
  flex: 0 0 auto;
  background: var(--bg-canvas);
  border-bottom: 1px solid var(--border-hairline);
}

.module-bar {
  display: flex;
  min-height: 48px;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 0 20px;
}

.module-bar__left {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 10px;
}

.module-bar__title {
  color: var(--text-primary);
  font-size: 14px;
  font-weight: 600;
  white-space: nowrap;
}

.project-pill {
  display: inline-flex;
  max-width: 300px;
  align-items: center;
  gap: 7px;
  padding: 3px 9px;
  border: 1px solid var(--border-hairline);
  border-radius: var(--radius-sm);
  background: var(--bg-input);
  color: var(--text-secondary);
  font-size: 12px;
}

.project-pill.is-offline {
  border-color: var(--tone-danger-border);
  background: var(--tone-danger-soft);
  color: var(--tone-danger-text);
}

.project-pill__name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.project-pill__mode {
  padding: 0 5px;
  border-radius: var(--radius-xs);
  background: var(--bg-surface);
  color: var(--text-muted);
  font-family: var(--font-mono);
  font-size: 10px;
}

.status-dot {
  width: 6px;
  height: 6px;
  flex: 0 0 6px;
  border-radius: 50%;
  background: var(--tone-success);
}

.status-dot.is-offline {
  background: var(--tone-danger);
}

.module-bar__right {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 10px;
}

.topbar-notice {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px var(--page-px);
  border-top: 1px solid var(--border-hairline);
  font-size: 12px;
}

.topbar-notice--error {
  background: var(--tone-danger-soft);
  color: var(--tone-danger-text);
}

.topbar-notice--warning {
  background: var(--tone-warning-soft);
  color: var(--tone-warning);
}
</style>

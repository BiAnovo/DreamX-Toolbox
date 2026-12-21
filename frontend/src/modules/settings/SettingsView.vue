<script setup lang="ts">
import { AudioLines, CheckCircle2, Keyboard, RefreshCw, Server, XCircle } from "@lucide/vue";
import { computed } from "vue";

import { useWorkspaceStore } from "@/stores/workspace";

const props = defineProps<{
  audioEngineOnline: boolean;
}>();

const emit = defineEmits<{
  "recheck-audio": [];
}>();

const workspace = useWorkspaceStore();
const resolveReady = computed(() => Boolean(workspace.ready || workspace.initialization?.connected));
const localOrigin = typeof window !== "undefined" ? window.location.origin : "http://127.0.0.1:8766";

async function refreshAll(): Promise<void> {
  emit("recheck-audio");
  try {
    await workspace.refresh({ rereadTimelines: false });
  } catch {
    // Diagnostics are surfaced on the card below.
  }
}
</script>

<template>
  <div class="settings-page">
    <header class="settings-head">
      <div>
        <span class="settings-eyebrow">系统 / 运行环境</span>
        <h2>环境与设置</h2>
        <p>查看 DreamX Toolbox 内置的达芬奇与音频双本地引擎运行状态。</p>
      </div>
      <button
        type="button"
        class="studio-btn studio-btn--subtle"
        :disabled="workspace.refreshing"
        @click="refreshAll"
      >
        <RefreshCw :size="13" :class="{ 'is-spin': workspace.refreshing }" />
        <span>刷新状态</span>
      </button>
    </header>

    <div class="settings-content">
      <!-- Resolve Engine Card -->
      <section class="service-card">
        <div class="service-card__top">
          <div class="service-card__title">
            <Server :size="16" class="service-icon" />
            <div>
              <strong>DaVinci Resolve 引擎（交付 & 摄像机编号）</strong>
              <p>{{ workspace.initialization?.project ?? "未检测到当前工程" }}</p>
            </div>
          </div>
          <span class="state-badge" :class="resolveReady ? 'is-ok' : 'is-off'">
            <CheckCircle2 v-if="resolveReady" :size="13" />
            <XCircle v-else :size="13" />
            <span>{{ workspace.initialization?.mode === "mock" ? "模拟模式运行中" : resolveReady ? "已连接 Resolve" : "未连接" }}</span>
          </span>
        </div>

        <div class="service-kv-grid mono">
          <div class="kv-cell">
            <span>Python 运行时</span>
            <strong>{{ workspace.initialization?.python_version?.split(" ")[0] ?? "—" }}</strong>
          </div>
          <div class="kv-cell">
            <span>Resolve 版本</span>
            <strong>{{ workspace.initialization?.resolve_version ?? "—" }}</strong>
          </div>
          <div class="kv-cell">
            <span>本地端口</span>
            <strong>{{ localOrigin }}</strong>
          </div>
        </div>
      </section>

      <!-- Audio Engine Card -->
      <section class="service-card">
        <div class="service-card__top">
          <div class="service-card__title">
            <AudioLines :size="16" class="service-icon" />
            <div>
              <strong>音频本地引擎（音频批量命名工作台）</strong>
              <p>纯 Node.js 文件扫描、安全复制、音频试听与转码服务</p>
            </div>
          </div>
          <span class="state-badge" :class="props.audioEngineOnline ? 'is-ok' : 'is-off'">
            <CheckCircle2 v-if="props.audioEngineOnline" :size="13" />
            <XCircle v-else :size="13" />
            <span>{{ props.audioEngineOnline ? "运行中" : "未启动" }}</span>
          </span>
        </div>

        <div class="service-kv-grid mono">
          <div class="kv-cell">
            <span>监听地址</span>
            <strong>http://127.0.0.1:4317</strong>
          </div>
          <div class="kv-cell">
            <span>支持格式</span>
            <strong>WAV / MP3 / FLAC / AIFF / OGG / M4A</strong>
          </div>
          <div class="kv-cell">
            <span>服务类型</span>
            <strong>Embedded Node Runtime</strong>
          </div>
        </div>
      </section>

      <!-- Shortcuts Card -->
      <section class="service-card">
        <div class="service-card__top">
          <div class="service-card__title">
            <Keyboard :size="16" class="service-icon" />
            <div>
              <strong>工作台快捷键与高效手势</strong>
              <p>全工具箱通用快捷方式</p>
            </div>
          </div>
        </div>
        <div class="shortcut-list">
          <div class="shortcut-row">
            <span>日夜双主题一键切换（暗黑工作室 / 极简浅色）</span>
            <kbd class="mono">顶栏右上角日夜图标</kbd>
          </div>
          <div class="shortcut-row">
            <span>多版本交付矩阵横向 / 跨行批量勾选</span>
            <kbd class="mono">按住左键拖拽划选</kbd>
          </div>
          <div class="shortcut-row">
            <span>多版本交付按 _ 后缀筛选时间线</span>
            <kbd class="mono">点击搜索框自动浮现</kbd>
          </div>
        </div>
      </section>
    </div>
  </div>
</template>

<style scoped lang="scss">
.settings-page {
  display: flex;
  flex: 1 1 auto;
  min-height: 0;
  flex-direction: column;
  overflow: auto;
  padding: 24px 32px 40px;
}

.settings-head {
  display: flex;
  max-width: 860px;
  width: 100%;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 22px;
}

.settings-eyebrow {
  color: var(--text-muted);
  font-size: 11.5px;
}

.settings-head h2 {
  margin: 4px 0 6px;
  color: var(--text-primary);
  font-size: 22px;
  font-weight: 600;
}

.settings-head p {
  margin: 0;
  color: var(--text-secondary);
  font-size: 12.5px;
}

.settings-content {
  display: flex;
  max-width: 860px;
  width: 100%;
  flex-direction: column;
  gap: 14px;
}

.service-card {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 18px 20px;
  border: 1px solid var(--border-hairline);
  border-radius: 12px;
  background: var(--bg-elevated);
}

.service-card__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
}

.service-card__title {
  display: flex;
  align-items: center;
  gap: 12px;
}

.service-icon {
  color: var(--accent);
}

.service-card__title strong {
  color: var(--text-primary);
  font-size: 14px;
  font-weight: 600;
}

.service-card__title p {
  margin: 2px 0 0;
  color: var(--text-muted);
  font-size: 12px;
}

.state-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 99px;
  font-size: 11.5px;
  font-weight: 500;
}

.state-badge.is-ok {
  border: 1px solid var(--tone-success-border);
  background: var(--tone-success-soft);
  color: #7ee7b8;
}

.state-badge.is-off {
  border: 1px solid var(--border-subtle);
  background: rgb(255 255 255 / 4%);
  color: var(--text-muted);
}

.service-kv-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
  padding: 12px 14px;
  border: 1px solid var(--border-hairline);
  border-radius: 8px;
  background: var(--bg-surface);
}

.kv-cell {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.kv-cell span {
  color: var(--text-muted);
  font-family: var(--font-ui);
  font-size: 11px;
}

.kv-cell strong {
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 500;
}

.shortcut-list {
  display: flex;
  flex-direction: column;
}

.shortcut-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 9px 0;
  border-bottom: 1px solid var(--border-hairline);
  color: var(--text-secondary);
  font-size: 12.5px;
}

.shortcut-row:last-child {
  border-bottom: 0;
  padding-bottom: 0;
}

.shortcut-row kbd {
  padding: 2px 8px;
  border: 1px solid var(--border-subtle);
  border-radius: 5px;
  background: var(--bg-surface);
  color: var(--text-primary);
  font-size: 11px;
}

.is-spin {
  animation: set-spin 750ms linear infinite;
}

@keyframes set-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>

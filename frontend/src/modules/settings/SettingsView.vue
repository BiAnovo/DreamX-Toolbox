<script setup lang="ts">
import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Film,
  FolderOpen,
  Keyboard,
  RefreshCw,
  RotateCcw,
  XCircle,
} from "@lucide/vue";
import { computed, onMounted, ref } from "vue";

import { api } from "@/api/client";
import { useAppFeedback } from "@/composables/useAppFeedback";
import { pushGlobalLog } from "@/shell/useGlobalLogs";
import { useWorkspaceStore } from "@/stores/workspace";

interface SystemEnvironment {
  python_version: string;
  python_executable: string;
  resolve_mode: string;
  resolve_connected: boolean;
  resolve_version: string | null;
  resolve_project: string | null;
  resolve_install_dir: string | null;
  resolve_custom_dir: string;
  resolve_dll_found: boolean;
  resolve_dll_path: string | null;
  ffmpeg_available: boolean;
  ffmpeg_path: string | null;
}

const props = defineProps<{
  audioEngineOnline: boolean;
}>();

const emit = defineEmits<{
  "recheck-audio": [];
}>();

const workspace = useWorkspaceStore();
const feedback = useAppFeedback();

const envInfo = ref<SystemEnvironment | null>(null);
const checking = ref(false);
const savingDir = ref(false);

const localOrigin = typeof window !== "undefined" ? window.location.origin : "http://127.0.0.1:8766";
const pythonOnline = computed(() => Boolean(envInfo.value || workspace.ready || workspace.initialization?.connected));

async function fetchEnvironment(): Promise<void> {
  const res = await fetch("/api/system/environment");
  if (!res.ok) throw new Error(`环境检测失败（HTTP ${res.status}）`);
  envInfo.value = (await res.json()) as SystemEnvironment;
}

async function refreshAll(): Promise<void> {
  if (checking.value) return;
  checking.value = true;
  emit("recheck-audio");
  try {
    await Promise.allSettled([
      fetchEnvironment(),
      workspace.refresh({ rereadTimelines: false }),
    ]);
    pushGlobalLog({
      module: "system",
      level: "info",
      tag: "ENV",
      message: `环境检测完成：Python ${envInfo.value?.python_version ?? "--"}，Node ${props.audioEngineOnline ? "在线" : "离线"}，fusionscript.dll ${envInfo.value?.resolve_dll_found ? "已找到" : "未检测到"}`,
    });
  } finally {
    checking.value = false;
  }
}

async function saveResolveDir(dirPath: string): Promise<void> {
  savingDir.value = true;
  try {
    const res = await fetch("/api/system/resolve-dir", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ resolve_install_dir: dirPath }),
    });
    const payload = await res.json();
    if (!res.ok) {
      throw new Error(payload?.detail || `保存失败（HTTP ${res.status}）`);
    }
    envInfo.value = payload as SystemEnvironment;
    if (dirPath) {
      const msg = envInfo.value.resolve_dll_found
        ? `已保存 Resolve 目录并检测到 fusionscript.dll`
        : `已保存目录，但未在该目录找到 fusionscript.dll`;
      pushGlobalLog({
        module: "system",
        level: envInfo.value.resolve_dll_found ? "success" : "warn",
        tag: "ENV",
        message: `${msg}（${dirPath}）`,
      });
      if (envInfo.value.resolve_dll_found) {
        feedback.message.success(msg);
      } else {
        feedback.message.warning(msg);
      }
    } else {
      pushGlobalLog({ module: "system", level: "info", tag: "ENV", message: "已恢复 DaVinci Resolve 自动目录检测" });
      feedback.message.success("已恢复自动检测");
    }
  } catch (error) {
    const msg = error instanceof Error ? error.message : "保存 Resolve 目录失败";
    feedback.message.error(msg);
  } finally {
    savingDir.value = false;
  }
}

async function pickResolveDirectory(): Promise<void> {
  if (savingDir.value) return;
  try {
    const picked = await api.pickDirectory(envInfo.value?.resolve_install_dir ?? undefined);
    if (picked.cancelled || !picked.path) return;
    await saveResolveDir(picked.path);
  } catch (error) {
    feedback.message.error(error instanceof Error ? error.message : "打开目录选择器失败");
  }
}

onMounted(() => {
  void fetchEnvironment().catch(() => {});
});
</script>

<template>
  <div class="settings-page">
    <!-- 48px Module Header Bar (Aligned with Deliver / Audio / Camera) -->
    <header class="module-bar">
      <div class="module-bar__left">
        <span class="module-bar__title">环境与设置</span>
        <span class="module-bar__sub">运行环境自检与 DaVinci Resolve 路径配置</span>
      </div>
      <button
        type="button"
        class="studio-btn studio-btn--subtle"
        :disabled="checking || workspace.refreshing"
        @click="refreshAll"
      >
        <RefreshCw :size="13" :class="{ 'is-spin': checking || workspace.refreshing }" />
        <span>刷新检测</span>
      </button>
    </header>

    <div class="settings-scroll">
      <div class="settings-content">
        <!-- 1. DaVinci Resolve Host Environment & Custom Path -->
        <section class="setting-card">
          <div class="card-head">
            <div class="card-head__title">
              <Film :size="15" class="card-icon" />
              <strong>DaVinci Resolve 宿主环境</strong>
            </div>
            <span
              class="state-badge"
              :class="envInfo?.resolve_dll_found ? 'is-ok' : 'is-warn'"
            >
              <CheckCircle2 v-if="envInfo?.resolve_dll_found" :size="12" />
              <AlertTriangle v-else :size="12" />
              <span>{{ envInfo?.resolve_dll_found ? "已检测到 fusionscript.dll" : "未检测到 Resolve 安装目录" }}</span>
            </span>
          </div>

          <div class="kv-rows">
            <div class="kv-row">
              <div class="kv-label">
                <span>Resolve 安装目录</span>
                <small>若安装在自定义盘符（如 D:\Davinci），请指定包含 fusionscript.dll 的目录</small>
              </div>
              <div class="path-controls">
                <span
                  class="path-box mono"
                  :title="envInfo?.resolve_install_dir || '自动检测默认路径'"
                >
                  {{ envInfo?.resolve_install_dir || "未检测到（默认扫描 C:\\Program Files\\Blackmagic Design\\DaVinci Resolve）" }}
                </span>
                <button
                  type="button"
                  class="studio-btn studio-btn--subtle btn-compact"
                  :disabled="savingDir"
                  @click="pickResolveDirectory"
                >
                  <FolderOpen :size="12" />
                  <span>选择目录</span>
                </button>
                <button
                  v-if="envInfo?.resolve_custom_dir"
                  type="button"
                  class="studio-btn studio-btn--ghost btn-compact"
                  title="恢复自动检测"
                  :disabled="savingDir"
                  @click="saveResolveDir('')"
                >
                  <RotateCcw :size="12" />
                  <span>重置</span>
                </button>
              </div>
            </div>

            <div class="kv-row">
              <div class="kv-label">
                <span>连接模式 / 工程</span>
                <small>需在 DaVinci Resolve Studio 偏好设置中启用「本地外部脚本」</small>
              </div>
              <div class="kv-value mono">
                <span>{{ workspace.initialization?.mode === "mock" ? "模拟模式" : workspace.initialization?.resolve_version || "未连接" }}</span>
                <span class="kv-dot">·</span>
                <span>{{ workspace.initialization?.project || "未检测到当前工程" }}</span>
              </div>
            </div>
          </div>
        </section>

        <!-- 2. Embedded Runtimes: Python & Node (+ Optional FFmpeg) -->
        <section class="setting-card">
          <div class="card-head">
            <div class="card-head__title">
              <Cpu :size="15" class="card-icon" />
              <strong>本地运行时（Python &amp; Node）</strong>
            </div>
            <span class="card-head__note">打包客户端已内置运行时，用户免装 Python / Node</span>
          </div>

          <div class="kv-rows">
            <div class="kv-row">
              <div class="kv-label">
                <span>Python 服务</span>
                <small>负责多版本交付与摄像机编号（监听 {{ localOrigin }}）</small>
              </div>
              <div class="runtime-right">
                <span class="mono runtime-ver">
                  Python {{ envInfo?.python_version || workspace.initialization?.python_version?.split(" ")[0] || "--" }}
                </span>
                <span class="state-badge" :class="pythonOnline ? 'is-ok' : 'is-off'">
                  <CheckCircle2 v-if="pythonOnline" :size="12" />
                  <XCircle v-else :size="12" />
                  <span>{{ pythonOnline ? "运行中" : "未连接" }}</span>
                </span>
              </div>
            </div>

            <div class="kv-row">
              <div class="kv-label">
                <span>Node 服务</span>
                <small>负责音频目录扫描、试听流、指纹去重与安全复制导出（127.0.0.1:4317）</small>
              </div>
              <div class="runtime-right">
                <span class="mono runtime-ver">Embedded Node</span>
                <span class="state-badge" :class="props.audioEngineOnline ? 'is-ok' : 'is-off'">
                  <CheckCircle2 v-if="props.audioEngineOnline" :size="12" />
                  <XCircle v-else :size="12" />
                  <span>{{ props.audioEngineOnline ? "运行中" : "未启动" }}</span>
                </span>
              </div>
            </div>

            <div class="kv-row">
              <div class="kv-label">
                <span>FFmpeg（可选）</span>
                <small>WAV / MP3 / FLAC / M4A 原生试听；仅 AIFF 格式转码试听需要 FFmpeg</small>
              </div>
              <div class="runtime-right">
                <span v-if="envInfo?.ffmpeg_path" class="mono runtime-ver runtime-path" :title="envInfo.ffmpeg_path">
                  {{ envInfo.ffmpeg_path }}
                </span>
                <span class="state-badge" :class="envInfo?.ffmpeg_available ? 'is-ok' : 'is-off'">
                  <CheckCircle2 v-if="envInfo?.ffmpeg_available" :size="12" />
                  <AlertTriangle v-else :size="12" />
                  <span>{{ envInfo?.ffmpeg_available ? "已就绪" : "未安装（可选）" }}</span>
                </span>
              </div>
            </div>
          </div>
        </section>

        <!-- 3. Studio Gestures & Shortcuts -->
        <section class="setting-card">
          <div class="card-head">
            <div class="card-head__title">
              <Keyboard :size="15" class="card-icon" />
              <strong>工作台高效手势</strong>
            </div>
          </div>

          <div class="kv-rows">
            <div class="kv-row">
              <span class="shortcut-name">日夜双主题涟漪切换（暗黑工作室 / 极简浅色）</span>
              <kbd class="mono">顶栏右上角日夜图标</kbd>
            </div>
            <div class="kv-row">
              <span class="shortcut-name">多版本交付矩阵横向 / 跨行批量勾选</span>
              <kbd class="mono">按住左键拖拽划选</kbd>
            </div>
            <div class="kv-row">
              <span class="shortcut-name">多版本交付按 _ 后缀快速筛选时间线</span>
              <kbd class="mono">点击搜索框自动浮现</kbd>
            </div>
            <div class="kv-row">
              <span class="shortcut-name">全局跨模块日志台展开 / 调整高度</span>
              <kbd class="mono">底部状态栏 · 拖动抽屉上沿</kbd>
            </div>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<style scoped lang="scss">
.settings-page {
  display: flex;
  flex: 1 1 auto;
  min-height: 0;
  flex-direction: column;
  overflow: hidden;
  background: var(--bg-canvas);
}

.module-bar {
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

.module-bar__left {
  display: flex;
  align-items: center;
  gap: 12px;
  min-width: 0;
}

.module-bar__title {
  color: var(--text-primary);
  font-size: 14px;
  font-weight: 600;
  white-space: nowrap;
}

.module-bar__sub {
  color: var(--text-muted);
  font-size: 12px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.settings-scroll {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  padding: 20px 24px 36px;
}

.settings-content {
  display: flex;
  max-width: 880px;
  width: 100%;
  flex-direction: column;
  gap: 14px;
}

.setting-card {
  display: flex;
  flex-direction: column;
  border: 1px solid var(--border-subtle);
  border-radius: 8px;
  background: var(--bg-elevated);
  overflow: hidden;
}

.card-head {
  display: flex;
  min-height: 42px;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 0 16px;
  border-bottom: 1px solid var(--border-hairline);
}

.card-head__title {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--text-primary);
  font-size: 13px;
}

.card-icon {
  color: var(--accent);
}

.card-head__note {
  color: var(--text-muted);
  font-size: 11.5px;
}

.kv-rows {
  display: flex;
  flex-direction: column;
  padding: 0 16px;
}

.kv-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 12px 0;
  border-bottom: 1px solid var(--border-hairline);
}

.kv-row:last-child {
  border-bottom: 0;
}

.kv-label {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.kv-label span {
  color: var(--text-primary);
  font-size: 12.5px;
  font-weight: 500;
}

.kv-label small {
  color: var(--text-muted);
  font-size: 11.5px;
}

.kv-value {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--text-secondary);
  font-size: 12px;
  white-space: nowrap;
}

.kv-dot {
  color: var(--text-muted);
}

.path-controls {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex-shrink: 0;
}

.path-box {
  max-width: 300px;
  overflow: hidden;
  padding: 4px 9px;
  border: 1px solid var(--border-hairline);
  border-radius: 6px;
  background: var(--bg-track);
  color: var(--text-secondary);
  font-size: 11.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.btn-compact {
  height: 26px;
  padding: 0 9px;
  font-size: 12px;
}

.runtime-right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}

.runtime-ver {
  color: var(--text-muted);
  font-size: 11.5px;
}

.runtime-path {
  max-width: 220px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.state-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 8px;
  border-radius: 5px;
  font-size: 11.5px;
  font-weight: 500;
  white-space: nowrap;
}

.state-badge.is-ok {
  border: 1px solid var(--tone-success-border);
  background: var(--tone-success-soft);
  color: var(--tone-success);
}

.state-badge.is-warn {
  border: 1px solid var(--tone-warning-border);
  background: var(--tone-warning-soft);
  color: var(--tone-warning);
}

.state-badge.is-off {
  border: 1px solid var(--border-subtle);
  background: var(--bg-track);
  color: var(--text-muted);
}

.shortcut-name {
  color: var(--text-secondary);
  font-size: 12.5px;
}

kbd {
  padding: 2px 8px;
  border: 1px solid var(--border-subtle);
  border-radius: 5px;
  background: var(--bg-track);
  color: var(--text-secondary);
  font-size: 11px;
  white-space: nowrap;
}

.is-spin {
  animation: settings-spin 800ms linear infinite;
}

@keyframes settings-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>

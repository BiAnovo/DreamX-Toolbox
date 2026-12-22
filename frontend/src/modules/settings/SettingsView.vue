<script setup lang="ts">
import {
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Film,
  FolderOpen,
  RefreshCw,
  RotateCcw,
  Wrench,
  X,
  XCircle,
} from "@lucide/vue";
import { NModal, NSelect } from "naive-ui";
import { computed, onMounted, ref } from "vue";

import { api } from "@/api/client";
import { useAppFeedback } from "@/composables/useAppFeedback";
import { pushGlobalLog } from "@/shell/useGlobalLogs";
import { useWorkspaceStore } from "@/stores/workspace";

interface DiscoveredPython {
  path: string;
  version: string;
  is_current: boolean;
  is_resolve_match: boolean;
}

interface ResolveLoadedPython {
  dll: string;
  executable: string;
  version: string;
}

interface SystemEnvironment {
  python_version: string;
  python_executable: string;
  python_mode: "auto" | "custom";
  python_custom_executable: string;
  resolve_loaded_python: ResolveLoadedPython | null;
  available_pythons: DiscoveredPython[];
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
  restart_required?: boolean;
}

interface RepairPythonResult {
  ok: boolean;
  repaired: boolean;
  needs_restart: boolean;
  actions: string[];
  warnings: string[];
  environment: SystemEnvironment;
}

interface DreamXDesktopBridge {
  isDesktop?: boolean;
  restartBackend?: () => Promise<{ ok: boolean; url?: string; error?: string }>;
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
const savingPython = ref(false);
const repairingPython = ref(false);
const repairModalOpen = ref(false);
const pythonRestartNeeded = ref(false);

const hasPythonMismatch = computed(() => {
  const loaded = envInfo.value?.resolve_loaded_python?.version;
  const current = envInfo.value?.python_version;
  if (!loaded || !current) return false;
  return !current.startsWith(`${loaded}.`);
});

function openRepairModal(): void {
  if (repairingPython.value) return;
  repairModalOpen.value = true;
}

function closeRepairModal(): void {
  if (repairingPython.value) return;
  repairModalOpen.value = false;
}

const localOrigin = typeof window !== "undefined" ? window.location.origin : "http://127.0.0.1:8766";
const pythonOnline = computed(() => Boolean(envInfo.value || workspace.ready || workspace.initialization?.connected));

const selectedPythonValue = computed(() => envInfo.value?.python_custom_executable || "");

const pythonSelectOptions = computed(() => {
  const autoLabel = envInfo.value?.resolve_loaded_python
    ? `自动适配（匹配 Resolve ${envInfo.value.resolve_loaded_python.version}）`
    : "自动适配（推荐）";
  const options: Array<{ label: string; value: string }> = [
    { label: autoLabel, value: "" },
  ];
  const list = envInfo.value?.available_pythons ?? [];
  for (const item of list) {
    const tags: string[] = [];
    if (item.is_resolve_match) tags.push("匹配 Resolve");
    if (item.is_current) tags.push("当前运行");
    const suffix = tags.length > 0 ? ` · ${tags.join(" / ")}` : "";
    options.push({
      label: `Python ${item.version}${suffix}`,
      value: item.path,
    });
  }
  const custom = envInfo.value?.python_custom_executable;
  if (custom && !options.some((opt) => opt.value === custom)) {
    options.push({ label: `自定义 · ${custom}`, value: custom });
  }
  return options;
});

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

async function savePythonRuntime(executablePath: string): Promise<void> {
  if (savingPython.value) return;
  savingPython.value = true;
  try {
    const res = await fetch("/api/system/python-runtime", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ python_executable: executablePath }),
    });
    const payload = await res.json();
    if (!res.ok) {
      throw new Error(payload?.detail || `保存失败（HTTP ${res.status}）`);
    }
    envInfo.value = payload as SystemEnvironment;
    pythonRestartNeeded.value = Boolean(payload?.restart_required);
    const label = executablePath ? `已指定 Python：${executablePath}` : "已切换为 Python 3.x 自动适配模式";
    pushGlobalLog({
      module: "system",
      level: "success",
      tag: "ENV",
      message: `${label}（重启客户端后生效）`,
    });
    feedback.message.success(`${executablePath ? "已保存自定义 Python" : "已恢复自动适配"}，重启客户端后生效`);
  } catch (error) {
    const msg = error instanceof Error ? error.message : "保存 Python 运行时失败";
    feedback.message.error(msg);
  } finally {
    savingPython.value = false;
  }
}

async function confirmRepairPythonService(): Promise<void> {
  if (repairingPython.value) return;
  repairingPython.value = true;
  const desktopBridge = (window as Window & { dreamxDesktop?: DreamXDesktopBridge }).dreamxDesktop;
  try {
    let payload: RepairPythonResult | null = null;
    try {
      const res = await fetch("/api/system/repair-python", { method: "POST" });
      if (res.ok) {
        payload = (await res.json()) as RepairPythonResult;
        envInfo.value = payload.environment;
      }
    } catch {
      payload = null;
    }

    if (!payload) {
      if (desktopBridge?.restartBackend) {
        pushGlobalLog({ module: "system", level: "warn", tag: "REPAIR", message: "Python 服务无响应，正在尝试热重启本地后端..." });
        const restarted = await desktopBridge.restartBackend();
        if (restarted.ok) {
          pythonRestartNeeded.value = false;
          repairModalOpen.value = false;
          feedback.message.success("已重启 Python 服务并恢复连接");
          return;
        }
        throw new Error(restarted.error || "热重启 Python 服务失败");
      }
      throw new Error("Python 服务离线，请重启客户端或本地服务");
    }

    for (const action of payload.actions) {
      pushGlobalLog({ module: "system", level: "info", tag: "REPAIR", message: action });
    }
    for (const warn of payload.warnings) {
      pushGlobalLog({ module: "system", level: "warn", tag: "REPAIR", message: warn });
    }

    const shouldRestart = payload.needs_restart || pythonRestartNeeded.value;
    if (shouldRestart && desktopBridge?.restartBackend) {
      pushGlobalLog({ module: "system", level: "info", tag: "REPAIR", message: "正在热重启 Python 服务以切换匹配的运行时..." });
      const restarted = await desktopBridge.restartBackend();
      if (restarted.ok) {
        pythonRestartNeeded.value = false;
        repairModalOpen.value = false;
        feedback.message.success("已自动切换并重启 Python 服务");
        return;
      }
      pushGlobalLog({ module: "system", level: "warn", tag: "REPAIR", message: restarted.error || "自动热重启失败，请手动重启客户端" });
    }

    await workspace.refresh({ rereadTimelines: false });
    repairModalOpen.value = false;

    if (payload.environment.resolve_connected) {
      pythonRestartNeeded.value = payload.needs_restart;
      feedback.message.success(
        `修复完成：已连接 DaVinci Resolve ${payload.environment.resolve_version || ""}`.trim(),
      );
    } else if (shouldRestart) {
      pythonRestartNeeded.value = true;
      feedback.message.warning("已校准 Python 运行时配置，请重启客户端生效");
    } else if (payload.warnings.length > 0) {
      feedback.message.warning(payload.warnings[0]);
    } else {
      feedback.message.success("Python 服务状态检查与重置已完成");
    }
  } catch (error) {
    const msg = error instanceof Error ? error.message : "修复 Python 服务失败";
    pushGlobalLog({ module: "system", level: "error", tag: "REPAIR", message: msg });
    feedback.message.error(msg);
  } finally {
    repairingPython.value = false;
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
                <span class="mono runtime-ver" :title="envInfo?.python_executable || ''">
                  Python {{ envInfo?.python_version || workspace.initialization?.python_version?.split(" ")[0] || "--" }}
                </span>
                <span class="state-badge" :class="pythonOnline ? 'is-ok' : 'is-off'">
                  <CheckCircle2 v-if="pythonOnline" :size="12" />
                  <XCircle v-else :size="12" />
                  <span>{{ pythonOnline ? "运行中" : "未连接" }}</span>
                </span>
                <button
                  type="button"
                  class="studio-btn studio-btn--subtle btn-compact"
                  title="查看修复步骤并修复 Python 与 Resolve 连接"
                  :disabled="repairingPython"
                  @click="openRepairModal"
                >
                  <RefreshCw v-if="repairingPython" :size="12" class="is-spin" />
                  <Wrench v-else :size="12" />
                  <span>{{ repairingPython ? "修复中" : "修复" }}</span>
                </button>
              </div>
            </div>

            <div class="kv-row">
              <div class="kv-label">
                <span>Python 适配策略</span>
                <small v-if="envInfo?.resolve_loaded_python">
                  当前 Resolve 已加载 Python {{ envInfo.resolve_loaded_python.version }} · 放行所有 Python 3.x（不支持 Python 2）
                </small>
                <small v-else>
                  放行所有 Python 3.x（不支持 Python 2）；默认自动匹配与 Resolve 兼容的版本，也可手动指定
                </small>
              </div>
              <div class="path-controls">
                <span v-if="pythonRestartNeeded" class="state-badge is-warn">
                  <AlertTriangle :size="12" />
                  <span>重启后生效</span>
                </span>
                <NSelect
                  class="python-select"
                  size="small"
                  :value="selectedPythonValue"
                  :options="pythonSelectOptions"
                  :disabled="savingPython"
                  @update:value="(val: string) => savePythonRuntime(val)"
                />
                <button
                  v-if="envInfo?.python_mode === 'custom'"
                  type="button"
                  class="studio-btn studio-btn--ghost btn-compact"
                  title="恢复自动适配"
                  :disabled="savingPython"
                  @click="savePythonRuntime('')"
                >
                  <RotateCcw :size="12" />
                  <span>自动</span>
                </button>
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
      </div>
    </div>

    <!-- Python Repair Confirmation Modal -->
    <NModal
      :show="repairModalOpen"
      :mask-closable="!repairingPython"
      :close-on-esc="!repairingPython"
      @update:show="(val: boolean) => { if (!val) closeRepairModal(); }"
    >
      <div class="repair-dialog" role="dialog" aria-modal="true" aria-labelledby="repair-dialog-title">
        <div class="repair-dialog__head">
          <div class="repair-dialog__title-group">
            <Wrench :size="15" class="card-icon" />
            <h3 id="repair-dialog-title">修复 Python 与 Resolve 连接</h3>
          </div>
          <button
            type="button"
            class="repair-dialog__close"
            :disabled="repairingPython"
            aria-label="关闭"
            @click="closeRepairModal"
          >
            <X :size="14" />
          </button>
        </div>

        <p class="repair-dialog__desc">
          确认后将按以下步骤自动校准并重建连接，不会关闭或修改已打开的 DaVinci Resolve 工程。
        </p>

        <div class="repair-summary">
          <div class="repair-summary__item">
            <span class="repair-summary__k">当前 Python 后端</span>
            <span class="repair-summary__v mono">
              Python {{ envInfo?.python_version || "--" }}
              <em class="repair-tag">{{ envInfo?.python_mode === "custom" ? "手动指定" : "自动适配" }}</em>
            </span>
          </div>
          <div class="repair-summary__item">
            <span class="repair-summary__k">Resolve 运行状态</span>
            <span class="repair-summary__v mono">
              <template v-if="envInfo?.resolve_loaded_python">
                已加载 Python {{ envInfo.resolve_loaded_python.version }}
                <em class="repair-tag" :class="hasPythonMismatch ? 'is-warn' : 'is-ok'">
                  {{ hasPythonMismatch ? "版本不一致" : "已匹配" }}
                </em>
              </template>
              <template v-else>
                {{ envInfo?.resolve_connected ? `已连接 ${envInfo.resolve_version || ""}` : "未检测到运行中的 Resolve" }}
              </template>
            </span>
          </div>
        </div>

        <ol class="repair-steps">
          <li>
            <strong>校准 Resolve 安装目录</strong>
            <span>从运行中的 Resolve.exe 自动定位 fusionscript.dll，并修正失效的目录配置。</span>
          </li>
          <li>
            <strong>校验 Python 3.x 运行时配置</strong>
            <span>若手动指定的 Python 路径失效或为 Python 2，将自动切回 Python 3+ 自动适配模式。</span>
          </li>
          <li>
            <strong>清空探测缓存并重新握手</strong>
            <span>重置脚本环境缓存并重建与 DaVinci Resolve 工程的桥接连接。</span>
          </li>
          <li>
            <strong>按需热重启本地 Python 服务</strong>
            <span>若检测到版本不一致、服务无响应或刚切换了适配策略，将自动重启本地 Python 服务使其生效。</span>
          </li>
        </ol>

        <div class="repair-dialog__foot">
          <button
            type="button"
            class="studio-btn studio-btn--ghost"
            :disabled="repairingPython"
            @click="closeRepairModal"
          >
            取消
          </button>
          <button
            type="button"
            class="studio-btn studio-btn--cta"
            :disabled="repairingPython"
            @click="confirmRepairPythonService"
          >
            <RefreshCw v-if="repairingPython" :size="13" class="is-spin" />
            <Wrench v-else :size="13" />
            <span>{{ repairingPython ? "修复中…" : "确认修复" }}</span>
          </button>
        </div>
      </div>
    </NModal>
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

.python-select {
  width: 280px;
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

.is-spin {
  animation: settings-spin 800ms linear infinite;
}

@keyframes settings-spin {
  to {
    transform: rotate(360deg);
  }
}

.repair-dialog {
  width: min(500px, calc(100vw - 32px));
  border: 1px solid var(--border-subtle);
  border-radius: 10px;
  background: var(--bg-elevated);
  box-shadow: 0 18px 48px rgb(0 0 0 / 48%);
  overflow: hidden;
}

.repair-dialog__head {
  display: flex;
  height: 46px;
  align-items: center;
  justify-content: space-between;
  padding: 0 16px;
  border-bottom: 1px solid var(--border-hairline);
}

.repair-dialog__title-group {
  display: flex;
  align-items: center;
  gap: 8px;
}

.repair-dialog__title-group h3 {
  margin: 0;
  color: var(--text-primary);
  font-size: 13.5px;
  font-weight: 600;
}

.repair-dialog__close {
  display: inline-flex;
  width: 26px;
  height: 26px;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--text-muted);
  cursor: pointer;
}

.repair-dialog__close:hover:not(:disabled) {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.repair-dialog__desc {
  margin: 0;
  padding: 12px 16px 0;
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 1.55;
}

.repair-summary {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 12px 16px 0;
  padding: 10px 12px;
  border: 1px solid var(--border-hairline);
  border-radius: 6px;
  background: var(--bg-track);
}

.repair-summary__item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-size: 11.5px;
}

.repair-summary__k {
  color: var(--text-muted);
}

.repair-summary__v {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--text-primary);
}

.repair-tag {
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--bg-surface);
  color: var(--text-secondary);
  font-family: var(--font-ui);
  font-size: 10.5px;
  font-style: normal;
}

.repair-tag.is-ok {
  background: var(--tone-success-soft);
  color: var(--tone-success);
}

.repair-tag.is-warn {
  background: var(--tone-warning-soft);
  color: var(--tone-warning);
}

.repair-steps {
  display: flex;
  flex-direction: column;
  gap: 9px;
  margin: 14px 16px 0;
  padding: 0;
  list-style: none;
  counter-reset: repair-step;
}

.repair-steps li {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-left: 24px;
  counter-increment: repair-step;
}

.repair-steps li::before {
  content: counter(repair-step);
  position: absolute;
  top: 1px;
  left: 0;
  display: inline-flex;
  width: 17px;
  height: 17px;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--border-subtle);
  border-radius: 4px;
  background: var(--bg-track);
  color: var(--text-secondary);
  font-family: var(--font-mono);
  font-size: 10.5px;
  font-weight: 600;
}

.repair-steps strong {
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 500;
}

.repair-steps span {
  color: var(--text-muted);
  font-size: 11.5px;
  line-height: 1.45;
}

.repair-dialog__foot {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 16px;
  padding: 12px 16px;
  border-top: 1px solid var(--border-hairline);
  background: var(--bg-surface);
}
</style>

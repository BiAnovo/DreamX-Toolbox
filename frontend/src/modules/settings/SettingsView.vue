<script setup lang="ts">
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardCopy,
  Cpu,
  Download,
  FileText,
  Film,
  FolderOpen,
  Globe,
  History,
  Info,
  Moon,
  RefreshCw,
  RotateCcw,
  Sun,
  Trash2,
  Wrench,
  X,
  XCircle,
} from "@lucide/vue";
import { NModal, NSelect } from "naive-ui";
import { computed, onMounted, ref } from "vue";

import { api } from "@/api/client";
import { useAppFeedback } from "@/composables/useAppFeedback";
import { type AppLocale, useI18n } from "@/i18n";
import {
  type GlobalLogModule,
  pushGlobalLog,
  useGlobalLogs,
} from "@/shell/useGlobalLogs";
import { useTheme } from "@/shell/useTheme";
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
  version?: string;
  restartBackend?: () => Promise<{ ok: boolean; url?: string; error?: string }>;
}

type SettingsTabId = "runtime" | "general" | "maintenance" | "changelog";
type MaintenanceFilterId = "all" | GlobalLogModule | "issues";

const props = defineProps<{
  audioEngineOnline: boolean;
}>();

const emit = defineEmits<{
  "recheck-audio": [];
}>();

const workspace = useWorkspaceStore();
const feedback = useAppFeedback();
const { isDark, setTheme } = useTheme();
const { locale, bi, setLocale } = useI18n();
const { entries: globalLogEntries, clearAll: clearGlobalLogs } = useGlobalLogs();

const activeTab = ref<SettingsTabId>("runtime");
const envInfo = ref<SystemEnvironment | null>(null);
const checking = ref(false);
const savingDir = ref(false);
const savingPython = ref(false);
const repairingPython = ref(false);
const repairModalOpen = ref(false);
const exportingBundle = ref(false);
const pythonRestartNeeded = ref(false);
const logFilter = ref<MaintenanceFilterId>("all");

const appVersion = "2.0.0";
const localOrigin = typeof window !== "undefined" ? window.location.origin : "http://127.0.0.1:8766";
const pythonOnline = computed(() => Boolean(envInfo.value || workspace.ready || workspace.initialization?.connected));
const selectedPythonValue = computed(() => envInfo.value?.python_custom_executable || "");

const issueLogCount = computed(() =>
  globalLogEntries.value.filter((entry) => entry.level === "error" || entry.level === "warn").length,
);

const filteredMaintenanceLogs = computed(() => {
  if (logFilter.value === "all") return globalLogEntries.value;
  if (logFilter.value === "issues") {
    return globalLogEntries.value.filter((entry) => entry.level === "error" || entry.level === "warn");
  }
  return globalLogEntries.value.filter((entry) => entry.module === logFilter.value);
});

const moduleLabelMap = computed<Record<GlobalLogModule, string>>(() => ({
  deliver: bi("交付", "Deliver"),
  audio: bi("音频", "Audio"),
  camera: bi("机位", "Cam"),
  system: bi("系统", "Sys"),
}));

const maintenanceFilterTabs = computed<Array<{ id: MaintenanceFilterId; label: string }>>(() => [
  { id: "all", label: bi("全部", "All") },
  { id: "deliver", label: bi("交付", "Deliver") },
  { id: "audio", label: bi("音频", "Audio") },
  { id: "camera", label: bi("机位", "Camera") },
  { id: "system", label: bi("系统", "System") },
  { id: "issues", label: bi("仅异常", "Issues") },
]);

const settingsTabs = computed<Array<{ id: SettingsTabId; label: string; badge?: string }>>(() => [
  { id: "runtime", label: bi("运行环境", "Runtime") },
  { id: "general", label: bi("通用偏好", "Preferences") },
  {
    id: "maintenance",
    label: bi("维护日志", "Maintenance Logs"),
    ...(issueLogCount.value > 0 ? { badge: String(issueLogCount.value) } : {}),
  },
  { id: "changelog", label: bi("更新日志", "Release Notes"), badge: `v${appVersion}` },
]);

const hasPythonMismatch = computed(() => {
  const loaded = envInfo.value?.resolve_loaded_python?.version;
  const current = envInfo.value?.python_version;
  if (!loaded || !current) return false;
  return !current.startsWith(`${loaded}.`);
});

const pythonSelectOptions = computed(() => {
  const autoLabel = envInfo.value?.resolve_loaded_python
    ? bi(
        `自动适配（匹配 Resolve ${envInfo.value.resolve_loaded_python.version}）`,
        `Auto-Adapt (Match Resolve ${envInfo.value.resolve_loaded_python.version})`,
      )
    : bi("自动适配（推荐）", "Auto-Adapt (Recommended)");
  const options: Array<{ label: string; value: string }> = [
    { label: autoLabel, value: "" },
  ];
  const list = envInfo.value?.available_pythons ?? [];
  for (const item of list) {
    const tags: string[] = [];
    if (item.is_resolve_match) tags.push(bi("匹配 Resolve", "Resolve Match"));
    if (item.is_current) tags.push(bi("当前运行", "Active"));
    const suffix = tags.length > 0 ? ` · ${tags.join(" / ")}` : "";
    options.push({
      label: `Python ${item.version}${suffix}`,
      value: item.path,
    });
  }
  const custom = envInfo.value?.python_custom_executable;
  if (custom && !options.some((opt) => opt.value === custom)) {
    options.push({ label: `${bi("自定义", "Custom")} · ${custom}`, value: custom });
  }
  return options;
});

const releaseNotes = computed(() => [
  {
    version: "v2.0.0",
    date: "2026-12-22",
    badge: bi("当前版本", "Current"),
    title: bi("DreamX Toolbox 统一工作台正式版", "DreamX Toolbox Unified Studio Release"),
    groups: [
      {
        kind: "feat" as const,
        label: bi("新增", "Added"),
        items: [
          bi(
            "整合「多版本交付」「音频批量命名」「摄像机编号」三大工作台，统一侧边栏与底部跨模块全局日志台。",
            "Unified Multi-Version Deliver, Audio Batch Rename, and Camera # into one desktop workbench with a global console.",
          ),
          bi(
            "Python 3+ 自动适配与手动运行时选择：放行所有 Python 3.x（拒绝 Python 2），自动匹配 Resolve 加载版本并新增 4 步修复确认弹窗与热重启。",
            "Python 3+ auto-adaptation and manual runtime selection with a 4-step repair confirmation modal and Electron hot-restart.",
          ),
          bi(
            "全界面中英文双语切换（ZH / EN）与深浅双主题涟漪切换；设置页升级为四板块结构（运行环境 / 通用偏好 / 维护日志 / 更新日志）。",
            "Full Chinese/English bilingual UI (ZH / EN), ripple Dark/Light themes, and 4-tab Settings with Maintenance Logs & Release Notes.",
          ),
        ],
      },
      {
        kind: "improve" as const,
        label: bi("优化", "Improved"),
        items: [
          bi(
            "多版本交付矩阵优化为 38px 纯单行紧凑布局与三色状态点（悬停显示完整轨道说明），同屏浏览效率翻倍。",
            "Compacted delivery timeline rows to crisp 38px single-line rows with 3-color status dots and hover tooltips.",
          ),
          bi(
            "目录选择器升级为 Electron 原生 Windows 对话框，大幅缩减安装包体积并清理音频命名样例默认值。",
            "Switched directory pickers to native Electron OS dialogs, slimmed installer size, and cleaned default audio naming fields.",
          ),
        ],
      },
      {
        kind: "fix" as const,
        label: bi("修复", "Fixed"),
        items: [
          bi(
            "隔离探测 fusionscript.dll，彻底避免 Python 与 Resolve 进程 ABI 不一致导致的原生崩溃。",
            "Isolated fusionscript.dll probing in a subprocess to eliminate native Access Violation crashes on Python ABI mismatches.",
          ),
          bi(
            "摄像机编号彻底移除 Mock 逻辑，修复桥接模式判定问题，直连真实 DaVinci Resolve 媒体池。",
            "Removed mock fallback from Camera # and fixed bridge detection to scan the live DaVinci Resolve Media Pool.",
          ),
        ],
      },
    ],
  },
  {
    version: "v1.x",
    date: "2025 – 2026",
    badge: bi("历史演进", "Legacy"),
    title: bi("独立工具阶段（已归档并入 2.0 体系）", "Standalone Tools Era (Merged into 2.0)"),
    groups: [
      {
        kind: "improve" as const,
        label: bi("演进", "History"),
        items: [
          bi(
            "原「达芬奇多版本交付 v2.9.0」「音频批量命名工作台 v3.1.0」「LuciferSetCamera 脚本」各自独立维护，现已全面统一重构为 DreamX Toolbox 2.0。",
            "Consolidated standalone Resolve Multi-Version (v2.9.0), Audio Workbench (v3.1.0), and LuciferSetCamera scripts into DreamX Toolbox 2.0.",
          ),
        ],
      },
    ],
  },
]);

function formatLogTime(timestamp: number): string {
  if (!timestamp || Number.isNaN(timestamp)) return "--:--:--";
  const d = new Date(timestamp);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}:${String(d.getSeconds()).padStart(2, "0")}`;
}

function buildPlainLogText(): string {
  return filteredMaintenanceLogs.value
    .slice()
    .reverse()
    .map((entry) => {
      const code = entry.code ? ` [${entry.code}]` : "";
      const hint = entry.hint ? ` | ${entry.hint}` : "";
      return `[${formatLogTime(entry.timestamp)}] [${moduleLabelMap.value[entry.module]}] [${entry.tag}]${code} ${entry.message}${hint}`;
    })
    .join("\n");
}

function buildDiagnosticSummary(): string {
  const lines = [
    `DreamX Toolbox v${appVersion}`,
    `Platform: ${navigator.platform || "Windows"} | Locale: ${locale.value}`,
    `Python: ${envInfo.value?.python_version ?? "--"} (${envInfo.value?.python_mode ?? "auto"}) — ${envInfo.value?.python_executable ?? "--"}`,
    `Resolve: ${envInfo.value?.resolve_connected ? `Connected ${envInfo.value.resolve_version ?? ""}` : "Disconnected"} | Project: ${envInfo.value?.resolve_project ?? "--"}`,
    `Resolve Dir: ${envInfo.value?.resolve_install_dir ?? "--"} (DLL: ${envInfo.value?.resolve_dll_found ? "Found" : "Missing"})`,
    `Resolve Loaded Python: ${envInfo.value?.resolve_loaded_python ? `${envInfo.value.resolve_loaded_python.version} (${envInfo.value.resolve_loaded_python.dll})` : "None"}`,
    `Node Audio Service: ${props.audioEngineOnline ? "Online (4317)" : "Offline"}`,
    `FFmpeg: ${envInfo.value?.ffmpeg_available ? envInfo.value.ffmpeg_path : "Not installed"}`,
    `Logs: ${globalLogEntries.value.length} total, ${issueLogCount.value} issues`,
  ];
  const recentIssues = globalLogEntries.value
    .filter((entry) => entry.level === "error" || entry.level === "warn")
    .slice(0, 8)
    .map((entry) => `- [${formatLogTime(entry.timestamp)}] [${entry.tag}] ${entry.message}`);
  if (recentIssues.length > 0) {
    lines.push("", "Recent Issues:", ...recentIssues);
  }
  return lines.join("\n");
}

async function copyDiagnosticSummary(): Promise<void> {
  try {
    await navigator.clipboard.writeText(buildDiagnosticSummary());
    feedback.message.success(bi("已复制环境诊断摘要到剪贴板", "Diagnostic summary copied to clipboard"));
  } catch {
    feedback.message.error(bi("复制失败，请检查剪贴板权限", "Failed to copy to clipboard"));
  }
}

async function copyAllLogs(): Promise<void> {
  const text = buildPlainLogText();
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    feedback.message.success(bi("已复制当前筛选日志", "Filtered logs copied"));
  } catch {
    feedback.message.error(bi("复制日志失败", "Failed to copy logs"));
  }
}

async function exportDiagnosticZip(): Promise<void> {
  if (exportingBundle.value) return;
  exportingBundle.value = true;
  try {
    const content = [buildDiagnosticSummary(), "", "=== Console Logs ===", buildPlainLogText() || "(empty)"].join("\n");
    const blob = await api.exportSupportLogs(content);
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `dreamx-toolbox-diagnostics-${Date.now()}.zip`;
    a.click();
    URL.revokeObjectURL(url);
    pushGlobalLog({
      module: "system",
      level: "success",
      tag: "EXPORT",
      message: bi("已导出本机诊断维护日志包 (.zip)", "Exported diagnostic support bundle (.zip)"),
    });
    feedback.message.success(bi("诊断日志包已导出", "Diagnostic bundle exported"));
  } catch (error) {
    const msg = error instanceof Error ? error.message : bi("导出诊断包失败", "Failed to export diagnostic bundle");
    feedback.message.error(msg);
  } finally {
    exportingBundle.value = false;
  }
}

async function fetchEnvironment(): Promise<void> {
  const res = await fetch("/api/system/environment");
  if (!res.ok) throw new Error(bi(`环境检测失败（HTTP ${res.status}）`, `Environment check failed (HTTP ${res.status})`));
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
      message: bi(
        `环境检测完成：Python ${envInfo.value?.python_version ?? "--"}，Node ${props.audioEngineOnline ? "在线" : "离线"}，fusionscript.dll ${envInfo.value?.resolve_dll_found ? "已找到" : "未检测到"}`,
        `Environment checked: Python ${envInfo.value?.python_version ?? "--"}, Node ${props.audioEngineOnline ? "online" : "offline"}, fusionscript.dll ${envInfo.value?.resolve_dll_found ? "found" : "missing"}`,
      ),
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
      throw new Error(payload?.detail || bi(`保存失败（HTTP ${res.status}）`, `Save failed (HTTP ${res.status})`));
    }
    envInfo.value = payload as SystemEnvironment;
    if (dirPath) {
      const msg = envInfo.value.resolve_dll_found
        ? bi("已保存 Resolve 目录并检测到 fusionscript.dll", "Resolve directory saved; fusionscript.dll found")
        : bi("已保存目录，但未在该目录找到 fusionscript.dll", "Directory saved, but fusionscript.dll was not found");
      pushGlobalLog({
        module: "system",
        level: envInfo.value.resolve_dll_found ? "success" : "warn",
        tag: "ENV",
        message: `${msg}（${dirPath}）`,
      });
      if (envInfo.value.resolve_dll_found) feedback.message.success(msg);
      else feedback.message.warning(msg);
    } else {
      pushGlobalLog({ module: "system", level: "info", tag: "ENV", message: bi("已恢复 DaVinci Resolve 自动目录检测", "Restored automatic DaVinci Resolve directory detection") });
      feedback.message.success(bi("已恢复自动检测", "Restored auto-detection"));
    }
  } catch (error) {
    feedback.message.error(error instanceof Error ? error.message : bi("保存 Resolve 目录失败", "Failed to save Resolve directory"));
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
    feedback.message.error(error instanceof Error ? error.message : bi("打开目录选择器失败", "Failed to open directory picker"));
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
      throw new Error(payload?.detail || bi(`保存失败（HTTP ${res.status}）`, `Save failed (HTTP ${res.status})`));
    }
    envInfo.value = payload as SystemEnvironment;
    pythonRestartNeeded.value = Boolean(payload?.restart_required);
    const label = executablePath
      ? bi(`已指定 Python：${executablePath}`, `Selected Python: ${executablePath}`)
      : bi("已切换为 Python 3.x 自动适配模式", "Switched to Python 3.x auto-adaptation");
    pushGlobalLog({
      module: "system",
      level: "success",
      tag: "ENV",
      message: `${label} (${bi("重启客户端后生效", "restart to apply")})`,
    });
    feedback.message.success(
      executablePath
        ? bi("已保存自定义 Python，重启客户端后生效", "Custom Python saved; restart app to apply")
        : bi("已恢复自动适配，重启客户端后生效", "Auto-adaptation restored; restart app to apply"),
    );
  } catch (error) {
    feedback.message.error(error instanceof Error ? error.message : bi("保存 Python 运行时失败", "Failed to save Python runtime"));
  } finally {
    savingPython.value = false;
  }
}

function openRepairModal(): void {
  if (repairingPython.value) return;
  repairModalOpen.value = true;
}

function closeRepairModal(): void {
  if (repairingPython.value) return;
  repairModalOpen.value = false;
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
        pushGlobalLog({ module: "system", level: "warn", tag: "REPAIR", message: bi("Python 服务无响应，正在尝试热重启本地后端...", "Python service unresponsive; restarting local backend...") });
        const restarted = await desktopBridge.restartBackend();
        if (restarted.ok) {
          pythonRestartNeeded.value = false;
          repairModalOpen.value = false;
          feedback.message.success(bi("已重启 Python 服务并恢复连接", "Python service restarted"));
          return;
        }
        throw new Error(restarted.error || bi("热重启 Python 服务失败", "Failed to restart Python service"));
      }
      throw new Error(bi("Python 服务离线，请重启客户端或本地服务", "Python service offline; please restart the app"));
    }

    for (const action of payload.actions) {
      pushGlobalLog({ module: "system", level: "info", tag: "REPAIR", message: action });
    }
    for (const warn of payload.warnings) {
      pushGlobalLog({ module: "system", level: "warn", tag: "REPAIR", message: warn });
    }

    const shouldRestart = payload.needs_restart || pythonRestartNeeded.value;
    if (shouldRestart && desktopBridge?.restartBackend) {
      pushGlobalLog({ module: "system", level: "info", tag: "REPAIR", message: bi("正在热重启 Python 服务以切换匹配的运行时...", "Restarting Python service to switch runtime...") });
      const restarted = await desktopBridge.restartBackend();
      if (restarted.ok) {
        pythonRestartNeeded.value = false;
        repairModalOpen.value = false;
        feedback.message.success(bi("已自动切换并重启 Python 服务", "Switched and restarted Python service"));
        return;
      }
      pushGlobalLog({ module: "system", level: "warn", tag: "REPAIR", message: restarted.error || bi("自动热重启失败，请手动重启客户端", "Auto-restart failed; please restart manually") });
    }

    await workspace.refresh({ rereadTimelines: false });
    repairModalOpen.value = false;

    if (payload.environment.resolve_connected) {
      pythonRestartNeeded.value = payload.needs_restart;
      feedback.message.success(
        bi(
          `修复完成：已连接 DaVinci Resolve ${payload.environment.resolve_version || ""}`.trim(),
          `Repaired: Connected to DaVinci Resolve ${payload.environment.resolve_version || ""}`.trim(),
        ),
      );
    } else if (shouldRestart) {
      pythonRestartNeeded.value = true;
      feedback.message.warning(bi("已校准 Python 运行时配置，请重启客户端生效", "Python runtime calibrated; restart app to apply"));
    } else if (payload.warnings.length > 0) {
      feedback.message.warning(payload.warnings[0]);
    } else {
      feedback.message.success(bi("Python 服务状态检查与重置已完成", "Python service check & reset completed"));
    }
  } catch (error) {
    const msg = error instanceof Error ? error.message : bi("修复 Python 服务失败", "Failed to repair Python service");
    pushGlobalLog({ module: "system", level: "error", tag: "REPAIR", message: msg });
    feedback.message.error(msg);
  } finally {
    repairingPython.value = false;
  }
}

function handleLocaleChange(next: AppLocale): void {
  setLocale(next);
}

onMounted(() => {
  void fetchEnvironment().catch(() => {});
});
</script>

<template>
  <div class="settings-page">
    <div class="settings-scroll">
      <div class="settings-shell">
        <!-- Editorial Page Header -->
        <header class="settings-hero">
          <div class="settings-hero__text">
            <span class="settings-eyebrow">{{ bi("系统 / 偏好设置", "System / Preferences") }}</span>
            <h1 class="settings-title">{{ bi("环境与设置", "Settings") }}</h1>
            <p class="settings-sub">
              {{ bi("管理 DaVinci Resolve 连接、本地运行时、界面偏好、维护日志与版本更新记录。", "Manage DaVinci Resolve runtime, preferences, local maintenance logs, and release notes.") }}
            </p>
          </div>

          <button
            type="button"
            class="studio-btn studio-btn--subtle"
            :disabled="checking || workspace.refreshing"
            @click="refreshAll"
          >
            <RefreshCw :size="13" :class="{ 'is-spin': checking || workspace.refreshing }" />
            <span>{{ bi("刷新检测", "Refresh") }}</span>
          </button>
        </header>

        <!-- Clean Underline Tab Navigation -->
        <nav class="settings-tabs" role="tablist" :aria-label="bi('设置分组', 'Settings sections')">
          <button
            v-for="tab in settingsTabs"
            :key="tab.id"
            type="button"
            role="tab"
            class="settings-tab"
            :class="{ 'is-active': activeTab === tab.id }"
            :aria-selected="activeTab === tab.id"
            @click="activeTab = tab.id"
          >
            <span>{{ tab.label }}</span>
            <span
              v-if="tab.badge"
              class="settings-tab__badge mono"
              :class="{ 'is-warn': tab.id === 'maintenance' }"
            >
              {{ tab.badge }}
            </span>
          </button>
        </nav>

        <!-- Tab 1: Runtime & Environment -->
        <div v-if="activeTab === 'runtime'" class="settings-content">
          <section class="setting-card">
            <div class="card-head">
              <div class="card-head__title">
                <Film :size="15" class="card-icon" />
                <strong>{{ bi("DaVinci Resolve 宿主环境", "DaVinci Resolve Host") }}</strong>
              </div>
              <span
                class="state-badge"
                :class="envInfo?.resolve_dll_found ? 'is-ok' : 'is-warn'"
              >
                <CheckCircle2 v-if="envInfo?.resolve_dll_found" :size="12" />
                <AlertTriangle v-else :size="12" />
                <span>{{ envInfo?.resolve_dll_found ? bi("已检测到 fusionscript.dll", "fusionscript.dll detected") : bi("未检测到 Resolve 安装目录", "Resolve directory not found") }}</span>
              </span>
            </div>

            <div class="kv-rows">
              <div class="kv-row">
                <div class="kv-label">
                  <span>{{ bi("Resolve 安装目录", "Install Directory") }}</span>
                  <small>{{ bi("若安装在自定义盘符（如 D:\\Davinci），请指定包含 fusionscript.dll 的目录", "Choose the folder containing fusionscript.dll if installed in a custom path") }}</small>
                </div>
                <div class="path-controls">
                  <span
                    class="path-box mono"
                    :title="envInfo?.resolve_install_dir || bi('自动检测默认路径', 'Auto-detect default paths')"
                  >
                    {{ envInfo?.resolve_install_dir || bi("未检测到（默认扫描 C:\\Program Files\\Blackmagic Design\\DaVinci Resolve）", "Not detected (scanning default Resolve paths)") }}
                  </span>
                  <button
                    type="button"
                    class="studio-btn studio-btn--subtle btn-compact"
                    :disabled="savingDir"
                    @click="pickResolveDirectory"
                  >
                    <FolderOpen :size="12" />
                    <span>{{ bi("选择目录", "Browse") }}</span>
                  </button>
                  <button
                    v-if="envInfo?.resolve_custom_dir"
                    type="button"
                    class="studio-btn studio-btn--ghost btn-compact"
                    :title="bi('恢复自动检测', 'Restore auto-detection')"
                    :disabled="savingDir"
                    @click="saveResolveDir('')"
                  >
                    <RotateCcw :size="12" />
                    <span>{{ bi("重置", "Reset") }}</span>
                  </button>
                </div>
              </div>

              <div class="kv-row">
                <div class="kv-label">
                  <span>{{ bi("连接模式 / 工程", "Connection / Project") }}</span>
                  <small>{{ bi("需在 DaVinci Resolve Studio 偏好设置中启用「本地外部脚本」", "Enable External Scripting → Local in DaVinci Resolve Studio preferences") }}</small>
                </div>
                <div class="kv-value mono">
                  <span>{{ workspace.initialization?.mode === "mock" ? bi("模拟模式", "Mock") : workspace.initialization?.resolve_version || bi("未连接", "Disconnected") }}</span>
                  <span class="kv-dot">·</span>
                  <span>{{ workspace.initialization?.project || bi("未检测到当前工程", "No active project") }}</span>
                </div>
              </div>
            </div>
          </section>

          <section class="setting-card">
            <div class="card-head">
              <div class="card-head__title">
                <Cpu :size="15" class="card-icon" />
                <strong>{{ bi("本地运行时（Python & Node）", "Local Runtimes (Python & Node)") }}</strong>
              </div>
              <span class="card-head__note">{{ bi("打包客户端已内置运行时，用户免装 Python / Node", "Runtimes bundled inside installer; zero manual setup needed") }}</span>
            </div>

            <div class="kv-rows">
              <div class="kv-row">
                <div class="kv-label">
                  <span>{{ bi("Python 服务", "Python Service") }}</span>
                  <small>{{ bi(`负责多版本交付与摄像机编号（监听 ${localOrigin}）`, `Powers Multi-Version Deliver & Camera # (${localOrigin})`) }}</small>
                </div>
                <div class="runtime-right">
                  <span class="mono runtime-ver" :title="envInfo?.python_executable || ''">
                    Python {{ envInfo?.python_version || workspace.initialization?.python_version?.split(" ")[0] || "--" }}
                  </span>
                  <span class="state-badge" :class="pythonOnline ? 'is-ok' : 'is-off'">
                    <CheckCircle2 v-if="pythonOnline" :size="12" />
                    <XCircle v-else :size="12" />
                    <span>{{ pythonOnline ? bi("运行中", "Running") : bi("未连接", "Offline") }}</span>
                  </span>
                  <button
                    type="button"
                    class="studio-btn studio-btn--subtle btn-compact"
                    :title="bi('查看修复步骤并修复 Python 与 Resolve 连接', 'Review steps and repair Python & Resolve connection')"
                    :disabled="repairingPython"
                    @click="openRepairModal"
                  >
                    <RefreshCw v-if="repairingPython" :size="12" class="is-spin" />
                    <Wrench v-else :size="12" />
                    <span>{{ repairingPython ? bi("修复中", "Fixing") : bi("修复", "Repair") }}</span>
                  </button>
                </div>
              </div>

              <div class="kv-row">
                <div class="kv-label">
                  <span>{{ bi("Python 适配策略", "Python Adaptation") }}</span>
                  <small v-if="envInfo?.resolve_loaded_python">
                    {{ bi(`当前 Resolve 已加载 Python ${envInfo.resolve_loaded_python.version} · 放行所有 Python 3.x（不支持 Python 2）`, `Resolve loaded Python ${envInfo.resolve_loaded_python.version} · Any Python 3.x supported (Python 2 rejected)`) }}
                  </small>
                  <small v-else>
                    {{ bi("放行所有 Python 3.x（不支持 Python 2）；默认自动匹配与 Resolve 兼容的版本，也可手动指定", "Allows any Python 3.x (Python 2 unsupported); auto-matches Resolve by default") }}
                  </small>
                </div>
                <div class="path-controls">
                  <span v-if="pythonRestartNeeded" class="state-badge is-warn">
                    <AlertTriangle :size="12" />
                    <span>{{ bi("重启后生效", "Restart required") }}</span>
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
                    :title="bi('恢复自动适配', 'Restore Auto-Adapt')"
                    :disabled="savingPython"
                    @click="savePythonRuntime('')"
                  >
                    <RotateCcw :size="12" />
                    <span>{{ bi("自动", "Auto") }}</span>
                  </button>
                </div>
              </div>

              <div class="kv-row">
                <div class="kv-label">
                  <span>{{ bi("Node 服务", "Node Service") }}</span>
                  <small>{{ bi("负责音频目录扫描、试听流、指纹去重与安全复制导出（127.0.0.1:4317）", "Audio folder scan, preview stream, hashing & safe copy export (127.0.0.1:4317)") }}</small>
                </div>
                <div class="runtime-right">
                  <span class="mono runtime-ver">Embedded Node</span>
                  <span class="state-badge" :class="props.audioEngineOnline ? 'is-ok' : 'is-off'">
                    <CheckCircle2 v-if="props.audioEngineOnline" :size="12" />
                    <XCircle v-else :size="12" />
                    <span>{{ props.audioEngineOnline ? bi("运行中", "Running") : bi("未启动", "Stopped") }}</span>
                  </span>
                </div>
              </div>

              <div class="kv-row">
                <div class="kv-label">
                  <span>{{ bi("FFmpeg（可选）", "FFmpeg (Optional)") }}</span>
                  <small>{{ bi("WAV / MP3 / FLAC / M4A 原生试听；仅 AIFF 格式转码试听需要 FFmpeg", "Native playback for WAV/MP3/FLAC/M4A; FFmpeg only needed for AIFF transcoding") }}</small>
                </div>
                <div class="runtime-right">
                  <span v-if="envInfo?.ffmpeg_path" class="mono runtime-ver runtime-path" :title="envInfo.ffmpeg_path">
                    {{ envInfo.ffmpeg_path }}
                  </span>
                  <span class="state-badge" :class="envInfo?.ffmpeg_available ? 'is-ok' : 'is-off'">
                    <CheckCircle2 v-if="envInfo?.ffmpeg_available" :size="12" />
                    <AlertTriangle v-else :size="12" />
                    <span>{{ envInfo?.ffmpeg_available ? bi("已就绪", "Ready") : bi("未安装（可选）", "Not installed") }}</span>
                  </span>
                </div>
              </div>
            </div>
          </section>
        </div>

        <!-- Tab 2: General Preferences -->
        <div v-else-if="activeTab === 'general'" class="settings-content">
          <section class="setting-card">
            <div class="card-head">
              <div class="card-head__title">
                <Globe :size="15" class="card-icon" />
                <strong>{{ bi("外观与语言", "Appearance & Language") }}</strong>
              </div>
            </div>

            <div class="kv-rows">
              <div class="kv-row">
                <div class="kv-label">
                  <span>{{ bi("界面语言", "Interface Language") }}</span>
                  <small>{{ bi("切换客户端工作区、提示弹窗与系统组件的显示语言", "Switch UI copy, dialogs, and component locale between Chinese and English") }}</small>
                </div>
                <div class="pref-segmented">
                  <button
                    type="button"
                    class="pref-seg-btn"
                    :class="{ 'is-active': locale === 'zh-CN' }"
                    @click="handleLocaleChange('zh-CN')"
                  >
                    简体中文
                  </button>
                  <button
                    type="button"
                    class="pref-seg-btn"
                    :class="{ 'is-active': locale === 'en-US' }"
                    @click="handleLocaleChange('en-US')"
                  >
                    English
                  </button>
                </div>
              </div>

              <div class="kv-row">
                <div class="kv-label">
                  <span>{{ bi("外观主题", "Theme") }}</span>
                  <small>{{ bi("适配暗黑调色工作室与明亮办公环境", "Choose dark colorist studio mode or clean daylight mode") }}</small>
                </div>
                <div class="pref-segmented">
                  <button
                    type="button"
                    class="pref-seg-btn"
                    :class="{ 'is-active': isDark }"
                    @click="setTheme('dark')"
                  >
                    <Moon :size="12" />
                    <span>{{ bi("暗黑工作室", "Dark Studio") }}</span>
                  </button>
                  <button
                    type="button"
                    class="pref-seg-btn"
                    :class="{ 'is-active': !isDark }"
                    @click="setTheme('light')"
                  >
                    <Sun :size="12" />
                    <span>{{ bi("极简浅色", "Light") }}</span>
                  </button>
                </div>
              </div>
            </div>
          </section>

          <section class="setting-card">
            <div class="card-head">
              <div class="card-head__title">
                <Info :size="15" class="card-icon" />
                <strong>{{ bi("关于 DreamX Toolbox", "About DreamX Toolbox") }}</strong>
              </div>
              <span class="state-badge is-ok mono">v{{ appVersion }}</span>
            </div>

            <div class="kv-rows">
              <div class="kv-row">
                <div class="kv-label">
                  <span>{{ bi("产品版本", "Version") }}</span>
                  <small>{{ bi("DreamX 后期自动化统一工具箱（多版本交付 · 音频命名 · 摄像机编号）", "DreamX Post-Production Automation Suite (Deliver · Audio · Camera #)") }}</small>
                </div>
                <span class="kv-value mono">DreamX Toolbox v{{ appVersion }}</span>
              </div>

              <div class="kv-row">
                <div class="kv-label">
                  <span>{{ bi("开源维护仓库", "Repository") }}</span>
                  <small>{{ bi("版本发布、问题追踪与源码维护", "Releases, issue tracking, and source code") }}</small>
                </div>
                <span class="kv-value mono">github.com/BiAnovo/DreamX-Toolbox</span>
              </div>
            </div>
          </section>
        </div>

        <!-- Tab 3: Local Maintenance & Diagnostic Logs (For User Feedback) -->
        <div v-else-if="activeTab === 'maintenance'" class="settings-content">
          <section class="setting-card">
            <div class="card-head">
              <div class="card-head__title">
                <FileText :size="15" class="card-icon" />
                <strong>{{ bi("问题反馈与诊断导出", "Feedback & Diagnostics Export") }}</strong>
              </div>
              <span class="card-head__note">{{ bi("仅包含本机运行状态与日志，不含素材文件", "Includes runtime status & logs only; no media files") }}</span>
            </div>

            <div class="kv-rows">
              <div class="kv-row">
                <div class="kv-label">
                  <span>{{ bi("导出完整诊断包", "Export Support Bundle") }}</span>
                  <small>{{ bi("打包 Resolve 连接状态、Python/Node 环境快照与运行日志，方便直接发给开发者排查问题", "Bundles Resolve status, Python/Node environment snapshot, and console logs into a ZIP for troubleshooting") }}</small>
                </div>
                <div class="path-controls">
                  <button
                    type="button"
                    class="studio-btn studio-btn--subtle btn-compact"
                    @click="copyDiagnosticSummary"
                  >
                    <ClipboardCopy :size="12" />
                    <span>{{ bi("复制环境摘要", "Copy Summary") }}</span>
                  </button>
                  <button
                    type="button"
                    class="studio-btn studio-btn--cta btn-compact"
                    :disabled="exportingBundle"
                    @click="exportDiagnosticZip"
                  >
                    <Download :size="12" />
                    <span>{{ exportingBundle ? bi("打包中…", "Exporting…") : bi("导出诊断包 (.zip)", "Export ZIP") }}</span>
                  </button>
                </div>
              </div>
            </div>
          </section>

          <section class="setting-card">
            <div class="card-head">
              <div class="card-head__title">
                <strong>{{ bi("本机运行日志", "Local Runtime Logs") }}</strong>
                <span class="log-count-chip mono">{{ filteredMaintenanceLogs.length }}</span>
              </div>

              <div class="log-toolbar">
                <div class="log-filters">
                  <button
                    v-for="tab in maintenanceFilterTabs"
                    :key="tab.id"
                    type="button"
                    class="log-filter-btn"
                    :class="{
                      'is-active': logFilter === tab.id,
                      'is-warn': tab.id === 'issues' && issueLogCount > 0,
                    }"
                    @click="logFilter = tab.id"
                  >
                    {{ tab.label }}
                  </button>
                </div>
                <button
                  type="button"
                  class="studio-btn studio-btn--ghost btn-compact"
                  :disabled="!filteredMaintenanceLogs.length"
                  @click="copyAllLogs"
                >
                  <ClipboardCopy :size="12" />
                  <span>{{ bi("复制", "Copy") }}</span>
                </button>
                <button
                  type="button"
                  class="studio-btn studio-btn--ghost btn-compact"
                  :disabled="!filteredMaintenanceLogs.length"
                  @click="clearGlobalLogs(logFilter)"
                >
                  <Trash2 :size="12" />
                  <span>{{ bi("清空", "Clear") }}</span>
                </button>
              </div>
            </div>

            <div class="maint-log-list">
              <div v-if="!filteredMaintenanceLogs.length" class="maint-log-empty">
                {{ bi("当前筛选下暂无本机运行日志", "No local runtime logs for this filter") }}
              </div>
              <div
                v-for="entry in filteredMaintenanceLogs"
                :key="entry.id"
                class="maint-log-row"
                :class="`is-${entry.level}`"
              >
                <span class="mlog-ts mono">{{ formatLogTime(entry.timestamp) }}</span>
                <span class="mlog-mod" :class="`mod-${entry.module}`">{{ moduleLabelMap[entry.module] }}</span>
                <span class="mlog-tag mono">{{ entry.tag }}</span>
                <span v-if="entry.code" class="mlog-code mono">{{ entry.code }}</span>
                <span class="mlog-msg">{{ entry.message }}</span>
                <span v-if="entry.hint" class="mlog-hint">· {{ entry.hint }}</span>
              </div>
            </div>
          </section>
        </div>

        <!-- Tab 4: Product Release Notes / Changelog -->
        <div v-else class="settings-content">
          <section
            v-for="release in releaseNotes"
            :key="release.version"
            class="setting-card release-card"
          >
            <div class="card-head">
              <div class="card-head__title">
                <History :size="15" class="card-icon" />
                <strong class="mono">{{ release.version }}</strong>
                <span class="release-title">{{ release.title }}</span>
              </div>
              <div class="release-meta">
                <span class="mono release-date">{{ release.date }}</span>
                <span
                  class="state-badge"
                  :class="release.version === `v${appVersion}` ? 'is-ok' : 'is-off'"
                >
                  {{ release.badge }}
                </span>
              </div>
            </div>

            <div class="release-body">
              <div
                v-for="group in release.groups"
                :key="group.label"
                class="release-group"
              >
                <span class="release-kind" :class="`is-${group.kind}`">{{ group.label }}</span>
                <ul class="release-list">
                  <li v-for="(item, idx) in group.items" :key="idx">
                    {{ item }}
                  </li>
                </ul>
              </div>
            </div>
          </section>
        </div>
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
            <h3 id="repair-dialog-title">{{ bi("修复 Python 与 Resolve 连接", "Repair Python & Resolve Connection") }}</h3>
          </div>
          <button
            type="button"
            class="repair-dialog__close"
            :disabled="repairingPython"
            :aria-label="bi('关闭', 'Close')"
            @click="closeRepairModal"
          >
            <X :size="14" />
          </button>
        </div>

        <p class="repair-dialog__desc">
          {{ bi("确认后将按以下步骤自动校准并重建连接，不会关闭或修改已打开的 DaVinci Resolve 工程。", "Runs the following checks and repairs automatically without closing or modifying your open Resolve project.") }}
        </p>

        <div class="repair-summary">
          <div class="repair-summary__item">
            <span class="repair-summary__k">{{ bi("当前 Python 后端", "Active Python Backend") }}</span>
            <span class="repair-summary__v mono">
              Python {{ envInfo?.python_version || "--" }}
              <em class="repair-tag">{{ envInfo?.python_mode === "custom" ? bi("手动指定", "Custom") : bi("自动适配", "Auto") }}</em>
            </span>
          </div>
          <div class="repair-summary__item">
            <span class="repair-summary__k">{{ bi("Resolve 运行状态", "Resolve Process") }}</span>
            <span class="repair-summary__v mono">
              <template v-if="envInfo?.resolve_loaded_python">
                {{ bi("已加载 Python", "Loaded Python") }} {{ envInfo.resolve_loaded_python.version }}
                <em class="repair-tag" :class="hasPythonMismatch ? 'is-warn' : 'is-ok'">
                  {{ hasPythonMismatch ? bi("版本不一致", "Mismatch") : bi("已匹配", "Matched") }}
                </em>
              </template>
              <template v-else>
                {{ envInfo?.resolve_connected ? `${bi("已连接", "Connected")} ${envInfo.resolve_version || ""}` : bi("未检测到运行中的 Resolve", "Resolve not running") }}
              </template>
            </span>
          </div>
        </div>

        <ol class="repair-steps">
          <li>
            <strong>{{ bi("校准 Resolve 安装目录", "Calibrate Resolve Install Directory") }}</strong>
            <span>{{ bi("从运行中的 Resolve.exe 自动定位 fusionscript.dll，并修正失效的目录配置。", "Locate fusionscript.dll from the running Resolve.exe process and fix invalid path settings.") }}</span>
          </li>
          <li>
            <strong>{{ bi("校验 Python 3.x 运行时配置", "Validate Python 3.x Configuration") }}</strong>
            <span>{{ bi("若手动指定的 Python 路径失效或为 Python 2，将自动切回 Python 3+ 自动适配模式。", "Reset broken or Python 2 custom paths back to Python 3+ auto-adaptation.") }}</span>
          </li>
          <li>
            <strong>{{ bi("清空探测缓存并重新握手", "Clear Probe Cache & Reconnect") }}</strong>
            <span>{{ bi("重置脚本环境缓存并重建与 DaVinci Resolve 工程的桥接连接。", "Clear cached scripting probes and establish a fresh handshake with DaVinci Resolve.") }}</span>
          </li>
          <li>
            <strong>{{ bi("按需热重启本地 Python 服务", "Hot-Restart Python Backend if Needed") }}</strong>
            <span>{{ bi("若检测到版本不一致、服务无响应或刚切换了适配策略，将自动重启本地 Python 服务使其生效。", "Automatically restart the local Python sidecar in Electron when a runtime switch or recovery is required.") }}</span>
          </li>
        </ol>

        <div class="repair-dialog__foot">
          <button
            type="button"
            class="studio-btn studio-btn--ghost"
            :disabled="repairingPython"
            @click="closeRepairModal"
          >
            {{ bi("取消", "Cancel") }}
          </button>
          <button
            type="button"
            class="studio-btn studio-btn--cta"
            :disabled="repairingPython"
            @click="confirmRepairPythonService"
          >
            <RefreshCw v-if="repairingPython" :size="13" class="is-spin" />
            <Wrench v-else :size="13" />
            <span>{{ repairingPython ? bi("修复中…", "Repairing…") : bi("确认修复", "Confirm Repair") }}</span>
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

.settings-scroll {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  padding: 28px 32px 44px;
}

.settings-shell {
  display: flex;
  max-width: 920px;
  width: 100%;
  flex-direction: column;
}

/* Breathable Editorial Header */
.settings-hero {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 20px;
}

.settings-hero__text {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.settings-eyebrow {
  color: var(--text-muted);
  font-size: 12px;
  font-weight: 500;
}

.settings-title {
  margin: 0;
  color: var(--text-primary);
  font-size: 24px;
  font-weight: 600;
  letter-spacing: -0.02em;
  line-height: 1.25;
}

.settings-sub {
  margin: 0;
  color: var(--text-muted);
  font-size: 13px;
  line-height: 1.5;
}

/* Underline Tab Bar */
.settings-tabs {
  display: flex;
  align-items: center;
  gap: 4px;
  margin-top: 22px;
  border-bottom: 1px solid var(--border-hairline);
}

.settings-tab {
  position: relative;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 10px 14px;
  border: 0;
  background: transparent;
  color: var(--text-muted);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: color 130ms ease;
}

.settings-tab:hover {
  color: var(--text-primary);
}

.settings-tab.is-active {
  color: var(--text-primary);
  font-weight: 600;
}

.settings-tab.is-active::after {
  content: "";
  position: absolute;
  right: 10px;
  bottom: -1px;
  left: 10px;
  height: 2px;
  border-radius: 2px 2px 0 0;
  background: var(--text-primary);
}

.settings-tab__badge {
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--bg-track);
  color: var(--text-muted);
  font-size: 10.5px;
  font-weight: 500;
}

.settings-tab__badge.is-warn {
  background: var(--tone-danger-soft);
  color: var(--tone-danger);
}

.settings-content {
  display: flex;
  flex-direction: column;
  gap: 14px;
  margin-top: 20px;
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
  min-height: 44px;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 0 16px;
  border-bottom: 1px solid var(--border-hairline);
  flex-wrap: wrap;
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
  padding: 13px 0;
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

/* Preferences Segmented Control */
.pref-segmented {
  display: inline-flex;
  padding: 3px;
  border: 1px solid var(--border-hairline);
  border-radius: 6px;
  background: var(--bg-track);
  gap: 2px;
}

.pref-seg-btn {
  display: inline-flex;
  height: 26px;
  align-items: center;
  gap: 5px;
  padding: 0 11px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--text-muted);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition: background-color 120ms ease, color 120ms ease;
}

.pref-seg-btn:hover {
  color: var(--text-primary);
}

.pref-seg-btn.is-active {
  background: var(--bg-track-active);
  color: var(--text-primary);
  box-shadow: 0 1px 2px rgb(0 0 0 / 16%);
}

/* Maintenance Logs Tab */
.log-count-chip {
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--bg-track);
  color: var(--text-muted);
  font-size: 11px;
}

.log-toolbar {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.log-filters {
  display: inline-flex;
  padding: 2px;
  border: 1px solid var(--border-hairline);
  border-radius: 6px;
  background: var(--bg-track);
  gap: 2px;
}

.log-filter-btn {
  height: 22px;
  padding: 0 8px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--text-muted);
  font-size: 11px;
  cursor: pointer;
}

.log-filter-btn:hover {
  color: var(--text-primary);
}

.log-filter-btn.is-active {
  background: var(--bg-track-active);
  color: var(--text-primary);
}

.log-filter-btn.is-warn {
  color: var(--tone-warning);
}

.maint-log-list {
  display: flex;
  max-height: 380px;
  flex-direction: column;
  gap: 5px;
  overflow-y: auto;
  padding: 12px 16px 14px;
  font-size: 11.5px;
}

.maint-log-empty {
  padding: 36px 0;
  color: var(--text-muted);
  text-align: center;
  font-size: 12px;
}

.maint-log-row {
  display: flex;
  align-items: baseline;
  gap: 7px;
  line-height: 1.5;
  color: var(--text-secondary);
}

.mlog-ts {
  color: var(--text-muted);
  font-size: 11px;
  flex-shrink: 0;
}

.mlog-mod {
  padding: 0 5px;
  border-radius: 4px;
  font-size: 10.5px;
  font-weight: 600;
  flex-shrink: 0;
}

.mlog-mod.mod-deliver {
  background: var(--accent-soft);
  color: var(--accent);
}

.mlog-mod.mod-audio {
  background: var(--tone-success-soft);
  color: var(--tone-success);
}

.mlog-mod.mod-camera {
  background: var(--tone-warning-soft);
  color: var(--tone-warning);
}

.mlog-mod.mod-system {
  background: var(--bg-surface);
  color: var(--text-secondary);
}

.mlog-tag {
  padding: 0 5px;
  border-radius: 4px;
  background: var(--bg-surface);
  color: var(--text-muted);
  font-size: 10px;
  font-weight: 600;
  flex-shrink: 0;
}

.maint-log-row.is-success .mlog-tag {
  background: var(--tone-success-soft);
  color: var(--tone-success);
}

.maint-log-row.is-warn .mlog-tag {
  background: var(--tone-warning-soft);
  color: var(--tone-warning);
}

.maint-log-row.is-error .mlog-tag {
  background: var(--tone-danger-soft);
  color: var(--tone-danger);
}

.mlog-code {
  padding: 0 5px;
  border-radius: 4px;
  background: var(--tone-danger-soft);
  color: var(--tone-danger);
  font-size: 10px;
  flex-shrink: 0;
}

.mlog-msg {
  color: var(--text-primary);
  word-break: break-word;
}

.maint-log-row.is-info .mlog-msg {
  color: var(--text-secondary);
}

.mlog-hint {
  color: var(--text-muted);
}

/* Release Notes Tab */
.release-title {
  color: var(--text-secondary);
  font-size: 12.5px;
  font-weight: 400;
}

.release-meta {
  display: flex;
  align-items: center;
  gap: 8px;
}

.release-date {
  color: var(--text-muted);
  font-size: 11.5px;
}

.release-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 14px 16px 16px;
}

.release-group {
  display: grid;
  grid-template-columns: 62px 1fr;
  align-items: start;
  gap: 12px;
}

.release-kind {
  display: inline-flex;
  justify-content: center;
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 600;
}

.release-kind.is-feat {
  background: var(--accent-soft);
  color: var(--accent);
}

.release-kind.is-improve {
  background: var(--tone-success-soft);
  color: var(--tone-success);
}

.release-kind.is-fix {
  background: var(--tone-warning-soft);
  color: var(--tone-warning);
}

.release-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 0;
  padding-left: 16px;
  color: var(--text-secondary);
  font-size: 12.5px;
  line-height: 1.55;
}

.is-spin {
  animation: settings-spin 800ms linear infinite;
}

@keyframes settings-spin {
  to {
    transform: rotate(360deg);
  }
}

/* Repair Confirmation Modal */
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

<script setup lang="ts">
import {
  AudioLines,
  Camera,
  Layers,
  PanelLeftClose,
  PanelLeftOpen,
  Search,
  Settings2,
} from "@lucide/vue";
import { NTooltip } from "naive-ui";
import { computed, onBeforeUnmount, onMounted, ref } from "vue";

import CommandPalette, { type PaletteCommand, type ToolboxRouteId } from "@/shell/CommandPalette.vue";
import { useWorkspaceStore } from "@/stores/workspace";

const props = defineProps<{
  activeRoute: ToolboxRouteId;
  audioEngineOnline: boolean;
}>();

const emit = defineEmits<{
  "update:activeRoute": [route: ToolboxRouteId];
}>();

const workspace = useWorkspaceStore();
const sidebarCollapsed = ref(false);
const paletteOpen = ref(false);
const isElectronTitlebarOverlay = computed(() =>
  typeof window !== "undefined" && Boolean((window as unknown as { __dreamxFrameless?: boolean }).__dreamxFrameless),
);

const navItems: Array<{
  id: ToolboxRouteId;
  label: string;
  subtitle: string;
  icon: "deliver" | "audio" | "camera";
}> = [
  { id: "deliver", label: "多版本交付", subtitle: "Resolve 矩阵批量出片", icon: "deliver" },
  { id: "audio", label: "音频批量命名", subtitle: "音频导入分类与重命名", icon: "audio" },
  { id: "camera", label: "摄像机编号", subtitle: "媒体池 Camera # 批写入", icon: "camera" },
];

const routeTitles: Record<ToolboxRouteId, string> = {
  deliver: "多版本交付",
  audio: "音频批量命名",
  camera: "摄像机编号",
  settings: "环境与设置",
};

const currentTitle = computed(() => routeTitles[props.activeRoute]);
const resolveOnline = computed(() => Boolean(workspace.ready || workspace.initialization?.connected));

const commands = computed<PaletteCommand[]>(() => [
  {
    id: "nav-deliver",
    label: "前往多版本交付",
    hint: "DaVinci Resolve 多时间线矩阵导出",
    group: "工作区",
    icon: "deliver",
    run: () => emit("update:activeRoute", "deliver"),
  },
  {
    id: "nav-audio",
    label: "前往音频批量命名",
    hint: "批量导入、试听、分类与命名导出",
    group: "工作区",
    icon: "audio",
    run: () => emit("update:activeRoute", "audio"),
  },
  {
    id: "nav-camera",
    label: "前往摄像机编号",
    hint: "DreamX SetCamera 媒体池机位识别写入",
    group: "工作区",
    icon: "camera",
    run: () => emit("update:activeRoute", "camera"),
  },
  {
    id: "nav-settings",
    label: "打开环境与设置",
    hint: "查看 Resolve 桥接、音频引擎状态与服务端口",
    group: "系统",
    icon: "settings",
    run: () => emit("update:activeRoute", "settings"),
  },
  {
    id: "toggle-sidebar",
    label: sidebarCollapsed.value ? "展开左侧边栏" : "折叠左侧边栏",
    hint: "切换 212px 完整导航 / 58px 极窄图标条",
    group: "视图",
    icon: "sidebar",
    run: () => { sidebarCollapsed.value = !sidebarCollapsed.value; },
  },
]);

function handleGlobalKeydown(event: KeyboardEvent): void {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    paletteOpen.value = !paletteOpen.value;
  }
}

onMounted(() => window.addEventListener("keydown", handleGlobalKeydown));
onBeforeUnmount(() => window.removeEventListener("keydown", handleGlobalKeydown));
</script>

<template>
  <div class="toolbox-shell">
    <!-- Top Integrated Titlebar (42px) -->
    <header class="toolbox-titlebar" :class="{ 'has-win-overlay': isElectronTitlebarOverlay }">
      <div class="titlebar-left">
        <span class="titlebar-brand">DreamX Toolbox</span>
        <span class="titlebar-sep" aria-hidden="true">/</span>
        <span class="titlebar-current">{{ currentTitle }}</span>
      </div>

      <div class="titlebar-right">
        <button
          type="button"
          class="quick-cmd-trigger"
          title="打开快捷操作面板 (Ctrl+K)"
          @click="paletteOpen = true"
        >
          <Search :size="12" aria-hidden="true" />
          <span>快捷操作</span>
          <kbd class="mono">Ctrl K</kbd>
        </button>

        <button
          type="button"
          class="engine-pill"
          :title="resolveOnline ? 'Resolve 引擎已就绪（点击查看详情）' : 'Resolve 引擎未连接'"
          @click="emit('update:activeRoute', 'settings')"
        >
          <span class="engine-dot" :class="{ 'is-online': resolveOnline }" />
          <span>{{ workspace.initialization?.mode === "mock" ? "模拟引擎" : resolveOnline ? "Resolve 就绪" : "本地应用" }}</span>
        </button>

        <button
          v-if="audioEngineOnline"
          type="button"
          class="engine-pill"
          title="音频本地运行时在线（127.0.0.1:4317）"
          @click="emit('update:activeRoute', 'settings')"
        >
          <span class="engine-dot is-online" />
          <span>音频引擎</span>
        </button>
      </div>
    </header>

    <!-- Main Body: Collapsible Sidebar + Active Module Viewport -->
    <div class="toolbox-body">
      <aside class="toolbox-sidebar" :class="{ 'is-collapsed': sidebarCollapsed }" aria-label="主导航">
        <!-- Brand Header -->
        <div class="sidebar-brand">
          <div class="dx-logo" aria-hidden="true">
            DX
          </div>
          <div v-if="!sidebarCollapsed" class="dx-brand-text">
            <strong>DreamX</strong>
            <span>Toolbox</span>
          </div>
        </div>

        <!-- Workspace Group Header + Collapse Toggle -->
        <div class="sidebar-section-head">
          <span v-if="!sidebarCollapsed">工作区</span>
          <NTooltip placement="right">
            <template #trigger>
              <button
                type="button"
                class="sidebar-collapse-btn"
                :aria-label="sidebarCollapsed ? '展开侧边栏' : '折叠侧边栏'"
                @click="sidebarCollapsed = !sidebarCollapsed"
              >
                <PanelLeftOpen v-if="sidebarCollapsed" :size="15" />
                <PanelLeftClose v-else :size="15" />
              </button>
            </template>
            {{ sidebarCollapsed ? "展开侧边栏" : "收起侧边栏" }}
          </NTooltip>
        </div>

        <!-- Module Nav List -->
        <nav class="sidebar-nav">
          <NTooltip
            v-for="item in navItems"
            :key="item.id"
            placement="right"
            :disabled="!sidebarCollapsed"
          >
            <template #trigger>
              <button
                type="button"
                class="nav-item"
                :class="{ 'is-active': activeRoute === item.id }"
                @click="emit('update:activeRoute', item.id)"
              >
                <span class="nav-item__icon" aria-hidden="true">
                  <Layers v-if="item.icon === 'deliver'" :size="16" />
                  <AudioLines v-else-if="item.icon === 'audio'" :size="16" />
                  <Camera v-else :size="16" />
                </span>
                <span v-if="!sidebarCollapsed" class="nav-item__label">{{ item.label }}</span>
              </button>
            </template>
            {{ item.label }} — {{ item.subtitle }}
          </NTooltip>
        </nav>

        <!-- Sidebar Footer -->
        <div class="sidebar-footer">
          <NTooltip placement="right" :disabled="!sidebarCollapsed">
            <template #trigger>
              <button
                type="button"
                class="nav-item"
                :class="{ 'is-active': activeRoute === 'settings' }"
                @click="emit('update:activeRoute', 'settings')"
              >
                <span class="nav-item__icon" aria-hidden="true">
                  <Settings2 :size="16" />
                </span>
                <span v-if="!sidebarCollapsed" class="nav-item__label">环境与设置</span>
              </button>
            </template>
            环境与设置
          </NTooltip>

          <div v-if="!sidebarCollapsed" class="sidebar-meta">
            <span>本地客户端</span>
            <span class="mono">v3.0.0</span>
          </div>
        </div>
      </aside>

      <!-- Active Module Viewport -->
      <div class="toolbox-viewport">
        <slot />
      </div>
    </div>

    <CommandPalette v-model:show="paletteOpen" :commands="commands" />
  </div>
</template>

<style scoped lang="scss">
.toolbox-shell {
  display: flex;
  width: 100%;
  height: 100vh;
  min-height: 0;
  flex-direction: column;
  overflow: hidden;
  background: var(--bg-canvas);
  color: var(--text-primary);
}

/* Integrated Titlebar */
.toolbox-titlebar {
  display: flex;
  height: 42px;
  flex: 0 0 42px;
  align-items: center;
  justify-content: space-between;
  padding: 0 16px;
  border-bottom: 1px solid var(--border-hairline);
  background: #101116;
  -webkit-app-region: drag;
  user-select: none;
}

.toolbox-titlebar.has-win-overlay {
  padding-right: 146px;
}

.titlebar-left,
.titlebar-right {
  display: flex;
  align-items: center;
  gap: 8px;
  -webkit-app-region: no-drag;
}

.titlebar-brand {
  color: var(--text-secondary);
  font-size: 12.5px;
  font-weight: 500;
}

.titlebar-sep {
  color: var(--text-muted);
  font-size: 12px;
}

.titlebar-current {
  color: var(--text-primary);
  font-size: 12.5px;
  font-weight: 600;
}

.quick-cmd-trigger {
  display: inline-flex;
  height: 26px;
  align-items: center;
  gap: 7px;
  padding: 0 9px;
  border: 1px solid var(--border-hairline);
  border-radius: 6px;
  background: rgb(255 255 255 / 3%);
  color: var(--text-muted);
  font-size: 11.5px;
  transition: all 130ms ease;
}

.quick-cmd-trigger:hover {
  border-color: var(--border-subtle);
  background: rgb(255 255 255 / 6%);
  color: var(--text-secondary);
}

.quick-cmd-trigger kbd {
  padding: 0 5px;
  border: 1px solid var(--border-hairline);
  border-radius: 4px;
  background: rgb(255 255 255 / 4%);
  color: var(--text-muted);
  font-size: 10px;
}

.engine-pill {
  display: inline-flex;
  height: 26px;
  align-items: center;
  gap: 6px;
  padding: 0 9px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 11.5px;
  transition: background-color 120ms ease;
}

.engine-pill:hover {
  background: rgb(255 255 255 / 4.5%);
  color: var(--text-primary);
}

.engine-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--text-muted);
}

.engine-dot.is-online {
  background: var(--tone-success);
  box-shadow: 0 0 8px rgb(62 207 142 / 55%);
}

/* Body Layout */
.toolbox-body {
  display: flex;
  min-height: 0;
  flex: 1 1 auto;
  overflow: hidden;
}

/* Collapsible Left Sidebar (Inspired by clean workspace shells) */
.toolbox-sidebar {
  display: flex;
  width: 212px;
  flex: 0 0 212px;
  flex-direction: column;
  border-right: 1px solid var(--border-hairline);
  background: #101116;
  transition: width 180ms cubic-bezier(0.2, 0.8, 0.2, 1), flex-basis 180ms cubic-bezier(0.2, 0.8, 0.2, 1);
}

.toolbox-sidebar.is-collapsed {
  width: 58px;
  flex-basis: 58px;
}

.sidebar-brand {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 16px 14px 12px;
}

.toolbox-sidebar.is-collapsed .sidebar-brand {
  justify-content: center;
  padding-inline: 0;
}

.dx-logo {
  display: grid;
  width: 30px;
  height: 30px;
  flex: 0 0 30px;
  place-items: center;
  border: 1px solid rgb(255 255 255 / 14%);
  border-radius: 8px;
  background: linear-gradient(145deg, #232735 0%, #14161e 100%);
  color: var(--text-primary);
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 700;
  letter-spacing: -0.02em;
}

.dx-brand-text {
  display: flex;
  min-width: 0;
  flex-direction: column;
  line-height: 1.25;
}

.dx-brand-text strong {
  color: var(--text-primary);
  font-size: 13.5px;
  font-weight: 700;
}

.dx-brand-text span {
  color: var(--text-muted);
  font-size: 11px;
}

.sidebar-section-head {
  display: flex;
  height: 28px;
  align-items: center;
  justify-content: space-between;
  padding: 0 12px 0 14px;
  margin-top: 6px;
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 500;
}

.toolbox-sidebar.is-collapsed .sidebar-section-head {
  justify-content: center;
  padding: 0;
}

.sidebar-collapse-btn {
  display: inline-flex;
  width: 24px;
  height: 24px;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--text-muted);
  transition: all 120ms ease;
}

.sidebar-collapse-btn:hover {
  background: rgb(255 255 255 / 6%);
  color: var(--text-primary);
}

.sidebar-nav {
  display: flex;
  flex: 1 1 auto;
  flex-direction: column;
  gap: 3px;
  padding: 6px 8px;
  overflow: auto;
}

.nav-item {
  display: flex;
  width: 100%;
  height: 36px;
  align-items: center;
  gap: 10px;
  padding: 0 10px;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 13px;
  font-weight: 500;
  text-align: left;
  transition: background-color 120ms ease, color 120ms ease, border-color 120ms ease;
}

.toolbox-sidebar.is-collapsed .nav-item {
  justify-content: center;
  padding: 0;
}

.nav-item:hover {
  background: rgb(255 255 255 / 4.5%);
  color: var(--text-primary);
}

.nav-item.is-active {
  border-color: var(--border-hairline);
  background: #1b1e28;
  color: var(--text-primary);
}

.nav-item.is-active .nav-item__icon {
  color: var(--accent);
}

.nav-item__icon {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  color: var(--text-muted);
}

.nav-item__label {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sidebar-footer {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 8px 12px;
  border-top: 1px solid var(--border-hairline);
}

.sidebar-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 10px;
  color: var(--text-muted);
  font-size: 11px;
}

/* Main Module Viewport */
.toolbox-viewport {
  display: flex;
  min-width: 0;
  min-height: 0;
  flex: 1 1 auto;
  flex-direction: column;
  overflow: hidden;
  background: var(--bg-canvas);
}
</style>

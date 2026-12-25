<script setup lang="ts">
import {
  AudioLines,
  Camera,
  Disc3,
  FileVideo,
  Layers,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Settings2,
  Shirt,
  Sun,
} from "@lucide/vue";
import { NTooltip } from "naive-ui";
import { computed, ref } from "vue";

import appIconDark from "@/assets/brand/DreamX-app-icon-dark.svg";
import appIconLight from "@/assets/brand/DreamX-app-icon-light.svg";
import hydraulicXIcon from "@/assets/brand/DreamX-icon-hydraulic-x.svg";
import wordmarkDark from "@/assets/brand/DreamX-wordmark-dark.svg";
import wordmarkLight from "@/assets/brand/DreamX-wordmark-light.svg";
import GlobalConsoleBar from "@/shell/GlobalConsoleBar.vue";
import { useI18n } from "@/i18n";
import { useTheme } from "@/shell/useTheme";
import { useWorkspaceOrder, type WorkspaceNavId } from "@/shell/useWorkspaceOrder";
import { useWorkspaceStore } from "@/stores/workspace";

export type ToolboxRouteId = WorkspaceNavId | "settings";

const props = defineProps<{
  activeRoute: ToolboxRouteId;
  audioEngineOnline: boolean;
}>();

const emit = defineEmits<{
  "update:activeRoute": [route: ToolboxRouteId];
}>();

const workspace = useWorkspaceStore();
const { isDark, isMono, toggleTheme, togglePalette } = useTheme();
const { isEn, bi, toggleLocale } = useI18n();
const { visibleOrder } = useWorkspaceOrder();

const sidebarCollapsed = ref(false);
const isElectronTitlebarOverlay =
  typeof navigator !== "undefined" && /\bElectron\b/i.test(navigator.userAgent);

interface WorkspaceNavItem {
  id: WorkspaceNavId;
  label: string;
  subtitle: string;
  icon: WorkspaceNavId;
}

const navCatalog = computed<Record<WorkspaceNavId, WorkspaceNavItem>>(() => ({
  deliver: { id: "deliver", label: bi("多版本交付", "Multi-Version Deliver"), subtitle: bi("Resolve 矩阵批量出片", "Batch Deliver Matrix"), icon: "deliver" },
  audio: { id: "audio", label: bi("音频批量命名", "Audio Batch Rename"), subtitle: bi("音频导入分类与重命名", "Classify & Rename Audio"), icon: "audio" },
  ncm: { id: "ncm", label: bi("音频格式转换", "Audio Converter"), subtitle: bi("NCM / QMC / MFLAC / MGG 无损解锁", "Lossless NCM / QMC / MFLAC / MGG"), icon: "ncm" },
  camera: { id: "camera", label: bi("摄像机编号", "Camera #"), subtitle: bi("媒体池 Camera # 批写入", "Batch Tag Media Pool"), icon: "camera" },
  compress: { id: "compress", label: bi("视频压制", "Video Compress"), subtitle: bi("只降不升 · 批量转码瘦身", "Downscale-Only Batch Transcode"), icon: "compress" },
}));

const navItems = computed<WorkspaceNavItem[]>(() =>
  visibleOrder.value.map((id) => navCatalog.value[id]),
);

const routeTitles = computed<Record<ToolboxRouteId, string>>(() => ({
  deliver: bi("多版本交付", "Multi-Version Deliver"),
  audio: bi("音频批量命名", "Audio Batch Rename"),
  ncm: bi("音频格式转换", "Audio Converter"),
  camera: bi("摄像机编号", "Camera #"),
  compress: bi("视频压制", "Video Compress"),
  settings: bi("环境与设置", "Settings"),
}));

const currentTitle = computed(() => routeTitles.value[props.activeRoute]);
const resolveOnline = computed(() => Boolean(workspace.ready || workspace.initialization?.connected));
const hasRuntimeWarning = computed(() => !resolveOnline.value || !props.audioEngineOnline);
</script>

<template>
  <div class="toolbox-shell">
    <!-- Top Integrated Titlebar (42px) -->
    <header class="toolbox-titlebar" :class="{ 'has-win-overlay': isElectronTitlebarOverlay }">
      <div class="titlebar-left">
        <img :src="hydraulicXIcon" alt="" class="titlebar-mark" aria-hidden="true">
        <span class="titlebar-brand">DreamX Toolbox</span>
        <span class="titlebar-sep" aria-hidden="true">/</span>
        <span class="titlebar-current">{{ currentTitle }}</span>
      </div>

      <div class="titlebar-right">
        <NTooltip placement="bottom">
          <template #trigger>
            <button
              type="button"
              class="lang-toggle-btn mono"
              :aria-label="bi('切换为英文界面', 'Switch to Chinese')"
              @click="toggleLocale"
            >
              {{ isEn ? "中" : "EN" }}
            </button>
          </template>
          {{ isEn ? "Switch to Chinese (简体中文)" : "Switch to English" }}
        </NTooltip>

        <NTooltip placement="bottom">
          <template #trigger>
            <button
              type="button"
              class="palette-toggle-btn"
              :aria-label="isMono ? bi('切换为 DreamX 品牌蓝配色', 'Switch to DreamX Brand Blue') : bi('切换为深邃黑白灰配色', 'Switch to Deep Monochrome')"
              @click="togglePalette($event)"
            >
              <Shirt :size="15" aria-hidden="true" />
            </button>
          </template>
          {{ isMono ? bi("当前：深邃黑白灰（点击切换为 DreamX 品牌蓝）", "Current: Deep Monochrome (Click for DreamX Blue)") : bi("当前：DreamX 品牌蓝（点击切换为深邃黑白灰）", "Current: DreamX Blue (Click for Deep Monochrome)") }}
        </NTooltip>

        <NTooltip placement="bottom">
          <template #trigger>
            <button
              type="button"
              class="theme-toggle-btn"
              :aria-label="isDark ? bi('切换为浅色主题', 'Switch to light theme') : bi('切换为暗黑主题', 'Switch to dark theme')"
              @click="toggleTheme($event)"
            >
              <Sun v-if="isDark" :size="15" />
              <Moon v-else :size="15" />
            </button>
          </template>
          {{ isDark ? bi("切换为日间浅色主题", "Switch to light mode") : bi("切换为夜间暗黑主题", "Switch to dark mode") }}
        </NTooltip>
      </div>
    </header>

    <!-- Main Body: Collapsible Sidebar + Active Module Viewport -->
    <div class="toolbox-body">
      <aside class="toolbox-sidebar" :class="{ 'is-collapsed': sidebarCollapsed }" aria-label="主导航">
        <div class="sidebar-brand" :class="{ 'is-collapsed': sidebarCollapsed }">
          <template v-if="sidebarCollapsed">
            <img
              :src="isDark ? appIconDark : appIconLight"
              alt="DreamX"
              class="dx-app-icon"
            >
          </template>
          <div v-else class="dx-wordmark-lockup">
            <img
              :src="isDark ? wordmarkDark : wordmarkLight"
              alt="DreamX"
              class="dx-wordmark"
            >
            <span class="dx-wordmark-sub">Toolbox</span>
          </div>
        </div>

        <div class="sidebar-section-head">
          <span v-if="!sidebarCollapsed">{{ bi("工作区", "Workspace") }}</span>
          <NTooltip placement="right">
            <template #trigger>
              <button
                type="button"
                class="sidebar-collapse-btn"
                :aria-label="sidebarCollapsed ? bi('展开侧边栏', 'Expand sidebar') : bi('折叠侧边栏', 'Collapse sidebar')"
                @click="sidebarCollapsed = !sidebarCollapsed"
              >
                <PanelLeftOpen v-if="sidebarCollapsed" :size="15" />
                <PanelLeftClose v-else :size="15" />
              </button>
            </template>
            {{ sidebarCollapsed ? bi("展开侧边栏", "Expand sidebar") : bi("收起侧边栏", "Collapse sidebar") }}
          </NTooltip>
        </div>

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
                :data-nav-id="item.id"
                @click="emit('update:activeRoute', item.id)"
              >
                <span class="nav-item__icon" aria-hidden="true">
                  <Layers v-if="item.icon === 'deliver'" :size="16" />
                  <AudioLines v-else-if="item.icon === 'audio'" :size="16" />
                  <Disc3 v-else-if="item.icon === 'ncm'" :size="16" />
                  <Camera v-else-if="item.icon === 'camera'" :size="16" />
                  <FileVideo v-else :size="16" />
                </span>
                <span v-if="!sidebarCollapsed" class="nav-item__label">{{ item.label }}</span>
              </button>
            </template>
            {{ item.label }} — {{ item.subtitle }}
          </NTooltip>
        </nav>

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
                <span v-if="!sidebarCollapsed" class="nav-item__label">{{ bi("环境与设置", "Settings") }}</span>
                <span
                  v-if="hasRuntimeWarning"
                  class="settings-alert-dot"
                  :title="bi('部分本地运行服务未就绪，点击查看运行环境', 'Some local services are offline — click to inspect Runtime')"
                />
              </button>
            </template>
            {{ bi("环境与设置", "Settings") }}
          </NTooltip>

          <div v-if="!sidebarCollapsed" class="sidebar-meta">
            <span>{{ bi("本地客户端", "Desktop App") }}</span>
            <span class="mono">v2.1.0</span>
          </div>
        </div>
      </aside>

      <div class="toolbox-viewport">
        <div class="toolbox-module-host">
          <slot />
        </div>
        <GlobalConsoleBar
          :active-route="activeRoute"
          :audio-engine-online="audioEngineOnline"
        />
      </div>
    </div>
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

.toolbox-titlebar {
  display: flex;
  height: 42px;
  flex: 0 0 42px;
  align-items: center;
  justify-content: space-between;
  padding: 0 16px;
  border-bottom: 1px solid var(--border-hairline);
  background: var(--bg-chrome);
  -webkit-app-region: drag;
  user-select: none;
}

.toolbox-titlebar.has-win-overlay {
  padding-right: 156px;
}

.titlebar-left,
.titlebar-right {
  display: flex;
  align-items: center;
  gap: 8px;
  -webkit-app-region: no-drag;
}

.titlebar-mark {
  width: 15px;
  height: 15px;
  flex: 0 0 15px;
  object-fit: contain;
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

.settings-alert-dot {
  width: 6px;
  height: 6px;
  margin-left: auto;
  flex: 0 0 6px;
  border-radius: 50%;
  background: var(--tone-warning);
}

.lang-toggle-btn {
  display: inline-flex;
  min-width: 28px;
  height: 26px;
  align-items: center;
  justify-content: center;
  padding: 0 6px;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 11px;
  font-weight: 600;
  cursor: pointer;
  transition: background-color 130ms ease, color 130ms ease, border-color 130ms ease;
}

.lang-toggle-btn:hover {
  border-color: var(--border-hairline);
  background: var(--bg-hover);
  color: var(--text-primary);
}

.palette-toggle-btn {
  display: inline-flex;
  width: 28px;
  height: 26px;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
  transition: background-color 130ms ease, color 130ms ease, border-color 130ms ease;
}

.palette-toggle-btn:hover {
  border-color: var(--border-hairline);
  background: var(--bg-hover);
  color: var(--text-primary);
}

.theme-toggle-btn {
  display: inline-flex;
  width: 28px;
  height: 28px;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--text-secondary);
  transition: background-color 130ms ease, color 130ms ease, border-color 130ms ease;
}

.theme-toggle-btn:hover {
  border-color: var(--border-hairline);
  background: var(--bg-hover);
  color: var(--text-primary);
}

.toolbox-body {
  display: flex;
  min-height: 0;
  flex: 1 1 auto;
  overflow: hidden;
}

.toolbox-sidebar {
  display: flex;
  width: 212px;
  flex: 0 0 212px;
  flex-direction: column;
  border-right: 1px solid var(--border-hairline);
  background-color: var(--bg-chrome);
  background-image: var(--brand-ambient);
  transition: width 180ms cubic-bezier(0.2, 0.8, 0.2, 1), flex-basis 180ms cubic-bezier(0.2, 0.8, 0.2, 1);
}

.toolbox-sidebar.is-collapsed {
  width: 58px;
  flex-basis: 58px;
}

.sidebar-brand {
  display: flex;
  align-items: center;
  padding: 16px 14px 12px;
}

.sidebar-brand.is-collapsed {
  justify-content: center;
  padding: 14px 0 10px;
}

.dx-wordmark-lockup {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 5px;
}

.dx-wordmark {
  display: block;
  height: 20px;
  width: auto;
  object-fit: contain;
}

.dx-wordmark-sub {
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 500;
  letter-spacing: 0.04em;
}

.dx-app-icon {
  display: block;
  width: 32px;
  height: 32px;
  border-radius: 7px;
  box-shadow: 0 0 0 1px var(--border-hairline);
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
  background: var(--bg-hover);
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
  background: var(--bg-hover);
  color: var(--text-primary);
}

.nav-item.is-active {
  border-color: var(--border-hairline);
  background: var(--bg-nav-active);
  color: var(--text-primary);
}

.nav-item__icon {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  color: var(--text-muted);
  opacity: 0.78;
  transition: opacity 120ms ease, color 120ms ease;
}

.nav-item__icon :deep(svg) {
  stroke: var(--brand-icon-stroke);
}

.nav-item:hover .nav-item__icon,
.nav-item.is-active .nav-item__icon {
  color: var(--accent);
  opacity: 1;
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

.toolbox-viewport {
  position: relative;
  display: flex;
  min-width: 0;
  min-height: 0;
  flex: 1 1 auto;
  flex-direction: column;
  overflow: hidden;
  background: var(--bg-canvas);
}

.toolbox-module-host {
  display: flex;
  min-width: 0;
  min-height: 0;
  flex: 1 1 auto;
  flex-direction: column;
  overflow: hidden;
}
</style>

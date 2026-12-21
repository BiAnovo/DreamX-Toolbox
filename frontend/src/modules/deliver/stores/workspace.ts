import { defineStore } from "pinia";

import { api } from "@/api/client";
import type {
  AudioRoleMapping,
  InitializationStatus,
  RenderPresetCatalog,
  TimelineListResult,
  TimelineSummary,
  VersionContract,
} from "@/api/types";
import { orderDeliveryIds } from "@/domain/versions";

export type AudioRoleMappingApplyResult = {
  refreshError: string | null;
};

export type SourceNamingLogEntry = {
  context?: string;
  id: string;
  level: "info" | "success" | "warning" | "error";
  title: string;
  detail: string;
  timestamp: number;
};

function recordFromDetails(value: unknown, key: string): unknown {
  return value && typeof value === "object"
    ? (value as Record<string, unknown>)[key]
    : undefined;
}

function conciseVersion(value: string | null | undefined): string {
  return value?.split(" ")[0] ?? "未知版本";
}

function localServiceEndpoint(): string {
  return window.location.origin.replace(/\/$/, "");
}

function mergeTimelineUpdates(
  inventory: TimelineListResult,
  updates: readonly TimelineSummary[],
): TimelineListResult {
  const updatedById = new Map(updates.map((timeline) => [timeline.timeline_id, timeline]));
  return {
    ...inventory,
    timelines: (inventory.timelines ?? []).map((timeline) => {
      const updated = updatedById.get(timeline.timeline_id);
      return updated ? { ...updated, is_current: timeline.is_current } : timeline;
    }),
  };
}

function mergeSelectedTimelineInventory(
  inventory: TimelineListResult,
  selected: TimelineListResult,
): TimelineListResult {
  const merged = mergeTimelineUpdates(inventory, selected.timelines ?? []);
  return {
    ...merged,
    project: selected.project ?? inventory.project ?? null,
    project_id: selected.project_id ?? inventory.project_id ?? null,
    errors: selected.errors ?? inventory.errors ?? [],
    warnings: selected.warnings ?? inventory.warnings ?? [],
    // A partial inspection cannot produce a complete inventory fingerprint.
    fingerprint: inventory.fingerprint ?? null,
  };
}

export const useWorkspaceStore = defineStore("workspace", {
  state: () => ({
    initialization: null as InitializationStatus | null,
    inventory: null as TimelineListResult | null,
    versions: [] as VersionContract[],
    renderPresetCatalog: null as RenderPresetCatalog | null,
    renderPresetSelections: {} as Record<string, string>,
    renderPresetsRefreshing: false,
    loading: false,
    refreshing: false,
    error: null as string | null,
    sourceNamingLogs: [] as SourceNamingLogEntry[],
  }),
  getters: {
    orderedVersions(state): VersionContract[] {
      const order = orderDeliveryIds(
        state.versions.map((version) => version.id),
      );
      const byId = new Map<string, VersionContract>(
        state.versions.map((version) => [version.id, version]),
      );
      return order.flatMap((id) => {
        const version = byId.get(id);
        return version ? [version] : [];
      });
    },
    ready(state): boolean {
      return Boolean(
        state.initialization?.ready || state.initialization?.simulation_ready,
      );
    },
  },
  actions: {
    adoptRenderPresetCatalog(catalog: RenderPresetCatalog, versions: VersionContract[]): void {
      const available = new Set(catalog.presets ?? []);
      const selections: Record<string, string> = {};
      for (const version of versions) {
        if (version.preset === null || version.preset === undefined) continue;
        const current = this.renderPresetSelections[version.id];
        const fallback = catalog.defaults?.[version.id] ?? version.preset;
        selections[version.id] = current && available.has(current) ? current : fallback;
      }
      this.renderPresetCatalog = catalog;
      this.renderPresetSelections = selections;
    },
    setRenderPreset(versionId: string, preset: string): void {
      if (!this.renderPresetCatalog?.presets?.includes(preset)) {
        throw new Error(`个人渲染预设不存在：${preset}`);
      }
      this.renderPresetSelections = { ...this.renderPresetSelections, [versionId]: preset };
    },
    async refreshRenderPresets(): Promise<void> {
      this.renderPresetsRefreshing = true;
      try {
        const catalog = await api.renderPresets();
        this.adoptRenderPresetCatalog(catalog, this.versions);
      } finally {
        this.renderPresetsRefreshing = false;
      }
    },
    recordOperationLog(
      entry: Omit<SourceNamingLogEntry, "id" | "timestamp">,
    ): void {
      this.sourceNamingLogs.unshift({
        ...entry,
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        timestamp: Date.now(),
      });
      if (this.sourceNamingLogs.length > 50) this.sourceNamingLogs.length = 50;
    },
    recordSourceNamingLog(
      entry: Omit<SourceNamingLogEntry, "id" | "timestamp">,
    ): void {
      this.recordOperationLog(entry);
    },
    recordTimelineIssues(inventory: TimelineListResult | null): void {
      for (const timeline of inventory?.timelines ?? []) {
        const errors = [...new Set((timeline.errors ?? []).filter(Boolean))];
        if (timeline.is_internal || errors.length === 0) continue;
        this.recordOperationLog({
          context: "TRACK",
          level: "error",
          title: `轨道状态异常：${timeline.name}`,
          detail: errors.join("；"),
        });
      }
    },
    recordInitializationLogs(initialization: InitializationStatus): void {
      const environment = recordFromDetails(
        initialization.details,
        "environment",
      );
      const runtimeKind = recordFromDetails(environment, "runtime_kind");
      const presetReadiness = recordFromDetails(
        initialization.details,
        "preset_readiness",
      );
      const presetValues =
        presetReadiness && typeof presetReadiness === "object"
          ? Object.values(presetReadiness)
          : [];
      const availablePresets = presetValues.filter(Boolean).length;
      const presetCount = presetValues.length;
      const embeddedRuntime = runtimeKind === "embedded";

      this.recordOperationLog({
        context: "BOOT",
        level: initialization.python_compatible ? "success" : "error",
        title: embeddedRuntime
          ? "内置 Python 运行时已就绪"
          : "开发 Python 运行时已就绪",
        detail: `Python ${conciseVersion(initialization.python_version)} · ${initialization.python_compatible ? "兼容性已验证" : "需要 Python 3.11"}`,
      });
      this.recordOperationLog({
        context: "BOOT",
        level: initialization.connected ? "success" : "error",
        title: initialization.connected
          ? "Resolve Bridge 已连接"
          : "Resolve Bridge 未连接",
        detail: `Resolve ${initialization.resolve_version ?? "未知版本"} · ${initialization.mode === "mock" ? "模拟环境" : "真实 Resolve"}`,
      });
      this.recordOperationLog({
        context: "BOOT",
        level: initialization.project ? "success" : "warning",
        title: initialization.project ? "当前工程已读取" : "未检测到当前工程",
        detail: initialization.project
          ? `${initialization.project} · ${initialization.timeline_count} 条时间线`
          : "请在 Resolve 中打开需要交付的工程和时间线。",
      });
      if (presetCount > 0) {
        this.recordOperationLog({
          context: "BOOT",
          level: availablePresets === presetCount ? "success" : "warning",
          title: "交付预设扫描完成",
          detail: `${availablePresets}/${presetCount} 个预设可用`,
        });
      }
      for (const warning of initialization.warnings ?? []) {
        this.recordOperationLog({
          context: "WARN",
          level: "warning",
          title: "初始化提醒",
          detail: warning,
        });
      }
      for (const error of initialization.errors ?? []) {
        this.recordOperationLog({
          context: "ERROR",
          level: "error",
          title: "初始化失败",
          detail: error,
        });
      }
    },
    async loadInitial(signal?: AbortSignal): Promise<void> {
      this.loading = true;
      this.error = null;
      this.recordOperationLog({
        context: "INIT",
        level: "info",
        title: "正在初始化工作台",
        detail: "正在连接 Resolve 并读取工程、时间线与交付预设。",
      });
      try {
        const [initialization, inventory, versions, renderPresetCatalog] = await Promise.all([
          api.initialization(signal),
          api.timelines(signal),
          api.versions(signal),
          api.renderPresets(signal),
        ]);
        this.initialization = initialization;
        this.inventory = inventory;
        this.versions = versions;
        this.adoptRenderPresetCatalog(renderPresetCatalog, versions);
        this.recordInitializationLogs(initialization);
        this.recordTimelineIssues(inventory);
        this.recordOperationLog({
          context: "BOOT",
          level: "success",
          title: "本机服务已启动",
          detail: `${localServiceEndpoint()} · 仅允许当前电脑访问`,
        });
      } catch (error) {
        this.error = error instanceof Error ? error.message : "加载工作区失败";
        this.recordOperationLog({
          context: "ERROR",
          level: "error",
          title: "工作台初始化失败",
          detail: this.error,
        });
        throw error;
      } finally {
        this.loading = false;
      }
    },
    async refresh(options: { rereadTimelines?: boolean; timelineIds?: readonly string[] } = {}): Promise<void> {
      this.refreshing = true;
      this.error = null;
      try {
        const [initialization, renderPresetCatalog] = await Promise.all([
          api.refreshInitialization(),
          api.renderPresets(),
        ]);
        let inventory: TimelineListResult;
        if (options.timelineIds !== undefined) {
          if (options.timelineIds.length === 0) {
            inventory = this.inventory && this.inventory.project_id === initialization.project_id
              ? this.inventory
              : await api.timelines();
          } else {
            const selected = await api.timelines(undefined, { timelineIds: options.timelineIds });
            inventory = this.inventory
              && this.inventory.project_id === selected.project_id
              ? mergeSelectedTimelineInventory(this.inventory, selected)
              : selected;
          }
        } else {
          inventory = options.rereadTimelines === false
          ? (
            this.inventory
            && this.inventory.project_id === initialization.project_id
            && (this.inventory.timelines ?? []).length === (initialization.timeline_count ?? 0)
              ? this.inventory
              : await api.timelines()
            )
          : await api.timelines(undefined, { authoritative: true });
        }
        this.initialization = initialization;
        this.inventory = inventory;
        this.adoptRenderPresetCatalog(renderPresetCatalog, this.versions);
        this.recordInitializationLogs(this.initialization);
        this.recordTimelineIssues(inventory);
      } catch (error) {
        this.error = error instanceof Error ? error.message : "重新检测失败";
        throw error;
      } finally {
        this.refreshing = false;
      }
    },
    async applyAudioRoleMapping(
      timelineId: string,
      roleMapping: AudioRoleMapping,
    ): Promise<AudioRoleMappingApplyResult> {
      const projectId = this.inventory?.project_id;
      if (!projectId) throw new Error("当前项目未就绪，无法应用轨道命名");
      const updated = await api.applyAudioRoleMapping(timelineId, {
        project_id: projectId,
        role_mapping: roleMapping,
      });
      try {
        this.inventory = mergeTimelineUpdates(this.inventory!, [updated]);
        return { refreshError: null };
      } catch (error) {
        return {
          refreshError:
            error instanceof Error ? error.message : "重新检测轨道状态失败",
        };
      }
    },
    async applyAudioRoleMappings(
      applications: Array<{
        timelineId: string;
        roleMapping: AudioRoleMapping;
      }>,
    ): Promise<AudioRoleMappingApplyResult> {
      const projectId = this.inventory?.project_id;
      if (!projectId) throw new Error("当前项目未就绪，无法应用轨道命名");
      const updated = await api.applyAudioRoleMappings({
        project_id: projectId,
        applications: applications.map((application) => ({
          timeline_id: application.timelineId,
          role_mapping: application.roleMapping,
        })),
      });
      try {
        this.inventory = mergeTimelineUpdates(this.inventory!, updated);
        return { refreshError: null };
      } catch (error) {
        return {
          refreshError:
            error instanceof Error ? error.message : "重新检测轨道状态失败",
        };
      }
    },
  },
});

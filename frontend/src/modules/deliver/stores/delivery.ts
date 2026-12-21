import { defineStore } from "pinia";

import { ApiError, api } from "@/api/client";
import type {
  BatchInfo,
  BatchCreateRequest,
  BatchPreflightRequest,
  BatchPreflightResult,
  BatchRetryFailedRequest,
  AudioRoleMapping,
  DeliveryEntry,
  DeliveryProfile,
  OutputConflict,
  TimelineSummary,
} from "@/api/types";
import { sanitizeBasename, validateBasename } from "@/domain/filenames";
import { orderDeliveryIds } from "@/domain/versions";

type DeliveryPhase = "editing" | "preflighting" | "blocked" | "ready" | "creating" | "attached" | "create-uncertain" | "retrying" | "retry-uncertain";
export type DeliveryPreflightRequest = BatchPreflightRequest;
type NormalizedDeliveryEntry = Omit<DeliveryEntry, "artifact"> & {
  artifact: NonNullable<DeliveryEntry["artifact"]>;
};

const AUTHORITATIVE_CONFLICT_CODES = new Set([
  "maintenance_quiesced",
  "preflight_stale",
  "warning_acknowledgement_required",
]);

function isAuthoritativeMutationRejection(error: unknown): error is ApiError {
  if (!(error instanceof ApiError) || error.status < 400 || error.status >= 500) return false;
  return error.status !== 409 || (error.code !== undefined && AUTHORITATIVE_CONFLICT_CODES.has(error.code));
}

const DEFAULT_ROLE_MAPPING: AudioRoleMapping = { dia: "", bgm: "", raw: "" };

function asText(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function normalizeDeliveryEntry(entry: DeliveryEntry): NormalizedDeliveryEntry {
  const isFinal = entry.id === "0_成片" || entry.id.startsWith("custom_final_");
  const isSrt = entry.id === "5_SRT" || entry.id.startsWith("custom_srt_") || entry.artifact === "srt";
  return {
    ...entry,
    artifact: entry.artifact ?? (isSrt ? "srt" : "video"),
    ...(isFinal ? {
      include_dia: true,
      include_bgm: true,
      include_ots: true,
      include_raw: false,
    } : isSrt ? {
      include_dia: false,
      include_bgm: false,
      include_ots: false,
      include_raw: false,
    } : {}),
  };
}

function roleLayoutKey(projectId: string, timeline: TimelineSummary): string {
  const audioTracks = (timeline.tracks ?? [])
    .filter((track) => track.kind === "audio")
    .map((track) => `${track.index}:${track.name}`)
    .join("|");
  return `${projectId}:${audioTracks}`;
}

function subtitleLayoutKey(timeline: TimelineSummary): string {
  return (timeline.tracks ?? [])
    .filter((track) => track.kind.toLocaleLowerCase() === "subtitle")
    .map((track) => `${track.index}:${track.name}`)
    .join("|");
}

function subtitleTrackIndexes(timeline: TimelineSummary): number[] {
  return (timeline.tracks ?? [])
    .filter((track) => track.kind.toLocaleLowerCase() === "subtitle")
    .map((track) => track.index);
}

function compactTrackRange(indices: number[]): string {
  const sorted = [...new Set(indices)].sort((left, right) => left - right);
  if (sorted.length === 0) return "";
  const ranges: string[] = [];
  let start = sorted[0]!;
  let end = start;
  for (const index of sorted.slice(1)) {
    if (index === end + 1) {
      end = index;
      continue;
    }
    ranges.push(`A${start}~A${end}`);
    start = index;
    end = index;
  }
  ranges.push(`A${start}~A${end}`);
  return ranges.join(",");
}

function roleMappingFromTimeline(timeline: TimelineSummary): AudioRoleMapping {
  const roleIndexes = (role: "DIA" | "BGM" | "RAW") => (timeline.tracks ?? [])
    .filter((track) => track.kind === "audio" && new RegExp(`^${role}_[0-9]+$`, "u").test(track.name))
    .map((track) => track.index);
  return {
    dia: compactTrackRange(roleIndexes("DIA")),
    bgm: compactTrackRange(roleIndexes("BGM")),
    raw: compactTrackRange(roleIndexes("RAW")),
  };
}

export const useDeliveryStore = defineStore("delivery", {
  state: () => ({
    selections: {} as Record<string, string[]>,
    basenames: {} as Record<string, string>,
    phase: "editing" as DeliveryPhase,
    preflight: null as BatchPreflightResult | null,
    clientRequestId: null as string | null,
    warningDigest: null as string | null,
    confirmedWarningDigest: null as string | null,
    requestSnapshot: null as string | null,
    pendingCreateRequest: null as BatchCreateRequest | null,
    pendingRetryRequest: null as BatchRetryFailedRequest | null,
    retrySourceBatchId: null as string | null,
    generation: 0,
    error: null as string | null,
    roleMappings: {} as Record<string, AudioRoleMapping>,
    roleMappingLayoutKeys: {} as Record<string, string>,
    subtitleTrackSelections: {} as Record<string, number | null>,
    subtitleTrackLayoutKeys: {} as Record<string, string>,
  }),
  getters: {
    selectedCount(state): number {
      return Object.values(state.selections).reduce((total, versions) => total + versions.length, 0);
    },
    selectedTimelineCount(state): number {
      return Object.values(state.selections).filter((versions) => versions.length > 0).length;
    },
    selectedCountForTimelineIds(state): (timelineIds: readonly string[]) => number {
      return (timelineIds: readonly string[]) => timelineIds.reduce(
        (total, timelineId) => total + (state.selections[timelineId]?.length ?? 0),
        0,
      );
    },
    warningConfirmed(state): boolean {
      return state.warningDigest !== null && state.warningDigest === state.confirmedWarningDigest;
    },
    canCreate(): boolean {
      if (this.phase !== "ready" || !this.preflight?.ok || !this.clientRequestId) return false;
      return (this.preflight.warning_codes?.length ?? 0) === 0 || this.warningConfirmed;
    },
    canReplayCreate(state): boolean {
      return state.phase === "create-uncertain" && state.pendingCreateRequest !== null;
    },
    canReplayRetry(state): boolean {
      return state.phase === "retry-uncertain" && state.pendingRetryRequest !== null && state.retrySourceBatchId !== null;
    },
    createLocked(state): boolean {
      return state.pendingCreateRequest !== null || state.pendingRetryRequest !== null;
    },
    preflightReusable(state): boolean {
      if (state.phase !== "ready" || !state.preflight?.ok || !state.clientRequestId) return false;
      const expiresAt = Date.parse(state.preflight.expires_at);
      return Number.isFinite(expiresAt) && expiresAt > Date.now();
    },
  },
  actions: {
    syncTimelines(timelines: readonly TimelineSummary[]): void {
      if (this.createLocked) return;
      let subtitleLayoutChanged = false;
      const validIds = new Set(timelines.map((timeline) => timeline.timeline_id));
      for (const id of Object.keys(this.selections)) {
        if (!validIds.has(id)) {
          delete this.selections[id];
          delete this.basenames[id];
          delete this.roleMappings[id];
          delete this.roleMappingLayoutKeys[id];
          delete this.subtitleTrackSelections[id];
          delete this.subtitleTrackLayoutKeys[id];
        }
      }
      for (const timeline of timelines) {
        this.selections[timeline.timeline_id] ??= [];
        this.basenames[timeline.timeline_id] ??= sanitizeBasename(timeline.name);
        const layoutKey = subtitleLayoutKey(timeline);
        const previousLayoutKey = this.subtitleTrackLayoutKeys[timeline.timeline_id];
        if (previousLayoutKey !== layoutKey) {
          const indexes = subtitleTrackIndexes(timeline);
          this.subtitleTrackSelections[timeline.timeline_id] = indexes.length === 1 ? indexes[0]! : null;
          this.subtitleTrackLayoutKeys[timeline.timeline_id] = layoutKey;
          if (previousLayoutKey !== undefined) subtitleLayoutChanged = true;
        }
      }
      if (subtitleLayoutChanged && (this.preflight !== null || this.clientRequestId !== null || this.phase !== "editing")) {
        this.resetIdentity();
      }
    },
    loadRoleMappings(projectId: string, timelines: readonly TimelineSummary[]): void {
      for (const timeline of timelines) {
        const key = roleLayoutKey(projectId, timeline);
        if (this.roleMappingLayoutKeys[timeline.timeline_id] === key && this.roleMappings[timeline.timeline_id]) continue;
        let mapping: AudioRoleMapping = roleMappingFromTimeline(timeline);
        try {
          const raw = localStorage.getItem(`resolve-mv:audio-roles:${key}`);
          if (raw) {
            const saved = JSON.parse(raw) as Partial<AudioRoleMapping>;
            mapping = {
              dia: asText(mapping.dia || saved.dia || DEFAULT_ROLE_MAPPING.dia),
              bgm: asText(mapping.bgm || saved.bgm || DEFAULT_ROLE_MAPPING.bgm),
              raw: asText(mapping.raw || saved.raw || DEFAULT_ROLE_MAPPING.raw),
            };
          }
        } catch {
          // Invalid local preferences never replace the server-side preflight.
        }
        this.roleMappings[timeline.timeline_id] = mapping;
        this.roleMappingLayoutKeys[timeline.timeline_id] = key;
      }
    },
    roleMappingFor(timelineId: string): AudioRoleMapping {
      return this.roleMappings[timelineId] ?? { ...DEFAULT_ROLE_MAPPING };
    },
    setTimelineRoleMapping(timelineId: string, role: keyof AudioRoleMapping, value: string): void {
      if (this.createLocked) return;
      const mapping = { ...this.roleMappingFor(timelineId), [role]: value };
      this.roleMappings[timelineId] = mapping;
      const key = this.roleMappingLayoutKeys[timelineId];
      if (key) {
        localStorage.setItem(`resolve-mv:audio-roles:${key}`, JSON.stringify(mapping));
      }
      this.invalidate();
    },
    subtitleTrackFor(timelineId: string): number | null {
      return this.subtitleTrackSelections[timelineId] ?? null;
    },
    setSubtitleTrack(timelineId: string, trackIndex: number | null): void {
      if (this.createLocked) return;
      this.subtitleTrackSelections[timelineId] = trackIndex;
      this.invalidate();
    },
    canReusePreflight(request: DeliveryPreflightRequest): boolean {
      return this.preflightReusable && this.requestSnapshot === JSON.stringify(request);
    },
    isSelected(timelineId: string, versionId: string): boolean {
      return this.selections[timelineId]?.includes(versionId) ?? false;
    },
    setVersion(timelineId: string, versionId: string, checked: boolean): void {
      if (this.createLocked) return;
      const current = new Set(this.selections[timelineId] ?? []);
      if (checked) current.add(versionId);
      else current.delete(versionId);
      this.selections[timelineId] = orderDeliveryIds([...current]);
      this.invalidate();
    },
    pruneSelections(allowedVersionIds: readonly string[]): void {
      const allowed = new Set(allowedVersionIds);
      let changed = false;
      for (const [timelineId, selected] of Object.entries(this.selections)) {
        const next = selected.filter((versionId) => allowed.has(versionId));
        if (next.length !== selected.length) {
          this.selections[timelineId] = next;
          changed = true;
        }
      }
      if (changed) this.invalidate();
    },
    setColumn(timelines: readonly TimelineSummary[], versionId: string, checked: boolean): void {
      if (this.createLocked) return;
      for (const timeline of timelines) {
        if (timeline.is_internal) continue;
        const current = new Set(this.selections[timeline.timeline_id] ?? []);
        if (checked) current.add(versionId);
        else current.delete(versionId);
        this.selections[timeline.timeline_id] = orderDeliveryIds([...current]);
      }
      this.invalidate();
    },
    setBasename(timelineId: string, value: string): void {
      if (this.createLocked) return;
      this.basenames[timelineId] = value;
      this.invalidate();
    },
    invalidate(): void {
      if (this.createLocked) {
        this.error = this.phase === "creating"
          ? "创建请求正在处理中，不能修改当前交付身份"
          : "创建结果未知，请先重放原创建请求以确认结果";
        return;
      }
      this.resetIdentity();
    },
    resetIdentity(error: string | null = null): void {
      this.generation += 1;
      this.phase = "editing";
      this.preflight = null;
      this.clientRequestId = null;
      this.warningDigest = null;
      this.confirmedWarningDigest = null;
      this.requestSnapshot = null;
      this.pendingCreateRequest = null;
      this.pendingRetryRequest = null;
      this.retrySourceBatchId = null;
      this.error = error;
    },
    buildRequest(input: {
      projectId: string;
      fingerprint: string;
      timelines: readonly TimelineSummary[];
      timelineIds?: readonly string[];
      profile: DeliveryProfile;
      renderPresets?: Record<string, string>;
      conflict?: OutputConflict;
    }): DeliveryPreflightRequest {
      const byId = new Map(input.timelines.map((timeline) => [timeline.timeline_id, timeline]));
      const allowedTimelineIds = input.timelineIds ? new Set(input.timelineIds) : null;
      const items = Object.entries(this.selections).flatMap(([timelineId, versions]) => {
        if (allowedTimelineIds && !allowedTimelineIds.has(timelineId)) return [];
        const timeline = byId.get(timelineId);
        if (!timeline || versions.length === 0) return [];
        const basename = this.basenames[timelineId] ?? "";
        const validation = validateBasename(basename);
        if (validation) throw new Error(`${timeline.name}: ${validation}`);
        const mapping = this.roleMappingFor(timelineId);
        const roleMapping: AudioRoleMapping = {
          dia: asText(mapping.dia),
          bgm: asText(mapping.bgm),
          raw: asText(mapping.raw).trim(),
        };
        const subtitleTrackIndex = this.subtitleTrackFor(timelineId);
        return [{
          timeline_id: timelineId,
          basename: asText(basename).trim(),
          versions: orderDeliveryIds(versions),
          role_mapping: roleMapping,
          ...(subtitleTrackIndex === null ? {} : { subtitle_track_index: subtitleTrackIndex }),
        }];
      });
      if (items.length === 0) throw new Error("请至少选择一个交付作业");
      const directories: Record<string, string> = { ...input.profile.directories };
      for (const entry of input.profile.entries ?? []) directories[entry.id] = entry.directory;
      const renderPresets = { ...(input.renderPresets ?? {}) };
      for (const entry of input.profile.entries ?? []) {
        if (entry.render_preset && !renderPresets[entry.id]) renderPresets[entry.id] = entry.render_preset;
      }
      return {
        project_id: input.projectId,
        timeline_fingerprint: input.fingerprint,
        directories,
        ...(Object.keys(renderPresets).length ? { render_presets: renderPresets } : {}),
        delivery_entries: (input.profile.entries ?? []).map(normalizeDeliveryEntry),
        items,
        timeline_snapshot: input.timelines.filter((timeline) =>
          items.some((item) => item.timeline_id === timeline.timeline_id),
        ),
        conflict: input.conflict ?? "skip",
      };
    },
    async runPreflight(request: DeliveryPreflightRequest): Promise<BatchPreflightResult | null> {
      if (this.createLocked) throw new Error("创建请求正在处理或结果未知，只能等待或重放原创建请求");
      const snapshot = JSON.stringify(request);
      const generation = ++this.generation;
      this.phase = "preflighting";
      this.requestSnapshot = snapshot;
      this.error = null;
      try {
        const result = await api.preflightBatch(request);
        if (generation !== this.generation || snapshot !== this.requestSnapshot) return null;
        this.preflight = result;
        if (result.ok) {
          this.phase = "ready";
          this.clientRequestId = crypto.randomUUID();
          this.warningDigest = (result.warning_codes ?? []).join("\u001f");
          this.pendingCreateRequest = null;
        } else {
          this.phase = "blocked";
          this.clientRequestId = null;
        }
        this.confirmedWarningDigest = null;
        return result;
      } catch (error) {
        if (generation === this.generation) {
          this.phase = "editing";
          this.error = error instanceof Error ? error.message : "预检失败";
        }
        throw error;
      }
    },
    confirmWarnings(confirmed: boolean): void {
      this.confirmedWarningDigest = confirmed ? this.warningDigest : null;
    },
    async createBatch(): Promise<BatchInfo> {
      const replayRequest = this.canReplayCreate ? this.pendingCreateRequest : null;
      if (!replayRequest && (!this.preflight || !this.clientRequestId || !this.canCreate)) {
        throw new Error("当前预检尚未允许创建批次");
      }
      const request = replayRequest ?? {
        preflight_id: this.preflight!.preflight_id,
        client_request_id: this.clientRequestId!,
        acknowledged_warning_codes: this.preflight!.warning_codes ?? [],
      };
      this.pendingCreateRequest = request;
      this.phase = "creating";
      this.error = null;
      try {
        const batch = await api.createBatch(request);
        this.phase = "attached";
        this.pendingCreateRequest = null;
        return batch;
      } catch (error) {
        if (error instanceof ApiError && error.code === "warning_acknowledgement_required" && error.preflight) {
          this.adoptPreflight(error.preflight);
        } else if (error instanceof ApiError && error.code === "preflight_stale") {
          this.resetIdentity("预检已失效，请重新预检");
        } else if (isAuthoritativeMutationRejection(error)) {
          this.phase = "ready";
          this.pendingCreateRequest = null;
          this.error = error instanceof Error ? error.message : "创建批次失败";
        } else {
          this.phase = "create-uncertain";
          this.error = "创建结果未知；只能使用同一请求标识重放";
        }
        throw error;
      }
    },
    async retryFailed(batchId: string): Promise<BatchInfo> {
      const replayRequest = this.canReplayRetry ? this.pendingRetryRequest : null;
      if (replayRequest && this.retrySourceBatchId !== batchId) {
        throw new Error("重试恢复身份与当前批次不匹配");
      }
      if (!replayRequest && this.createLocked) {
        throw new Error("已有创建或重试请求正在处理，不能发起竞争操作");
      }
      const request = replayRequest ?? { client_request_id: crypto.randomUUID() };
      this.pendingRetryRequest = request;
      this.retrySourceBatchId = batchId;
      this.phase = "retrying";
      this.error = null;
      try {
        const batch = await api.retryFailed(batchId, request);
        this.phase = "attached";
        this.pendingRetryRequest = null;
        this.retrySourceBatchId = null;
        return batch;
      } catch (error) {
        if (isAuthoritativeMutationRejection(error)) {
          this.phase = "attached";
          this.pendingRetryRequest = null;
          this.retrySourceBatchId = null;
          this.error = error instanceof Error ? error.message : "重试失败";
        } else {
          this.phase = "retry-uncertain";
          this.error = "重试结果未知；只能使用同一请求标识重放以确认批次身份";
        }
        throw error;
      }
    },
    adoptPreflight(preflight: BatchPreflightResult): void {
      this.preflight = preflight;
      this.phase = preflight.ok ? "ready" : "blocked";
      this.clientRequestId = preflight.ok ? crypto.randomUUID() : null;
      this.warningDigest = (preflight.warning_codes ?? []).join("\u001f");
      this.confirmedWarningDigest = null;
      this.pendingCreateRequest = null;
      this.pendingRetryRequest = null;
      this.retrySourceBatchId = null;
    },
  },
});

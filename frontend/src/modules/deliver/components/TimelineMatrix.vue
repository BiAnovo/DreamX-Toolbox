<script setup lang="ts">
import {
  ArrowDownAZ,
  ArrowDownZA,
  ArrowUpDown,
  Check,
  CheckCheck,
  Eraser,
  Eye,
  EyeOff,
  Filter,
  Search,
  Scissors,
  Sliders,
  Tags,
  X,
} from "@lucide/vue";
import { NPopover, NSelect, NTooltip } from "naive-ui";
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";

import type { AudioRoleMapping, DeliveryEntry, TimelineSummary } from "@/api/types";
import { useAppFeedback } from "@/composables/useAppFeedback";
import { useI18n } from "@/i18n";
import { validateBasename } from "@/domain/filenames";
import { displayTrackExpression, trackExpressionForStore } from "@/domain/track-expression";
import { deliveryCode, deliveryName, deliveryShortName, orderDeliveryDisplayIds } from "@/domain/versions";
import { useDeliveryStore } from "@/stores/delivery";
import { useProfileStore } from "@/stores/profiles";
import { useWorkspaceStore } from "@/stores/workspace";

const emit = defineEmits<{
  "filter-change": [timelineIds: string[]];
  "filter-state-change": [active: boolean];
}>();

const workspace = useWorkspaceStore();
const profiles = useProfileStore();
const delivery = useDeliveryStore();
const feedback = useAppFeedback();
const { bi } = useI18n();

const showInternal = ref(false);
const timelineScope = ref<"all" | "delivery" | "attention">("all");
const timelineSort = ref<"asc" | "desc" | null>(null);
const timelineSearch = ref("");
const selectedSuffixFields = ref<string[]>([]);
const suffixPopoverOpen = ref(false);
const searchInputRef = ref<HTMLInputElement | null>(null);

/* Drag-to-paint matrix selection (DAW / Resolve style) */
const isPainting = ref(false);
const paintTargetChecked = ref(true);

function endPainting(): void {
  isPainting.value = false;
}

onMounted(() => {
  window.addEventListener("pointerup", endPainting);
  window.addEventListener("pointercancel", endPainting);
});

onBeforeUnmount(() => {
  window.removeEventListener("pointerup", endPainting);
  window.removeEventListener("pointercancel", endPainting);
});

function startPaintPad(event: PointerEvent, row: TimelineSummary, versionId: string): void {
  if (event.button !== 0 || locked.value || !isVersionEligible(row, versionId)) return;
  event.preventDefault();
  const nextChecked = !delivery.isSelected(row.timeline_id, versionId);
  isPainting.value = true;
  paintTargetChecked.value = nextChecked;
  delivery.setVersion(row.timeline_id, versionId, nextChecked);
}

function enterPaintPad(row: TimelineSummary, versionId: string): void {
  if (!isPainting.value || locked.value || !isVersionEligible(row, versionId)) return;
  if (delivery.isSelected(row.timeline_id, versionId) !== paintTargetChecked.value) {
    delivery.setVersion(row.timeline_id, versionId, paintTargetChecked.value);
  }
}

function togglePadByKeyboard(row: TimelineSummary, versionId: string): void {
  if (locked.value || !isVersionEligible(row, versionId)) return;
  delivery.setVersion(row.timeline_id, versionId, !delivery.isSelected(row.timeline_id, versionId));
}

function handleSearchKeydown(event: KeyboardEvent): void {
  if (event.key === "Backspace" && timelineSearch.value === "" && selectedSuffixFields.value.length > 0) {
    selectedSuffixFields.value = selectedSuffixFields.value.slice(0, -1);
  } else if (event.key === "Escape") {
    suffixPopoverOpen.value = false;
    searchInputRef.value?.blur();
  }
}

const selectedRowIds = ref<Set<string>>(new Set());
const activePopoverTimelineId = ref<string | null>(null);
const basenamePopoverOpen = ref(false);
const basenameFieldDraft = ref("_v1");
const applyingRoleTimelineId = ref<string | null>(null);
const applyingAllRoles = ref(false);

const trackDraft = reactive({
  dia: "",
  bgm: "",
  raw: "",
  subtitle: null as number | null,
});

const FINAL_VERSION = "0_成片";
const DELIVERY_TIMELINE_NAME = /^\d+(?:\s*[+＋]\s*\d+)?$/u;

const locked = computed(() => delivery.createLocked);
const timelines = computed(() => workspace.inventory?.timelines ?? []);

function isDeliveryTimelineName(name: string): boolean {
  return DELIVERY_TIMELINE_NAME.test(name.trim());
}

function isRoleMissing(row: TimelineSummary, role: "dia" | "bgm"): boolean {
  return role === "dia" ? (row.dialogue_track_count ?? 0) === 0 : (row.bgm_track_count ?? 0) === 0;
}

function needsAttention(row: TimelineSummary): boolean {
  if (row.is_internal) return false;
  return !row.compliant || isRoleMissing(row, "dia") || isRoleMissing(row, "bgm") || (row.errors?.length ?? 0) > 0;
}

const deliveryEntries = computed<DeliveryEntry[]>(() => {
  const entries = profiles.selected?.entries ?? [];
  if (entries.length > 0) {
    return [...entries]
      .sort((left, right) => left.number - right.number)
      .map((entry, index) => ({ ...entry, number: index + 1 }));
  }
  return orderDeliveryDisplayIds(workspace.versions.map((version) => version.id)).flatMap((id, index) => {
    const version = workspace.versions.find((item) => item.id === id);
    return version
      ? [{
          id,
          number: index + 1,
          name: deliveryName(id),
          folder_name: deliveryShortName(id),
          directory: "",
          include_dia: id !== "5_SRT",
          include_bgm: !["1_纯净版", "2_有字幕版", "4_人声音效版", "5_SRT"].includes(id),
          include_ots: !["1_纯净版", "2_有字幕版", "5_SRT"].includes(id),
          include_raw: false,
          artifact: id === "5_SRT" ? "srt" : id === "1_纯净版" ? "video_srt" : "video",
          render_preset: version.preset ?? null,
        }]
      : [];
  });
});

watch(
  () => deliveryEntries.value.map((entry) => entry.id),
  (ids) => delivery.pruneSelections(ids),
  { immediate: true },
);

function codeFor(entry: DeliveryEntry, index: number): string {
  if (profiles.selected?.entries?.length) return `S${index + 1}`;
  return deliveryCode(entry.id);
}

function shortLabelFor(entry: DeliveryEntry): string {
  const raw = entry.folder_name || entry.name;
  const builtinNames = new Set(["0_成片", "1_纯净版", "2_有字幕版", "3_无字幕完整版", "4_人声音效版", "5_SRT"]);
  if (builtinNames.has(entry.id) && raw === deliveryName(entry.id)) {
    return deliveryShortName(entry.id);
  }
  return raw.replace(/^\d+[、.\s]+/u, "") || raw;
}

const visibleBaseTimelines = computed(() =>
  timelines.value.filter((tl) => showInternal.value || !tl.is_internal),
);

const attentionCount = computed(() =>
  visibleBaseTimelines.value.filter((tl) => needsAttention(tl)).length,
);

function underscoreFields(name: string): string[] {
  return [...new Set(name.split("_").slice(1).map((field) => field.trim()).filter((field) => field.length > 0))];
}

const suffixFieldStats = computed(() => {
  const counts = new Map<string, number>();
  for (const tl of visibleBaseTimelines.value) {
    for (const field of underscoreFields(tl.name)) {
      counts.set(field, (counts.get(field) ?? 0) + 1);
    }
  }
  return [...counts.entries()]
    .sort((left, right) => right[1] - left[1] || left[0].localeCompare(right[0], "zh-CN", { caseFirst: "upper" }))
    .map(([field, count]) => ({ field, count }));
});

watch(suffixFieldStats, (stats) => {
  const available = new Set(stats.map((item) => item.field));
  const pruned = selectedSuffixFields.value.filter((field) => available.has(field));
  if (pruned.length !== selectedSuffixFields.value.length) {
    selectedSuffixFields.value = pruned;
  }
});

function toggleSuffixField(field: string): void {
  if (selectedSuffixFields.value.includes(field)) {
    selectedSuffixFields.value = selectedSuffixFields.value.filter((item) => item !== field);
  } else {
    selectedSuffixFields.value = [...selectedSuffixFields.value, field];
  }
}

function clearSuffixFields(): void {
  selectedSuffixFields.value = [];
}

const filtered = computed(() => {
  const terms = timelineSearch.value.trim().toLocaleLowerCase("zh-CN").split(/\s+/u).filter(Boolean);
  const activeSuffixes = selectedSuffixFields.value;
  const result = visibleBaseTimelines.value.filter((tl) => {
    if (timelineScope.value === "delivery" && !isDeliveryTimelineName(tl.name)) return false;
    if (timelineScope.value === "attention" && !needsAttention(tl)) return false;
    if (activeSuffixes.length > 0) {
      const fields = underscoreFields(tl.name);
      if (!activeSuffixes.some((suffix) => fields.includes(suffix))) return false;
    }
    if (terms.length === 0) return true;
    const basename = delivery.basenames[tl.timeline_id] ?? "";
    const searchable = `${tl.name} ${tl.timeline_id} ${basename}`.toLocaleLowerCase("zh-CN");
    return terms.every((term) => searchable.includes(term));
  });
  if (timelineSort.value) {
    const dir = timelineSort.value === "asc" ? 1 : -1;
    result.sort((a, b) => a.name.localeCompare(b.name, "zh-CN") * dir);
  }
  return result;
});

const timelineFilterActive = computed(() =>
  showInternal.value
  || timelineScope.value !== "all"
  || selectedSuffixFields.value.length > 0
  || timelineSearch.value.trim().length > 0,
);

watch(
  [filtered, timelineFilterActive],
  ([rows, active]) => {
    emit("filter-change", rows.map((row) => row.timeline_id));
    emit("filter-state-change", active);
  },
  { immediate: true },
);

watch(timelines, (rows) => {
  const valid = new Set(rows.map((row) => row.timeline_id));
  const next = new Set([...selectedRowIds.value].filter((id) => valid.has(id)));
  if (next.size !== selectedRowIds.value.size) selectedRowIds.value = next;
});

function isVersionEligible(timeline: TimelineSummary, versionId: string): boolean {
  if (timeline.is_internal) return false;
  const entry = deliveryEntries.value.find((item) => item.id === versionId);
  if (entry?.artifact === "srt" || versionId === "5_SRT") {
    const subtitleCount = timeline.subtitle_track_count
      ?? (timeline.tracks ?? []).filter((track) => track.kind.toLocaleLowerCase() === "subtitle").length;
    return subtitleCount > 0;
  }
  if (!workspace.versions.some((version) => version.id === versionId)) return timeline.compliant;
  if (timeline.eligible_versions !== undefined) return (timeline.eligible_versions as string[]).includes(versionId);
  return timeline.compliant;
}

function ineligibleReason(timeline: TimelineSummary, entry: DeliveryEntry): string {
  if (timeline.is_internal) return "内部临时时间线不可导出";
  if (entry.artifact === "srt" || entry.id === "5_SRT") return "该时间线未检测到字幕轨，无法导出 SRT";
  return timelineIssueText(timeline) || "该时间线轨道未就绪，请先检查音轨映射";
}

function eligibleRows(versionId: string): TimelineSummary[] {
  return filtered.value.filter((tl) => isVersionEligible(tl, versionId));
}

function isColumnAllSelected(versionId: string): boolean {
  const eligible = eligibleRows(versionId);
  return eligible.length > 0 && eligible.every((tl) => delivery.isSelected(tl.timeline_id, versionId));
}

function toggleColumn(versionId: string): void {
  if (locked.value) return;
  const eligible = eligibleRows(versionId);
  if (eligible.length === 0) return;
  const allOn = isColumnAllSelected(versionId);
  delivery.setColumn(eligible, versionId, !allOn);
}

function eligibleEntriesForRow(row: TimelineSummary): DeliveryEntry[] {
  return deliveryEntries.value.filter((entry) => isVersionEligible(row, entry.id));
}

function rowVersionSelectionState(row: TimelineSummary): "none" | "partial" | "all" {
  const eligible = eligibleEntriesForRow(row);
  if (eligible.length === 0) return "none";
  const selected = eligible.filter((entry) => delivery.isSelected(row.timeline_id, entry.id)).length;
  if (selected === 0) return "none";
  return selected === eligible.length ? "all" : "partial";
}

function toggleRowAllVersions(row: TimelineSummary): void {
  if (locked.value || row.is_internal) return;
  const eligible = eligibleEntriesForRow(row);
  if (eligible.length === 0) return;
  const nextChecked = rowVersionSelectionState(row) !== "all";
  for (const entry of eligible) {
    delivery.setVersion(row.timeline_id, entry.id, nextChecked);
  }
}

const selectableCells = computed(() =>
  deliveryEntries.value.flatMap((entry) =>
    eligibleRows(entry.id).map((timeline) => ({ timeline, versionId: entry.id })),
  ),
);

const allMatrixSelected = computed(
  () =>
    selectableCells.value.length > 0 &&
    selectableCells.value.every(({ timeline, versionId }) => delivery.isSelected(timeline.timeline_id, versionId)),
);

function toggleAllMatrix(): void {
  if (locked.value || selectableCells.value.length === 0) return;
  const next = !allMatrixSelected.value;
  for (const { timeline, versionId } of selectableCells.value) {
    delivery.setVersion(timeline.timeline_id, versionId, next);
  }
}

function clearAllJobs(): void {
  if (locked.value) return;
  for (const tl of timelines.value) {
    for (const versionId of [...(delivery.selections[tl.timeline_id] ?? [])]) {
      delivery.setVersion(tl.timeline_id, versionId, false);
    }
  }
}

/* Row selection for bulk actions */
const selectableFilteredRows = computed(() => filtered.value.filter((row) => !row.is_internal));
const allFilteredRowsChecked = computed(
  () =>
    selectableFilteredRows.value.length > 0 &&
    selectableFilteredRows.value.every((row) => selectedRowIds.value.has(row.timeline_id)),
);

function toggleHeaderRowCheck(): void {
  const next = new Set(selectedRowIds.value);
  if (allFilteredRowsChecked.value) {
    for (const row of selectableFilteredRows.value) next.delete(row.timeline_id);
  } else {
    for (const row of selectableFilteredRows.value) next.add(row.timeline_id);
  }
  selectedRowIds.value = next;
}

function toggleRowCheck(timelineId: string): void {
  const next = new Set(selectedRowIds.value);
  if (next.has(timelineId)) next.delete(timelineId);
  else next.add(timelineId);
  selectedRowIds.value = next;
}

function clearRowSelection(): void {
  selectedRowIds.value = new Set();
}

function bulkSelectVersions(checked: boolean): void {
  if (locked.value) return;
  for (const tl of timelines.value) {
    if (!selectedRowIds.value.has(tl.timeline_id) || tl.is_internal) continue;
    for (const entry of deliveryEntries.value) {
      if (checked && !isVersionEligible(tl, entry.id)) continue;
      delivery.setVersion(tl.timeline_id, entry.id, checked);
    }
  }
}

/* Timeline status & metadata helpers */
function timelineIssueText(row: TimelineSummary | undefined): string {
  if (!row) return "";
  return [...new Set((row.errors ?? []).filter(Boolean))].join("；");
}

function statusTone(row: TimelineSummary): "ready" | "warn" | "err" | "muted" {
  if (row.is_internal) return "muted";
  if (isRoleMissing(row, "dia") || isRoleMissing(row, "bgm")) {
    return "warn";
  }
  return row.compliant ? "ready" : "err";
}

function statusText(row: TimelineSummary): string {
  if (row.is_internal) return "内部副本";
  if (isRoleMissing(row, "dia") || isRoleMissing(row, "bgm")) {
    return isVersionEligible(row, FINAL_VERSION) ? "仅成片可导" : "待映射音轨";
  }
  return row.compliant ? "全规格就绪" : "轨道异常";
}

function statusTooltip(row: TimelineSummary): string {
  if (row.is_internal) return bi("内部临时时间线（不可导出）", "Internal temp timeline (not exportable)");
  const trackCounts = bi(
    `${row.audio_track_count ?? 0} 音轨 · ${row.subtitle_track_count ?? subtitleTracks(row).length} 字幕轨`,
    `${row.audio_track_count ?? 0} audio · ${row.subtitle_track_count ?? subtitleTracks(row).length} subtitle`,
  );
  const missing: string[] = [];
  if (isRoleMissing(row, "dia")) missing.push("DIA");
  if (isRoleMissing(row, "bgm")) missing.push("BGM");
  if (missing.length > 0) {
    const prefix = isVersionEligible(row, FINAL_VERSION)
      ? bi("仅成片可导", "Final cut only")
      : bi("待映射音轨", "Unmapped audio");
    return `${prefix} · ${bi("未映射", "Missing")} ${missing.join(" / ")} (${trackCounts})`;
  }
  if (row.compliant) {
    return `${bi("全规格就绪", "All specs ready")} (${trackCounts})`;
  }
  const detail = timelineIssueText(row);
  return detail ? `${bi("轨道异常", "Track error")} · ${detail}` : `${bi("轨道异常", "Track error")} (${trackCounts})`;
}

function subtitleTracks(row: TimelineSummary) {
  return (row.tracks ?? []).filter((track) => track.kind.toLocaleLowerCase() === "subtitle");
}

function subtitleOptionsFor(row: TimelineSummary) {
  return subtitleTracks(row).map((track) => ({
    label: `S${track.index} · ${track.name || `字幕 ${track.index}`}`,
    value: track.index,
  }));
}

function compactTrackLabel(expression: string | undefined): string {
  const text = displayTrackExpression(expression ?? "");
  return text || "—";
}

function subtitlePillLabel(row: TimelineSummary): string {
  const subs = subtitleTracks(row);
  if (subs.length === 0) return "无";
  const selected = delivery.subtitleTrackFor(row.timeline_id);
  if (selected !== null) return `S${selected}`;
  return subs.length === 1 ? `S${subs[0]!.index}` : `选(${subs.length})`;
}

/* Basename validation & bulk remove suffix */
const basenameErrors = computed(() =>
  new Map(
    timelines.value.flatMap((row) => {
      const err = validateBasename(delivery.basenames[row.timeline_id] ?? "");
      return err ? [[row.timeline_id, err] as const] : [];
    }),
  ),
);

function removeBasenameField(scope: "selected" | "filtered"): void {
  if (locked.value) return;
  const field = basenameFieldDraft.value.trim();
  if (!field) {
    feedback.message.error("请输入要去除的后缀字段，例如 _v1");
    return;
  }
  const escaped = field.replace(/[.*+?^${}()|[\]\\]/gu, "\\$&");
  const pattern = new RegExp(`[_-]?${escaped}`, "gu");
  const targets = scope === "selected" && selectedRowIds.value.size > 0
    ? timelines.value.filter((tl) => selectedRowIds.value.has(tl.timeline_id) && !tl.is_internal)
    : filtered.value.filter((tl) => !tl.is_internal);

  let changed = 0;
  for (const tl of targets) {
    const current = delivery.basenames[tl.timeline_id] ?? "";
    if (!current.includes(field)) continue;
    delivery.setBasename(tl.timeline_id, current.replace(pattern, ""));
    changed += 1;
  }
  basenamePopoverOpen.value = false;
  if (changed > 0) {
    feedback.message.success(`已从 ${changed} 条交付文件名中去除“${field}”`);
  } else {
    feedback.message.warning(`未在目标文件名中找到“${field}”`);
  }
}

/* Role mapping validation & popover editor */
function roleMappingSummary(mapping: AudioRoleMapping): string {
  return [
    `配音 ${mapping.dia || "未填"}`,
    `音乐 ${mapping.bgm || "未填"}`,
    ...(mapping.raw?.trim() ? [`备轨 ${mapping.raw}`] : []),
  ].join("，");
}

function validateRoleMapping(row: TimelineSummary, mapping: AudioRoleMapping): string | null {
  const roles: Array<[string, string, boolean]> = [
    ["配音", mapping.dia, true],
    ["音乐", mapping.bgm, true],
    ["备轨", mapping.raw ?? "", false],
  ];
  const used = new Map<number, string>();
  const maxTrack = row.audio_track_count ?? 0;
  for (const [label, expression, required] of roles) {
    const value = expression.trim();
    if (!value) {
      if (required) return `${row.name}：${label}范围不能为空`;
      continue;
    }
    for (const part of value.toUpperCase().split(",")) {
      const normalized = part.trim();
      const rangeMatch = /^A?(\d+)\s*(?:~|-)\s*A?(\d+)$/u.exec(normalized);
      const singleMatch = /^A?(\d+)$/u.exec(normalized);
      const start = Number(rangeMatch?.[1] ?? singleMatch?.[1]);
      const end = Number(rangeMatch?.[2] ?? singleMatch?.[1]);
      if (!Number.isInteger(start) || !Number.isInteger(end)) {
        return `${row.name}：${label}范围格式无效（${expression}）`;
      }
      if (end < start) {
        return `${row.name}：${label}起始轨不能大于结束轨（A${start}~A${end}）`;
      }
      if (maxTrack > 0 && (start < 1 || end > maxTrack)) {
        return `${row.name}：${label}范围超出 A1~A${maxTrack}`;
      }
      for (let idx = start; idx <= end; idx += 1) {
        const previous = used.get(idx);
        if (previous === label) return `${row.name}：${label}重复包含 A${idx}`;
        if (previous) return `${row.name}：A${idx} 同时属于${previous}和${label}`;
        used.set(idx, label);
      }
    }
  }
  return null;
}

function openTrackPopover(row: TimelineSummary): void {
  if (locked.value || row.is_internal) return;
  const mapping = delivery.roleMappingFor(row.timeline_id);
  trackDraft.dia = displayTrackExpression(mapping.dia ?? "");
  trackDraft.bgm = displayTrackExpression(mapping.bgm ?? "");
  trackDraft.raw = displayTrackExpression(mapping.raw ?? "");
  trackDraft.subtitle = delivery.subtitleTrackFor(row.timeline_id);
  activePopoverTimelineId.value = row.timeline_id;
}

function handlePopoverVisibleChange(timelineId: string, show: boolean): void {
  if (!show && activePopoverTimelineId.value === timelineId) {
    activePopoverTimelineId.value = null;
  }
}

function commitTrackDraft(row: TimelineSummary, applyToSelected: boolean): void {
  const dia = trackExpressionForStore(trackDraft.dia);
  const bgm = trackExpressionForStore(trackDraft.bgm);
  const raw = trackExpressionForStore(trackDraft.raw);

  const targets = applyToSelected && selectedRowIds.value.size > 0
    ? timelines.value.filter((tl) => selectedRowIds.value.has(tl.timeline_id) && !tl.is_internal)
    : [row];

  for (const target of targets) {
    delivery.setTimelineRoleMapping(target.timeline_id, "dia", dia);
    delivery.setTimelineRoleMapping(target.timeline_id, "bgm", bgm);
    delivery.setTimelineRoleMapping(target.timeline_id, "raw", raw);
    if (trackDraft.subtitle !== null) {
      const hasSub = subtitleTracks(target).some((t) => t.index === trackDraft.subtitle);
      if (hasSub) delivery.setSubtitleTrack(target.timeline_id, trackDraft.subtitle);
    } else if (targets.length === 1) {
      delivery.setSubtitleTrack(target.timeline_id, null);
    }
  }

  activePopoverTimelineId.value = null;
  feedback.message.success(
    targets.length > 1
      ? `已将音轨规则批量套用到 ${targets.length} 条时间线`
      : `已更新 ${row.name} 的音轨与字幕映射`,
  );
}

const pendingRoleRows = computed(() =>
  filtered.value.filter((row) => !row.is_internal && (isRoleMissing(row, "dia") || isRoleMissing(row, "bgm"))),
);

async function applyRoleMappingToResolve(row: TimelineSummary): Promise<void> {
  if (!workspace.ready || locked.value || row.is_internal || applyingRoleTimelineId.value || applyingAllRoles.value) return;
  // Save draft first if popover is open on this row
  if (activePopoverTimelineId.value === row.timeline_id) {
    delivery.setTimelineRoleMapping(row.timeline_id, "dia", trackExpressionForStore(trackDraft.dia));
    delivery.setTimelineRoleMapping(row.timeline_id, "bgm", trackExpressionForStore(trackDraft.bgm));
    delivery.setTimelineRoleMapping(row.timeline_id, "raw", trackExpressionForStore(trackDraft.raw));
  }
  const mapping = delivery.roleMappingFor(row.timeline_id);
  const invalid = validateRoleMapping(row, mapping);
  if (invalid) {
    workspace.recordSourceNamingLog({ level: "error", title: `未应用 ${row.name} 轨道命名`, detail: invalid });
    feedback.message.error(invalid);
    return;
  }
  const confirmed = await feedback.confirm({
    title: "写入源时间线轨道命名",
    content: `将在 Resolve 中修改“${row.name}”的音频轨道名称（${roleMappingSummary(mapping)}），改名后立即重新检测。`,
    positiveText: "确认写入",
    negativeText: "取消",
  });
  if (!confirmed) return;
  applyingRoleTimelineId.value = row.timeline_id;
  activePopoverTimelineId.value = null;
  try {
    const result = await workspace.applyAudioRoleMapping(row.timeline_id, mapping);
    delivery.invalidate();
    workspace.recordSourceNamingLog({
      level: result?.refreshError ? "warning" : "success",
      title: `已应用 ${row.name} 的轨道命名`,
      detail: result?.refreshError ? `已改名，但复检失败：${result.refreshError}` : roleMappingSummary(mapping),
    });
    feedback.message.success(`已写入 ${row.name} 的轨道命名`);
  } catch (error) {
    const detail = error instanceof Error ? error.message : "应用轨道命名失败";
    workspace.recordSourceNamingLog({ level: "error", title: `未应用 ${row.name} 轨道命名`, detail });
    feedback.message.error(detail);
  } finally {
    applyingRoleTimelineId.value = null;
  }
}

async function applyBulkRoleMappings(rows: readonly TimelineSummary[]): Promise<void> {
  if (!workspace.ready || locked.value || applyingAllRoles.value || rows.length === 0) return;
  const applications = rows.map((row) => ({
    row,
    timelineId: row.timeline_id,
    roleMapping: delivery.roleMappingFor(row.timeline_id),
  }));
  const invalid = applications
    .map((item) => validateRoleMapping(item.row, item.roleMapping))
    .find((msg): msg is string => Boolean(msg));
  if (invalid) {
    feedback.message.error(invalid);
    return;
  }
  const confirmed = await feedback.confirm({
    title: "批量写入源时间线轨道命名",
    content: `将按当前映射修改 ${applications.length} 条源时间线的 Resolve 音轨名称，全部校验通过后执行。是否继续？`,
    positiveText: `写入 ${applications.length} 条`,
    negativeText: "取消",
  });
  if (!confirmed) return;
  applyingAllRoles.value = true;
  try {
    await workspace.applyAudioRoleMappings(
      applications.map((item) => ({ timelineId: item.timelineId, roleMapping: item.roleMapping })),
    );
    delivery.invalidate();
    feedback.message.success(`已批量写入 ${applications.length} 条时间线的轨道命名`);
  } catch (error) {
    feedback.message.error(error instanceof Error ? error.message : "批量写入轨道命名失败");
  } finally {
    applyingAllRoles.value = false;
  }
}

function cycleSort(): void {
  timelineSort.value = timelineSort.value === null ? "asc" : timelineSort.value === "asc" ? "desc" : null;
}

const selectedJobCount = computed(() =>
  filtered.value.reduce((total, tl) => total + (delivery.selections[tl.timeline_id]?.length ?? 0), 0),
);
const selectedTimelineCount = computed(() =>
  filtered.value.filter((tl) => (delivery.selections[tl.timeline_id]?.length ?? 0) > 0).length,
);

function openBulkTrackFromSelection(): void {
  const firstId = [...selectedRowIds.value][0];
  const target = timelines.value.find((tl) => tl.timeline_id === firstId);
  if (target) openTrackPopover(target);
}
</script>

<template>
  <section class="matrix-stage" aria-label="时间线与交付作业">
    <!-- Lightweight Toolbar -->
    <div class="stage-toolbar">
      <div class="stage-toolbar__left">
        <div class="segmented" role="group" aria-label="时间线范围筛选">
          <button
            type="button"
            class="seg-btn"
            :class="{ 'is-active': timelineScope === 'all' }"
            @click="timelineScope = 'all'"
          >
            {{ bi("全部", "All") }} <span class="mono">{{ visibleBaseTimelines.length }}</span>
          </button>
          <button
            type="button"
            class="seg-btn"
            :class="{ 'is-active': timelineScope === 'delivery' }"
            @click="timelineScope = 'delivery'"
          >
            {{ bi("仅编号成片", "Numbered Only") }}
          </button>
          <button
            type="button"
            class="seg-btn"
            :class="{ 'is-active': timelineScope === 'attention' }"
            @click="timelineScope = 'attention'"
          >
            {{ bi("待处理", "Needs Setup") }} <span v-if="attentionCount > 0" class="seg-warn mono">{{ attentionCount }}</span>
          </button>
        </div>

        <!-- Smart search + embedded underscore suffix filter (Linear / Raycast style) -->
        <NPopover
          :show="suffixPopoverOpen"
          trigger="manual"
          placement="bottom-start"
          @clickoutside="suffixPopoverOpen = false"
        >
          <template #trigger>
            <div
              class="search-combo"
              :class="{ 'is-open': suffixPopoverOpen, 'has-filters': selectedSuffixFields.length > 0 }"
              @click="searchInputRef?.focus()"
            >
              <Search :size="13" class="search-combo__icon" aria-hidden="true" />
              <span
                v-for="field in selectedSuffixFields"
                :key="field"
                class="search-chip mono"
              >
                <span>_{{ field }}</span>
                <button
                  type="button"
                  class="search-chip__x"
                  :aria-label="`移除后缀 _${field}`"
                  @click.stop="toggleSuffixField(field)"
                >
                  <X :size="10" />
                </button>
              </span>
              <input
                ref="searchInputRef"
                v-model="timelineSearch"
                type="text"
                class="search-combo__input"
                :placeholder="selectedSuffixFields.length > 0 ? bi('继续筛选…', 'Filter more…') : bi('搜索时间线、交付名或 _后缀…', 'Search timelines, filename, or _suffix…')"
                aria-label="搜索时间线或按后缀筛选"
                @focus="suffixPopoverOpen = true"
                @keydown="handleSearchKeydown"
              >
              <button
                type="button"
                class="search-combo__filter-btn"
                :class="{ 'is-active': selectedSuffixFields.length > 0 || suffixPopoverOpen }"
                :title="suffixFieldStats.length > 0 ? `按 _ 后缀筛选（检测到 ${suffixFieldStats.length} 个后缀）` : '按 _ 后缀筛选'"
                aria-label="展开后缀筛选"
                @click.stop="suffixPopoverOpen = !suffixPopoverOpen"
              >
                <Filter :size="12" />
              </button>
            </div>
          </template>

          <div class="suffix-popover">
            <div class="suffix-popover__head">
              <strong>按 _ 分隔后缀筛选</strong>
              <button
                v-if="selectedSuffixFields.length > 0"
                type="button"
                class="studio-btn studio-btn--ghost studio-btn--xs"
                @click="clearSuffixFields"
              >
                清空
              </button>
            </div>
            <div v-if="suffixFieldStats.length > 0" class="suffix-popover__grid">
              <button
                v-for="item in suffixFieldStats"
                :key="item.field"
                type="button"
                class="suffix-pill mono"
                :class="{ 'is-active': selectedSuffixFields.includes(item.field) }"
                @click="toggleSuffixField(item.field)"
              >
                <span>_{{ item.field }}</span>
                <small>{{ item.count }}</small>
              </button>
            </div>
            <p v-else class="suffix-popover__empty">
              当前工程时间线名中未检测到 <code>_</code> 后缀（如 <code>101_v5</code>、<code>102_定稿</code>）。检测到时会自动出现在这里，点击即可嵌入搜索框筛选。
            </p>
          </div>
        </NPopover>

        <NTooltip>
          <template #trigger>
            <button
              type="button"
              class="studio-btn studio-btn--ghost studio-btn--icon"
              :aria-label="timelineSort === 'asc' ? '当前正序' : timelineSort === 'desc' ? '当前倒序' : '按名称排序'"
              @click="cycleSort"
            >
              <ArrowDownAZ v-if="timelineSort === 'asc'" :size="14" />
              <ArrowDownZA v-else-if="timelineSort === 'desc'" :size="14" />
              <ArrowUpDown v-else :size="14" />
            </button>
          </template>
          {{ timelineSort === "asc" ? "名称正序（点击切倒序）" : timelineSort === "desc" ? "名称倒序（点击恢复默认）" : "按时间线名称排序" }}
        </NTooltip>

        <NTooltip>
          <template #trigger>
            <button
              type="button"
              class="studio-btn studio-btn--ghost studio-btn--icon"
              :class="{ 'is-toggle-on': showInternal }"
              aria-label="显示或隐藏内部临时时间线"
              @click="showInternal = !showInternal"
            >
              <Eye v-if="showInternal" :size="14" />
              <EyeOff v-else :size="14" />
            </button>
          </template>
          {{ showInternal ? "正在显示 __RVM 内部时间线（点击隐藏）" : "显示 __RVM 内部临时时间线" }}
        </NTooltip>

        <span class="selection-summary">
          {{ bi("已选", "Selected") }} <strong class="mono">{{ selectedTimelineCount }}</strong> {{ bi("条 ·", "timelines ·") }}
          <strong class="mono">{{ selectedJobCount }}</strong> {{ bi("个交付作业", "jobs") }}
        </span>
      </div>

      <div class="stage-toolbar__right">
        <button
          v-if="pendingRoleRows.length > 0"
          type="button"
          class="studio-btn studio-btn--accent"
          :disabled="locked || applyingAllRoles || !workspace.ready"
          @click="applyBulkRoleMappings(pendingRoleRows)"
        >
          <Tags :size="13" />
          <span>{{ bi(`应用待命名音轨 (${pendingRoleRows.length})`, `Apply Audio Tags (${pendingRoleRows.length})`) }}</span>
        </button>

        <NPopover
          v-model:show="basenamePopoverOpen"
          trigger="click"
          placement="bottom-end"
        >
          <template #trigger>
            <button type="button" class="studio-btn studio-btn--ghost" :disabled="locked">
              <Scissors :size="13" />
              <span>{{ bi("去后缀", "Strip Suffix") }}</span>
            </button>
          </template>
          <div class="mini-popover">
            <div class="mini-popover__title">
              批量去除交付文件名字段
            </div>
            <input
              v-model="basenameFieldDraft"
              type="text"
              class="studio-input studio-input--mono"
              placeholder="例如 _v1 或 _final"
              @keydown.enter.prevent="removeBasenameField('filtered')"
            >
            <div class="mini-popover__actions">
              <button
                type="button"
                class="studio-btn studio-btn--ghost"
                @click="basenamePopoverOpen = false"
              >
                取消
              </button>
              <button
                type="button"
                class="studio-btn studio-btn--accent"
                @click="removeBasenameField('filtered')"
              >
                应用到当前列表
              </button>
            </div>
          </div>
        </NPopover>

        <button
          type="button"
          class="studio-btn studio-btn--ghost"
          :disabled="locked || selectableCells.length === 0"
          @click="toggleAllMatrix"
        >
          <CheckCheck :size="13" />
          <span>{{ allMatrixSelected ? bi("取消全选", "Unselect All") : bi("全选矩阵", "Select All") }}</span>
        </button>

        <button
          v-if="selectedJobCount > 0"
          type="button"
          class="studio-btn studio-btn--ghost"
          :disabled="locked"
          @click="clearAllJobs"
        >
          <Eraser :size="13" />
          <span>{{ bi("清空", "Clear") }}</span>
        </button>
      </div>
    </div>

    <!-- Gridless Timeline List -->
    <div class="timeline-scroll" :class="{ 'is-painting': isPainting }">
      <div class="tl-header">
        <div>
          <button
            type="button"
            class="check-box"
            :class="{ 'is-checked': allFilteredRowsChecked }"
            :disabled="selectableFilteredRows.length === 0"
            title="选中行以便批量修改音轨或版本"
            aria-label="全选或取消全选行"
            @click="toggleHeaderRowCheck"
          >
            <Check v-if="allFilteredRowsChecked" :size="11" :stroke-width="3" />
          </button>
        </div>
        <div>{{ bi("时间线", "Timeline") }}</div>
        <div>{{ bi("交付文件名", "Output Basename") }}</div>
        <div>{{ bi("音轨与字幕映射（点击原地修改）", "Audio & Subtitle Tracks (Click to Edit)") }}</div>
        <div class="version-matrix-head">
          <NTooltip placement="top">
            <template #trigger>
              <button
                type="button"
                class="row-all-dot row-all-dot--head"
                :class="{ 'is-all': allMatrixSelected }"
                :disabled="locked || selectableCells.length === 0"
                aria-label="全选或清空当前全部版本"
                @click="toggleAllMatrix"
              >
                <span class="row-all-dot__pip" />
              </button>
            </template>
            点击全选 / 清空全部版本（也可按住鼠标在 S1~S{{ deliveryEntries.length }} 上直接划选）
          </NTooltip>
          <NTooltip
            v-for="(entry, index) in deliveryEntries"
            :key="entry.id"
            placement="top"
          >
            <template #trigger>
              <button
                type="button"
                class="ver-col-head mono"
                :class="{ 'is-all-on': isColumnAllSelected(entry.id) }"
                :disabled="locked || eligibleRows(entry.id).length === 0"
                @click="toggleColumn(entry.id)"
              >
                {{ codeFor(entry, index) }}
              </button>
            </template>
            点击整列全选 / 取消：{{ codeFor(entry, index) }} · {{ shortLabelFor(entry) }}
          </NTooltip>
        </div>
      </div>

      <div v-if="filtered.length === 0" class="empty-stage">
        <p v-if="timelines.length === 0">
          当前 Resolve 工程没有读取到时间线，请确认工程已打开后点击右上角「同步 Resolve」。
        </p>
        <p v-else>
          当前筛选条件下没有匹配的时间线。
        </p>
      </div>

      <div v-else class="tl-body">
        <div
          v-for="row in filtered"
          :key="row.timeline_id"
          class="tl-row"
          :class="{
            'is-selected': selectedRowIds.has(row.timeline_id),
            'is-internal': row.is_internal,
            'is-warn': statusTone(row) === 'warn',
            'is-err': statusTone(row) === 'err',
          }"
        >
          <!-- Row checkbox -->
          <div>
            <button
              type="button"
              class="check-box"
              :class="{ 'is-checked': selectedRowIds.has(row.timeline_id) }"
              :disabled="row.is_internal"
              :aria-label="`选中时间线 ${row.name}`"
              @click="toggleRowCheck(row.timeline_id)"
            >
              <Check v-if="selectedRowIds.has(row.timeline_id)" :size="11" :stroke-width="3" />
            </button>
          </div>

          <!-- Col 1: Timeline Identity (Compact Single-Line) -->
          <div class="tl-identity">
            <NTooltip placement="top-start">
              <template #trigger>
                <span class="tl-dot" :class="`is-${statusTone(row)}`" />
              </template>
              {{ statusTooltip(row) }}
            </NTooltip>
            <span class="tl-name" :title="`${row.name} (${row.timeline_id})`">{{ row.name }}</span>
            <span v-if="row.is_current" class="tl-current-tag">当前</span>
          </div>

          <!-- Col 2: Borderless inline editable output basename -->
          <div class="inline-fn-wrap">
            <NTooltip :disabled="!basenameErrors.has(row.timeline_id)">
              <template #trigger>
                <input
                  type="text"
                  class="inline-fn mono"
                  :class="{ 'is-error': basenameErrors.has(row.timeline_id) }"
                  :value="delivery.basenames[row.timeline_id] ?? ''"
                  :disabled="locked || row.is_internal"
                  :aria-label="`${row.name} 交付文件名`"
                  placeholder="输入交付文件名"
                  @input="delivery.setBasename(row.timeline_id, ($event.target as HTMLInputElement).value)"
                >
              </template>
              {{ basenameErrors.get(row.timeline_id) }}
            </NTooltip>
          </div>

          <!-- Col 3: Compact Inline Track Pills + Popover Editor -->
          <div class="track-cell">
            <NPopover
              :show="activePopoverTimelineId === row.timeline_id"
              trigger="manual"
              placement="bottom-start"
              @update:show="(show) => handlePopoverVisibleChange(row.timeline_id, show)"
              @clickoutside="handlePopoverVisibleChange(row.timeline_id, false)"
            >
              <template #trigger>
                <div class="track-pills">
                  <button
                    type="button"
                    class="track-pill"
                    :class="{
                      'is-empty': !delivery.roleMappingFor(row.timeline_id).dia,
                      'is-warn': isRoleMissing(row, 'dia') && !delivery.roleMappingFor(row.timeline_id).dia,
                      'is-editing': activePopoverTimelineId === row.timeline_id,
                    }"
                    :disabled="locked || row.is_internal"
                    @click="openTrackPopover(row)"
                  >
                    <span class="tp-k">DIA</span>
                    <span>{{ compactTrackLabel(delivery.roleMappingFor(row.timeline_id).dia) }}</span>
                  </button>

                  <button
                    type="button"
                    class="track-pill"
                    :class="{
                      'is-empty': !delivery.roleMappingFor(row.timeline_id).bgm,
                      'is-warn': isRoleMissing(row, 'bgm') && !delivery.roleMappingFor(row.timeline_id).bgm,
                      'is-editing': activePopoverTimelineId === row.timeline_id,
                    }"
                    :disabled="locked || row.is_internal"
                    @click="openTrackPopover(row)"
                  >
                    <span class="tp-k">BGM</span>
                    <span>{{ compactTrackLabel(delivery.roleMappingFor(row.timeline_id).bgm) }}</span>
                  </button>

                  <button
                    type="button"
                    class="track-pill"
                    :class="{
                      'is-empty': !delivery.roleMappingFor(row.timeline_id).raw,
                      'is-editing': activePopoverTimelineId === row.timeline_id,
                    }"
                    :disabled="locked || row.is_internal"
                    @click="openTrackPopover(row)"
                  >
                    <span class="tp-k">RAW</span>
                    <span>{{ compactTrackLabel(delivery.roleMappingFor(row.timeline_id).raw) }}</span>
                  </button>

                  <button
                    type="button"
                    class="track-pill"
                    :class="{
                      'is-warn': subtitleTracks(row).length === 0 || (subtitleTracks(row).length > 1 && delivery.subtitleTrackFor(row.timeline_id) === null),
                      'is-editing': activePopoverTimelineId === row.timeline_id,
                    }"
                    :disabled="locked || row.is_internal"
                    @click="openTrackPopover(row)"
                  >
                    <span class="tp-k">SUB</span>
                    <span>{{ subtitlePillLabel(row) }}</span>
                  </button>
                </div>
              </template>

              <div class="track-popover" @keydown.esc="activePopoverTimelineId = null">
                <div class="track-popover__head">
                  <strong>音轨与字幕映射</strong>
                  <span class="mono">{{ row.name }} · A1~A{{ row.audio_track_count ?? 0 }}</span>
                </div>

                <div class="track-popover__grid">
                  <label class="tp-field">
                    <span>配音 DIA（如 1~5）</span>
                    <input
                      v-model="trackDraft.dia"
                      type="text"
                      class="studio-input studio-input--mono"
                      placeholder="1~5"
                      @keydown.enter.prevent="commitTrackDraft(row, false)"
                    >
                  </label>
                  <label class="tp-field">
                    <span>音乐 BGM（如 6~8）</span>
                    <input
                      v-model="trackDraft.bgm"
                      type="text"
                      class="studio-input studio-input--mono"
                      placeholder="6~8"
                      @keydown.enter.prevent="commitTrackDraft(row, false)"
                    >
                  </label>
                </div>

                <label class="tp-field">
                  <span>备轨 RAW（可留空，多段用逗号如 9,11~12）</span>
                  <input
                    v-model="trackDraft.raw"
                    type="text"
                    class="studio-input studio-input--mono"
                    placeholder="留空表示无备轨"
                    @keydown.enter.prevent="commitTrackDraft(row, false)"
                  >
                </label>

                <div v-if="subtitleTracks(row).length > 0" class="tp-field">
                  <span>导出字幕轨</span>
                  <NSelect
                    size="small"
                    clearable
                    :value="trackDraft.subtitle"
                    :options="subtitleOptionsFor(row)"
                    placeholder="选择字幕轨"
                    @update:value="(val) => { trackDraft.subtitle = val === null ? null : Number(val); }"
                  />
                </div>
                <div v-else class="tp-sub-empty">
                  该时间线无字幕轨
                </div>

                <div class="track-popover__foot">
                  <div class="track-popover__foot-left">
                    <button
                      v-if="selectedRowIds.size > 1"
                      type="button"
                      class="studio-btn studio-btn--ghost studio-btn--xs"
                      @click="commitTrackDraft(row, true)"
                    >
                      套用到已选 {{ selectedRowIds.size }} 行
                    </button>
                    <button
                      type="button"
                      class="studio-btn studio-btn--ghost studio-btn--xs"
                      :disabled="!workspace.ready || applyingRoleTimelineId === row.timeline_id"
                      title="直接把当前范围写入 Resolve 源时间线的音轨名称"
                      @click="applyRoleMappingToResolve(row)"
                    >
                      写入源轨名
                    </button>
                  </div>
                  <div class="track-popover__foot-right">
                    <button
                      type="button"
                      class="studio-btn studio-btn--ghost studio-btn--xs"
                      @click="activePopoverTimelineId = null"
                    >
                      取消
                    </button>
                    <button
                      type="button"
                      class="studio-btn studio-btn--accent studio-btn--xs"
                      @click="commitTrackDraft(row, false)"
                    >
                      应用
                    </button>
                  </div>
                </div>
              </div>
            </NPopover>
          </div>

          <!-- Col 4: Studio Console-Style Version Pads (supports drag-to-paint + subtle dot toggle) -->
          <div class="version-matrix-row">
            <NTooltip placement="top">
              <template #trigger>
                <button
                  type="button"
                  class="row-all-dot"
                  :class="`is-${rowVersionSelectionState(row)}`"
                  :disabled="locked || row.is_internal || eligibleEntriesForRow(row).length === 0"
                  :aria-pressed="rowVersionSelectionState(row) === 'all'"
                  :aria-label="`横向一键全选或取消 ${row.name} 的全部可用版本`"
                  @click="toggleRowAllVersions(row)"
                >
                  <span class="row-all-dot__pip" />
                </button>
              </template>
              {{
                rowVersionSelectionState(row) === "all"
                  ? `整行已全选 · 点击清空 ${row.name}`
                  : `点击一键全选 ${row.name}（S1~S${deliveryEntries.length}），或按住鼠标横向划选`
              }}
            </NTooltip>
            <NTooltip
              v-for="(entry, index) in deliveryEntries"
              :key="entry.id"
              placement="top"
            >
              <template #trigger>
                <button
                  type="button"
                  class="ver-pad mono"
                  :class="{ 'is-on': isVersionEligible(row, entry.id) && delivery.isSelected(row.timeline_id, entry.id) }"
                  :disabled="locked || !isVersionEligible(row, entry.id)"
                  :aria-pressed="delivery.isSelected(row.timeline_id, entry.id)"
                  @pointerdown="startPaintPad($event, row, entry.id)"
                  @pointerenter="enterPaintPad(row, entry.id)"
                  @keydown.enter.prevent="togglePadByKeyboard(row, entry.id)"
                  @keydown.space.prevent="togglePadByKeyboard(row, entry.id)"
                >
                  {{ codeFor(entry, index) }}
                </button>
              </template>
              {{
                isVersionEligible(row, entry.id)
                  ? `${codeFor(entry, index)} · ${shortLabelFor(entry)}`
                  : ineligibleReason(row, entry)
              }}
            </NTooltip>
          </div>
        </div>
      </div>
    </div>

    <!-- Floating Bulk Action Pill -->
    <div class="bulk-float" :class="{ 'is-visible': selectedRowIds.size > 0 }">
      <span class="bulk-float__count mono">已选 {{ selectedRowIds.size }} 条</span>
      <button
        type="button"
        class="studio-btn studio-btn--ghost studio-btn--xs"
        :disabled="locked"
        @click="openBulkTrackFromSelection"
      >
        <Sliders :size="12" />
        <span>统一音轨</span>
      </button>
      <button
        type="button"
        class="studio-btn studio-btn--accent studio-btn--xs"
        :disabled="locked"
        @click="bulkSelectVersions(true)"
      >
        全选版本
      </button>
      <button
        type="button"
        class="studio-btn studio-btn--ghost studio-btn--xs"
        :disabled="locked"
        @click="bulkSelectVersions(false)"
      >
        清空版本
      </button>
      <button
        type="button"
        class="studio-btn studio-btn--ghost studio-btn--xs"
        @click="clearRowSelection"
      >
        取消
      </button>
    </div>
  </section>
</template>

<style scoped lang="scss">
.matrix-stage {
  position: relative;
  display: flex;
  flex: 1 1 auto;
  min-height: 0;
  flex-direction: column;
  background: var(--bg-canvas);
}

.stage-toolbar {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 20px;
  border-bottom: 1px solid var(--border-hairline);
  flex-wrap: wrap;
}

.stage-toolbar__left,
.stage-toolbar__right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.segmented {
  display: inline-flex;
  padding: 2px;
  border: 1px solid var(--border-hairline);
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
}

.seg-btn {
  display: inline-flex;
  height: 24px;
  align-items: center;
  gap: 5px;
  padding: 0 9px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--text-muted);
  font-size: 11.5px;
  font-weight: 500;
  transition: all 120ms ease;
}

.seg-btn:hover {
  color: var(--text-secondary);
}

.seg-btn.is-active {
  background: var(--bg-active);
  color: var(--text-primary);
}

.seg-warn {
  padding: 0 5px;
  border-radius: 99px;
  background: var(--tone-warning-soft);
  color: var(--tone-warning);
  font-size: 10.5px;
}

/* Smart Search Combo with Embedded Suffix Chips */
.search-combo {
  display: inline-flex;
  min-width: 224px;
  max-width: 380px;
  min-height: 28px;
  align-items: center;
  gap: 5px;
  padding: 2px 4px 2px 9px;
  border: 1px solid var(--border-hairline);
  border-radius: var(--radius-sm);
  background: var(--bg-input);
  cursor: text;
  transition: border-color 140ms ease, background-color 140ms ease, box-shadow 140ms ease;
}

.search-combo:hover {
  border-color: var(--border-subtle);
  background: var(--bg-input-hover);
}

.search-combo.is-open,
.search-combo:focus-within {
  border-color: var(--accent-border);
  background: var(--bg-input-focus);
  box-shadow: 0 0 0 2px rgb(94 158 255 / 14%);
}

.search-combo__icon {
  flex: 0 0 auto;
  color: var(--text-muted);
}

.search-chip {
  display: inline-flex;
  height: 20px;
  flex: 0 0 auto;
  align-items: center;
  gap: 3px;
  padding: 0 4px 0 6px;
  border: 1px solid var(--accent-border);
  border-radius: 4px;
  background: var(--accent-soft);
  color: #bfd8ff;
  font-size: 11px;
}

.search-chip__x {
  display: inline-flex;
  width: 14px;
  height: 14px;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 0;
  border-radius: 3px;
  background: transparent;
  color: #8ab8ff;
}

.search-chip__x:hover {
  background: rgb(255 255 255 / 10%);
  color: #fff;
}

.search-combo__input {
  width: 150px;
  min-width: 80px;
  flex: 1 1 auto;
  height: 22px;
  padding: 0;
  border: 0;
  background: transparent;
  color: var(--text-primary);
  font-size: 12px;
}

.search-combo__input::placeholder {
  color: var(--text-muted);
}

.search-combo__input:focus {
  outline: none;
}

.search-combo__filter-btn {
  display: inline-flex;
  width: 22px;
  height: 22px;
  flex: 0 0 22px;
  align-items: center;
  justify-content: center;
  padding: 0;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--text-muted);
  transition: all 120ms ease;
}

.search-combo__filter-btn:hover {
  background: rgb(255 255 255 / 7%);
  color: var(--text-primary);
}

.search-combo__filter-btn.is-active {
  color: var(--accent);
}

.studio-btn--icon {
  width: 28px;
  height: 28px;
  padding: 0;
}

.studio-btn--xs {
  height: 25px;
  padding: 0 8px;
  font-size: 11.5px;
}

.is-toggle-on {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent);
}

.selection-summary {
  margin-left: 4px;
  color: var(--text-muted);
  font-size: 12px;
}

.selection-summary strong {
  color: var(--text-secondary);
  font-weight: 600;
}

/* Gridless Scrollable List */
.timeline-scroll {
  flex: 1 1 auto;
  min-height: 0;
  overflow: auto;
  padding: 0 20px 64px;
}

.timeline-scroll.is-painting {
  user-select: none;
}

.tl-header,
.tl-row {
  display: grid;
  min-width: 990px;
  grid-template-columns:
    28px
    minmax(175px, 1.15fr)
    minmax(150px, 0.95fr)
    315px
    minmax(300px, auto);
  align-items: center;
  gap: 14px;
}

.tl-header {
  position: sticky;
  z-index: var(--z-sticky);
  top: 0;
  height: 36px;
  border-bottom: 1px solid var(--border-subtle);
  background: var(--bg-canvas);
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 500;
  letter-spacing: 0.02em;
}

.tl-row {
  min-height: 38px;
  padding: 4px 0;
  border-bottom: 1px solid var(--border-hairline);
  transition: background-color 110ms ease;
}

.tl-row:hover {
  background: rgb(255 255 255 / 2.4%);
}

.tl-row.is-selected {
  background: rgb(94 158 255 / 4.8%);
}

.tl-row.is-err {
  background: rgb(239 91 103 / 3.5%);
}

.tl-row.is-internal {
  opacity: 0.56;
}

.check-box {
  display: grid;
  width: 15px;
  height: 15px;
  margin-left: 5px;
  padding: 0;
  place-items: center;
  border: 1.5px solid rgb(255 255 255 / 22%);
  border-radius: 4px;
  background: transparent;
  color: var(--bg-canvas);
  transition: all 120ms ease;
}

.check-box:hover:not(:disabled) {
  border-color: rgb(255 255 255 / 45%);
}

.check-box.is-checked {
  border-color: var(--accent);
  background: var(--accent);
}

.check-box:disabled {
  opacity: 0.25;
  cursor: not-allowed;
}

/* Identity Column (Single-Line Compact) */
.tl-identity {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 8px;
}

.tl-dot {
  width: 7px;
  height: 7px;
  flex: 0 0 7px;
  border-radius: 50%;
  cursor: help;
}

.tl-dot.is-ready {
  background: var(--tone-success);
}

.tl-dot.is-warn {
  background: var(--tone-warning);
}

.tl-dot.is-err {
  background: var(--tone-danger);
}

.tl-dot.is-muted {
  background: var(--text-muted);
  opacity: 0.55;
}

.tl-name {
  overflow: hidden;
  color: var(--text-primary);
  font-size: 13px;
  font-weight: 500;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.tl-current-tag {
  flex: 0 0 auto;
  padding: 0 5px;
  border-radius: 4px;
  background: var(--accent-soft);
  color: #a6caff;
  font-size: 10px;
  font-weight: 500;
}

/* Borderless Filename Input */
.inline-fn-wrap {
  min-width: 0;
}

.inline-fn {
  width: 100%;
  height: 28px;
  margin-left: -8px;
  padding: 0 8px;
  border: 1px solid transparent;
  border-radius: var(--radius-xs);
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  transition: background-color 130ms ease, border-color 130ms ease, color 130ms ease;
}

.inline-fn:hover:not(:disabled) {
  background: rgb(255 255 255 / 4%);
  color: var(--text-primary);
}

.inline-fn:focus {
  outline: none;
  border-color: var(--accent-border);
  background: var(--bg-input-focus);
  color: var(--text-primary);
}

.inline-fn.is-error {
  border-color: var(--tone-danger-border);
  background: var(--tone-danger-soft);
  color: #ffb3ba;
}

/* Compact Inline Track Pills */
.track-pills {
  display: flex;
  align-items: center;
  gap: 5px;
  flex-wrap: nowrap;
}

.track-pill {
  display: inline-flex;
  height: 24px;
  align-items: center;
  gap: 4px;
  padding: 0 7px;
  border: 1px solid var(--border-hairline);
  border-radius: 5px;
  background: rgb(255 255 255 / 3.5%);
  color: var(--text-secondary);
  font-family: var(--font-mono);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
  transition: all 120ms ease;
}

.track-pill:hover:not(:disabled) {
  border-color: var(--border-strong);
  background: var(--bg-hover);
  color: var(--text-primary);
}

.track-pill.is-editing {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: #bdd8ff;
}

.track-pill.is-empty {
  border-color: rgb(255 255 255 / 4.5%);
  background: transparent;
  color: var(--text-muted);
}

.track-pill.is-warn {
  border-color: var(--tone-warning-border);
  background: var(--tone-warning-soft);
  color: #f3c46b;
}

.track-pill:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}

.tp-k {
  color: var(--text-muted);
  font-size: 9.5px;
  font-weight: 600;
  letter-spacing: 0.03em;
}

/* Track Popover Editor */
.track-popover {
  display: flex;
  width: 300px;
  flex-direction: column;
  gap: 10px;
  padding: 4px 2px;
}

.track-popover__head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}

.track-popover__head strong {
  color: var(--text-primary);
  font-size: 12.5px;
  font-weight: 600;
}

.track-popover__head span {
  color: var(--text-muted);
  font-size: 11px;
}

.track-popover__grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}

.tp-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.tp-field > span {
  color: var(--text-secondary);
  font-size: 11px;
}

.tp-sub-empty {
  padding: 6px 8px;
  border-radius: var(--radius-xs);
  background: rgb(255 255 255 / 3%);
  color: var(--text-muted);
  font-size: 11.5px;
}

.track-popover__foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding-top: 4px;
  border-top: 1px solid var(--border-hairline);
}

.track-popover__foot-left,
.track-popover__foot-right {
  display: flex;
  align-items: center;
  gap: 4px;
}

/* Studio Console Version Pads */
.version-matrix-head,
.version-matrix-row {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
}

.ver-col-head {
  display: inline-flex;
  width: 44px;
  height: 24px;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 600;
  transition: all 120ms ease;
}

.ver-col-head:hover:not(:disabled) {
  background: rgb(255 255 255 / 6%);
  color: var(--text-primary);
}

.ver-col-head.is-all-on {
  color: var(--accent);
}

.ver-pad {
  display: inline-flex;
  width: 44px;
  height: 28px;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--border-hairline);
  border-radius: 6px;
  background: rgb(255 255 255 / 2.2%);
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 600;
  transition: all 120ms cubic-bezier(0.2, 0.8, 0.2, 1);
}

.ver-pad:hover:not(:disabled) {
  border-color: var(--border-strong);
  background: var(--bg-hover);
  color: var(--text-secondary);
}

.ver-pad.is-on {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  box-shadow: 0 0 10px var(--accent-glow);
  color: var(--accent);
}

.ver-pad.is-on:hover:not(:disabled) {
  background: rgb(94 158 255 / 22%);
  color: var(--accent-hover);
}

.ver-pad:disabled {
  border-style: dashed;
  opacity: 0.34;
  cursor: not-allowed;
}

/* Minimalist Row-All Status Dot (Silent until hovered/active) */
.row-all-dot {
  display: inline-grid;
  width: 20px;
  height: 24px;
  margin-right: 4px;
  padding: 0;
  place-items: center;
  border: 0;
  border-radius: 5px;
  background: transparent;
  transition: background-color 120ms ease;
}

.row-all-dot:hover:not(:disabled) {
  background: rgb(255 255 255 / 6%);
}

.row-all-dot:disabled {
  opacity: 0.22;
  cursor: not-allowed;
}

.row-all-dot__pip {
  width: 7px;
  height: 7px;
  border: 1.5px solid rgb(255 255 255 / 16%);
  border-radius: 50%;
  background: transparent;
  transition: all 140ms ease;
}

.tl-row:hover .row-all-dot:not(:disabled) .row-all-dot__pip,
.row-all-dot:hover:not(:disabled) .row-all-dot__pip {
  border-color: rgb(255 255 255 / 48%);
  transform: scale(1.12);
}

.row-all-dot.is-partial .row-all-dot__pip {
  border-color: var(--accent);
  background: rgb(94 158 255 / 26%);
  box-shadow: 0 0 8px rgb(94 158 255 / 35%);
}

.row-all-dot.is-all .row-all-dot__pip {
  border-color: var(--tone-success);
  background: var(--tone-success);
  box-shadow: 0 0 9px rgb(62 207 142 / 55%);
}

/* Suffix Filter Popover */
.suffix-pill {
  display: inline-flex;
  height: 25px;
  align-items: center;
  gap: 5px;
  padding: 0 8px;
  border: 1px solid var(--border-hairline);
  border-radius: 99px;
  background: rgb(255 255 255 / 3%);
  color: var(--text-secondary);
  font-size: 11px;
  transition: all 120ms ease;
}

.suffix-pill:hover {
  border-color: var(--border-strong);
  background: var(--bg-hover);
  color: var(--text-primary);
}

.suffix-pill.is-active {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: #b8d6ff;
}

.suffix-pill small {
  color: var(--text-muted);
  font-size: 10px;
}

.suffix-pill.is-active small {
  color: #8ab8ff;
}

.suffix-popover {
  display: flex;
  width: 276px;
  flex-direction: column;
  gap: 10px;
  padding: 2px;
}

.suffix-popover__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.suffix-popover__head strong {
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 600;
}

.suffix-popover__grid {
  display: flex;
  max-height: 200px;
  flex-wrap: wrap;
  gap: 6px;
  overflow: auto;
}

.suffix-popover__empty {
  margin: 0;
  color: var(--text-muted);
  font-size: 11.5px;
  line-height: 1.5;
}

.suffix-popover__empty code {
  padding: 1px 4px;
  border-radius: 3px;
  background: rgb(255 255 255 / 6%);
  color: var(--text-secondary);
  font-family: var(--font-mono);
}

.empty-stage {
  display: grid;
  min-height: 200px;
  place-items: center;
  color: var(--text-muted);
  font-size: 13px;
}

/* Mini Popover (Remove suffix) */
.mini-popover {
  display: flex;
  width: 240px;
  flex-direction: column;
  gap: 10px;
  padding: 2px;
}

.mini-popover__title {
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 600;
}

.mini-popover__actions {
  display: flex;
  justify-content: flex-end;
  gap: 6px;
}

/* Floating Bulk Pill */
.bulk-float {
  position: fixed;
  z-index: 40;
  bottom: 42px;
  left: 50%;
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 10px 6px 14px;
  border: 1px solid var(--border-subtle);
  border-radius: 99px;
  background: var(--bg-popover);
  box-shadow: var(--shadow-popover);
  opacity: 0;
  pointer-events: none;
  transform: translate(-50%, 14px);
  transition: opacity 170ms ease, transform 170ms cubic-bezier(0.2, 0.8, 0.2, 1);
}

.bulk-float.is-visible {
  opacity: 1;
  pointer-events: auto;
  transform: translate(-50%, 0);
}

.bulk-float__count {
  padding-right: 8px;
  border-right: 1px solid var(--border-subtle);
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 600;
}
</style>

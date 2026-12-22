<script setup lang="ts">
import {
  Copy,
  ExternalLink,
  FolderOpen,
  MoreHorizontal,
  Pencil,
  Plus,
  RefreshCw,
  Trash2,
  X,
} from "@lucide/vue";
import { NSelect, NTooltip } from "naive-ui";
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";

import { api } from "@/api/client";
import type { DeliveryEntry, DeliveryProfile, VersionContract } from "@/api/types";
import { useAppFeedback } from "@/composables/useAppFeedback";
import { useI18n } from "@/i18n";
import { localizeUserMessage } from "@/domain/log-localization";
import { deliveryName, deliveryShortName, orderDeliveryDisplayIds } from "@/domain/versions";
import { useDeliveryStore } from "@/stores/delivery";
import { useProfileStore } from "@/stores/profiles";
import { useWorkspaceStore } from "@/stores/workspace";

const profiles = useProfileStore();
const workspace = useWorkspaceStore();
const delivery = useDeliveryStore();
const feedback = useAppFeedback();
const { bi } = useI18n();

const drawerOpen = ref(false);
const editingId = ref<string | null>(null);
const highlightedEntryId = ref<string | null>(null);
const baseline = ref<string | null>(null);
const submissionError = ref<string | null>(null);
const confirmingClose = ref(false);
const rootDirectory = ref("");
const expandingRoot = ref(false);
const profileMenuOpen = ref(false);
const profileMenuBtnRef = ref<HTMLButtonElement | null>(null);
const profileMenuRef = ref<HTMLElement | null>(null);
const profileMenuStyle = ref<Record<string, string>>({});

const form = reactive({
  name: "",
  directories: {} as Record<string, string>,
  entries: [] as DeliveryEntry[],
});

const fieldErrors = reactive({
  name: null as string | null,
  directories: {} as Record<string, string>,
});

type DeliveryType = "final" | "srt" | "custom";

const deliveryTypeOptions: Array<{ label: string; value: DeliveryType }> = [
  { label: "成片", value: "final" },
  { label: "SRT", value: "srt" },
  { label: "自定义", value: "custom" },
];

const BUILTIN_FINAL_ID = "0_成片";
const BUILTIN_SRT_ID = "5_SRT";

const profileOptions = computed(() =>
  profiles.profiles.map((profile) => ({
    label: `${profile.name}（${entryCountForProfile(profile)} 项）`,
    value: profile.id,
  })),
);

const renderPresetOptions = computed(() =>
  (workspace.renderPresetCatalog?.presets ?? []).map((preset) => ({
    label: preset,
    value: preset,
  })),
);

const directoryVersions = computed(() => {
  const byId = new Map<string, VersionContract>(workspace.versions.map((version) => [version.id, version]));
  return orderDeliveryDisplayIds(workspace.versions.map((version) => version.id)).flatMap((id) => {
    const version = byId.get(id);
    return version ? [version] : [];
  });
});

function entryCountForProfile(profile: DeliveryProfile): number {
  return profile.entries?.length || directoryVersions.value.length || 6;
}

function folderNameFromPath(path: string): string | undefined {
  return path.replace(/[\\/]+$/u, "").split(/[\\/]/u).pop() || undefined;
}

function parentDirectory(path: string): string {
  const normalized = path.replace(/\\/gu, "/").replace(/\/+$/u, "");
  const slash = normalized.lastIndexOf("/");
  if (slash < 0) return "";
  const parent = normalized.slice(0, slash);
  return parent === "" ? "/" : /^[A-Za-z]:$/u.test(parent) ? `${parent}/` : parent;
}

function commonRoot(entries: readonly DeliveryEntry[]): string {
  const parents = entries.filter((entry) => entry.directory).map((entry) => parentDirectory(entry.directory));
  if (parents.length === 0) return "";
  const first = parents[0]!;
  return parents.every((parent) => parent.toLowerCase() === first.toLowerCase()) ? first : "";
}

function deliveryType(entry: DeliveryEntry): DeliveryType {
  if (entry.id === BUILTIN_FINAL_ID || entry.id.startsWith("custom_final_")) return "final";
  if (entry.id === BUILTIN_SRT_ID || entry.id.startsWith("custom_srt_") || entry.artifact === "srt") return "srt";
  return "custom";
}

function audioRulesDisabled(entry: DeliveryEntry): boolean {
  return deliveryType(entry) !== "custom";
}

const profileEntries = computed<DeliveryEntry[]>(() => {
  const profile = profiles.selected;
  if (profile?.entries?.length) {
    return [...profile.entries]
      .map((entry) => {
        const type = deliveryType(entry);
        const builtinNames = new Set(["0_成片", "1_纯净版", "2_有字幕版", "3_无字幕完整版", "4_人声音效版", "5_SRT"]);
        return {
          ...entry,
          folder_name: entry.folder_name ?? folderNameFromPath(entry.directory) ?? entry.name,
          include_dia: type === "final" ? true : type === "srt" ? false : entry.include_dia,
          include_bgm: type === "final" ? true : type === "srt" ? false : entry.include_bgm,
          include_ots: type === "final" ? true : type === "srt" ? false : (entry.include_ots ?? !["1_纯净版", "2_有字幕版", "5_SRT"].includes(entry.id)),
          include_raw: type === "final" || type === "srt" ? false : entry.include_raw,
          artifact: entry.artifact ?? (type === "srt" ? "srt" : "video"),
          name: builtinNames.has(entry.id) ? deliveryName(entry.id) : entry.name,
        };
      })
      .sort((a, b) => a.number - b.number)
      .map((entry, index) => ({ ...entry, number: index + 1 }));
  }
  return directoryVersions.value.map((version, index) => ({
    id: version.id,
    number: index + 1,
    name: deliveryName(version.id),
    folder_name: folderNameFromPath(profile?.directories?.[version.id] ?? "") ?? deliveryName(version.id),
    directory: profile?.directories?.[version.id] ?? "",
    render_preset: version.preset ?? null,
    include_dia: version.id !== "5_SRT",
    include_bgm: !["1_纯净版", "2_有字幕版", "4_人声音效版", "5_SRT"].includes(version.id),
    include_ots: !["1_纯净版", "2_有字幕版", "5_SRT"].includes(version.id),
    include_raw: false,
    artifact: version.id === "5_SRT" ? "srt" : version.id === "1_纯净版" ? "video_srt" : "video",
  }));
});

const currentRootDisplay = computed(() => commonRoot(profileEntries.value));
const locked = computed(() => delivery.createLocked);
const interactionLocked = computed(() => locked.value || profiles.busy);
const formBusy = computed(() => interactionLocked.value || expandingRoot.value);

const dirty = computed(() => {
  if (!baseline.value) return false;
  return snapshotForm() !== baseline.value;
});

function snapshotForm(): string {
  return JSON.stringify({
    name: form.name,
    rootDirectory: rootDirectory.value,
    entries: form.entries.map((entry) => ({
      id: entry.id,
      number: entry.number,
      name: entry.name,
      folder_name: entry.folder_name,
      directory: entry.directory,
      render_preset: entry.render_preset,
      include_dia: entry.include_dia,
      include_bgm: entry.include_bgm,
      include_ots: entry.include_ots,
      include_raw: entry.include_raw,
      artifact: entry.artifact,
    })),
  });
}

function clearValidation(): void {
  fieldErrors.name = null;
  fieldErrors.directories = {};
  submissionError.value = null;
}

function folderNameError(name: string): string | null {
  if (!name.trim()) return "文件夹名不能为空";
  if (
    name !== name.trim() ||
    /[<>:"/\\|?*]/u.test(name) ||
    [...name].some((char) => char.charCodeAt(0) < 32) ||
    /[. ]$/u.test(name) ||
    /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/iu.test(name)
  ) {
    return "文件夹名含非法字符或 Windows 保留名";
  }
  return null;
}

function derivedDirectory(folderName: string, baseRoot = rootDirectory.value): string {
  if (!baseRoot || folderNameError(folderName)) return "";
  const separator = baseRoot.includes("\\") ? "\\" : "/";
  return `${baseRoot.replace(/[\\/]+$/u, "")}${separator}${folderName}`;
}

function selectedDirectories(entries: readonly DeliveryEntry[] = form.entries): Record<string, string> {
  return Object.fromEntries(entries.map((entry) => [entry.id, entry.directory]));
}

function selectedRenderPresets(entries: readonly DeliveryEntry[] = form.entries): Record<string, string> {
  return Object.fromEntries(
    entries
      .filter((entry) => entry.render_preset || workspace.renderPresetSelections[entry.id])
      .map((entry) => [entry.id, entry.render_preset ?? workspace.renderPresetSelections[entry.id]!]),
  ) as Record<string, string>;
}

function chipShortLabel(entry: DeliveryEntry): string {
  const raw = entry.folder_name || entry.name;
  const builtinNames = new Set(["0_成片", "1_纯净版", "2_有字幕版", "3_无字幕完整版", "4_人声音效版", "5_SRT"]);
  if (builtinNames.has(entry.id) && raw === deliveryName(entry.id)) {
    return deliveryShortName(entry.id);
  }
  return raw.replace(/^\d+[、.\s]+/u, "") || raw;
}

function entryPresetLabel(entry: DeliveryEntry): string {
  if (deliveryType(entry) === "srt") return "复用纯净版 SRT";
  return workspace.renderPresetSelections[entry.id] ?? entry.render_preset ?? "未选预设";
}

function entryRulesSummary(entry: DeliveryEntry): string {
  if (deliveryType(entry) === "srt") return "无音轨（字幕）";
  const parts = [
    entry.include_dia ? "配音" : null,
    entry.include_bgm ? "音乐" : null,
    entry.include_ots ? "音效" : null,
    entry.include_raw ? "原始" : null,
  ].filter(Boolean);
  return parts.length ? parts.join(" / ") : "静音";
}

function applyProfileRenderPresets(profile: DeliveryProfile | null): void {
  if (!profile) return;
  const fromEntries = Object.fromEntries(
    (profile.entries ?? [])
      .filter((entry) => Boolean(entry.render_preset))
      .map((entry) => [entry.id, entry.render_preset!]),
  );
  const merged = { ...(profile.render_presets ?? {}), ...fromEntries };
  for (const [versionId, preset] of Object.entries(merged)) {
    if (workspace.renderPresetCatalog?.presets?.includes(preset)) {
      workspace.setRenderPreset(versionId, preset);
    }
  }
}

watch(
  () => profiles.selected,
  (profile) => {
    applyProfileRenderPresets(profile);
  },
  { immediate: true },
);

function selectProfile(id: string | null): void {
  if (interactionLocked.value) return;
  profiles.select(id);
  delivery.invalidate();
}

function nextCustomId(): string {
  const ids = new Set(form.entries.map((entry) => entry.id));
  let candidate = `custom_${crypto.randomUUID?.() ?? `${Date.now()}_${form.entries.length + 1}`}`;
  while (ids.has(candidate)) candidate = `custom_${Date.now()}_${Math.random().toString(16).slice(2)}`;
  return candidate;
}

function nextTypedId(type: "final" | "srt"): string {
  const ids = new Set(form.entries.map((entry) => entry.id));
  const prefix = type === "final" ? "custom_final_" : "custom_srt_";
  let candidate = `${prefix}${crypto.randomUUID?.() ?? `${Date.now()}_${form.entries.length + 1}`}`;
  while (ids.has(candidate)) candidate = `${prefix}${Date.now()}_${Math.random().toString(16).slice(2)}`;
  return candidate;
}

function isTypedCustomId(id: string): boolean {
  return id.startsWith("custom_final_") || id.startsWith("custom_srt_");
}

function openDrawer(highlightId: string | null = null, autoAdd = false): void {
  if (interactionLocked.value) return;
  const profile = profiles.selected;
  editingId.value = profile && !profile.built_in ? profile.id : null;
  form.name = profile ? `${profile.name}${profile.built_in ? " 副本" : ""}` : "自定义交付方案";
  form.entries = profileEntries.value.map((entry) => ({
    ...entry,
    render_preset: deliveryType(entry) === "srt"
      ? null
      : (workspace.renderPresetSelections[entry.id] ?? entry.render_preset ?? null),
  }));
  form.directories = selectedDirectories(form.entries);
  rootDirectory.value = commonRoot(form.entries);
  clearValidation();
  baseline.value = snapshotForm();

  if (autoAdd) {
    const added = addEntry();
    highlightedEntryId.value = added.id;
  } else {
    highlightedEntryId.value = highlightId;
  }
  drawerOpen.value = true;

  if (highlightedEntryId.value) {
    void nextTick(() => {
      document
        .querySelector<HTMLElement>(`[data-spec-card-id="${highlightedEntryId.value}"]`)
        ?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  }
}

function closeDrawerForce(): void {
  drawerOpen.value = false;
  editingId.value = null;
  highlightedEntryId.value = null;
  baseline.value = null;
  clearValidation();
}

async function requestCloseDrawer(): Promise<void> {
  if (!drawerOpen.value || formBusy.value || confirmingClose.value) return;
  if (!dirty.value) {
    closeDrawerForce();
    return;
  }
  confirmingClose.value = true;
  try {
    const confirmed = await feedback.confirm({
      title: "放弃规格修改",
      content: "当前交付规格修改尚未保存，确定放弃并关闭吗？",
      positiveText: "放弃修改",
      negativeText: "继续编辑",
    });
    if (confirmed) closeDrawerForce();
  } finally {
    confirmingClose.value = false;
  }
}

function updateFolderName(index: number, value: string): void {
  const current = form.entries[index];
  if (!current) return;
  form.entries[index] = {
    ...current,
    folder_name: value,
    name: value,
    directory: derivedDirectory(value),
  };
  form.directories = selectedDirectories();
  delete fieldErrors.directories[current.id];
  submissionError.value = null;
}

function updateEntryType(index: number, type: DeliveryType): void {
  const current = form.entries[index];
  if (!current || formBusy.value) return;
  if (type === "final") {
    const duplicate = form.entries.some((entry, idx) => idx !== index && entry.id === BUILTIN_FINAL_ID);
    form.entries[index] = {
      ...current,
      id: duplicate ? nextTypedId("final") : BUILTIN_FINAL_ID,
      artifact: "video",
      include_dia: true,
      include_bgm: true,
      include_ots: true,
      include_raw: false,
    };
  } else if (type === "srt") {
    const duplicate = form.entries.some((entry, idx) => idx !== index && entry.id === BUILTIN_SRT_ID);
    form.entries[index] = {
      ...current,
      id: duplicate ? nextTypedId("srt") : BUILTIN_SRT_ID,
      artifact: "srt",
      include_dia: false,
      include_bgm: false,
      include_ots: false,
      include_raw: false,
      render_preset: null,
    };
  } else {
    form.entries[index] = {
      ...current,
      id: current.id === BUILTIN_FINAL_ID || current.id === BUILTIN_SRT_ID || isTypedCustomId(current.id)
        ? nextCustomId()
        : current.id,
      artifact: current.artifact === "srt" ? "video" : current.artifact ?? "video",
    };
  }
  form.entries.forEach((entry, idx) => { entry.number = idx + 1; });
  form.directories = selectedDirectories();
  clearValidation();
}

function updateEntryPreset(index: number, preset: string): void {
  const current = form.entries[index];
  if (!current) return;
  form.entries[index] = { ...current, render_preset: preset };
  try {
    workspace.setRenderPreset(current.id, preset);
  } catch {
    // Custom entry preset validated on save/preflight.
  }
}

function toggleEntryRule(index: number, key: "include_dia" | "include_bgm" | "include_ots" | "include_raw"): void {
  const current = form.entries[index];
  if (!current || audioRulesDisabled(current) || formBusy.value) return;
  form.entries[index] = { ...current, [key]: !current[key] };
}

function addEntry(): DeliveryEntry {
  const number = form.entries.length + 1;
  const folderName = `自定义规格 ${number}`;
  const entry: DeliveryEntry = {
    id: nextCustomId(),
    number,
    name: folderName,
    folder_name: folderName,
    directory: derivedDirectory(folderName),
    render_preset: workspace.renderPresetCatalog?.presets?.[0] ?? null,
    include_dia: true,
    include_bgm: true,
    include_ots: true,
    include_raw: false,
    artifact: "video",
  };
  form.entries.push(entry);
  form.directories = selectedDirectories();
  clearValidation();
  return entry;
}

function removeEntry(index: number): void {
  if (form.entries.length <= 1 || formBusy.value) return;
  form.entries.splice(index, 1);
  form.entries.forEach((entry, idx) => { entry.number = idx + 1; });
  form.directories = selectedDirectories();
  clearValidation();
}

async function pickRootDirectory(fromRibbon: boolean): Promise<void> {
  if (formBusy.value || confirmingClose.value) return;
  expandingRoot.value = true;
  try {
    const initialDir = (drawerOpen.value ? rootDirectory.value : currentRootDisplay.value) || undefined;
    const selection = await api.pickDirectory(initialDir);
    if (selection.cancelled || !selection.path) return;

    const chosenPath = selection.path;
    const activeProfile = profiles.selected;

    // Direct save when picking from ribbon on a user-owned profile
    if (fromRibbon && !drawerOpen.value && activeProfile && !activeProfile.built_in) {
      const updatedEntries = profileEntries.value.map((entry) => ({
        ...entry,
        directory: derivedDirectory(entry.folder_name ?? entry.name, chosenPath),
      }));
      await profiles.update(activeProfile.id, {
        name: activeProfile.name,
        directories: selectedDirectories(updatedEntries),
        render_presets: selectedRenderPresets(updatedEntries),
        entries: updatedEntries,
        expected_revision: activeProfile.revision,
      });
      delivery.invalidate();
      feedback.message.success(`输出母目录已设为：${chosenPath}`);
      return;
    }

    if (!drawerOpen.value) openDrawer();
    rootDirectory.value = chosenPath;
    form.entries = form.entries.map((entry) => ({
      ...entry,
      directory: derivedDirectory(entry.folder_name ?? entry.name, chosenPath),
    }));
    form.directories = selectedDirectories();
    clearValidation();
    feedback.message.success(
      activeProfile?.built_in
        ? "已选定新母目录（内置预设不可直接覆盖，请点击“保存方案”存为自定义预设）"
        : "已更新母目录，点击“保存方案”生效",
    );
  } catch (error) {
    feedback.message.error(localizeUserMessage(error instanceof Error ? error.message : "", "选择输出母目录失败"));
  } finally {
    expandingRoot.value = false;
  }
}

async function openDirectory(path: string, label: string): Promise<void> {
  const dir = path.trim();
  if (!dir) {
    feedback.message.warning(`${label} 尚未配置目录`);
    return;
  }
  try {
    await api.openDirectory(dir);
  } catch (error) {
    feedback.message.error(localizeUserMessage(error instanceof Error ? error.message : "", "打开目录失败"));
  }
}

async function refreshRenderPresets(): Promise<void> {
  try {
    await workspace.refreshRenderPresets();
    delivery.invalidate();
    feedback.message.success(`已同步 ${workspace.renderPresetCatalog?.presets?.length ?? 0} 个 Resolve 渲染预设`);
  } catch (error) {
    feedback.message.error(localizeUserMessage(error instanceof Error ? error.message : "", "读取渲染预设失败"));
  }
}

function nextCopyName(base: string): string {
  const candidateBase = `${base} 副本`;
  const existing = new Set(profiles.profiles.map((p) => p.name.trim().toLocaleLowerCase()));
  if (!existing.has(candidateBase.toLocaleLowerCase())) return candidateBase;
  for (let i = 2; i < 1000; i += 1) {
    const candidate = `${candidateBase} ${i}`;
    if (!existing.has(candidate.toLocaleLowerCase())) return candidate;
  }
  return `${candidateBase} ${Date.now()}`;
}

async function saveAsNewProfile(): Promise<void> {
  if (formBusy.value) return;
  editingId.value = null;
  form.name = nextCopyName(form.name.replace(/\s*副本(?:\s*\d+)?$/u, "") || "自定义方案");
  await save();
}

function toggleProfileMenu(event: Event): void {
  event.stopPropagation();
  profileMenuOpen.value = !profileMenuOpen.value;
  if (profileMenuOpen.value && profileMenuBtnRef.value) {
    const rect = profileMenuBtnRef.value.getBoundingClientRect();
    const menuWidth = 158;
    const left = Math.min(window.innerWidth - menuWidth - 12, Math.max(12, rect.left));
    profileMenuStyle.value = {
      left: `${Math.round(left)}px`,
      top: `${Math.round(rect.bottom + 6)}px`,
      minWidth: `${menuWidth}px`,
    };
  }
}

function closeProfileMenu(): void {
  profileMenuOpen.value = false;
}

function handleProfileMenuOutside(event: PointerEvent): void {
  if (!profileMenuOpen.value) return;
  const target = event.target as Node | null;
  if (target && (profileMenuBtnRef.value?.contains(target) || profileMenuRef.value?.contains(target))) return;
  closeProfileMenu();
}

async function duplicateActiveProfileFromMenu(): Promise<void> {
  closeProfileMenu();
  if (!profiles.selected || formBusy.value) return;
  openDrawer();
  await nextTick();
  await saveAsNewProfile();
}

function createNewProfileFromMenu(): void {
  closeProfileMenu();
  openDrawer();
  editingId.value = null;
  form.name = nextCopyName("自定义交付方案");
}

onMounted(() => {
  document.addEventListener("pointerdown", handleProfileMenuOutside);
});

onBeforeUnmount(() => {
  document.removeEventListener("pointerdown", handleProfileMenuOutside);
});

async function deleteActiveProfile(): Promise<void> {
  const target = profiles.selected;
  if (!target || target.built_in || formBusy.value) return;
  const confirmed = await feedback.confirm({
    title: "删除交付方案",
    content: `确定删除预设“${target.name}”吗？不会影响硬盘上已输出的文件。`,
    positiveText: "确认删除",
    negativeText: "取消",
  });
  if (!confirmed) return;
  try {
    await profiles.remove(target.id);
    delivery.invalidate();
    closeDrawerForce();
    feedback.message.success(`已删除预设“${target.name}”`);
  } catch (error) {
    feedback.message.error(localizeUserMessage(error instanceof Error ? error.message : "", "删除预设失败"));
  }
}

function validateForm(): boolean {
  clearValidation();
  let valid = true;
  if (!form.name.trim()) {
    fieldErrors.name = "方案名称不能为空";
    valid = false;
  }
  for (const entry of form.entries) {
    const err = folderNameError(entry.folder_name ?? "") ?? (!entry.directory.trim() ? "请先选择输出母目录" : null);
    if (err) {
      fieldErrors.directories[entry.id] = err;
      valid = false;
    }
  }
  if (!valid) {
    submissionError.value = "请先修正标红字段（方案名称、母目录或文件夹名）后再保存。";
  }
  return valid;
}

async function save(): Promise<void> {
  if (formBusy.value || !validateForm()) return;
  const name = form.name.trim();
  const payload = {
    name,
    directories: selectedDirectories(),
    render_presets: selectedRenderPresets(),
    entries: form.entries.map((entry, idx) => ({ ...entry, number: idx + 1 })),
  };
  try {
    if (editingId.value) {
      const current = profiles.profiles.find((p) => p.id === editingId.value);
      await profiles.update(editingId.value, {
        ...payload,
        ...(current ? { expected_revision: current.revision } : {}),
      });
      feedback.message.success("交付方案已更新");
    } else {
      await profiles.create(payload);
      feedback.message.success(`已创建新方案“${name}”`);
    }
    delivery.invalidate();
    closeDrawerForce();
  } catch (error) {
    submissionError.value = localizeUserMessage(
      error instanceof Error ? error.message : "",
      "保存失败，请检查方案名称是否重复及各规格渲染预设是否有效。",
    );
  }
}
</script>

<template>
  <section class="spec-ribbon" aria-label="交付方案">
    <div class="spec-ribbon__row1">
      <div class="spec-ribbon__left">
        <span class="ribbon-label">{{ bi("方案", "Profile") }}</span>

        <div class="profile-select-wrap">
          <NSelect
            size="small"
            :value="profiles.selected?.id ?? null"
            :options="profileOptions"
            :disabled="interactionLocked || profiles.loading"
            :placeholder="bi('选择交付方案', 'Select profile')"
            :aria-label="bi('选择交付方案', 'Select profile')"
            @update:value="selectProfile"
          />
        </div>

        <button
          ref="profileMenuBtnRef"
          type="button"
          class="studio-btn studio-btn--ghost profile-more-btn"
          :class="{ 'is-open': profileMenuOpen }"
          :disabled="interactionLocked"
          title="更多方案操作"
          aria-label="更多方案操作"
          @click="toggleProfileMenu($event)"
        >
          <MoreHorizontal :size="14" />
        </button>

        <span class="ribbon-sep" aria-hidden="true" />

        <div class="root-picker-group">
          <button
            type="button"
            class="root-path-btn"
            :disabled="formBusy"
            :title="currentRootDisplay ? `当前输出母目录：${currentRootDisplay}（点击重新选择）` : '点击选择输出母目录'"
            @click="pickRootDirectory(true)"
          >
            <FolderOpen :size="13" aria-hidden="true" />
            <span class="root-path-btn__text mono">
              {{ currentRootDisplay || bi("选择输出母目录…", "Select output folder…") }}
            </span>
            <span class="root-path-btn__action">{{ bi("选择目录", "Browse") }}</span>
          </button>
          <NTooltip v-if="currentRootDisplay">
            <template #trigger>
              <button
                type="button"
                class="root-open-btn"
                aria-label="在资源管理器中打开母目录"
                @click="openDirectory(currentRootDisplay, '输出母目录')"
              >
                <ExternalLink :size="13" />
              </button>
            </template>
            打开输出母目录
          </NTooltip>
        </div>
      </div>

      <div class="spec-ribbon__right">
        <button
          type="button"
          class="studio-btn studio-btn--subtle"
          :disabled="interactionLocked"
          @click="openDrawer()"
        >
          <Pencil :size="13" />
          <span>{{ bi("编辑规格与目录", "Edit Specs & Paths") }}</span>
        </button>
      </div>
    </div>

    <div class="spec-chips-row">
      <NTooltip v-for="(entry, index) in profileEntries" :key="entry.id" placement="bottom">
        <template #trigger>
          <button
            type="button"
            class="spec-chip"
            :disabled="interactionLocked"
            @click="openDrawer(entry.id)"
          >
            <span class="spec-chip__code mono">S{{ index + 1 }}</span>
            <span class="spec-chip__name">{{ chipShortLabel(entry) }}</span>
            <span class="spec-chip__preset">{{ entryPresetLabel(entry) }}</span>
          </button>
        </template>
        <div class="spec-tooltip">
          <div><strong>S{{ index + 1 }} · {{ entry.folder_name || entry.name }}</strong></div>
          <div>渲染预设：{{ entryPresetLabel(entry) }}</div>
          <div>音轨规则：{{ entryRulesSummary(entry) }}</div>
          <div v-if="entry.directory" class="mono">目录：{{ entry.directory }}</div>
        </div>
      </NTooltip>

      <button
        type="button"
        class="spec-chip-add"
        :disabled="interactionLocked"
        @click="openDrawer(null, true)"
      >
        <Plus :size="12" />
        <span>{{ bi("添加规格", "Add Spec") }}</span>
      </button>
    </div>

    <!-- Floating Profile Actions Menu (Aligned with Audio ··· Menu) -->
    <Teleport to="body">
      <div
        v-if="profileMenuOpen"
        ref="profileMenuRef"
        class="deliver-float-menu"
        :style="profileMenuStyle"
      >
        <button
          type="button"
          class="deliver-menu-opt"
          :disabled="interactionLocked"
          @click="closeProfileMenu(); openDrawer()"
        >
          编辑规格与目录
        </button>
        <button
          type="button"
          class="deliver-menu-opt"
          :disabled="formBusy"
          @click="createNewProfileFromMenu()"
        >
          新增方案
        </button>
        <button
          type="button"
          class="deliver-menu-opt"
          :disabled="formBusy || !profiles.selected"
          @click="duplicateActiveProfileFromMenu()"
        >
          另存为新方案
        </button>
        <button
          type="button"
          class="deliver-menu-opt"
          :disabled="formBusy || workspace.renderPresetsRefreshing"
          @click="closeProfileMenu(); refreshRenderPresets()"
        >
          刷新 Resolve 预设
        </button>
        <div class="deliver-menu-sep" />
        <button
          type="button"
          class="deliver-menu-opt is-danger"
          :disabled="formBusy || !profiles.selected || profiles.selected.built_in"
          @click="closeProfileMenu(); deleteActiveProfile()"
        >
          删除方案
        </button>
      </div>
    </Teleport>

    <!-- Right Slide-over Drawer for full spec & profile editing -->
    <Teleport to="body">
      <div
        v-if="drawerOpen"
        class="drawer-backdrop"
        @click="requestCloseDrawer"
      />
      <aside
        v-if="drawerOpen"
        class="spec-drawer"
        role="dialog"
        aria-modal="true"
        aria-label="编辑交付规格与目录"
      >
        <header class="spec-drawer__head">
          <div>
            <h2>编辑交付规格与目录</h2>
            <p>保存后将即时同步至顶部方案条及时间线版本矩阵</p>
          </div>
          <button
            type="button"
            class="studio-btn studio-btn--ghost"
            :disabled="formBusy"
            aria-label="关闭抽屉"
            @click="requestCloseDrawer"
          >
            <X :size="16" />
          </button>
        </header>

        <div class="spec-drawer__body">
          <div class="drawer-section">
            <div class="drawer-section__row">
              <label class="field-label" for="drawer-profile-name">方案名称</label>
              <div class="drawer-inline-actions">
                <button
                  type="button"
                  class="studio-btn studio-btn--ghost studio-btn--xs"
                  :disabled="formBusy || workspace.renderPresetsRefreshing"
                  @click="refreshRenderPresets"
                >
                  <RefreshCw :size="12" :class="{ 'is-spin': workspace.renderPresetsRefreshing }" />
                  <span>刷新预设</span>
                </button>
                <button
                  v-if="editingId"
                  type="button"
                  class="studio-btn studio-btn--ghost studio-btn--xs"
                  :disabled="formBusy"
                  @click="saveAsNewProfile"
                >
                  <Copy :size="12" />
                  <span>另存为新方案</span>
                </button>
                <button
                  v-if="profiles.selected && !profiles.selected.built_in && editingId"
                  type="button"
                  class="studio-btn studio-btn--ghost studio-btn--xs is-danger-text"
                  :disabled="formBusy"
                  @click="deleteActiveProfile"
                >
                  <Trash2 :size="12" />
                  <span>删除</span>
                </button>
              </div>
            </div>
            <input
              id="drawer-profile-name"
              v-model="form.name"
              type="text"
              class="studio-input"
              :class="{ 'is-error': Boolean(fieldErrors.name) }"
              placeholder="输入方案名称，例如：定稿交付目录"
              @input="fieldErrors.name = null"
            >
            <p v-if="fieldErrors.name" class="field-error">
              {{ fieldErrors.name }}
            </p>
          </div>

          <div class="drawer-section">
            <label class="field-label">输出母目录（所有规格将在此目录下自动创建子文件夹）</label>
            <div class="drawer-root-bar">
              <div class="drawer-root-path mono" :title="rootDirectory || '尚未选择'">
                {{ rootDirectory || "尚未选择母目录" }}
              </div>
              <button
                type="button"
                class="studio-btn studio-btn--subtle"
                :disabled="formBusy"
                @click="pickRootDirectory(false)"
              >
                <FolderOpen :size="13" />
                <span>选择目录</span>
              </button>
              <button
                v-if="rootDirectory"
                type="button"
                class="studio-btn studio-btn--ghost"
                aria-label="打开母目录"
                @click="openDirectory(rootDirectory, '输出母目录')"
              >
                <ExternalLink :size="13" />
              </button>
            </div>
          </div>

          <div v-if="submissionError" class="drawer-error" role="alert">
            {{ submissionError }}
          </div>

          <div class="drawer-specs-list">
            <div
              v-for="(entry, index) in form.entries"
              :key="entry.id"
              :data-spec-card-id="entry.id"
              class="spec-card"
              :class="{
                'is-highlighted': entry.id === highlightedEntryId,
                'is-error': Boolean(fieldErrors.directories[entry.id]),
              }"
            >
              <div class="spec-card__head">
                <div class="spec-card__head-left">
                  <span class="spec-chip__code mono">S{{ index + 1 }}</span>
                  <input
                    type="text"
                    class="spec-title-input"
                    :class="{ 'is-error': Boolean(fieldErrors.directories[entry.id]) }"
                    :value="entry.folder_name ?? entry.name"
                    placeholder="输出子文件夹名"
                    aria-label="输出子文件夹名"
                    @input="updateFolderName(index, ($event.target as HTMLInputElement).value)"
                  >
                </div>
                <button
                  type="button"
                  class="studio-btn studio-btn--ghost studio-btn--icon is-danger-text"
                  :disabled="form.entries.length <= 1 || formBusy"
                  title="删除该规格"
                  aria-label="删除该规格"
                  @click="removeEntry(index)"
                >
                  <Trash2 :size="13" />
                </button>
              </div>

              <div class="spec-card__body">
                <div class="spec-card__grid">
                  <div class="spec-card__field">
                    <span class="field-label">交付类型</span>
                    <div class="seg-control" role="group" aria-label="交付类型">
                      <button
                        v-for="opt in deliveryTypeOptions"
                        :key="opt.value"
                        type="button"
                        class="seg-control__btn"
                        :class="{ 'is-active': deliveryType(entry) === opt.value }"
                        :disabled="formBusy"
                        @click="updateEntryType(index, opt.value)"
                      >
                        {{ opt.label }}
                      </button>
                    </div>
                  </div>
                  <div class="spec-card__field">
                    <span class="field-label">Resolve 渲染预设</span>
                    <NSelect
                      v-if="deliveryType(entry) !== 'srt'"
                      size="small"
                      :value="entry.render_preset ?? null"
                      :options="renderPresetOptions"
                      :disabled="formBusy"
                      placeholder="选择渲染预设"
                      @update:value="(val) => updateEntryPreset(index, String(val))"
                    />
                    <div v-else class="spec-preset-static">
                      复用纯净版 SRT
                    </div>
                  </div>
                </div>

                <div class="spec-card__rules">
                  <span class="field-label">音轨规则</span>
                  <div class="seg-control seg-control--rules" :class="{ 'is-disabled': audioRulesDisabled(entry) }">
                    <button
                      type="button"
                      class="seg-control__btn"
                      :class="{ 'is-on': entry.include_dia }"
                      :disabled="audioRulesDisabled(entry) || formBusy"
                      @click="toggleEntryRule(index, 'include_dia')"
                    >
                      配音 DIA
                    </button>
                    <button
                      type="button"
                      class="seg-control__btn"
                      :class="{ 'is-on': entry.include_bgm }"
                      :disabled="audioRulesDisabled(entry) || formBusy"
                      @click="toggleEntryRule(index, 'include_bgm')"
                    >
                      音乐 BGM
                    </button>
                    <button
                      type="button"
                      class="seg-control__btn"
                      :class="{ 'is-on': entry.include_ots }"
                      :disabled="audioRulesDisabled(entry) || formBusy"
                      @click="toggleEntryRule(index, 'include_ots')"
                    >
                      音效 OTS
                    </button>
                    <button
                      type="button"
                      class="seg-control__btn"
                      :class="{ 'is-on': entry.include_raw }"
                      :disabled="audioRulesDisabled(entry) || formBusy"
                      @click="toggleEntryRule(index, 'include_raw')"
                    >
                      原始 RAW
                    </button>
                  </div>
                </div>

                <p v-if="fieldErrors.directories[entry.id]" class="field-error">
                  {{ fieldErrors.directories[entry.id] }}
                </p>
              </div>

              <div v-if="entry.directory" class="spec-card__foot">
                <span class="spec-card__path mono" :title="entry.directory">
                  {{ entry.directory }}
                </span>
                <button
                  type="button"
                  class="spec-open-btn"
                  title="打开此规格输出目录"
                  @click="openDirectory(entry.directory, entry.folder_name || entry.name)"
                >
                  <ExternalLink :size="11" />
                  <span>打开</span>
                </button>
              </div>
            </div>
          </div>
        </div>

        <footer class="spec-drawer__foot">
          <button
            type="button"
            class="studio-btn studio-btn--subtle"
            :disabled="formBusy"
            @click="addEntry"
          >
            <Plus :size="13" />
            <span>新增自定义规格</span>
          </button>

          <div class="spec-drawer__foot-actions">
            <button
              type="button"
              class="studio-btn studio-btn--ghost"
              :disabled="formBusy"
              @click="requestCloseDrawer"
            >
              取消
            </button>
            <button
              type="button"
              class="studio-btn studio-btn--cta"
              :disabled="formBusy"
              @click="save"
            >
              {{ editingId ? "保存方案" : "保存为新方案" }}
            </button>
          </div>
        </footer>
      </aside>
    </Teleport>
  </section>
</template>

<style scoped lang="scss">
.spec-ribbon {
  display: flex;
  flex: 0 0 auto;
  flex-direction: column;
  gap: 9px;
  padding: 11px 20px;
  border-bottom: 1px solid var(--border-hairline);
  background: var(--bg-canvas);
}

.spec-ribbon__row1 {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  flex-wrap: wrap;
}

.spec-ribbon__left {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.ribbon-label {
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.04em;
  white-space: nowrap;
}

.profile-select-wrap {
  width: 224px;
}

.profile-more-btn {
  width: 28px;
  height: 28px;
  padding: 0;
  flex: 0 0 28px;
}

.profile-more-btn.is-open {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.ribbon-sep {
  width: 1px;
  height: 12px;
  background: var(--border-subtle);
  margin: 0 2px;
}

:global(.deliver-float-menu) {
  position: fixed;
  z-index: 1060;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 4px;
  border-radius: 8px;
  background: var(--bg-popover);
  box-shadow: var(--shadow-popover);
  font-family: var(--font-ui);
}

:global(.deliver-menu-opt) {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 6px 10px;
  border: 0;
  border-radius: 5px;
  background: transparent;
  color: var(--text-secondary);
  font-size: 12.5px;
  font-family: inherit;
  text-align: left;
  white-space: nowrap;
  cursor: pointer;
}

:global(.deliver-menu-opt:hover:not(:disabled)) {
  background: var(--bg-hover);
  color: var(--text-primary);
}

:global(.deliver-menu-opt:disabled) {
  opacity: 0.38;
  cursor: not-allowed;
}

:global(.deliver-menu-opt.is-danger) {
  color: var(--tone-danger);
}

:global(.deliver-menu-opt.is-danger:hover:not(:disabled)) {
  background: var(--tone-danger-soft);
}

:global(.deliver-menu-sep) {
  height: 1px;
  margin: 3px 6px;
  background: var(--border-hairline);
}

.root-picker-group {
  display: inline-flex;
  max-width: min(440px, 100%);
  align-items: center;
  border: 1px solid var(--border-hairline);
  border-radius: var(--radius-sm);
  background: rgb(255 255 255 / 3%);
  transition: border-color 140ms ease, background-color 140ms ease;
}

.root-picker-group:hover {
  border-color: var(--border-subtle);
  background: rgb(255 255 255 / 4.5%);
}

.root-path-btn {
  display: inline-flex;
  min-width: 0;
  height: 28px;
  align-items: center;
  gap: 7px;
  padding: 0 10px;
  border: 0;
  background: transparent;
  color: var(--text-secondary);
  font-size: 11.5px;
}

.root-path-btn:hover:not(:disabled) {
  color: var(--text-primary);
}

.root-path-btn__text {
  max-width: 260px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.root-path-btn__action {
  flex: 0 0 auto;
  padding-left: 7px;
  border-left: 1px solid var(--border-hairline);
  color: var(--accent);
  font-family: var(--font-ui);
  font-size: 11px;
  font-weight: 500;
}

.root-open-btn {
  display: inline-flex;
  width: 28px;
  height: 28px;
  flex: 0 0 28px;
  align-items: center;
  justify-content: center;
  border: 0;
  border-left: 1px solid var(--border-hairline);
  background: transparent;
  color: var(--text-muted);
}

.root-open-btn:hover {
  color: var(--text-primary);
}

.spec-chips-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.spec-chip {
  display: inline-flex;
  height: 26px;
  align-items: center;
  gap: 6px;
  padding: 0 9px 0 6px;
  border: 1px solid var(--border-hairline);
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
  color: var(--text-secondary);
  font-size: 12px;
  transition: background-color 140ms ease, border-color 140ms ease, color 140ms ease;
}

.spec-chip:hover:not(:disabled) {
  border-color: var(--border-strong);
  background: var(--bg-hover);
  color: var(--text-primary);
}

.spec-chip__code {
  padding: 1px 5px;
  border-radius: 4px;
  background: rgb(255 255 255 / 7%);
  color: var(--text-primary);
  font-size: 10.5px;
  font-weight: 600;
}

.spec-chip__name {
  max-width: 148px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.spec-chip__preset {
  padding-left: 6px;
  border-left: 1px solid var(--border-hairline);
  color: var(--text-muted);
  font-size: 10.5px;
  white-space: nowrap;
}

.spec-chip-add {
  display: inline-flex;
  height: 26px;
  align-items: center;
  gap: 4px;
  padding: 0 8px;
  border: 1px dashed rgb(255 255 255 / 14%);
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text-muted);
  font-size: 11.5px;
  transition: all 140ms ease;
}

.spec-chip-add:hover:not(:disabled) {
  border-color: var(--accent-border);
  background: var(--accent-soft);
  color: var(--accent);
}

.spec-tooltip {
  display: grid;
  gap: 3px;
  font-size: 11.5px;
  line-height: 1.45;
}

/* Slide-over Drawer (docked cleanly below the 42px integrated titlebar) */
.drawer-backdrop {
  position: fixed;
  inset: 42px 0 0;
  z-index: 1020;
  background: rgb(0 0 0 / 56%);
  backdrop-filter: blur(2px);
}

.spec-drawer {
  position: fixed;
  top: 42px;
  right: 0;
  bottom: 0;
  z-index: 1030;
  display: flex;
  width: min(540px, 94vw);
  flex-direction: column;
  border-top: 1px solid var(--border-hairline);
  border-left: 1px solid var(--border-subtle);
  background: var(--bg-elevated);
  box-shadow: var(--shadow-drawer);
}

.spec-drawer__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 20px;
  border-bottom: 1px solid var(--border-hairline);
}

.spec-drawer__head h2 {
  margin: 0;
  color: var(--text-primary);
  font-size: 14px;
  font-weight: 600;
}

.spec-drawer__head p {
  margin: 3px 0 0;
  color: var(--text-muted);
  font-size: 11.5px;
}

.spec-drawer__body {
  display: flex;
  flex: 1 1 auto;
  min-height: 0;
  flex-direction: column;
  gap: 14px;
  overflow: auto;
  padding: 16px 20px;
}

.drawer-section {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.drawer-section__row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.drawer-inline-actions {
  display: flex;
  align-items: center;
  gap: 4px;
}

.studio-btn--xs {
  height: 24px;
  padding: 0 7px;
  font-size: 11px;
}

.studio-btn--icon {
  width: 28px;
  height: 28px;
  padding: 0;
  flex: 0 0 28px;
}

.is-danger-text {
  color: #f07d87;
}

.is-danger-text:hover:not(:disabled) {
  background: var(--tone-danger-soft);
  color: #ffb3ba;
}

.field-label {
  color: var(--text-secondary);
  font-size: 11px;
  font-weight: 500;
}

.field-error {
  margin: 2px 0 0;
  color: #ff949e;
  font-size: 11.5px;
}

.drawer-root-bar {
  display: flex;
  align-items: center;
  gap: 8px;
}

.drawer-root-path {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  padding: 6px 10px;
  border: 1px solid var(--border-hairline);
  border-radius: var(--radius-sm);
  background: var(--bg-input);
  color: var(--text-secondary);
  font-size: 11.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.drawer-error {
  padding: 9px 12px;
  border: 1px solid var(--tone-danger-border);
  border-radius: var(--radius-sm);
  background: var(--tone-danger-soft);
  color: #ffb3ba;
  font-size: 12px;
}

.drawer-specs-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.spec-card {
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border: 1px solid var(--border-subtle);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  transition: border-color 140ms ease;
}

.spec-card.is-highlighted {
  border-color: var(--accent-border);
  box-shadow: 0 0 0 1px var(--accent-soft);
}

.spec-card.is-error {
  border-color: var(--tone-danger-border);
}

.spec-card__head {
  display: flex;
  height: 40px;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 0 10px 0 12px;
  border-bottom: 1px solid var(--border-hairline);
}

.spec-card__head-left {
  display: flex;
  min-width: 0;
  flex: 1 1 auto;
  align-items: center;
  gap: 8px;
}

/* Borderless inline-editable title — matches Audio module inline inputs */
.spec-title-input {
  width: 100%;
  min-width: 0;
  height: 26px;
  padding: 0 7px;
  margin-left: -4px;
  border: 1px solid transparent;
  border-radius: 5px;
  background: transparent;
  color: var(--text-primary);
  font-size: 13px;
  font-weight: 600;
  outline: none;
  transition: background-color 120ms ease, border-color 120ms ease;
}

.spec-title-input:hover {
  background: var(--bg-input);
  border-color: var(--border-hairline);
}

.spec-title-input:focus {
  background: var(--bg-input-focus);
  border-color: var(--accent-border);
}

.spec-title-input.is-error {
  border-color: var(--tone-danger-border);
  background: var(--tone-danger-soft);
}

.spec-card__body {
  display: flex;
  flex-direction: column;
  gap: 11px;
  padding: 12px 12px 11px;
}

.spec-card__grid {
  display: grid;
  grid-template-columns: 156px minmax(0, 1fr);
  gap: 10px;
}

.spec-card__field {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.spec-preset-static {
  display: flex;
  height: 28px;
  align-items: center;
  padding: 0 10px;
  border: 1px solid var(--border-hairline);
  border-radius: 6px;
  background: var(--bg-track);
  color: var(--text-muted);
  font-size: 12px;
}

/* Soft Translucent Segmented Controls (Never Black Holes Inside Charcoal Cards) */
.seg-control {
  display: inline-flex;
  width: 100%;
  height: 28px;
  align-items: center;
  gap: 2px;
  padding: 2px;
  border: 1px solid var(--border-hairline);
  border-radius: 6px;
  background: var(--bg-track);
}

.seg-control.is-disabled {
  opacity: 0.52;
}

.seg-control__btn {
  display: inline-flex;
  height: 22px;
  flex: 1 1 0;
  align-items: center;
  justify-content: center;
  padding: 0 6px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--text-muted);
  font-size: 11.5px;
  font-weight: 500;
  white-space: nowrap;
  cursor: pointer;
  transition: background-color 110ms ease, color 110ms ease, box-shadow 110ms ease;
}

.seg-control__btn:hover:not(:disabled) {
  color: var(--text-primary);
}

.seg-control__btn.is-active {
  background: var(--bg-track-active);
  color: var(--text-primary);
  font-weight: 600;
  box-shadow: var(--shadow-track-active);
}

.seg-control__btn.is-on {
  background: var(--accent-soft);
  color: var(--accent);
  font-weight: 600;
}

.seg-control__btn:disabled {
  cursor: not-allowed;
}

.spec-card__rules {
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.spec-card__foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 6px 12px;
  border-top: 1px solid var(--border-hairline);
  background: var(--bg-elevated);
}

.spec-card__path {
  min-width: 0;
  overflow: hidden;
  color: var(--text-muted);
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.spec-open-btn {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 4px;
  padding: 2px 6px;
  border: 0;
  border-radius: 4px;
  background: transparent;
  color: var(--text-muted);
  font-size: 11px;
  cursor: pointer;
  transition: background-color 110ms ease, color 110ms ease;
}

.spec-open-btn:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.spec-drawer__foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 12px 20px;
  border-top: 1px solid var(--border-hairline);
}

.spec-drawer__foot-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.is-spin {
  animation: spec-spin 800ms linear infinite;
}

@keyframes spec-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>

import { computed, ref } from "vue";

export type WorkspaceNavId = "deliver" | "audio" | "ncm" | "camera" | "compress";
export type DropPosition = "before" | "after";

export const DEFAULT_WORKSPACE_ORDER: readonly WorkspaceNavId[] = [
  "deliver",
  "audio",
  "ncm",
  "camera",
  "compress",
];

const ORDER_STORAGE_KEY = "dreamx.workspace.nav-order.v1";
const HIDDEN_STORAGE_KEY = "dreamx.workspace.nav-hidden.v1";

/**
 * Validate and normalize a saved workspace order:
 * - drops unknown / duplicate IDs
 * - appends any newly introduced modules in default order
 */
export function normalizeWorkspaceOrder(raw: unknown): WorkspaceNavId[] {
  const validSet = new Set<string>(DEFAULT_WORKSPACE_ORDER);
  const result: WorkspaceNavId[] = [];
  const seen = new Set<string>();

  if (Array.isArray(raw)) {
    for (const item of raw) {
      if (typeof item === "string" && validSet.has(item) && !seen.has(item)) {
        seen.add(item);
        result.push(item as WorkspaceNavId);
      }
    }
  }

  for (const id of DEFAULT_WORKSPACE_ORDER) {
    if (!seen.has(id)) {
      result.push(id);
    }
  }

  return result;
}

/**
 * Validate saved hidden workspace IDs:
 * - keeps only valid unique IDs
 * - guarantees at least 1 module stays visible (never hides all modules)
 */
export function normalizeHiddenWorkspaceIds(raw: unknown): WorkspaceNavId[] {
  const validSet = new Set<string>(DEFAULT_WORKSPACE_ORDER);
  const result: WorkspaceNavId[] = [];
  const seen = new Set<string>();

  if (Array.isArray(raw)) {
    for (const item of raw) {
      if (typeof item === "string" && validSet.has(item) && !seen.has(item)) {
        seen.add(item);
        result.push(item as WorkspaceNavId);
      }
    }
  }

  if (result.length >= DEFAULT_WORKSPACE_ORDER.length) {
    return [];
  }

  return result;
}

export function reorderWorkspaceList(
  list: readonly WorkspaceNavId[],
  fromId: WorkspaceNavId,
  targetId: WorkspaceNavId,
  position: DropPosition,
): WorkspaceNavId[] {
  if (fromId === targetId) return [...list];

  const next = list.filter((id) => id !== fromId);
  const targetIndex = next.indexOf(targetId);
  if (targetIndex === -1) return [...list];

  const insertAt = position === "after" ? targetIndex + 1 : targetIndex;
  next.splice(insertAt, 0, fromId);
  return next;
}

export function stepWorkspaceItem(
  list: readonly WorkspaceNavId[],
  id: WorkspaceNavId,
  delta: -1 | 1,
): WorkspaceNavId[] {
  const index = list.indexOf(id);
  const nextIndex = index + delta;
  if (index === -1 || nextIndex < 0 || nextIndex >= list.length) {
    return [...list];
  }
  const next = [...list];
  [next[index], next[nextIndex]] = [next[nextIndex], next[index]];
  return next;
}

function loadSavedOrder(): WorkspaceNavId[] {
  if (typeof window === "undefined") {
    return [...DEFAULT_WORKSPACE_ORDER];
  }
  try {
    const raw = window.localStorage.getItem(ORDER_STORAGE_KEY);
    if (!raw) return [...DEFAULT_WORKSPACE_ORDER];
    return normalizeWorkspaceOrder(JSON.parse(raw));
  } catch {
    return [...DEFAULT_WORKSPACE_ORDER];
  }
}

function loadSavedHidden(): WorkspaceNavId[] {
  if (typeof window === "undefined") {
    return [];
  }
  try {
    const raw = window.localStorage.getItem(HIDDEN_STORAGE_KEY);
    if (!raw) return [];
    return normalizeHiddenWorkspaceIds(JSON.parse(raw));
  } catch {
    return [];
  }
}

function persistJson(key: string, value: unknown): void {
  if (typeof window === "undefined") return;
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Ignore storage quota / privacy mode failures.
  }
}

const currentOrder = ref<WorkspaceNavId[]>(loadSavedOrder());
const hiddenIds = ref<WorkspaceNavId[]>(loadSavedHidden());

export function useWorkspaceOrder() {
  const order = currentOrder;
  const hiddenSet = computed(() => new Set<WorkspaceNavId>(hiddenIds.value));

  const visibleOrder = computed<WorkspaceNavId[]>(() =>
    currentOrder.value.filter((id) => !hiddenSet.value.has(id)),
  );

  const isCustomOrder = computed(() =>
    currentOrder.value.some((id, idx) => id !== DEFAULT_WORKSPACE_ORDER[idx]),
  );

  const isCustomized = computed(() => isCustomOrder.value || hiddenIds.value.length > 0);

  function isHidden(id: WorkspaceNavId): boolean {
    return hiddenSet.value.has(id);
  }

  function isLastVisible(id: WorkspaceNavId): boolean {
    return !hiddenSet.value.has(id) && visibleOrder.value.length <= 1;
  }

  function setOrder(next: WorkspaceNavId[]): void {
    const normalized = normalizeWorkspaceOrder(next);
    currentOrder.value = normalized;
    persistJson(ORDER_STORAGE_KEY, normalized);
  }

  function setHiddenIds(next: WorkspaceNavId[]): void {
    const normalized = normalizeHiddenWorkspaceIds(next);
    hiddenIds.value = normalized;
    persistJson(HIDDEN_STORAGE_KEY, normalized);
  }

  function setVisible(id: WorkspaceNavId, visible: boolean): boolean {
    if (visible) {
      if (!hiddenSet.value.has(id)) return false;
      setHiddenIds(hiddenIds.value.filter((item) => item !== id));
      return true;
    }

    if (hiddenSet.value.has(id)) return false;
    if (visibleOrder.value.length <= 1) return false;
    setHiddenIds([...hiddenIds.value, id]);
    return true;
  }

  function moveItem(
    fromId: WorkspaceNavId,
    targetId: WorkspaceNavId,
    position: DropPosition,
  ): boolean {
    const next = reorderWorkspaceList(currentOrder.value, fromId, targetId, position);
    const changed = next.some((id, idx) => id !== currentOrder.value[idx]);
    if (!changed) return false;
    setOrder(next);
    return true;
  }

  function stepItem(id: WorkspaceNavId, delta: -1 | 1): boolean {
    const next = stepWorkspaceItem(currentOrder.value, id, delta);
    const changed = next.some((idVal, idx) => idVal !== currentOrder.value[idx]);
    if (!changed) return false;
    setOrder(next);
    return true;
  }

  function resetOrder(): void {
    setOrder([...DEFAULT_WORKSPACE_ORDER]);
    setHiddenIds([]);
  }

  return {
    order,
    hiddenIds,
    visibleOrder,
    isCustomOrder,
    isCustomized,
    isHidden,
    isLastVisible,
    setVisible,
    moveItem,
    stepItem,
    resetOrder,
  };
}

<script setup lang="ts">
import {
  AudioLines,
  Camera,
  Layers,
  PanelLeft,
  Search,
  Settings2,
} from "@lucide/vue";
import { computed, nextTick, ref, watch } from "vue";

export type ToolboxRouteId = "deliver" | "audio" | "camera" | "settings";

export interface PaletteCommand {
  id: string;
  label: string;
  hint: string;
  group: string;
  icon: "deliver" | "audio" | "camera" | "settings" | "sidebar";
  run: () => void;
}

const props = defineProps<{
  show: boolean;
  commands: readonly PaletteCommand[];
}>();

const emit = defineEmits<{
  "update:show": [value: boolean];
}>();

const query = ref("");
const activeIndex = ref(0);
const inputRef = ref<HTMLInputElement | null>(null);

const filtered = computed(() => {
  const q = query.value.trim().toLowerCase();
  if (!q) return props.commands;
  return props.commands.filter(
    (cmd) =>
      cmd.label.toLowerCase().includes(q) ||
      cmd.hint.toLowerCase().includes(q) ||
      cmd.group.toLowerCase().includes(q),
  );
});

watch(
  () => props.show,
  (visible) => {
    if (!visible) return;
    query.value = "";
    activeIndex.value = 0;
    void nextTick(() => inputRef.value?.focus());
  },
);

watch(filtered, () => {
  activeIndex.value = 0;
});

function close(): void {
  emit("update:show", false);
}

function execute(cmd: PaletteCommand | undefined): void {
  if (!cmd) return;
  close();
  cmd.run();
}

function handleKeydown(event: KeyboardEvent): void {
  if (event.key === "Escape") {
    event.preventDefault();
    close();
  } else if (event.key === "ArrowDown") {
    event.preventDefault();
    if (filtered.value.length > 0) {
      activeIndex.value = (activeIndex.value + 1) % filtered.value.length;
    }
  } else if (event.key === "ArrowUp") {
    event.preventDefault();
    if (filtered.value.length > 0) {
      activeIndex.value = (activeIndex.value - 1 + filtered.value.length) % filtered.value.length;
    }
  } else if (event.key === "Enter") {
    event.preventDefault();
    execute(filtered.value[activeIndex.value]);
  }
}
</script>

<template>
  <Teleport to="body">
    <div v-if="show" class="cmd-backdrop" @click="close">
      <div
        class="cmd-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="快捷操作面板"
        @click.stop
        @keydown="handleKeydown"
      >
        <div class="cmd-input-row">
          <Search :size="15" class="cmd-search-icon" aria-hidden="true" />
          <input
            ref="inputRef"
            v-model="query"
            type="text"
            class="cmd-input"
            placeholder="输入模块名或命令…"
          >
          <kbd class="cmd-kbd mono">ESC</kbd>
        </div>

        <div class="cmd-list" role="listbox">
          <button
            v-for="(cmd, idx) in filtered"
            :key="cmd.id"
            type="button"
            class="cmd-item"
            :class="{ 'is-active': idx === activeIndex }"
            role="option"
            :aria-selected="idx === activeIndex"
            @mouseenter="activeIndex = idx"
            @click="execute(cmd)"
          >
            <span class="cmd-item__icon" aria-hidden="true">
              <Layers v-if="cmd.icon === 'deliver'" :size="15" />
              <AudioLines v-else-if="cmd.icon === 'audio'" :size="15" />
              <Camera v-else-if="cmd.icon === 'camera'" :size="15" />
              <Settings2 v-else-if="cmd.icon === 'settings'" :size="15" />
              <PanelLeft v-else :size="15" />
            </span>
            <span class="cmd-item__main">
              <strong>{{ cmd.label }}</strong>
              <small>{{ cmd.hint }}</small>
            </span>
            <span class="cmd-item__group">{{ cmd.group }}</span>
          </button>

          <p v-if="filtered.length === 0" class="cmd-empty">
            没有匹配的快捷操作
          </p>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped lang="scss">
.cmd-backdrop {
  position: fixed;
  inset: 0;
  z-index: 1200;
  display: grid;
  align-items: start;
  justify-items: center;
  padding-top: min(16vh, 130px);
  background: rgb(0 0 0 / 58%);
  backdrop-filter: blur(3px);
}

.cmd-dialog {
  width: min(520px, calc(100vw - 24px));
  overflow: hidden;
  border: 1px solid var(--border-subtle);
  border-radius: 12px;
  background: #15171f;
  box-shadow: 0 28px 72px rgb(0 0 0 / 72%);
}

.cmd-input-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 12px 14px;
  border-bottom: 1px solid var(--border-hairline);
}

.cmd-search-icon {
  flex: 0 0 auto;
  color: var(--text-muted);
}

.cmd-input {
  flex: 1 1 auto;
  border: 0;
  background: transparent;
  color: var(--text-primary);
  font-size: 13.5px;
}

.cmd-input::placeholder {
  color: var(--text-muted);
}

.cmd-input:focus {
  outline: none;
}

.cmd-kbd {
  padding: 2px 6px;
  border: 1px solid var(--border-subtle);
  border-radius: 4px;
  background: rgb(255 255 255 / 4%);
  color: var(--text-muted);
  font-size: 10px;
}

.cmd-list {
  display: flex;
  max-height: 320px;
  flex-direction: column;
  gap: 2px;
  overflow: auto;
  padding: 6px;
}

.cmd-item {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--text-secondary);
  text-align: left;
  transition: background-color 100ms ease, color 100ms ease;
}

.cmd-item.is-active {
  background: rgb(255 255 255 / 7%);
  color: var(--text-primary);
}

.cmd-item__icon {
  display: grid;
  width: 26px;
  height: 26px;
  flex: 0 0 26px;
  place-items: center;
  border-radius: 6px;
  background: rgb(255 255 255 / 4.5%);
  color: var(--accent);
}

.cmd-item__main {
  display: flex;
  min-width: 0;
  flex: 1 1 auto;
  flex-direction: column;
  gap: 1px;
}

.cmd-item__main strong {
  font-size: 12.5px;
  font-weight: 500;
}

.cmd-item__main small {
  color: var(--text-muted);
  font-size: 11px;
}

.cmd-item__group {
  color: var(--text-muted);
  font-size: 11px;
}

.cmd-empty {
  margin: 0;
  padding: 24px 0;
  color: var(--text-muted);
  font-size: 12px;
  text-align: center;
}
</style>

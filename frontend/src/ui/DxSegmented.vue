<script setup lang="ts" generic="T extends string">
export interface SegmentedOption<V extends string = string> {
  id: V;
  label: string;
  count?: number;
}

defineProps<{
  modelValue: T;
  options: readonly SegmentedOption<T>[];
  size?: "sm" | "md";
}>();

const emit = defineEmits<{
  "update:modelValue": [value: T];
}>();
</script>

<template>
  <div class="dx-segmented" :class="`is-${size ?? 'sm'}`" role="tablist">
    <button
      v-for="opt in options"
      :key="opt.id"
      type="button"
      role="tab"
      class="dx-segmented__btn"
      :class="{ 'is-active': modelValue === opt.id }"
      :aria-selected="modelValue === opt.id"
      @click="emit('update:modelValue', opt.id)"
    >
      <span>{{ opt.label }}</span>
      <span v-if="opt.count !== undefined" class="dx-segmented__count mono">{{ opt.count }}</span>
    </button>
  </div>
</template>

<style scoped lang="scss">
.dx-segmented {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  padding: 2px;
  border: 1px solid var(--border-hairline);
  border-radius: var(--radius-sm);
  background: var(--bg-elevated);
}

.dx-segmented__btn {
  display: inline-flex;
  height: 24px;
  align-items: center;
  justify-content: center;
  gap: 5px;
  padding: 0 10px;
  border: 0;
  border-radius: var(--radius-xs);
  background: transparent;
  color: var(--text-muted);
  font-size: 11.5px;
  font-weight: 500;
  white-space: nowrap;
  transition: background-color 110ms ease, color 110ms ease;
}

.dx-segmented.is-md .dx-segmented__btn {
  height: 28px;
  padding: 0 12px;
  font-size: 12px;
}

.dx-segmented__btn:hover:not(.is-active) {
  color: var(--text-primary);
}

.dx-segmented__btn.is-active {
  background: var(--bg-active);
  color: var(--text-primary);
}

.dx-segmented__count {
  opacity: 0.78;
}
</style>

<script setup lang="ts">
defineProps<{
  title: string;
  description?: string;
  pills?: readonly string[];
  clickable?: boolean;
}>();

const emit = defineEmits<{
  click: [];
}>();
</script>

<template>
  <div class="dx-empty-wrap">
    <component
      :is="clickable ? 'button' : 'div'"
      :type="clickable ? 'button' : undefined"
      class="dx-dropzone"
      :class="{ 'is-clickable': clickable }"
      @click="clickable && emit('click')"
    >
      <span v-if="$slots.icon" class="dx-dropzone__icon">
        <slot name="icon" />
      </span>
      <strong class="dx-dropzone__title">{{ title }}</strong>
      <p v-if="description" class="dx-dropzone__desc">{{ description }}</p>
      <div v-if="pills && pills.length" class="dx-dropzone__pills">
        <span v-for="pill in pills" :key="pill" class="dx-spec-pill">{{ pill }}</span>
      </div>
      <slot name="actions" />
    </component>
  </div>
</template>

<style scoped lang="scss">
.dx-empty-wrap {
  display: grid;
  min-height: 100%;
  padding: 28px 0;
  place-items: center;
}

.dx-dropzone {
  display: flex;
  width: min(100%, 560px);
  flex-direction: column;
  align-items: center;
  gap: 10px;
  padding: 36px 28px;
  border: 1px dashed var(--border-strong);
  border-radius: var(--radius-lg);
  background: var(--bg-elevated);
  color: var(--text-primary);
  text-align: center;
  transition: border-color 150ms ease, background-color 150ms ease, transform 150ms ease;
}

.dx-dropzone.is-clickable {
  cursor: pointer;
}

.dx-dropzone.is-clickable:hover {
  border-color: var(--accent-border);
  background: var(--bg-surface);
  transform: translateY(-1px);
}

.dx-dropzone__icon {
  display: inline-flex;
  width: 52px;
  height: 52px;
  align-items: center;
  justify-content: center;
  border: 1px solid var(--border-subtle);
  border-radius: 14px;
  background: var(--bg-surface);
  color: var(--accent);
}

.dx-dropzone__icon :deep(svg) {
  stroke: var(--brand-icon-stroke);
}

.dx-dropzone__title {
  font-size: 14px;
  font-weight: 600;
}

.dx-dropzone__desc {
  max-width: 440px;
  margin: 0;
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 1.6;
}

.dx-dropzone__pills {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  justify-content: center;
  margin-top: 4px;
}

.dx-spec-pill {
  padding: 2px 8px;
  border: 1px solid var(--border-hairline);
  border-radius: 5px;
  background: var(--bg-input);
  color: var(--text-muted);
  font-size: 11px;
}
</style>

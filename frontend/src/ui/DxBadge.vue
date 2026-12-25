<script setup lang="ts">
export type BadgeTone = "neutral" | "accent" | "success" | "warning" | "danger";

defineProps<{
  tone?: BadgeTone;
  variant?: "soft" | "outline";
  mono?: boolean;
}>();
</script>

<template>
  <span
    class="dx-badge"
    :class="[
      `tone-${tone ?? 'neutral'}`,
      `variant-${variant ?? 'soft'}`,
      { mono },
    ]"
  >
    <slot />
  </span>
</template>

<style scoped lang="scss">
.dx-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 5px;
  padding: 2px 7px;
  border: 1px solid transparent;
  border-radius: 5px;
  font-size: 11px;
  font-weight: 500;
  line-height: 1.4;
  white-space: nowrap;
}

.dx-badge.tone-neutral {
  background: var(--bg-surface);
  color: var(--text-secondary);
}

.dx-badge.tone-neutral.variant-outline {
  border-color: var(--border-hairline);
  background: var(--bg-input);
}

.dx-badge.tone-accent {
  background: var(--accent-soft);
  color: var(--accent-text);
}

.dx-badge.tone-accent.variant-outline {
  border-color: var(--accent-border);
}

.dx-badge.tone-success {
  background: var(--tone-success-soft);
  color: var(--tone-success);
}

.dx-badge.tone-success.variant-outline {
  border-color: var(--tone-success-border);
}

.dx-badge.tone-warning {
  background: var(--tone-warning-soft);
  color: var(--tone-warning);
}

.dx-badge.tone-warning.variant-outline {
  border-color: var(--tone-warning-border);
}

.dx-badge.tone-danger {
  background: var(--tone-danger-soft);
  color: var(--tone-danger);
}

.dx-badge.tone-danger.variant-outline {
  border-color: var(--tone-danger-border);
}
</style>

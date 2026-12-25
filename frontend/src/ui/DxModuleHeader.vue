<script setup lang="ts">
defineProps<{
  title: string;
}>();
</script>

<template>
  <header class="dx-module-header-shell">
    <div class="dx-module-header">
      <div class="dx-module-header__left">
        <span class="dx-module-header__title">{{ title }}</span>
        <slot name="meta" />
      </div>

      <div class="dx-module-header__actions">
        <slot name="actions" />
      </div>
    </div>
    <slot name="banner" />
  </header>
</template>

<style scoped lang="scss">
.dx-module-header-shell {
  flex: 0 0 auto;
  border-bottom: 1px solid var(--border-hairline);
  background: var(--bg-canvas);
}

.dx-module-header {
  display: flex;
  min-height: 48px;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 0 var(--page-px);
}

.dx-module-header__left {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 10px;
}

.dx-module-header__title {
  color: var(--text-primary);
  font-size: 14px;
  font-weight: 600;
  white-space: nowrap;
}

.dx-module-header__actions {
  display: flex;
  flex-shrink: 0;
  align-items: center;
  gap: 8px;
}
</style>

<script setup lang="ts">
import { AlertTriangle } from "@lucide/vue";

import WorkspaceHomeView from "@/modules/audio/views/WorkspaceHomeView.vue";
import "@/modules/audio/styles/workbench.scss";

defineProps<{
  engineOnline: boolean;
}>();
</script>

<template>
  <div class="audio-wrapper">
    <div v-if="!engineOnline" class="audio-offline-bar" role="status">
      <AlertTriangle :size="14" aria-hidden="true" />
      <span>Node 本地服务（127.0.0.1:4317）尚未连接，部分文件扫描与转码功能暂不可用。</span>
    </div>
    <div class="audio-module-scope">
      <WorkspaceHomeView :engine-online="engineOnline" />
    </div>
  </div>
</template>

<style scoped lang="scss">
.audio-wrapper {
  display: flex;
  flex: 1 1 auto;
  min-height: 0;
  flex-direction: column;
  overflow: hidden;
  background: var(--bg-canvas);
}

.audio-offline-bar {
  display: flex;
  flex: 0 0 auto;
  align-items: center;
  gap: 8px;
  padding: 7px 20px;
  border-bottom: 1px solid var(--tone-warning-border);
  background: var(--tone-warning-soft);
  color: var(--tone-warning);
  font-size: 12px;
}
</style>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from "vue";

import AppProviders from "@/AppProviders.vue";
import AppErrorBoundary from "@/components/AppErrorBoundary.vue";
import AudioModuleView from "@/modules/audio/AudioModuleView.vue";
import { checkRuntimeHealth } from "@/modules/audio/services/localRuntime";
import CameraView from "@/modules/camera/CameraView.vue";
import CompressView from "@/modules/compress/CompressView.vue";
import DeliverView from "@/modules/deliver/DeliverView.vue";
import NcmView from "@/modules/ncm/NcmView.vue";
import SettingsView from "@/modules/settings/SettingsView.vue";
import ToolboxShell, { type ToolboxRouteId } from "@/shell/ToolboxShell.vue";
import { useWorkspaceOrder } from "@/shell/useWorkspaceOrder";

const { visibleOrder } = useWorkspaceOrder();
const activeRoute = ref<ToolboxRouteId>(visibleOrder.value[0] ?? "deliver");
const audioEngineOnline = ref(false);
let healthTimer: ReturnType<typeof setInterval> | null = null;

async function probeAudioEngine(): Promise<void> {
  try {
    const res = await checkRuntimeHealth();
    audioEngineOnline.value = Boolean(res?.ok);
    if (audioEngineOnline.value) return;
  } catch {
    audioEngineOnline.value = false;
  }

  const desktopBridge = (
    window as Window & {
      dreamxDesktop?: { ensureNodeService?: () => Promise<{ ok: boolean }> };
    }
  ).dreamxDesktop;
  if (!desktopBridge?.ensureNodeService) return;
  try {
    const ensured = await desktopBridge.ensureNodeService();
    if (ensured?.ok) {
      const retry = await checkRuntimeHealth();
      audioEngineOnline.value = Boolean(retry?.ok);
    }
  } catch {
    audioEngineOnline.value = false;
  }
}

onMounted(() => {
  void probeAudioEngine();
  healthTimer = setInterval(() => { void probeAudioEngine(); }, 8000);
});

onBeforeUnmount(() => {
  if (healthTimer) clearInterval(healthTimer);
});
</script>

<template>
  <AppProviders>
    <svg class="dx-svg-defs" aria-hidden="true" focusable="false">
      <defs>
        <linearGradient
          id="dx-brand-grad"
          gradientUnits="userSpaceOnUse"
          x1="2"
          y1="2"
          x2="22"
          y2="22"
        >
          <stop offset="0%" stop-color="#8B5CF6" />
          <stop offset="52%" stop-color="#5B5BF0" />
          <stop offset="100%" stop-color="#60A5FA" />
        </linearGradient>
        <linearGradient
          id="dx-brand-grad-light"
          gradientUnits="userSpaceOnUse"
          x1="2"
          y1="2"
          x2="22"
          y2="22"
        >
          <stop offset="0%" stop-color="#7C3AED" />
          <stop offset="52%" stop-color="#4F46E5" />
          <stop offset="100%" stop-color="#2563EB" />
        </linearGradient>
      </defs>
    </svg>
    <div class="app-shell">
      <AppErrorBoundary>
        <ToolboxShell
          v-model:active-route="activeRoute"
          :audio-engine-online="audioEngineOnline"
        >
          <KeepAlive>
            <DeliverView v-if="activeRoute === 'deliver'" />
            <AudioModuleView v-else-if="activeRoute === 'audio'" :engine-online="audioEngineOnline" />
            <NcmView v-else-if="activeRoute === 'ncm'" />
            <CameraView v-else-if="activeRoute === 'camera'" />
            <CompressView v-else-if="activeRoute === 'compress'" />
            <SettingsView
              v-else
              :audio-engine-online="audioEngineOnline"
              @recheck-audio="probeAudioEngine"
            />
          </KeepAlive>
        </ToolboxShell>
      </AppErrorBoundary>
    </div>
  </AppProviders>
</template>

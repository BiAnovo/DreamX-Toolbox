<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from "vue";

import AppProviders from "@/AppProviders.vue";
import AppErrorBoundary from "@/components/AppErrorBoundary.vue";
import AudioModuleView from "@/modules/audio/AudioModuleView.vue";
import { checkRuntimeHealth } from "@/modules/audio/services/localRuntime";
import CameraView from "@/modules/camera/CameraView.vue";
import DeliverView from "@/modules/deliver/DeliverView.vue";
import SettingsView from "@/modules/settings/SettingsView.vue";
import ToolboxShell, { type ToolboxRouteId } from "@/shell/ToolboxShell.vue";

const activeRoute = ref<ToolboxRouteId>("deliver");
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
    <div class="app-shell">
      <AppErrorBoundary>
        <ToolboxShell
          v-model:active-route="activeRoute"
          :audio-engine-online="audioEngineOnline"
        >
          <KeepAlive>
            <DeliverView v-if="activeRoute === 'deliver'" />
            <AudioModuleView v-else-if="activeRoute === 'audio'" :engine-online="audioEngineOnline" />
            <CameraView v-else-if="activeRoute === 'camera'" />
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

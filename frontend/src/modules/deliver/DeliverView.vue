<script setup lang="ts">
import { ChevronDown, Play, RefreshCw } from "@lucide/vue";
import { NDropdown, NSpin } from "naive-ui";
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";

import { ApiError } from "@/api/client";
import PreflightModal from "@/components/PreflightModal.vue";
import ProfileBand from "@/components/ProfileBand.vue";
import ProgressPanel from "@/components/ProgressPanel.vue";
import StatusHeader from "@/components/StatusHeader.vue";
import TimelineMatrix from "@/components/TimelineMatrix.vue";
import { useAppFeedback } from "@/composables/useAppFeedback";
import { useBatchPolling } from "@/composables/useBatchPolling";
import { localizeUserMessage } from "@/domain/log-localization";
import { useI18n } from "@/i18n";
import { useBatchStore } from "@/stores/batch";
import { useDeliveryStore } from "@/stores/delivery";
import { useProfileStore } from "@/stores/profiles";
import { useWorkspaceStore } from "@/stores/workspace";

const workspace = useWorkspaceStore();
const profiles = useProfileStore();
const delivery = useDeliveryStore();
const batch = useBatchStore();
const polling = useBatchPolling();
const feedback = useAppFeedback();
const { bi } = useI18n();

const loading = ref(true);
const initializing = ref(false);
const filteredTimelineIds = ref<string[] | null>(null);
const timelineFilterActive = ref(false);
const showPreflight = ref(false);
const pendingExportRequest = ref<ReturnType<typeof delivery.buildRequest> | null>(null);
const controller = new AbortController();

const activeBatch = computed(() => Boolean(batch.current && !batch.terminal));
const visibleSelectedCount = computed(() =>
  filteredTimelineIds.value === null
    ? delivery.selectedCount
    : delivery.selectedCountForTimelineIds(filteredTimelineIds.value),
);

const canPreflight = computed(
  () =>
    workspace.ready &&
    visibleSelectedCount.value > 0 &&
    Boolean(profiles.selected) &&
    !activeBatch.value &&
    delivery.phase !== "preflighting" &&
    !delivery.createLocked,
);

const canResumePolling = computed(() =>
  Boolean(
    batch.current &&
      !batch.polling &&
      (!batch.terminal || batch.lastEventSeq < batch.current.last_event_seq),
  ),
);

const syncMenuOptions = computed(() => [
  {
    label: bi("刷新时间线与预设", "Refresh Timelines & Presets"),
    key: "refresh",
  },
  {
    label: bi("完全重连并重新初始化工作台", "Reconnect & Reinitialize Workbench"),
    key: "reinitialize",
  },
]);

function handleTimelineFilterChange(ids: string[]): void {
  filteredTimelineIds.value = ids;
}

function handleTimelineFilterStateChange(active: boolean): void {
  timelineFilterActive.value = active;
}

function handleSyncMenuSelect(key: string): void {
  if (key === "reinitialize") {
    void initializeWorkspace();
  } else {
    void refreshProject();
  }
}

function dismissCompletedBatch(): void {
  if (delivery.createLocked || activeBatch.value) return;
  batch.current = null;
  batch.events = [];
  delivery.resetIdentity();
  feedback.message.success("已清空上批次状态，可直接选择下一批导出");
}

async function refreshProject(): Promise<void> {
  if (delivery.createLocked || workspace.refreshing) return;
  if (!timelineFilterActive.value && (workspace.inventory?.timelines?.length ?? 0) > 20) {
    const confirmed = await feedback.confirm({
      title: "确认同步全部时间线",
      content: "当前未筛选且工程时间线较多，同步将遍历全部时间线，是否继续？",
      positiveText: "继续同步",
      negativeText: "取消",
    });
    if (confirmed === false) return;
  }
  workspace.recordOperationLog({
    context: "INIT",
    level: "info",
    title: "正在同步 Resolve 状态",
    detail: "正在重新读取 Resolve 连接、工程、时间线和交付预设。",
  });
  feedback.loading.start();
  try {
    const selectedIds = filteredTimelineIds.value ?? [];
    await workspace.refresh(
      timelineFilterActive.value ? { timelineIds: selectedIds } : {},
    );
    delivery.syncTimelines(workspace.inventory?.timelines ?? []);
    if (workspace.inventory?.project_id) {
      delivery.loadRoleMappings(
        workspace.inventory.project_id,
        workspace.inventory.timelines ?? [],
      );
    }
    delivery.invalidate();
    if (batch.terminal) {
      batch.current = null;
      batch.events = [];
    }
    feedback.loading.finish();
    feedback.message.success("已同步 Resolve 最新状态");
  } catch (error) {
    feedback.loading.error();
    feedback.message.error(
      localizeUserMessage(error instanceof Error ? error.message : "", "同步状态失败，请查看日志后重试。"),
    );
  }
}

async function initializeWorkspace(): Promise<void> {
  if (delivery.createLocked || initializing.value) return;
  initializing.value = true;
  workspace.recordOperationLog({
    context: "INIT",
    level: "info",
    title: "正在重新初始化工作台",
    detail: "正在重新连接 Resolve，并清理残留批次状态、重新读取工程与预设。",
  });
  feedback.loading.start();
  try {
    await Promise.all([
      workspace.loadInitial(controller.signal),
      profiles.load(controller.signal),
      batch.loadRecent(controller.signal),
    ]);
    delivery.syncTimelines(workspace.inventory?.timelines ?? []);
    if (workspace.inventory?.project_id) {
      delivery.loadRoleMappings(
        workspace.inventory.project_id,
        workspace.inventory.timelines ?? [],
      );
    }
    delivery.resetIdentity();
    feedback.loading.finish();
    feedback.message.success("工作台已重新连接并就绪");
  } catch (error) {
    feedback.loading.error();
    feedback.message.error(
      localizeUserMessage(error instanceof Error ? error.message : "", "重新初始化失败，请查看日志后重试。"),
    );
  } finally {
    initializing.value = false;
    loading.value = false;
  }
}

onMounted(async () => {
  feedback.loading.start();
  try {
    await Promise.all([
      workspace.loadInitial(controller.signal),
      profiles.load(controller.signal),
      batch.loadRecent(controller.signal),
    ]);
    delivery.syncTimelines(workspace.inventory?.timelines ?? []);
    if (workspace.inventory?.project_id) {
      delivery.loadRoleMappings(
        workspace.inventory.project_id,
        workspace.inventory.timelines ?? [],
      );
    }
    if (
      batch.current &&
      (!batch.terminal || batch.lastEventSeq < batch.current.last_event_seq)
    ) {
      polling.start();
    }
    feedback.loading.finish();
  } catch (error) {
    if (!controller.signal.aborted) {
      feedback.loading.error();
      feedback.notification.error({
        title: "工作台加载失败",
        content: localizeUserMessage(error instanceof Error ? error.message : "", "无法加载工作台，请点击“同步 Resolve”重试。"),
      });
    }
  } finally {
    loading.value = false;
  }
});

onBeforeUnmount(() => {
  controller.abort();
});

watch(
  () => workspace.inventory?.fingerprint,
  () => {
    delivery.syncTimelines(workspace.inventory?.timelines ?? []);
    if (workspace.inventory?.project_id) {
      delivery.loadRoleMappings(
        workspace.inventory.project_id,
        workspace.inventory.timelines ?? [],
      );
    }
  },
);

watch(
  () => (batch.current && batch.terminal ? batch.current.id : null),
  async (batchId) => {
    if (!batchId) return;
    if (batch.current?.status === "cancelled") return;
    try {
      await workspace.refresh({ rereadTimelines: false });
    } catch (error) {
      feedback.message.warning(
        `批次结束后未能刷新时间线：${localizeUserMessage(error instanceof Error ? error.message : "", "请点击“同步 Resolve”重新读取。")}`,
      );
    }
  },
);

async function exportDelivery(): Promise<void> {
  if (
    !canPreflight.value ||
    !workspace.inventory?.project_id ||
    !workspace.inventory.fingerprint ||
    !profiles.selected
  ) {
    return;
  }
  // Automatically detach completed/failed/cancelled batch so the operator can
  // start the next batch seamlessly without restarting the app.
  if (batch.terminal) {
    batch.current = null;
    batch.events = [];
    delivery.resetIdentity();
  }
  try {
    const request = delivery.buildRequest({
      projectId: workspace.inventory.project_id,
      fingerprint: workspace.inventory.fingerprint,
      timelines: workspace.inventory.timelines ?? [],
      ...(filteredTimelineIds.value === null ? {} : { timelineIds: filteredTimelineIds.value }),
      profile: profiles.selected,
      renderPresets: workspace.renderPresetSelections,
      conflict: "skip",
    });
    pendingExportRequest.value = request;
    showPreflight.value = true;
  } catch (error) {
    showPreflight.value = false;
    feedback.message.error(
      localizeUserMessage(error instanceof Error ? error.message : "", "预检失败，请查看具体问题后重试。"),
    );
  }
}

function resumeUncertainCreate(): void {
  showPreflight.value = true;
}

function attached(): void {
  polling.start();
}

async function cancelBatch(): Promise<void> {
  if (!batch.current || delivery.createLocked) return;
  const confirmed = await feedback.confirm({
    title: "取消当前批次",
    content: "取消请求会在当前安全检查点生效，已产生的交付结果不会自动删除。",
    positiveText: "请求取消",
  });
  if (!confirmed) return;
  try {
    await batch.cancel();
    polling.start();
    feedback.message.warning("已提交取消请求");
  } catch (error) {
    feedback.message.error(
      localizeUserMessage(error instanceof Error ? error.message : "", "取消失败，请查看日志后重试。"),
    );
  }
}

async function retryFailed(): Promise<void> {
  if (!batch.current || (delivery.createLocked && !delivery.canReplayRetry)) return;
  try {
    const retried = await delivery.retryFailed(batch.current.id);
    batch.attach(retried);
    polling.start();
    feedback.message.success("失败项重试批次已创建");
  } catch (error) {
    if (error instanceof ApiError && error.preflight) {
      delivery.adoptPreflight(error.preflight);
      showPreflight.value = true;
      feedback.message.warning("重试前出现新的警告，请重新确认");
      return;
    }
    feedback.message.error(
      localizeUserMessage(error instanceof Error ? error.message : "", "重试失败，请查看日志后重试。"),
    );
  }
}
</script>

<template>
  <div class="workbench">
    <StatusHeader>
      <template #actions>
        <div class="split-sync">
          <button
            type="button"
            class="studio-btn studio-btn--ghost split-sync__main"
            :disabled="workspace.refreshing || initializing || delivery.createLocked"
            :title="bi('同步 Resolve 工程、时间线与渲染预设', 'Sync Resolve project, timelines & render presets')"
            @click="refreshProject"
          >
            <RefreshCw :size="13" :class="{ 'is-spin': workspace.refreshing || initializing }" />
            <span>{{ bi("同步 Resolve", "Sync Resolve") }}</span>
          </button>
          <NDropdown
            trigger="click"
            placement="bottom-end"
            :options="syncMenuOptions"
            @select="handleSyncMenuSelect"
          >
            <button
              type="button"
              class="studio-btn studio-btn--ghost split-sync__more"
              :disabled="workspace.refreshing || initializing || delivery.createLocked"
              aria-label="更多同步选项"
              title="更多同步选项"
            >
              <ChevronDown :size="13" />
            </button>
          </NDropdown>
        </div>

        <button
          v-if="delivery.canReplayCreate"
          type="button"
          class="studio-btn studio-btn--accent"
          @click="resumeUncertainCreate"
        >
          <RefreshCw :size="13" />
          <span>恢复创建</span>
        </button>

        <button
          v-if="canResumePolling"
          type="button"
          class="studio-btn studio-btn--subtle"
          @click="polling.start"
        >
          <RefreshCw :size="13" />
          <span>恢复轮询</span>
        </button>

        <button
          type="button"
          class="studio-btn studio-btn--cta"
          :disabled="!canPreflight"
          @click="exportDelivery"
        >
          <Play :size="13" fill="currentColor" />
          <span>{{ bi("导出", "Export") }}</span>
          <span class="cta-badge mono">{{ visibleSelectedCount }}</span>
        </button>
      </template>
    </StatusHeader>

    <ProgressPanel
      v-if="!loading"
      @cancel="cancelBatch"
      @retry="retryFailed"
      @dismiss="dismissCompletedBatch"
    />

    <main class="workbench__main">
      <div v-if="loading" class="loading-workbench" aria-live="polite">
        <NSpin size="large" description="正在连接 DaVinci Resolve 工作台…" />
      </div>
      <template v-else>
        <ProfileBand />
        <TimelineMatrix
          @filter-change="handleTimelineFilterChange"
          @filter-state-change="handleTimelineFilterStateChange"
        />
      </template>
    </main>

    <PreflightModal
      v-model:show="showPreflight"
      :request="pendingExportRequest"
      @attached="attached"
    />
  </div>
</template>

<style scoped lang="scss">
.loading-workbench {
  display: grid;
  flex: 1 1 auto;
  min-height: 360px;
  place-items: center;
}

.split-sync {
  display: inline-flex;
  align-items: center;
  border: 1px solid var(--border-hairline);
  border-radius: var(--radius-sm);
  background: rgb(255 255 255 / 2.6%);
}

.split-sync__main {
  height: 29px;
  border-radius: 5px 0 0 5px;
}

.split-sync__more {
  width: 24px;
  height: 29px;
  padding: 0;
  border-left: 1px solid var(--border-hairline);
  border-radius: 0 5px 5px 0;
}

.cta-badge {
  padding: 1px 6px;
  border-radius: 99px;
  background: rgb(12 13 16 / 14%);
  font-size: 11px;
}

.studio-btn--cta:disabled .cta-badge {
  background: rgb(255 255 255 / 7%);
}

.is-spin {
  animation: wb-spin 750ms linear infinite;
}

@keyframes wb-spin {
  to {
    transform: rotate(360deg);
  }
}
</style>

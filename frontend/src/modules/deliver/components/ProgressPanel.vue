<script setup lang="ts">
import { Check, ChevronDown, ChevronUp, CircleAlert, LoaderCircle, RotateCcw, Square } from "@lucide/vue";
import { computed, ref } from "vue";

import { useBatchStore } from "@/stores/batch";
import { useDeliveryStore } from "@/stores/delivery";

const emit = defineEmits<{
  cancel: [];
  retry: [];
  dismiss: [];
}>();

const batch = useBatchStore();
const delivery = useDeliveryStore();
const detailsExpanded = ref(true);

const stages = [
  { key: "preflight", label: "预检" },
  { key: "provision", label: "准备时间线" },
  { key: "mask", label: "配置轨道" },
  { key: "render", label: "渲染输出" },
  { key: "finalize", label: "收尾交付" },
] as const;

const isVisible = computed(() => Boolean(batch.current || delivery.phase === "preflighting"));

const stageIndex = computed(() => {
  const current = batch.current;
  if (!current) return delivery.phase === "preflighting" ? 0 : -1;
  if (current.status === "completed" || current.status === "completed_with_errors") return stages.length - 1;
  if (current.status === "cancelled" || (current.status === "failed" && current.stage === "failed")) return stages.length - 1;

  const stage = (current.stage ?? "").toLowerCase();
  if (stage.includes("final") || stage.includes("cleanup") || stage.includes("manifest") || stage.includes("recovery")) return 4;
  if (stage.includes("render") || stage.includes("executing") || stage.includes("delivery") || stage.includes("process")) return 3;
  if (stage.includes("enablement") || stage.includes("mask")) return 2;
  if (stage.includes("provision") || stage === "running" || stage.includes("coordinator") || stage.includes("setup")) return 1;
  return 0;
});

const hasFailure = computed(() => {
  const current = batch.current;
  return Boolean(
    current &&
      (current.status === "failed" ||
        current.status === "completed_with_errors" ||
        (current.stage ?? "").includes("failed") ||
        (current.stage ?? "").includes("unsafe")),
  );
});

const isActive = computed(() => {
  const status = batch.current?.status;
  return delivery.phase === "preflighting" || status === "running" || status === "cancelling";
});

const hasFailedItems = computed(
  () => batch.current?.items.some((item) => item.status === "failed") ?? false,
);

const currentLabel = computed(() => {
  const current = batch.current;
  if (!current) return delivery.phase === "preflighting" ? "正在预检" : "等待开始";
  if (current.status === "completed") return "批次已完成";
  if (current.status === "completed_with_errors") return "完成，但存在失败项";
  if (current.status === "cancelled") return "批次已取消";
  if (current.status === "cancelling") return "正在取消";
  if (current.status === "failed") return "批次执行失败";
  return stages[stageIndex.value]?.label ?? "处理中";
});

const progressPercent = computed(() => {
  const current = batch.current;
  if (!current) return 0;
  if (current.status === "completed" || current.status === "completed_with_errors") return 100;
  return Math.round(Math.max(0, Math.min(1, current.progress)) * 100);
});

const itemSummary = computed(() => {
  const items = batch.current?.items ?? [];
  const completed = items.filter((item) => ["completed", "skipped"].includes(item.status)).length;
  const failed = items.filter((item) => item.status === "failed").length;
  return { completed, failed, total: items.length };
});

const taskRows = computed(() => (batch.current?.items ?? []).map((item) => {
  const resources = item.temporary_timelines ?? [];
  const activeResource = [...resources].reverse().find((resource) => resource.cleanup_state !== "deleted") ?? resources.at(-1);
  let phase = "排队中";
  if (item.status === "completed") phase = "已交付";
  else if (item.status === "failed") phase = "失败";
  else if (item.status === "cancelled") phase = "已取消";
  else if (item.status === "skipped") phase = "已跳过";
  else if (activeResource?.cleanup_state === "deleting") phase = "清理中";
  else if (activeResource?.preparation_state === "track_masked" || activeResource?.preparation_state === "preserved") phase = "已配轨道";
  else if (activeResource?.preparation_state === "renamed") phase = "已备时间线";
  else if (activeResource?.preparation_state === "copied" || activeResource?.preparation_state === "created") phase = "已建副本";
  else if (item.status === "running") phase = currentLabel.value;
  return {
    ...item,
    phase,
    resourceCount: resources.length,
  };
}));

function stageState(index: number): "done" | "active" | "pending" | "failed" {
  if (hasFailure.value && index === stageIndex.value) return "failed";
  if (stageIndex.value < 0) return "pending";
  if (index < stageIndex.value || (index === stageIndex.value && progressPercent.value === 100)) return "done";
  if (index === stageIndex.value) return "active";
  return "pending";
}

function taskTone(status: string): string {
  if (status === "completed") return "done";
  if (status === "failed") return "failed";
  if (status === "running") return "active";
  return "pending";
}
</script>

<template>
  <section
    v-if="isVisible"
    class="exec-strip"
    data-testid="batch-progress-panel"
    aria-label="批次进度"
  >
    <div class="exec-strip__top">
      <div class="exec-strip__left">
        <span
          class="exec-badge"
          :class="{
            'is-done': batch.current?.status === 'completed',
            'is-failed': hasFailure,
            'is-muted': batch.current?.status === 'cancelled',
          }"
        >
          <LoaderCircle v-if="isActive" :size="13" class="is-spin" aria-hidden="true" />
          <Check v-else-if="batch.current?.status === 'completed'" :size="13" aria-hidden="true" />
          <CircleAlert v-else-if="hasFailure" :size="13" aria-hidden="true" />
          <span>{{ currentLabel }}</span>
        </span>

        <ol class="exec-stages" aria-label="执行阶段">
          <template v-for="(stage, index) in stages" :key="stage.key">
            <li class="exec-stage" :class="`is-${stageState(index)}`">
              {{ stage.label }}
            </li>
            <li v-if="index < stages.length - 1" class="exec-stage-sep" aria-hidden="true" />
          </template>
        </ol>
      </div>

      <div class="exec-strip__right">
        <span v-if="itemSummary.total > 0" class="exec-meta mono">
          {{ itemSummary.completed }}/{{ itemSummary.total }} 项
          <template v-if="itemSummary.failed"> · {{ itemSummary.failed }} 失败</template>
        </span>
        <span class="exec-percent mono">{{ progressPercent }}%</span>

        <button
          v-if="taskRows.length > 0"
          type="button"
          class="studio-btn studio-btn--ghost"
          @click="detailsExpanded = !detailsExpanded"
        >
          <span>明细</span>
          <ChevronUp v-if="detailsExpanded" :size="13" />
          <ChevronDown v-else :size="13" />
        </button>

        <button
          v-if="isActive && batch.current"
          type="button"
          class="studio-btn studio-btn--danger"
          :disabled="delivery.createLocked"
          @click="emit('cancel')"
        >
          <Square :size="12" />
          <span>取消批次</span>
        </button>

        <button
          v-if="batch.terminal && (hasFailedItems || delivery.canReplayRetry)"
          type="button"
          class="studio-btn studio-btn--accent"
          :disabled="delivery.createLocked && !delivery.canReplayRetry"
          @click="emit('retry')"
        >
          <RotateCcw :size="13" />
          <span>{{ delivery.canReplayRetry ? "确认重试结果" : `重试失败项 (${itemSummary.failed})` }}</span>
        </button>

        <button
          v-if="batch.terminal"
          type="button"
          class="studio-btn studio-btn--subtle"
          :disabled="delivery.createLocked"
          @click="emit('dismiss')"
        >
          开始下一批
        </button>
      </div>
    </div>

    <div class="exec-track" aria-hidden="true">
      <div
        class="exec-track__fill"
        :class="{
          'is-done': batch.current?.status === 'completed',
          'is-failed': hasFailure,
        }"
        :style="{ width: `${progressPercent}%` }"
      />
    </div>

    <div v-if="detailsExpanded && taskRows.length > 0" class="exec-details" aria-label="批次任务列表">
      <div
        v-for="task in taskRows"
        :key="task.id"
        class="exec-card"
        :class="`is-${taskTone(task.status)}`"
      >
        <div class="exec-card__main">
          <strong :title="task.timeline_name ?? task.timeline_id">
            {{ task.timeline_name ?? task.timeline_id }}
          </strong>
          <small class="mono">
            {{ task.versions.join(" / ") || "—" }}
            <template v-if="task.resourceCount"> · {{ task.resourceCount }} 临时版本</template>
          </small>
          <small v-if="task.error" class="exec-card__err" :title="task.error">
            {{ task.error }}
          </small>
        </div>
        <span class="exec-card__state">{{ task.phase }}</span>
      </div>
    </div>
  </section>
</template>

<style scoped lang="scss">
.exec-strip {
  flex: 0 0 auto;
  background: #13161f;
  border-bottom: 1px solid var(--border-subtle);
}

.exec-strip__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 9px 20px;
  flex-wrap: wrap;
}

.exec-strip__left {
  display: flex;
  min-width: 0;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}

.exec-badge {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--accent);
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
}

.exec-badge.is-done {
  color: var(--tone-success);
}

.exec-badge.is-failed {
  color: var(--tone-danger);
}

.exec-badge.is-muted {
  color: var(--text-secondary);
}

.is-spin {
  animation: exec-spin 900ms linear infinite;
}

@keyframes exec-spin {
  to {
    transform: rotate(360deg);
  }
}

.exec-stages {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.exec-stage {
  padding: 2px 8px;
  border-radius: 99px;
  color: var(--text-muted);
  font-size: 11px;
  white-space: nowrap;
}

.exec-stage.is-done {
  color: var(--text-secondary);
}

.exec-stage.is-active {
  background: var(--accent-soft);
  box-shadow: inset 0 0 0 1px var(--accent-border);
  color: var(--text-primary);
}

.exec-stage.is-failed {
  background: var(--tone-danger-soft);
  box-shadow: inset 0 0 0 1px var(--tone-danger-border);
  color: #ffb3ba;
}

.exec-stage-sep {
  width: 10px;
  height: 1px;
  background: var(--border-subtle);
}

.exec-strip__right {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.exec-meta {
  color: var(--text-muted);
  font-size: 11.5px;
}

.exec-percent {
  color: var(--text-primary);
  font-size: 14px;
  font-weight: 600;
}

.exec-track {
  width: 100%;
  height: 2px;
  background: rgb(255 255 255 / 5%);
}

.exec-track__fill {
  height: 100%;
  background: linear-gradient(90deg, var(--accent), #8fc0ff);
  transition: width 320ms ease;
}

.exec-track__fill.is-done {
  background: var(--tone-success);
}

.exec-track__fill.is-failed {
  background: var(--tone-danger);
}

.exec-details {
  display: grid;
  max-height: 196px;
  overflow: auto;
  grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
  gap: 8px;
  padding: 10px 20px 12px;
  border-top: 1px solid var(--border-hairline);
  background: rgb(0 0 0 / 20%);
}

.exec-card {
  display: flex;
  min-width: 0;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 7px 10px;
  border: 1px solid var(--border-hairline);
  border-radius: var(--radius-sm);
  background: rgb(255 255 255 / 2.6%);
}

.exec-card__main {
  display: grid;
  min-width: 0;
  gap: 2px;
}

.exec-card__main strong,
.exec-card__main small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.exec-card__main strong {
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 500;
}

.exec-card__main small {
  color: var(--text-muted);
  font-size: 11px;
}

.exec-card__err {
  color: #ff9ba7 !important;
}

.exec-card__state {
  flex: 0 0 auto;
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 500;
}

.exec-card.is-done .exec-card__state {
  color: var(--tone-success);
}

.exec-card.is-active .exec-card__state {
  color: var(--accent);
}

.exec-card.is-failed {
  border-color: var(--tone-danger-border);
}

.exec-card.is-failed .exec-card__state {
  color: var(--tone-danger);
}
</style>

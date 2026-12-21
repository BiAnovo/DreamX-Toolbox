<script setup lang="ts">
import { NAlert, NButton, NSpace } from "naive-ui";
import { nextTick, onErrorCaptured, ref } from "vue";

import type { BatchInfo } from "@/api/types";
import { classifyUiFailure } from "@/domain/ui-diagnostics";
import type { DiagnosticCode } from "@/domain/ui-diagnostics";
import { useBatchStore } from "@/stores/batch";

type BatchStatus = BatchInfo["status"];

interface BatchRecoverySnapshot {
  shortId: string;
  status: BatchStatus;
}

const batchStatusLabels: Record<BatchStatus, string> = {
  created: "已创建",
  running: "运行中",
  completed: "已完成",
  completed_with_errors: "已完成（含错误）",
  failed: "失败",
  cancelling: "正在取消",
  cancelled: "已取消",
};

const batch = useBatchStore();
const failed = ref(false);
const diagnosticCode = ref<DiagnosticCode>("UI-RUNTIME-001");
const recoverySurface = ref<HTMLElement | null>(null);
const batchSnapshot = ref<BatchRecoverySnapshot | null>();
let batchSnapshotCaptured = false;

function snapshotBatch(): BatchRecoverySnapshot | null {
  const current = batch.current;
  if (!current) return null;
  return {
    shortId: /^[a-f\d]{12}$/iu.test(current.id) ? current.id.slice(0, 8) : "不可用",
    status: current.status,
  };
}

onErrorCaptured((_error, _instance, info) => {
  diagnosticCode.value = classifyUiFailure(info);
  if (!batchSnapshotCaptured) {
    batchSnapshot.value = snapshotBatch();
    batchSnapshotCaptured = true;
  }
  failed.value = true;
  void nextTick(() => recoverySurface.value?.focus());

  // The fallback owns this browser failure; backend batch state is left untouched.
  return false;
});
</script>

<template>
  <slot v-if="!failed" />
  <main
    v-else
    ref="recoverySurface"
    class="app-recovery"
    role="alert"
    aria-live="assertive"
    aria-atomic="true"
    tabindex="-1"
  >
    <div class="app-recovery__content">
      <NAlert type="error" title="界面暂时无法继续运行" :show-icon="true">
        <p>
          当前浏览器界面已停止更新。后端任务状态未因本次界面异常而改变，请通过恢复入口重新确认运行状态。
        </p>
        <p class="app-recovery__diagnostic">
          诊断编号：<span class="mono">{{ diagnosticCode }}</span>
        </p>
        <dl v-if="batchSnapshot" class="app-recovery__batch" aria-label="异常发生时的批次状态快照">
          <div>
            <dt>批次</dt>
            <dd class="mono">
              {{ batchSnapshot.shortId }}
            </dd>
          </div>
          <div>
            <dt>状态</dt>
            <dd :data-batch-status="batchSnapshot.status">
              {{ batchStatusLabels[batchSnapshot.status] }}
            </dd>
          </div>
        </dl>
        <p v-else class="app-recovery__batch-empty">
          异常发生时没有可显示的批次。
        </p>
      </NAlert>
      <NSpace class="app-recovery__actions" :size="8" wrap>
        <NButton tag="a" href="/" type="primary">
          重新载入并初始化界面
        </NButton>
      </NSpace>
    </div>
  </main>
</template>

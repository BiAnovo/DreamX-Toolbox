import { onBeforeUnmount, ref } from "vue";

import { useBatchStore } from "@/stores/batch";

export function useBatchPolling() {
  const batch = useBatchStore();
  const active = ref(false);
  let generation = 0;
  let timer: ReturnType<typeof setTimeout> | null = null;
  let controller: AbortController | null = null;

  function isCurrent(requestController: AbortController, currentGeneration: number): boolean {
    return active.value && currentGeneration === generation && controller === requestController;
  }

  function stop(): void {
    generation += 1;
    active.value = false;
    if (timer) clearTimeout(timer);
    timer = null;
    controller?.abort();
    controller = null;
    batch.polling = false;
  }

  async function poll(currentGeneration: number): Promise<void> {
    if (!active.value || currentGeneration !== generation || !batch.current) return;
    const requestController = new AbortController();
    controller = requestController;
    try {
      const refreshed = await batch.refresh(requestController.signal);
      if (!isCurrent(requestController, currentGeneration)) return;
      const appended = await batch.drainEvents(requestController.signal);
      if (!isCurrent(requestController, currentGeneration)) return;
      batch.consecutiveErrors = 0;
      batch.error = null;
      const drained = refreshed ? batch.lastEventSeq >= refreshed.last_event_seq : true;
      batch.consecutiveNoProgress = drained || appended > 0 ? 0 : batch.consecutiveNoProgress + 1;
      if (batch.terminal && drained) {
        stop();
        return;
      }
      if (batch.terminal && batch.consecutiveNoProgress >= 5) {
        batch.error = "终态事件连续 5 次没有进展，轮询已暂停；请检查日志文件后手动恢复";
        stop();
        return;
      }
    } catch (error) {
      if (requestController.signal.aborted || !isCurrent(requestController, currentGeneration)) return;
      batch.consecutiveErrors += 1;
      batch.error = error instanceof Error ? error.message : "批次轮询失败";
      if (batch.consecutiveErrors >= 8) {
        batch.error = `轮询连续失败 ${batch.consecutiveErrors} 次，已暂停：${batch.error}`;
        stop();
        return;
      }
    } finally {
      if (controller === requestController) controller = null;
    }
    if (!active.value || currentGeneration !== generation) return;
    const delay = Math.min(5000, 750 * 2 ** Math.min(batch.consecutiveErrors, 3));
    timer = setTimeout(() => void poll(currentGeneration), delay);
  }

  function start(): void {
    stop();
    if (!batch.current) return;
    batch.consecutiveErrors = 0;
    batch.consecutiveNoProgress = 0;
    batch.error = null;
    active.value = true;
    batch.polling = true;
    const currentGeneration = generation;
    void poll(currentGeneration);
  }

  onBeforeUnmount(stop);
  return { active, start, stop };
}

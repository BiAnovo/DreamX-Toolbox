import { defineStore } from "pinia";

import { api } from "@/api/client";
import type { BatchEvent, BatchInfo } from "@/api/types";

const terminalStates = new Set(["completed", "completed_with_errors", "failed", "cancelled"]);
const activeStates = new Set(["running", "cancelling"]);

export const useBatchStore = defineStore("batch", {
  state: () => ({
    current: null as BatchInfo | null,
    events: [] as BatchEvent[],
    loading: false,
    polling: false,
    consecutiveErrors: 0,
    consecutiveNoProgress: 0,
    error: null as string | null,
  }),
  getters: {
    terminal(state): boolean {
      return state.current ? terminalStates.has(state.current.status) : false;
    },
    lastEventSeq(state): number {
      return state.events.at(-1)?.seq ?? 0;
    },
    logs(state): BatchEvent[] {
      return state.events;
    },
  },
  actions: {
    async loadRecent(signal?: AbortSignal): Promise<void> {
      this.loading = true;
      try {
        const batches = await api.batches(signal);
        // Historical batches remain auditable through the API, but must not occupy
        // the live console every time the workbench opens.
        this.current = batches.find((candidate) => activeStates.has(candidate.status)) ?? null;
        this.events = [];
      } finally {
        this.loading = false;
      }
    },
    attach(batch: BatchInfo): void {
      if (this.current?.id !== batch.id) this.events = [];
      this.current = batch;
      this.error = null;
      this.consecutiveErrors = 0;
      this.consecutiveNoProgress = 0;
    },
    async refresh(signal?: AbortSignal): Promise<BatchInfo | null> {
      const batchId = this.current?.id;
      if (!batchId) return null;
      const refreshed = await api.batch(batchId, signal);
      if (signal?.aborted || this.current?.id !== batchId) return null;
      if (refreshed.id !== batchId) throw new Error(`批次刷新身份不匹配：期望 ${batchId}，收到 ${refreshed.id}`);
      this.current = refreshed;
      return refreshed;
    },
    async drainEvents(signal?: AbortSignal): Promise<number> {
      const batchId = this.current?.id;
      if (!batchId) return 0;
      const cursor = this.lastEventSeq;
      const incoming = [...await api.batchEvents(batchId, cursor, signal)].sort((left, right) => left.seq - right.seq);
      if (signal?.aborted || this.current?.id !== batchId || this.lastEventSeq !== cursor) return 0;
      if (incoming.length === 0) return 0;
      const seen = new Set(this.events.map((event) => event.seq));
      let expected = cursor + 1;
      const appended: BatchEvent[] = [];
      for (const event of incoming) {
        if (event.batch_id && event.batch_id !== batchId) throw new Error(`批次事件身份不匹配：期望 ${batchId}，收到 ${event.batch_id}`);
        if (seen.has(event.seq) || event.seq <= cursor) continue;
        if (event.seq !== expected) throw new Error(`批次事件序列不连续：期望 ${expected}，收到 ${event.seq}`);
        appended.push(event);
        seen.add(event.seq);
        expected += 1;
      }
      this.events.push(...appended);
      return appended.length;
    },
    async cancel(): Promise<void> {
      if (!this.current) return;
      this.current = await api.cancelBatch(this.current.id);
    },
  },
});

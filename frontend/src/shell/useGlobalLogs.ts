import { computed, ref } from "vue";

import type { BatchEvent } from "@/api/types";
import { localizeLogMessage, localizeUserMessage } from "@/domain/log-localization";
import { useI18n } from "@/i18n";
import { translateConsoleText } from "@/i18n/logTranslator";
import { useWorkspaceStore as useAudioWorkspaceStore } from "@/modules/audio/stores/workspace";
import { useBatchStore } from "@/stores/batch";
import { useWorkspaceStore } from "@/stores/workspace";

export type GlobalLogModule = "deliver" | "audio" | "ncm" | "camera" | "compress" | "system";
export type GlobalLogLevel = "info" | "success" | "warn" | "error";

export interface UnifiedLogEntry {
  id: string;
  timestamp: number;
  module: GlobalLogModule;
  level: GlobalLogLevel;
  tag: string;
  message: string;
  code?: string;
  hint?: string;
}

const customLogs = ref<UnifiedLogEntry[]>([]);
let nextCustomId = 1;

export function pushGlobalLog(input: {
  module: GlobalLogModule;
  level?: GlobalLogLevel;
  tag: string;
  message: string;
  code?: string;
  hint?: string;
}): void {
  customLogs.value.push({
    id: `custom-${nextCustomId++}`,
    timestamp: Date.now(),
    module: input.module,
    level: input.level ?? "info",
    tag: input.tag.toUpperCase(),
    message: input.message,
    ...(input.code ? { code: input.code } : {}),
    ...(input.hint ? { hint: input.hint } : {}),
  });
  if (customLogs.value.length > 400) {
    customLogs.value.splice(0, customLogs.value.length - 400);
  }
}

export function clearCustomLogs(module?: GlobalLogModule): void {
  if (!module) {
    customLogs.value = [];
    return;
  }
  customLogs.value = customLogs.value.filter((entry) => entry.module !== module);
}

function normalizeTag(value: string | null | undefined, fallback: string): string {
  const tag = value?.trim().toUpperCase();
  return tag && /^[A-Z0-9_-]{1,14}$/u.test(tag) ? tag : fallback;
}

function batchErrorCode(event: BatchEvent): string | undefined {
  if (event.level !== "error") return undefined;
  if (event.failure?.code) return event.failure.code;
  if (event.error_code) return event.error_code;
  const msg = event.message.toLocaleLowerCase("zh-CN");
  if (msg.includes("audio role mapping") || msg.includes("track range")) return "RVM-AUDIO-MAPPING-001";
  if (msg.includes("timeline activation") || msg.includes("activate_timeline")) return "RVM-TIMELINE-ACTIVATION-001";
  if (msg.includes("render")) return "RVM-RENDER-001";
  if (msg.includes("restore") || msg.includes("recovery") || msg.includes("恢复")) return "RVM-RECOVERY-001";
  return "RVM-BATCH-001";
}

function mapLevel(level: string | undefined): GlobalLogLevel {
  if (level === "error") return "error";
  if (level === "warn" || level === "warning") return "warn";
  if (level === "success" || level === "ok") return "success";
  return "info";
}

export function useGlobalLogs() {
  const batchStore = useBatchStore();
  const deliverWorkspace = useWorkspaceStore();
  const audioWorkspace = useAudioWorkspaceStore();
  const { locale } = useI18n();

  const entries = computed<UnifiedLogEntry[]>(() => {
    const activeLocale = locale.value;
    const tr = (text: string) => translateConsoleText(text, activeLocale);

    const deliverBatchEntries: UnifiedLogEntry[] = batchStore.logs.map((event) => {
      const code = batchErrorCode(event);
      const rawMessage = event.failure
        ? `${event.failure.title}：${event.failure.problem}`
        : activeLocale === "en-US"
          ? event.message
          : event.level === "error"
            ? localizeUserMessage(event.message, "批次发生错误，请查看详情。")
            : localizeLogMessage(event.message);
      return {
        id: `deliver-batch-${event.seq}`,
        timestamp: event.timestamp ? Date.parse(event.timestamp) || Date.now() : Date.now(),
        module: "deliver",
        level: mapLevel(event.level),
        tag: normalizeTag(event.stage, "BATCH"),
        message: tr(rawMessage),
        ...(code ? { code } : {}),
        ...(event.failure?.solution ? { hint: tr(event.failure.solution) } : {}),
      };
    });

    const deliverOpEntries: UnifiedLogEntry[] = deliverWorkspace.sourceNamingLogs.map((entry) => ({
      id: `deliver-op-${entry.id}`,
      timestamp: entry.timestamp,
      module: "deliver",
      level: mapLevel(entry.level),
      tag: normalizeTag(entry.context, "SYNC"),
      message: tr(`${entry.title}：${entry.detail}`),
    }));

    const audioEntries: UnifiedLogEntry[] = audioWorkspace.consoleLogs.map((entry) => ({
      id: `audio-${entry.id}`,
      timestamp: entry.timestamp ? Date.parse(entry.timestamp) || Date.now() : Date.now(),
      module: "audio",
      level: mapLevel(entry.level),
      tag: normalizeTag(entry.action, "AUDIO"),
      message: tr(entry.message),
      ...(entry.code ? { code: entry.code } : {}),
    }));

    const translatedCustomEntries: UnifiedLogEntry[] = customLogs.value.map((entry) => ({
      ...entry,
      message: tr(entry.message),
      ...(entry.hint ? { hint: tr(entry.hint) } : {}),
    }));

    return [
      ...deliverBatchEntries,
      ...deliverOpEntries,
      ...audioEntries,
      ...translatedCustomEntries,
    ].sort((a, b) => b.timestamp - a.timestamp);
  });

  function clearAll(filter: "all" | GlobalLogModule | "issues"): void {
    if (filter === "all" || filter === "issues") {
      audioWorkspace.clearLogs();
      deliverWorkspace.sourceNamingLogs.splice(0);
      clearCustomLogs();
      return;
    }
    if (filter === "audio") {
      audioWorkspace.clearLogs();
      return;
    }
    if (filter === "deliver") {
      deliverWorkspace.sourceNamingLogs.splice(0);
      return;
    }
    clearCustomLogs(filter);
  }

  return {
    entries,
    clearAll,
  };
}

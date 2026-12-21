<script setup lang="ts">
import { CircleAlert, CircleCheck, Info } from "@lucide/vue";
import { NCheckbox, NModal, NSpin } from "naive-ui";
import { computed, ref, watch } from "vue";

import type { BatchInfo, BatchPreflightRequest, BatchPreflightResult } from "@/api/types";
import { useAppFeedback } from "@/composables/useAppFeedback";
import { localizeUserMessage } from "@/domain/log-localization";
import { deliveryCode, deliveryName } from "@/domain/versions";
import { useBatchStore } from "@/stores/batch";
import { useDeliveryStore } from "@/stores/delivery";
import { useWorkspaceStore } from "@/stores/workspace";

const props = defineProps<{ show: boolean; request?: BatchPreflightRequest | null }>();
const emit = defineEmits<{
  "update:show": [value: boolean];
  attached: [batch: BatchInfo];
}>();

const delivery = useDeliveryStore();
const batch = useBatchStore();
const workspace = useWorkspaceStore();
const feedback = useAppFeedback();
const awaitingConfirmation = ref(false);

watch(
  () => [props.show, props.request] as const,
  ([show]) => {
    if (show && props.request) awaitingConfirmation.value = true;
  },
  { immediate: true },
);

const warningCodes = computed(() => delivery.preflight?.warning_codes ?? []);
const createInFlight = computed(() => delivery.phase === "creating");

function preflightErrorMessage(message: unknown): string {
  const raw = (typeof message === "string" ? message : String(message ?? "")).trim();
  if (!raw) return "预检返回了未说明的错误";
  const outputExists = /^output already exists and overwrite is disabled:\s*(.+)$/i.exec(raw);
  if (outputExists) return `输出文件已存在，当前策略禁止覆盖：${outputExists[1]}。请删除同名文件、修改交付名或更换输出目录。`;
  const subtitleMissing = /selected subtitle track does not exist:\s*subtitle:(\d+)/i.exec(raw);
  if (subtitleMissing) return `所选字幕轨不存在（S${subtitleMissing[1]}）。请同步状态并重新选择字幕轨。`;
  if (/multiple subtitle tracks require an explicit selection/i.test(raw)) return "检测到多条字幕轨，请先点击该行 SUB 胶囊指定导出字幕轨。";
  if (/output directory|directory.*(absolute|unavailable)|directories must map every version/i.test(raw)) return `交付目录配置有问题：${raw}。请检查每个交付规格的目录是否存在且可写。`;
  if (/timeline inventory fingerprint changed|selected timeline state changed|preflight is stale/i.test(raw)) return localizeUserMessage(raw, "时间线状态已变更，请点击“同步 Resolve”后重新预检。");
  const localized = localizeUserMessage(raw, "");
  return localized || `预检失败：${raw}`;
}

type StructuredPreflightIssue = NonNullable<BatchPreflightResult["issues"]>[number];

const rawStructuredIssues = computed(() => delivery.preflight?.issues ?? []);
const structuredIssues = computed(() =>
  rawStructuredIssues.value.map((issue) => ({
    ...issue,
    message: preflightErrorMessage(issue.message),
  })),
);
const hasBlockingIssue = computed(() =>
  structuredIssues.value.some((issue) => issue.severity === "error") || delivery.preflight?.ok === false,
);
const structuredMessages = computed(() => new Set(rawStructuredIssues.value.map((issue) => issue.message)));
const legacyErrors = computed(() =>
  (delivery.preflight?.errors ?? [])
    .filter((message) => !structuredMessages.value.has(message))
    .map(preflightErrorMessage),
);
const legacyWarnings = computed(() =>
  (delivery.preflight?.warnings ?? [])
    .filter((message) => !structuredMessages.value.has(message))
    .map((message) => localizeUserMessage(message, "预检发现需要确认的提醒，请查看具体内容。")),
);

type ExportPreviewRow = {
  timelineId: string;
  timelineName: string;
  versionCode: string;
  versionName: string;
  format: "MP4" | "SRT";
  filename: string;
  directory: string;
};

type RolePreviewEntry = {
  role: string;
  source: string;
  target: string;
};

function currentPreflightRequest(): BatchPreflightRequest | null {
  if (!delivery.requestSnapshot) return null;
  try {
    const request = JSON.parse(delivery.requestSnapshot) as BatchPreflightRequest;
    return Array.isArray(request.items) ? request : null;
  } catch {
    return null;
  }
}

function outputFormats(version: string, request?: BatchPreflightRequest | null): Array<"MP4" | "SRT"> {
  const custom = request?.delivery_entries?.find((entry) => entry.id === version);
  if (custom?.artifact === "srt") return ["SRT"];
  if (custom?.artifact === "video_srt") return ["MP4", "SRT"];
  if (version === "1_纯净版") return ["MP4", "SRT"];
  if (version === "5_SRT") return ["SRT"];
  return ["MP4"];
}

function previewOutputPaths(request: BatchPreflightRequest | null): string[] {
  if (!request) return [];
  return request.items.flatMap((item) =>
    item.versions.flatMap((version) => {
      const directory = request.directories[version] ?? "";
      const prefix = directory.replace(/[\\/]+$/u, "");
      return outputFormats(version, request).map((format) => {
        const extension = format === "SRT" ? "srt" : "mp4";
        const filename = `${item.basename}.${extension}`;
        return prefix ? `${prefix}\\${filename}` : filename;
      });
    }),
  );
}

function splitOutputPath(path: string): { filename: string; directory: string } {
  const separatorIndex = Math.max(path.lastIndexOf("\\"), path.lastIndexOf("/"));
  if (separatorIndex < 0) return { filename: path, directory: "—" };
  return {
    filename: path.slice(separatorIndex + 1),
    directory: path.slice(0, separatorIndex),
  };
}

const exportPreviewRows = computed<ExportPreviewRow[]>(() => {
  const request = currentPreflightRequest() ?? props.request ?? null;
  const paths = delivery.preflight?.planned_outputs?.length
    ? delivery.preflight.planned_outputs
    : previewOutputPaths(request);
  if (paths.length === 0) return [];
  const timelineNames = new Map(
    (workspace.inventory?.timelines ?? []).map((timeline) => [timeline.timeline_id, timeline.name]),
  );
  const entryMap = new Map((request?.delivery_entries ?? []).map((entry) => [entry.id, entry]));
  const orderedEntryIds = request?.delivery_entries
    ?.slice()
    .sort((left, right) => left.number - right.number)
    .map((entry) => entry.id) ?? [];

  const codeFor = (version: string): string => {
    const index = orderedEntryIds.indexOf(version);
    return index >= 0 ? `S${index + 1}` : deliveryCode(version);
  };

  const metadata = (request?.items ?? []).flatMap((item) =>
    item.versions.flatMap((version) =>
      outputFormats(version, request).map((format) => ({
        format,
        timelineId: item.timeline_id,
        timelineName: timelineNames.get(item.timeline_id) ?? delivery.basenames[item.timeline_id] ?? "未知时间线",
        versionCode: codeFor(version),
        versionName: entryMap.get(version)?.name ?? deliveryName(version),
      })),
    ),
  );

  return paths.map((path, index) => ({
    ...(metadata[index] ?? {
      format: path.toLocaleLowerCase().endsWith(".srt") ? ("SRT" as const) : ("MP4" as const),
      timelineId: "",
      timelineName: "未知时间线",
      versionCode: "?",
      versionName: "未知版本",
    }),
    ...splitOutputPath(path),
  }));
});

const groupedPreview = computed(() => {
  const groups = new Map<string, { timelineId: string; timelineName: string; rows: ExportPreviewRow[] }>();
  for (const row of exportPreviewRows.value) {
    const key = row.timelineId || row.timelineName;
    const existing = groups.get(key) ?? { timelineId: row.timelineId, timelineName: row.timelineName, rows: [] };
    existing.rows.push(row);
    groups.set(key, existing);
  }
  return [...groups.values()];
});

function splitRolePreviewEntry(entry: string): { source: string; target: string } {
  const separator = " -> ";
  const separatorIndex = entry.lastIndexOf(separator);
  if (separatorIndex < 0) return { source: entry, target: "—" };
  return {
    source: entry.slice(0, separatorIndex),
    target: entry.slice(separatorIndex + separator.length),
  };
}

function isNoOpRolePreview(source: unknown, target: unknown): boolean {
  const sourceText = String(source ?? "");
  const sourceName = sourceText.includes(": ")
    ? sourceText.slice(sourceText.lastIndexOf(": ") + 2)
    : sourceText;
  return String(sourceName ?? "").trim() === String(target ?? "").trim();
}

const rolePreviewByTimeline = computed(() => {
  const map = new Map<string, RolePreviewEntry[]>();
  for (const [timelineId, preview] of Object.entries(delivery.preflight?.role_preview ?? {})) {
    const entries = Object.entries(preview).flatMap(([role, list]) =>
      list
        .map((item) => ({ role, ...splitRolePreviewEntry(item) }))
        .filter((mapping) => !isNoOpRolePreview(mapping.source, mapping.target)),
    );
    if (entries.length > 0) map.set(timelineId, entries);
  }
  return map;
});

function issueVersion(issue: StructuredPreflightIssue): string | null {
  return issue.version ? deliveryName(issue.version) : null;
}

function requestClose(show = false): void {
  if (!show && (createInFlight.value || delivery.phase === "preflighting")) return;
  emit("update:show", show);
}

async function start(): Promise<void> {
  const request = props.request;
  if (awaitingConfirmation.value) awaitingConfirmation.value = false;
  if (request && !delivery.canReusePreflight(request)) {
    try {
      const result = await delivery.runPreflight(request);
      if (!result) {
        awaitingConfirmation.value = true;
        return;
      }
      if (!result.ok) return;
      delivery.confirmWarnings(true);
    } catch (error) {
      awaitingConfirmation.value = true;
      feedback.message.error(
        localizeUserMessage(error instanceof Error ? error.message : "", "预检失败，请查看具体问题后重试。"),
      );
      return;
    }
  }
  try {
    const created = await delivery.createBatch();
    batch.attach(created);
    emit("update:show", false);
    emit("attached", created);
    feedback.notification.success({
      title: "渲染批次已启动",
      content: `批次 ${created.id} 已进入执行队列`,
      duration: 4500,
    });
  } catch (error) {
    feedback.message.error(
      localizeUserMessage(error instanceof Error ? error.message : "", "创建批次失败，请查看日志后重试。"),
    );
  }
}
</script>

<template>
  <NModal
    :show="props.show"
    preset="card"
    :style="{ width: 'min(760px, calc(100vw - 24px))' }"
    :mask-closable="false"
    :aria-label="awaitingConfirmation ? '确认导出' : '导出前检查结果'"
    @update:show="requestClose"
  >
    <template #header>
      <div class="pf-title">
        <span>{{ awaitingConfirmation ? "确认导出计划" : "导出预检结果" }}</span>
      </div>
    </template>

    <div class="pf-body">
      <div v-if="delivery.phase === 'preflighting'" class="pf-loading">
        <NSpin size="medium" description="正在核验时间线状态、目录权限与输出冲突…" />
      </div>

      <template v-else>
        <!-- Summary Metrics -->
        <div class="pf-stats">
          <div class="pf-stat">
            <span class="pf-stat__k">参与时间线</span>
            <strong class="pf-stat__v mono">{{ groupedPreview.length }}</strong>
          </div>
          <div class="pf-stat">
            <span class="pf-stat__k">计划输出文件</span>
            <strong class="pf-stat__v mono">{{ exportPreviewRows.length }}</strong>
          </div>
          <div class="pf-stat">
            <span class="pf-stat__k">预检状态</span>
            <strong
              class="pf-stat__v"
              :class="{
                'is-ok': delivery.preflight?.ok && warningCodes.length === 0,
                'is-warn': warningCodes.length > 0 && !hasBlockingIssue,
                'is-err': hasBlockingIssue,
              }"
            >
              {{
                awaitingConfirmation
                  ? "待确认"
                  : hasBlockingIssue
                    ? "未通过"
                    : warningCodes.length > 0
                      ? `${warningCodes.length} 项提醒`
                      : "已通过"
              }}
            </strong>
          </div>
        </div>

        <!-- Subtle Status Note -->
        <div v-if="awaitingConfirmation && props.request" class="pf-banner pf-banner--info">
          <Info :size="14" />
          <span>点击“确认并开始渲染”将先执行一次快速安全预检，确认无冲突后立即启动队列。</span>
        </div>

        <div v-else-if="delivery.preflight?.ok" class="pf-banner pf-banner--ok">
          <CircleCheck :size="14" />
          <span>预检通过。执行期间请勿在同一 Resolve 实例中切换工程或修改时间线，完成后将自动恢复。</span>
        </div>

        <!-- Blocking / Structured Issues -->
        <div v-if="structuredIssues.length > 0" class="pf-banner" :class="hasBlockingIssue ? 'pf-banner--err' : 'pf-banner--warn'">
          <CircleAlert :size="14" class="pf-banner__icon" />
          <div class="pf-issues">
            <strong>需要处理的问题</strong>
            <ul>
              <li v-for="(issue, index) in structuredIssues" :key="`${issue.code}-${index}`" :data-issue-code="issue.code">
                <span>{{ issue.message }}</span>
                <small v-if="issueVersion(issue) || issue.path" class="mono">
                  {{ [issueVersion(issue), issue.path].filter(Boolean).join(" · ") }}
                </small>
              </li>
            </ul>
          </div>
        </div>

        <div v-if="!delivery.preflight?.ok && legacyErrors.length > 0" class="pf-banner pf-banner--err">
          <CircleAlert :size="14" class="pf-banner__icon" />
          <div class="pf-issues">
            <strong>预检未通过</strong>
            <ul>
              <li v-for="err in legacyErrors" :key="err">
                {{ err }}
              </li>
            </ul>
          </div>
        </div>

        <!-- Warnings acknowledgement -->
        <div v-if="(delivery.preflight?.warnings?.length ?? 0) > 0" class="pf-banner pf-banner--warn">
          <CircleAlert :size="14" class="pf-banner__icon" />
          <div class="pf-issues">
            <strong>需确认提醒</strong>
            <ul v-if="legacyWarnings.length > 0">
              <li v-for="warn in legacyWarnings" :key="warn">
                {{ warn }}
              </li>
            </ul>
            <NCheckbox
              class="pf-confirm-check"
              :checked="delivery.warningConfirmed"
              :disabled="delivery.createLocked"
              @update:checked="delivery.confirmWarnings"
            >
              我已确认以上 {{ warningCodes.length }} 项警告并继续导出
            </NCheckbox>
          </div>
        </div>

        <!-- Clean Grouped Export Preview -->
        <div v-if="groupedPreview.length > 0" class="pf-groups">
          <div v-for="group in groupedPreview" :key="group.timelineId || group.timelineName" class="pf-group">
            <div class="pf-group__head">
              <strong>{{ group.timelineName }}</strong>
              <span class="mono">{{ group.rows.length }} 个文件</span>
            </div>
            <div class="pf-group__rows">
              <div
                v-for="(row, index) in group.rows"
                :key="`${row.filename}-${index}`"
                class="pf-file-row"
              >
                <span class="pf-code mono">{{ row.versionCode }}</span>
                <span class="pf-fmt mono">{{ row.format }}</span>
                <span class="pf-fname mono" :title="row.filename">{{ row.filename }}</span>
                <span class="pf-dir mono" :title="row.directory">{{ row.directory }}</span>
              </div>
            </div>
            <div v-if="rolePreviewByTimeline.get(group.timelineId)?.length" class="pf-renames">
              <span class="pf-renames__label">临时轨改名：</span>
              <span
                v-for="(m, idx) in rolePreviewByTimeline.get(group.timelineId)"
                :key="`${m.role}-${idx}`"
                class="pf-rename-pill mono"
              >
                {{ m.source }} → {{ m.target }}
              </span>
            </div>
          </div>
        </div>

        <p v-if="delivery.error" class="pf-err-inline" role="alert">
          {{ delivery.error }}
        </p>
      </template>
    </div>

    <template #footer>
      <div class="pf-foot">
        <button
          type="button"
          class="studio-btn studio-btn--ghost"
          :disabled="createInFlight || delivery.phase === 'preflighting'"
          @click="requestClose(false)"
        >
          {{ delivery.preflight?.ok || awaitingConfirmation ? "返回修改" : "关闭" }}
        </button>

        <button
          v-if="awaitingConfirmation && props.request"
          type="button"
          class="studio-btn studio-btn--cta"
          :disabled="createInFlight || delivery.phase === 'preflighting'"
          @click="start"
        >
          确认并开始渲染
        </button>

        <button
          v-else-if="delivery.preflight?.ok"
          type="button"
          class="studio-btn studio-btn--cta"
          :disabled="(!delivery.canCreate && !delivery.canReplayCreate) || createInFlight"
          @click="start"
        >
          {{ delivery.canReplayCreate ? "重放创建请求" : "确认导出" }}
        </button>
      </div>
    </template>
  </NModal>
</template>

<style scoped lang="scss">
.pf-title {
  color: var(--text-primary);
  font-size: 14px;
  font-weight: 600;
}

.pf-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.pf-loading {
  display: grid;
  min-height: 160px;
  place-items: center;
}

.pf-stats {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 10px;
}

.pf-stat {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding: 10px 12px;
  border: 1px solid var(--border-hairline);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
}

.pf-stat__k {
  color: var(--text-muted);
  font-size: 11px;
}

.pf-stat__v {
  color: var(--text-primary);
  font-size: 16px;
  font-weight: 600;
}

.pf-stat__v.is-ok {
  color: var(--tone-success);
}

.pf-stat__v.is-warn {
  color: var(--tone-warning);
}

.pf-stat__v.is-err {
  color: var(--tone-danger);
}

.pf-banner {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 9px 12px;
  border: 1px solid var(--border-hairline);
  border-radius: var(--radius-sm);
  font-size: 12px;
  line-height: 1.45;
}

.pf-banner__icon {
  flex: 0 0 auto;
  margin-top: 2px;
}

.pf-banner--info {
  background: var(--accent-soft);
  border-color: var(--accent-border);
  color: #bfd8ff;
}

.pf-banner--ok {
  background: var(--tone-success-soft);
  border-color: var(--tone-success-border);
  color: #8ee8be;
}

.pf-banner--warn {
  background: var(--tone-warning-soft);
  border-color: var(--tone-warning-border);
  color: #f3c974;
}

.pf-banner--err {
  background: var(--tone-danger-soft);
  border-color: var(--tone-danger-border);
  color: #ffb3ba;
}

.pf-issues {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 5px;
}

.pf-issues ul {
  margin: 0;
  padding-left: 16px;
}

.pf-issues li {
  margin: 2px 0;
}

.pf-issues small {
  display: block;
  opacity: 0.8;
  font-size: 11px;
}

.pf-confirm-check {
  margin-top: 6px;
}

.pf-groups {
  display: flex;
  max-height: min(44vh, 340px);
  flex-direction: column;
  gap: 8px;
  overflow: auto;
}

.pf-group {
  border: 1px solid var(--border-hairline);
  border-radius: var(--radius-md);
  background: var(--bg-surface);
  overflow: hidden;
}

.pf-group__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 7px 12px;
  border-bottom: 1px solid var(--border-hairline);
  background: rgb(255 255 255 / 2%);
  font-size: 12px;
}

.pf-group__head strong {
  color: var(--text-primary);
  font-weight: 600;
}

.pf-group__head span {
  color: var(--text-muted);
  font-size: 11px;
}

.pf-group__rows {
  display: flex;
  flex-direction: column;
}

.pf-file-row {
  display: grid;
  grid-template-columns: 34px 38px minmax(120px, 0.9fr) minmax(140px, 1.4fr);
  align-items: center;
  gap: 8px;
  padding: 6px 12px;
  border-bottom: 1px solid var(--border-hairline);
  font-size: 11.5px;
}

.pf-file-row:last-child {
  border-bottom: 0;
}

.pf-code {
  color: var(--accent);
  font-weight: 600;
}

.pf-fmt {
  padding: 1px 5px;
  border-radius: 4px;
  background: rgb(255 255 255 / 6%);
  color: var(--text-secondary);
  font-size: 10px;
  text-align: center;
}

.pf-fname {
  overflow: hidden;
  color: var(--text-primary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pf-dir {
  overflow: hidden;
  color: var(--text-muted);
  font-size: 11px;
  text-align: right;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pf-renames {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  padding: 6px 12px;
  border-top: 1px solid var(--border-hairline);
  background: rgb(0 0 0 / 16%);
  font-size: 11px;
}

.pf-renames__label {
  color: var(--text-muted);
}

.pf-rename-pill {
  padding: 1px 6px;
  border-radius: 4px;
  background: rgb(255 255 255 / 5%);
  color: var(--text-secondary);
}

.pf-err-inline {
  margin: 0;
  color: #ff949e;
  font-size: 12px;
}

.pf-foot {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>

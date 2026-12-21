const EXACT_MESSAGES: Record<string, string> = {
  "Batch created": "已创建批次",
  "Batch execution started": "批次开始执行",
  "Task timelines created and renamed": "已创建并完成任务时间线命名",
  "Task timelines created and prepared": "已创建并完成任务时间线准备",
  "Resolve foreground is reserved for absolute S/M preparation": "Resolve 前台仅用于绝对 S/M 准备",
  "Not Found": "未找到目标资源",
};

const FINISHED_STATUS: Record<string, string> = {
  cancelled: "已取消",
  completed: "已完成",
  completed_with_errors: "完成，但存在错误",
  failed: "失败",
};

const REPLACEMENTS: Array<readonly [string, string]> = [
  ["queued clean render did not produce one non-empty SRT sidecar: ", "纯净版渲染未生成有效的 SRT 字幕文件："],
  ["已保留已生成文件，便于核对: ", "已保留已生成文件，便于核对："],
  ["queued render recovery failed: ", "渲染队列恢复失败："],
  ["queue recovery failed: ", "渲染队列恢复失败："],
  ["render queue was not restored to its pre-batch snapshot", "渲染队列未恢复到批次开始前的快照"],
  ["could not delete owned queue job:", "无法删除本批次拥有的队列任务："],
  ["could not delete owned queue job", "无法删除本批次拥有的队列任务"],
];

export function localizeLogMessage(message: string): string {
  const exact = EXACT_MESSAGES[message];
  if (exact) return exact;

  const finished = /^Batch finished with status ([a-z_]+)$/i.exec(message);
  if (finished) return `批次已结束，状态为：${FINISHED_STATUS[finished[1]!] ?? finished[1]}`;

  let localized = message;
  for (const [english, chinese] of REPLACEMENTS) localized = localized.replaceAll(english, chinese);
  return localized;
}

const PREFLIGHT_REFRESH_MESSAGE =
  "时间线状态已变化，当前预检结果已失效。请点击“刷新状态”，确认源时间线、轨道启用状态和出入点后重新预检。";

/** Convert technical API failures into actionable Chinese UI copy. */
function messageText(message: unknown): string {
  if (typeof message === "string") return message;
  if (Array.isArray(message)) {
    const parts = message.map((item) => messageText(item)).filter(Boolean);
    return parts.join("；");
  }
  if (message && typeof message === "object") {
    const value = message as Record<string, unknown>;
    return messageText(value.message ?? value.msg ?? value.detail ?? value.error ?? "");
  }
  if (message === null || message === undefined) return "";
  return String(message);
}

export function localizeUserMessage(message: unknown, fallback = "操作失败，请查看日志中的具体原因。"): string {
  const trimmed = messageText(message).trim();
  if (!trimmed) return fallback;
  if (/^track range is required$/i.test(trimmed)) return "配音和音乐范围不能为空，请填写起止音轨。";
  const invalidTrack = /^invalid audio-track range:\s*['"]?(.+?)['"]?$/i.exec(trimmed);
  if (invalidTrack) return `音轨范围无效：${invalidTrack[1]}`;
  const missingTracks = /^audio tracks do not exist:\s*(.+)$/i.exec(trimmed);
  if (missingTracks) return `填写的音轨不存在：${missingTracks[1]}`;
  const duplicateTrack = /^a role cannot contain the same audio track more than once$/i.test(trimmed);
  if (duplicateTrack) return "同一音轨角色的范围不能重复。";
  if (/^A\d+ overlaps (DIA|BGM|RAW) and (DIA|BGM|RAW)$/i.test(trimmed)) {
    return "音轨角色范围不能重叠。";
  }
  const renderPresetMismatch = /^(?:value error,\s*)?render presets must map every rendered version; missing=\[(.*?)\], extra=\[(.*?)\]$/i.exec(trimmed);
  if (renderPresetMismatch) {
    const missing = renderPresetMismatch[1]?.trim();
    const extra = renderPresetMismatch[2]?.trim();
    const details = [
      missing ? `缺少：${missing}` : "",
      extra ? `多余：${extra}` : "",
    ].filter(Boolean).join("；");
    return `当前交付条目的渲染预设配置不完整${details ? `（${details}）` : ""}。请为每个需要输出视频的交付条目选择渲染预设，SRT 条目无需选择。`;
  }
  if (/^the current project has no stable ID$/i.test(trimmed)) {
    return "Resolve 已连接，但当前工程尚未就绪；请在 Resolve 中打开工程后重试。";
  }
  if (/^there is no active timeline with a stable ID$/i.test(trimmed)) {
    return "Resolve 已连接，但当前没有可用时间线；请在 Resolve 中打开一条时间线后重试。";
  }
  if (/^failed to read timeline count:/i.test(trimmed)) {
    return "Resolve 已连接，但读取时间线数量失败；请稍后点击“刷新状态”重试。";
  }
  if (
    /^timeline inventory fingerprint changed:/i.test(trimmed) ||
    /^preflight is stale: timeline inventory changed$/i.test(trimmed) ||
    /^preflight is stale: project, timelines, or request changed$/i.test(trimmed)
  ) {
    return PREFLIGHT_REFRESH_MESSAGE;
  }
  if (/^preflight is stale:/i.test(trimmed)) {
    return "预检结果已失效，请点击“刷新状态”后重新预检。";
  }
  if (/failed to fetch|networkerror|load failed/i.test(trimmed)) {
    return "无法连接本机服务，请确认自动化服务正在运行，然后点击“刷新状态”。";
  }
  const localized = localizeLogMessage(trimmed);
  if (localized !== trimmed) return localized;
  // Do not expose an untranslated English sentence in a user-facing prompt.
  if (!/[\u3400-\u9fff]/u.test(trimmed) && /[A-Za-z]{3,}/u.test(trimmed)) return fallback;
  return localized;
}

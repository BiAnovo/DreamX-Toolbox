import type { AppLocale } from "./index";

const EXACT_ZH_TO_EN: Record<string, string> = {
  "已初始化工作台，并恢复本地规则配置。": "Workbench initialized and local naming rules restored.",
  "开始初始化自检。": "Starting runtime self-check.",
  "试听服务正常：桌面运行时已连接。": "Preview service online: Desktop runtime connected.",
  "试听服务正常：本地运行时已连接。": "Preview service online: Local Node runtime connected.",
  "当前素材缺少可用的音频源，无法试听。": "No playable audio source for this clip.",
  "当前环境不支持 HTML 音频播放。": "HTML audio playback is not supported in this environment.",
  "浏览器无法直接解码当前音频，正在尝试转 WAV 试听。": "Browser cannot decode audio directly; transcoding to WAV for preview.",
  "本地音频播放失败，浏览器无法解码当前音频源。": "Local audio playback failed: unsupported audio format.",
  "当前浏览器不支持可写目录导入，请取消 backup 选项后使用普通导入。": "Writable folder import is unsupported here; disable backup to use standard import.",
  "所选项目文件夹内没有可导入文件。": "No importable files found in the selected folder.",
  "所选项目文件夹内没有可导入音频文件。": "No supported audio files found in the selected folder.",
  "已取消项目文件夹选择。": "Project folder selection cancelled.",
  "当前导入模式下没有可导入文件。": "No importable files under the current import mode.",
  "当前仍有未解决的重名冲突，执行已阻止。": "Export blocked: unresolved duplicate filename conflicts remain.",
  "当前没有待执行的结果项。": "No renamed items ready to export.",
  "已取消输出目录选择，本次执行未开始。": "Output folder selection cancelled; execution aborted.",
  "已取消输出目录选择，本次导出未开始。": "Output folder selection cancelled; export aborted.",
  "控制台会话日志已清空。": "Console session logs cleared.",
  "已重置脚本环境探测缓存": "Cleared scripting probe cache",
  "检测到失效或不兼容的自定义 Python 配置，已重置为自动适配": "Invalid custom Python detected; reset to Auto-Adapt",
  "已确认目标 Python 配置，需要重启 Python 服务以切换生效": "Target Python verified; restart Python service to apply",
  "未检测到运行中的 DaVinci Resolve 进程，请先启动 Resolve": "No running DaVinci Resolve process detected; launch Resolve first",
  "当前有正在执行的渲染任务，暂跳过桥接重置": "Active render job detected; skipped bridge reset",
  "Resolve 正在运行但未能建立脚本连接，请检查 Resolve 偏好设置中是否开启「本地外部脚本」": "Resolve is running but scripting failed; enable External Scripting → Local in Preferences",
  "已恢复 DaVinci Resolve 自动目录检测": "Restored automatic DaVinci Resolve directory detection",
  "已切换为 Python 3.x 自动适配模式（重启客户端后生效）": "Switched to Python 3.x auto-adaptation (restart app to apply)",
  "已导出本机诊断维护日志包 (.zip)": "Exported local diagnostic bundle (.zip)",
  "扫描媒体池失败": "Failed to scan Media Pool",
  "写入摄像机编号失败": "Failed to write Camera # metadata",
  "正在初始化工作台：正在连接 Resolve 并读取工程、时间线与交付预设。": "Initializing workbench: connecting to Resolve and loading project, timelines & presets.",
  "正在同步 Resolve 状态：正在重新读取 Resolve 连接、工程、时间线和交付预设。": "Syncing Resolve state: reloading connection, project, timelines & render presets.",
  "正在重新初始化工作台：正在重新连接 Resolve，并清理残留批次状态、重新读取工程与预设。": "Reinitializing workbench: reconnecting to Resolve and clearing stale batch state.",
  "未检测到当前工程：请在 Resolve 中打开需要交付的工程和时间线。": "No active project: open a project and timeline in DaVinci Resolve.",
  "已创建批次": "Batch created",
  "批次开始执行": "Batch execution started",
  "已创建并完成任务时间线命名": "Task timelines created and renamed",
  "已创建并完成任务时间线准备": "Task timelines created and prepared",
  "Resolve 前台仅用于绝对 S/M 准备": "Resolve foreground is reserved for absolute S/M preparation",
  "未找到目标资源": "Target resource not found",
};

const REGEX_ZH_TO_EN: Array<readonly [RegExp, (...args: string[]) => string]> = [
  [
    /^本机服务已启动：(.+?)\s*·\s*仅允许当前电脑访问$/u,
    (_m, endpoint) => `Local service started: ${endpoint} · Localhost only`,
  ],
  [
    /^(内置|开发)\s*Python 运行时已就绪：Python\s+(.+?)\s*·\s*(兼容性已验证|需要 Python 3\.\S+)$/u,
    (_m, kind, ver, compat) =>
      `${kind === "内置" ? "Embedded" : "Dev"} Python runtime ready: Python ${ver} · ${compat === "兼容性已验证" ? "Compatible" : "Python 3.x required"}`,
  ],
  [
    /^Resolve Bridge (已连接|未连接)：Resolve\s+(.+?)\s*·\s*(模拟环境|真实 Resolve)$/u,
    (_m, state, ver, mode) =>
      `Resolve Bridge ${state === "已连接" ? "connected" : "disconnected"}: Resolve ${ver === "未知版本" ? "unknown" : ver} · ${mode === "模拟环境" ? "Mock" : "Live Resolve"}`,
  ],
  [
    /^当前工程已读取：(.+?)\s*·\s*(\d+)\s*条时间线$/u,
    (_m, proj, count) => `Project loaded: ${proj} · ${count} timelines`,
  ],
  [
    /^交付预设扫描完成：(\d+)\/(\d+)\s*个预设可用$/u,
    (_m, avail, total) => `Render presets scanned: ${avail}/${total} available`,
  ],
  [
    /^轨道状态异常：(.+?)：(.+)$/u,
    (_m, name, detail) => `Track issue (${name}): ${translateTrackDetailEn(detail)}`,
  ],
  [
    /^扫描媒体池「(.+?)」完成：共\s*(\d+)\s*条，待写入\s*(\d+)\s*条，未匹配\s*(\d+)\s*条$/u,
    (_m, proj, total, pending, unmatched) =>
      `Scanned Media Pool "${proj}": ${total} clips, ${pending} pending, ${unmatched} unmatched`,
  ],
  [
    /^已写入\s*(\d+)\s*条素材的\s*(.+?)(，工程已保存)?$/u,
    (_m, count, prop, saved) => `Updated ${prop} on ${count} clip(s)${saved ? ", project saved" : ""}`,
  ],
  [
    /^环境检测完成：Python\s+(.+?)，Node\s+(在线|离线)，fusionscript\.dll\s+(已找到|未检测到)$/u,
    (_m, py, nodeState, dllState) =>
      `Environment checked: Python ${py}, Node ${nodeState === "在线" ? "online" : "offline"}, fusionscript.dll ${dllState === "已找到" ? "found" : "missing"}`,
  ],
  [
    /^已自动校准 Resolve 安装目录：(.+)$/u,
    (_m, dir) => `Auto-calibrated Resolve directory: ${dir}`,
  ],
  [
    /^Python 服务与 DaVinci Resolve\s*(.*?)\s*连接正常$/u,
    (_m, ver) => `Python service connected to DaVinci Resolve ${ver}`.trim(),
  ],
  [
    /^检测到 Resolve 已加载 Python\s+(.+?)，当前后端为\s+(.+?)，需重启后端自动切换$/u,
    (_m, loaded, current) =>
      `Resolve loaded Python ${loaded}, backend is ${current}; restart required to switch`,
  ],
  [
    /^已保存 Resolve 目录并检测到 fusionscript\.dll（(.+?)）$/u,
    (_m, dir) => `Resolve directory saved; fusionscript.dll detected (${dir})`,
  ],
  [
    /^已保存目录，但未在该目录找到 fusionscript\.dll（(.+?)）$/u,
    (_m, dir) => `Directory saved, but fusionscript.dll not found (${dir})`,
  ],
  [
    /^已指定 Python：(.+?)(（重启客户端后生效）|\s*\(重启客户端后生效\))?$/u,
    (_m, exe) => `Selected Python: ${exe} (restart to apply)`,
  ],
  [
    /^试听服务不可用，不影响导入导出：(.+)$/u,
    (_m, detail) => `Preview service unavailable (import/export unaffected): ${detail}`,
  ],
  [
    /^已应用\s*(\d+)\s*条待处理项到右侧结果池。$/u,
    (_m, count) => `Applied ${count} pending item(s) to preview.`,
  ],
  [
    /^已清空\s*(\d+)\s*条待处理项。$/u,
    (_m, count) => `Cleared ${count} pending item(s).`,
  ],
  [
    /^已退回\s*(\d+)\s*条已处理项到左侧待处理池。$/u,
    (_m, count) => `Moved ${count} item(s) back to pending.`,
  ],
  [
    /^已从本地目录导入\s*(\d+)\s*个音频文件。$/u,
    (_m, count) => `Imported ${count} audio file(s) from local folder.`,
  ],
  [
    /^已保存\s*(\d+)\s*条词条校准。$/u,
    (_m, count) => `Saved ${count} calibration rule(s).`,
  ],
  [
    /^已保存预设“(.+?)”。$/u,
    (_m, name) => `Saved preset "${name}".`,
  ],
  [
    /^已另存为新预设“(.+?)”。$/u,
    (_m, name) => `Saved as new preset "${name}".`,
  ],
  [
    /^已新增规则“(.+?)”。$/u,
    (_m, name) => `Created new rule "${name}".`,
  ],
  [
    /^已导出规则“(.+?)”。$/u,
    (_m, name) => `Exported rule "${name}".`,
  ],
  [
    /^已更新预设名称为“(.+?)”，待保存。$/u,
    (_m, name) => `Renamed preset to "${name}" (unsaved).`,
  ],
  [
    /^已重置预设“(.+?)”。$/u,
    (_m, name) => `Reset preset "${name}".`,
  ],
  [
    /^已删除预设“(.+?)”。$/u,
    (_m, name) => `Deleted preset "${name}".`,
  ],
  [
    /^已选择导出地址：(.+)$/u,
    (_m, dir) => `Selected export directory: ${dir}`,
  ],
  [
    /^已导出批次日志\s*\((.+?)\)。$/u,
    (_m, trigger) => `Exported batch log (${trigger}).`,
  ],
  [
    /^已跳过\s*(\d+)\s*个非音频文件。$/u,
    (_m, count) => `Skipped ${count} non-audio file(s).`,
  ],
  [
    /^导入任务已开始：(\d+)\s*个文件等待读取。$/u,
    (_m, count) => `Import started: reading ${count} file(s).`,
  ],
  [
    /^导出任务已开始，界面已锁定：(\d+)\s*个文件.*$/u,
    (_m, count) => `Export started (UI locked): processing ${count} file(s).`,
  ],
  [
    /^工作台初始化失败：(.+)$/u,
    (_m, detail) => `Workbench initialization failed: ${detail}`,
  ],
  [
    /^初始化提醒：(.+)$/u,
    (_m, detail) => `Initialization notice: ${detail}`,
  ],
  [
    /^初始化失败：(.+)$/u,
    (_m, detail) => `Initialization failed: ${detail}`,
  ],
  [
    /^批次已结束，状态为：(.+)$/u,
    (_m, status) => `Batch finished with status: ${status}`,
  ],
  [
    /^导入扫描完成：新增\s*(\d+)\s*条视频（队列共\s*(\d+)\s*条，总计\s*(.+?)）$/u,
    (_m, added, total, size) => `Scan finished: added ${added} video(s) (${total} in queue, ${size})`,
  ],
  [
    /^开始试压单条：(.+)$/u,
    (_m, name) => `Test compressing: ${name}`,
  ],
  [
    /^开始批量压制：共\s*(\d+)\s*条（并发\s*(\d+)\s*路，编码器\s*(.+?)）$/u,
    (_m, count, conc, enc) => `Started batch compression: ${count} item(s), concurrency ${conc}, ${enc}`,
  ],
  [
    /^压制完成：成功\s*(\d+)\s*条，跳过\s*(\d+)\s*条，节省\s*(.+?)（-(.+?)%）$/u,
    (_m, done, skipped, saved, pct) => `Compression complete: ${done} done, ${skipped} skipped, saved ${saved} (-${pct}%)`,
  ],
  [
    /^压制结束：成功\s*(\d+)\s*条，失败\s*(\d+)\s*条，请查看日志$/u,
    (_m, done, failed) => `Finished with errors: ${done} done, ${failed} failed`,
  ],
  [
    /^(?:NCM|音频)解锁完成：成功\s*(\d+)\s*首(?:，失败\s*(\d+)\s*首)?(?:，已忽略\s*(\d+)\s*个(?:非 NCM |不支持的)文件)?$/u,
    (_m, ok, failed, skipped) => {
      const parts = [`Audio unlock complete: ${ok} succeeded`];
      if (failed) parts.push(`${failed} failed`);
      if (skipped) parts.push(`${skipped} unsupported skipped`);
      return parts.join(", ");
    },
  ],
  [
    /^(?:NCM|音频)\s*批量导出完成：已保存\s*(\d+)\s*首至\s*(.+)$/u,
    (_m, count, dir) => `Audio batch export complete: saved ${count} track(s) to ${dir}`,
  ],
  [
    /^(?:NCM|音频)\s*批量导出完成：成功\s*(\d+)\s*首，失败\s*(\d+)\s*首（(.+?)）$/u,
    (_m, ok, failed, dir) => `Audio batch export finished: ${ok} saved, ${failed} failed (${dir})`,
  ],
  [
    /^(?:NCM|音频)\s*批量下载已触发：共\s*(\d+)\s*首$/u,
    (_m, count) => `Triggered browser download for ${count} unlocked track(s)`,
  ],
  [
    /^(?:NCM|音频)\s*导出失败：(.+)$/u,
    (_m, detail) => `Audio export failed: ${detail}`,
  ],
];

const PHRASE_REPLACEMENTS_EN: Array<readonly [string, string]> = [
  ["未识别到 DIA_数字 格式的对白轨道", "Missing DIA_<n> dialogue track"],
  ["未识别到 BGM_数字 格式的音乐轨道", "Missing BGM_<n> music track"],
  ["未识别到 OTS_数字 格式的音效轨道", "Missing OTS_<n> SFX track"],
  ["未识别到 RAW_数字 格式的原始轨道", "Missing RAW_<n> raw track"],
  ["未检测到字幕轨道", "No subtitle track detected"],
  ["无法连接桌面运行时，请重新打开应用。", "Unable to reach desktop runtime; please reopen the app."],
  ["无法连接本地运行时，请确认 `npm run service` 已启动。", "Local Node runtime offline."],
  ["初始化自检完成", "Runtime self-check completed"],
  ["浏览器播放能力", "Browser audio playback"],
  ["本地文件系统能力", "Local filesystem access"],
  ["全部可用", "all ready"],
  ["；", "; "],
];

function translateTrackDetailEn(detail: string): string {
  let out = detail;
  for (const [zh, en] of PHRASE_REPLACEMENTS_EN) {
    out = out.replaceAll(zh, en);
  }
  return out;
}

/** Reactively translate console log messages when UI locale is en-US. */
export function translateConsoleText(text: string, locale: AppLocale): string {
  if (locale !== "en-US" || !text) return text;
  const trimmed = text.trim();
  const exact = EXACT_ZH_TO_EN[trimmed];
  if (exact) return exact;

  for (const [pattern, formatter] of REGEX_ZH_TO_EN) {
    const match = pattern.exec(trimmed);
    if (match) return formatter(...match);
  }

  let out = trimmed;
  for (const [zh, en] of PHRASE_REPLACEMENTS_EN) {
    if (out.includes(zh)) {
      out = out.replaceAll(zh, en);
    }
  }
  return out;
}

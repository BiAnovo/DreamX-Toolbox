export interface CameraRulePreset {
  id: string;
  labelZh: string;
  labelEn: string;
  example: string;
  pattern: string;
  summaryZh: string;
  summaryEn: string;
}

export interface FileNameToken {
  index: number;
  text: string;
  kind: "alpha" | "digit" | "alnum" | "cjk" | "sep" | "ext";
  start: number;
  end: number;
  clickable: boolean;
}

export interface InferredCameraRule {
  pattern: string;
  extracted: string;
  summaryZh: string;
  summaryEn: string;
  matchedStart: number;
  matchedEnd: number;
}

export interface PatternTestResult {
  valid: boolean;
  matched: boolean;
  value: string | null;
  start: number;
  end: number;
  error?: string;
}

export const DEFAULT_CAMERA_PATTERN = "^(?P<camera>[A-Za-z])\\d{3}";

export const CAMERA_RULE_PRESETS: readonly CameraRulePreset[] = [
  {
    id: "reel-letter",
    labelZh: "卷号首字母 (A003 → A)",
    labelEn: "Reel Letter (A003 → A)",
    example: "A003_C012_0628.mov",
    pattern: "^(?P<camera>[A-Za-z])\\d{3}",
    summaryZh: "提取文件名开头、后跟 3 位数字的机位字母（ARRI / RED / Sony 常用）",
    summaryEn: "Leading camera letter followed by 3 digits (ARRI / RED / Sony)",
  },
  {
    id: "cam-prefix",
    labelZh: "CAM 前缀 (CamB / CAM_02)",
    labelEn: "CAM Prefix (CamB / CAM_02)",
    example: "20260512_CAM_B_001.mp4",
    pattern: "(?:^|[_\\-\\s])[Cc][Aa][Mm](?:[Ee][Rr][Aa])?[_\\-\\s]?(?P<camera>[A-Za-z]|\\d{1,2})(?=$|[_\\-\\s.])",
    summaryZh: "提取 CAM / Camera 后紧跟的机位字母或数字编号",
    summaryEn: "Letter or 1–2 digits immediately after CAM / Camera",
  },
  {
    id: "cn-camera",
    labelZh: "中文机位 (A机 / 1号机)",
    labelEn: "CN Tag (A机 / 1号机)",
    example: "主舞台_B机_003.mp4",
    pattern: "(?:^|[_\\-\\s])(?P<camera>[A-Za-z0-9]{1,2})号?机(?=$|[_\\-\\s.])",
    summaryZh: "提取「机」或「号机」前面的机位字母/数字",
    summaryEn: "Letter or number immediately before 机 / 号机",
  },
  {
    id: "second-segment",
    labelZh: "第 2 段独立字母 (*_A_*)",
    labelEn: "2nd Segment Letter (*_A_*)",
    example: "Day1_A_0012.mov",
    pattern: "^[^_\\-]+[_\\-](?P<camera>[A-Za-z])(?=[_\\-.]|$)",
    summaryZh: "提取第 1 个分隔符后的独立机位字母",
    summaryEn: "Single letter in the 2nd delimiter-separated segment",
  },
];

function escapeRegexLiteral(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function caseInsensitiveAscii(word: string): string {
  return word
    .split("")
    .map((ch) => {
      if (/[A-Za-z]/.test(ch)) {
        return `[${ch.toUpperCase()}${ch.toLowerCase()}]`;
      }
      return escapeRegexLiteral(ch);
    })
    .join("");
}

/** Strip folder prefixes and quotes when user pastes a full path or drops a file. */
export function extractFileNameOnly(raw: string): string {
  const cleaned = raw.trim().replace(/^["']|["']$/g, "");
  if (!cleaned) return "";
  const parts = cleaned.split(/[\\/]/);
  return (parts[parts.length - 1] ?? "").trim();
}

/** Convert Python named capture `(?P<name>...)` to JS `(?<name>...)` for instant client preview. */
export function pythonPatternToJsRegExp(pattern: string): RegExp {
  const jsSource = pattern.replace(/\(\?P<([A-Za-z_][A-Za-z0-9_]*)>/g, "(?<$1>");
  return new RegExp(jsSource);
}

/** Test a Python-dialect camera regex against a filename locally (mirrors backend `_extract_camera`). */
export function testCameraPattern(pattern: string, rawFileName: string): PatternTestResult {
  const fileName = extractFileNameOnly(rawFileName);
  if (!pattern.trim()) {
    return { valid: false, matched: false, value: null, start: -1, end: -1, error: "规则不能为空" };
  }

  let regex: RegExp;
  try {
    regex = pythonPatternToJsRegExp(pattern);
  } catch (error) {
    return {
      valid: false,
      matched: false,
      value: null,
      start: -1,
      end: -1,
      error: error instanceof Error ? error.message : "正则表达式语法错误",
    };
  }

  if (!fileName) {
    return { valid: true, matched: false, value: null, start: -1, end: -1 };
  }

  const match = regex.exec(fileName);
  if (!match) {
    return { valid: true, matched: false, value: null, start: -1, end: -1 };
  }

  let value: string | undefined;
  if (match.groups && "camera" in match.groups) {
    value = match.groups.camera;
  } else if (match.length > 1) {
    value = match[1];
  } else {
    value = match[0];
  }

  const trimmed = (value ?? "").trim();
  if (!trimmed) {
    return { valid: true, matched: false, value: null, start: -1, end: -1 };
  }

  // Locate exact highlight range inside the matched span.
  const fullStart = match.index;
  const relIdx = match[0].indexOf(trimmed);
  const start = relIdx >= 0 ? fullStart + relIdx : fullStart;
  const end = start + trimmed.length;

  return {
    valid: true,
    matched: true,
    value: trimmed,
    start,
    end,
  };
}

/**
 * Split a filename into clickable tokens so non-technical users can point & click
 * whichever part represents the camera ID.
 */
export function tokenizeFileName(rawFileName: string): FileNameToken[] {
  const fileName = extractFileNameOnly(rawFileName);
  if (!fileName) return [];

  const extMatch = /\.([A-Za-z0-9]{2,5})$/.exec(fileName);
  const stem = extMatch ? fileName.slice(0, extMatch.index) : fileName;
  const ext = extMatch ? extMatch[0] : "";

  const tokens: FileNameToken[] = [];
  let cursor = 0;

  // Match keywords first (Cam/Camera before single uppercase letter, 1-2 digits, or separator;
  // plus Chinese camera keywords), then separators, ASCII letters, digits, CJK runs, or single chars.
  const tokenRegex =
    /(?:[Cc][Aa][Mm](?:[Ee][Rr][Aa])?(?=(?:[A-Z]|\d{1,2})(?:[_\-\s.]|$)|[_\-\s.]|$))|号机|机位|机|[_\-\s.]+|[A-Za-z]+|\d+|[\u4e00-\u9fff]+|./g;

  let m: RegExpExecArray | null;
  while ((m = tokenRegex.exec(stem)) !== null) {
    const text = m[0];
    const start = m.index;
    const end = start + text.length;

    let kind: FileNameToken["kind"] = "alnum";
    let clickable = true;

    if (/^[_\-\s.]+$/.test(text)) {
      kind = "sep";
      clickable = false;
    } else if (/^\d+$/.test(text)) {
      kind = "digit";
    } else if (/^[A-Za-z]+$/.test(text)) {
      kind = "alpha";
    } else if (/^[\u4e00-\u9fff]+$/.test(text)) {
      kind = "cjk";
      clickable = !["号机", "机位", "机"].includes(text);
    }

    tokens.push({
      index: tokens.length,
      text,
      kind,
      start,
      end,
      clickable,
    });
    cursor = end;
  }

  if (ext) {
    tokens.push({
      index: tokens.length,
      text: ext,
      kind: "ext",
      start: cursor,
      end: cursor + ext.length,
      clickable: false,
    });
  }

  return tokens;
}

function generalizeTokenAtom(token: FileNameToken): {
  regex: string;
  descZh: string;
  descEn: string;
} {
  if (token.kind === "alpha") {
    if (token.text.length === 1) {
      return { regex: "[A-Za-z]", descZh: "单个字母", descEn: "a single letter" };
    }
    return {
      regex: `[A-Za-z]{1,${Math.max(token.text.length, 4)}}`,
      descZh: "字母标识",
      descEn: "letters",
    };
  }
  if (token.kind === "digit") {
    const len = token.text.length;
    return {
      regex: len <= 2 ? "\\d{1,2}" : `\\d{${len}}`,
      descZh: len <= 2 ? "1~2 位数字" : `${len} 位数字`,
      descEn: len <= 2 ? "1–2 digits" : `${len} digits`,
    };
  }
  if (token.kind === "cjk") {
    return {
      regex: "[^_\\-\\s.]+",
      descZh: "文字标识",
      descEn: "text label",
    };
  }
  return {
    regex: "[A-Za-z0-9]+",
    descZh: "字母/数字标识",
    descEn: "alphanumeric label",
  };
}

/**
 * Given a sample filename and the index of the token the user clicked,
 * synthesize a clean, generalized Python-compatible camera regex.
 */
export function buildRuleFromTokenClick(
  rawFileName: string,
  tokenIndex: number,
): InferredCameraRule | null {
  const fileName = extractFileNameOnly(rawFileName);
  const tokens = tokenizeFileName(fileName);
  const target = tokens[tokenIndex];
  if (!target || !target.clickable) return null;

  const prev = tokens[tokenIndex - 1];
  const prev2 = tokens[tokenIndex - 2];
  const next = tokens[tokenIndex + 1];
  const atom = generalizeTokenAtom(target);

  // Case 1: Directly preceded by CAM / Camera (with or without separator)
  if (prev && /^cam(?:era)?$/i.test(prev.text)) {
    const kw = caseInsensitiveAscii(prev.text);
    const pattern = `(?:^|[_\\-\\s])${kw}(?P<camera>${atom.regex})(?=[_\\-\\s.]|$)`;
    return makeInferredResult(
      pattern,
      fileName,
      `提取 ${prev.text.toUpperCase()} 后紧跟的${atom.descZh}`,
      `Extract ${atom.descEn} right after ${prev.text.toUpperCase()}`,
    );
  }
  if (prev?.kind === "sep" && prev2 && /^cam(?:era)?$/i.test(prev2.text)) {
    const kw = caseInsensitiveAscii(prev2.text);
    const sepEsc = escapeRegexLiteral(prev.text[0]);
    const pattern = `(?:^|[_\\-\\s])${kw}${sepEsc}?(?P<camera>${atom.regex})(?=[_\\-\\s.]|$)`;
    return makeInferredResult(
      pattern,
      fileName,
      `提取 ${prev2.text.toUpperCase()} 后的${atom.descZh}`,
      `Extract ${atom.descEn} after ${prev2.text.toUpperCase()}`,
    );
  }

  // Case 2: Chinese camera suffixes like "A机", "1号机"
  if (next && (next.text === "机" || next.text === "号机")) {
    const suffixPattern = next.text === "号机" ? "号?机" : "机";
    const pattern = `(?:^|[_\\-\\s])(?P<camera>${atom.regex})${suffixPattern}`;
    return makeInferredResult(
      pattern,
      fileName,
      `提取「${next.text}」前面的${atom.descZh}`,
      `Extract ${atom.descEn} before "${next.text}"`,
    );
  }

  // Case 3: Chinese prefix "机位A", "机位_02"
  if (prev && prev.text === "机位") {
    const pattern = `机位[_\\-\\s]?(?P<camera>${atom.regex})(?=[_\\-\\s.]|$)`;
    return makeInferredResult(
      pattern,
      fileName,
      `提取「机位」后的${atom.descZh}`,
      `Extract ${atom.descEn} after "机位"`,
    );
  }
  if (prev?.kind === "sep" && prev2 && prev2.text === "机位") {
    const pattern = `机位[_\\-\\s]?(?P<camera>${atom.regex})(?=[_\\-\\s.]|$)`;
    return makeInferredResult(
      pattern,
      fileName,
      `提取「机位」后的${atom.descZh}`,
      `Extract ${atom.descEn} after "机位"`,
    );
  }

  // Case 4: Leading single letter + digits (ARRI / RED / Sony reel naming, e.g. A003 -> A)
  if (tokenIndex === 0 && target.kind === "alpha" && target.text.length === 1 && next?.kind === "digit") {
    const digitLen = next.text.length;
    const pattern = digitLen >= 2
      ? `^(?P<camera>[A-Za-z])\\d{${digitLen}}`
      : "^(?P<camera>[A-Za-z])\\d+";
    return makeInferredResult(
      pattern,
      fileName,
      `提取文件名开头、后跟 ${digitLen} 位数字的机位字母`,
      `Leading camera letter followed by ${digitLen} digit(s)`,
    );
  }

  // Case 5: Beginning of filename followed by separator (e.g. A_001.mov or Cam1_002.mov)
  if (tokenIndex === 0 && (!next || next.kind === "sep" || next.kind === "ext")) {
    const trailing = next?.kind === "sep" ? escapeRegexLiteral(next.text[0]) : "(?:[_\\-.]|$)";
    const pattern = `^(?P<camera>${atom.regex})${trailing}`;
    return makeInferredResult(
      pattern,
      fileName,
      `提取文件名开头的${atom.descZh}`,
      `Extract leading ${atom.descEn}`,
    );
  }

  // Case 6: Segment anchored by delimiters (e.g. Day1_B_001.mov -> 2nd segment)
  const stemTokens = tokens.filter((t) => t.kind !== "ext");
  const sepsBefore = stemTokens.slice(0, tokenIndex).filter((t) => t.kind === "sep");
  if (sepsBefore.length > 0 && prev?.kind === "sep") {
    const sepChar = prev.text[0];
    const sepClass = sepChar === "_" || sepChar === "-" ? "[_\\-]" : escapeRegexLiteral(sepChar);
    const nonSepClass = sepChar === "_" || sepChar === "-" ? "[^_\\-]+" : `[^${escapeRegexLiteral(sepChar)}]+`;
    const prefixSegments = Array.from({ length: sepsBefore.length }, () => `${nonSepClass}${sepClass}`).join("");

    // If immediately followed by digits inside the same segment (e.g. Day1_B003_C01.mov -> B)
    if (target.kind === "alpha" && target.text.length === 1 && next?.kind === "digit") {
      const pattern = `^${prefixSegments}(?P<camera>[A-Za-z])\\d{${next.text.length}}`;
      return makeInferredResult(
        pattern,
        fileName,
        `提取第 ${sepsBefore.length + 1} 段开头、后跟 ${next.text.length} 位数字的机位字母`,
        `Extract camera letter at start of segment #${sepsBefore.length + 1}`,
      );
    }

    const trailing = next?.kind === "sep"
      ? `(?=${sepClass}|\\.|$)`
      : next?.kind === "ext" || !next
        ? "(?=\\.|$)"
        : "";
    const pattern = `^${prefixSegments}(?P<camera>${atom.regex})${trailing}`;
    return makeInferredResult(
      pattern,
      fileName,
      `提取第 ${sepsBefore.length + 1} 段中的${atom.descZh}`,
      `Extract ${atom.descEn} in segment #${sepsBefore.length + 1}`,
    );
  }

  // Case 7: Preceded by a fixed letter prefix inside the same segment (e.g. M2 -> 2 or C001 -> 001)
  if (prev && prev.kind === "alpha" && target.kind === "digit") {
    const prefixLit = caseInsensitiveAscii(prev.text);
    const anchor = tokenIndex === 1 ? "^" : "(?:^|[_\\-\\s])";
    const pattern = `${anchor}${prefixLit}(?P<camera>${atom.regex})(?=[_\\-\\s.]|$)`;
    return makeInferredResult(
      pattern,
      fileName,
      `提取「${prev.text}」后紧跟的${atom.descZh}`,
      `Extract ${atom.descEn} right after "${prev.text}"`,
    );
  }

  // Fallback: Anchor by prefix/suffix context
  const beforeCtx = prev ? escapeRegexLiteral(prev.text) : "^";
  const afterCtx = next && next.kind !== "ext" ? `(?=${escapeRegexLiteral(next.text)})` : "(?=\\.|$)";
  const pattern = `${beforeCtx}(?P<camera>${atom.regex})${afterCtx}`;
  return makeInferredResult(
    pattern,
    fileName,
    `按当前位置提取${atom.descZh}`,
    `Extract ${atom.descEn} at this position`,
  );
}

function makeInferredResult(
  pattern: string,
  fileName: string,
  summaryZh: string,
  summaryEn: string,
): InferredCameraRule | null {
  const tested = testCameraPattern(pattern, fileName);
  if (!tested.valid || !tested.matched || !tested.value) {
    return null;
  }
  return {
    pattern,
    extracted: tested.value,
    summaryZh,
    summaryEn,
    matchedStart: tested.start,
    matchedEnd: tested.end,
  };
}

/**
 * Automatically infer the most likely camera-extraction regex from a sample filename.
 * Tries high-confidence industry patterns in priority order:
 *   1. Explicit CAM / Camera prefix (e.g. CAM_A_001.mov, CamB-02.mp4, 2026_Camera2_01.mov)
 *   2. Explicit Chinese camera tag (e.g. A机_001.mp4, 1号机_主舞台.mov, 机位B_01.mov)
 *   3. Cinema reel prefix (e.g. A003C012_240628.mxf, B012_0628.mov)
 *   4. Isolated single letter in any delimiter segment (e.g. Day1_A_001.mov, Show-B-02.mp4)
 *   5. Leading letter + 1~2 digits before delimiter (e.g. A1_001.mov, C02_Clip.mp4)
 *   6. First clickable token fallback
 */
export function autoInferCameraRule(rawFileName: string): InferredCameraRule | null {
  const fileName = extractFileNameOnly(rawFileName);
  if (!fileName) return null;

  // 1. Explicit CAM / Camera prefix
  const camPattern =
    "(?:^|[_\\-\\s])[Cc][Aa][Mm](?:[Ee][Rr][Aa])?[_\\-\\s]?(?P<camera>[A-Za-z]|\\d{1,2})(?=$|[_\\-\\s.])";
  const camHit = makeInferredResult(
    camPattern,
    fileName,
    "已识别 CAM / Camera 机位标识",
    "Detected CAM / Camera prefix",
  );
  if (camHit) return camHit;

  // 2a. Chinese suffix: A机 / 1号机 / B号机
  const cnSuffixPattern = "(?:^|[_\\-\\s])(?P<camera>[A-Za-z0-9]{1,2})号?机(?=$|[_\\-\\s.])";
  const cnSuffixHit = makeInferredResult(
    cnSuffixPattern,
    fileName,
    "已识别中文机位后缀（如 A机 / 1号机）",
    "Detected Chinese camera tag (e.g. A机 / 1号机)",
  );
  if (cnSuffixHit) return cnSuffixHit;

  // 2b. Chinese prefix: 机位A / 机位_02
  const cnPrefixPattern = "机位[_\\-\\s]?(?P<camera>[A-Za-z0-9]{1,2})(?=$|[_\\-\\s.])";
  const cnPrefixHit = makeInferredResult(
    cnPrefixPattern,
    fileName,
    "已识别「机位」前缀编号",
    "Detected 「机位」 prefix tag",
  );
  if (cnPrefixHit) return cnPrefixHit;

  // 3. Cinema reel letter + 3+ digits at start (ARRI / RED / Sony: A003C012..., B001_...)
  const reelHit = makeInferredResult(
    DEFAULT_CAMERA_PATTERN,
    fileName,
    "已识别开头卷号首字母（如 A003 → A）",
    "Detected leading reel letter (e.g. A003 → A)",
  );
  if (reelHit) return reelHit;

  // 4. Isolated single letter in a delimiter-separated segment (e.g. Day1_B_001.mov or A_001.mov)
  const tokens = tokenizeFileName(fileName);
  for (const token of tokens) {
    if (token.kind !== "alpha" || token.text.length !== 1) continue;
    const prev = tokens[token.index - 1];
    const next = tokens[token.index + 1];
    const boundedLeft = !prev || prev.kind === "sep";
    const boundedRight = !next || next.kind === "sep" || next.kind === "ext";
    if (boundedLeft && boundedRight) {
      const built = buildRuleFromTokenClick(fileName, token.index);
      if (built) return built;
    }
  }

  // 5. Cinema reel letter in a later segment (e.g. Day1_A003_C012.mov)
  for (const token of tokens) {
    if (token.kind === "alpha" && token.text.length === 1) {
      const prev = tokens[token.index - 1];
      const next = tokens[token.index + 1];
      if (prev?.kind === "sep" && next?.kind === "digit" && next.text.length >= 3) {
        const built = buildRuleFromTokenClick(fileName, token.index);
        if (built) return built;
      }
    }
  }

  // 6. Leading single letter + 1-2 digits (e.g. A01_001.mov -> A)
  if (tokens[0]?.kind === "alpha" && tokens[0].text.length === 1 && tokens[1]?.kind === "digit") {
    const built = buildRuleFromTokenClick(fileName, 0);
    if (built) return built;
  }

  // 7. Fallback: first clickable token
  const firstClickable = tokens.find((t) => t.clickable);
  if (firstClickable) {
    return buildRuleFromTokenClick(fileName, firstClickable.index);
  }

  return null;
}

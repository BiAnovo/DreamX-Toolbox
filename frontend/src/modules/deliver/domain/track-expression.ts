export type TrackSegmentDraft = {
  start: string;
  end: string;
};

export type TrackSegmentResult = {
  error: string | null;
  expression: string;
  selectedCount: number;
};

const RANGE_SEPARATOR = /[-‐‑‒–—―]/gu;
const LIST_SEPARATOR = /[，、；;]/gu;

export function displayTrackExpression(expression: string): string {
  return expression
    .replaceAll(/A/giu, "")
    .replaceAll(RANGE_SEPARATOR, "~")
    .replaceAll(LIST_SEPARATOR, ",")
    .replaceAll(/\s+/gu, "");
}

export function trackExpressionForStore(value: string): string {
  const cleaned = displayTrackExpression(value)
    .replaceAll(/[^\d~,]/gu, "")
    .replaceAll(/,{2,}/gu, ",");
  return cleaned.split(",").map((part) => {
    if (!part) return "";
    const separatorIndex = part.indexOf("~");
    if (separatorIndex < 0) return `A${part}`;
    const start = part.slice(0, separatorIndex);
    const end = part.slice(separatorIndex + 1).replaceAll("~", "");
    if (!start) return "";
    return `A${start}~${end ? `A${end}` : ""}`;
  }).join(",");
}

export function trackSegmentsFromExpression(expression: string): TrackSegmentDraft[] {
  const display = displayTrackExpression(expression);
  if (!display) return [{ start: "", end: "" }];
  return display.split(",").map((part) => {
    const [start = "", end = ""] = part.split("~", 2);
    return {
      start: start.replaceAll(/\D/gu, ""),
      end: end.replaceAll(/\D/gu, ""),
    };
  });
}

export function normalizeTrackSegments(
  segments: readonly TrackSegmentDraft[],
  maxTrack: number,
): TrackSegmentResult {
  const nonempty = segments.filter((segment) => segment.start || segment.end);
  if (nonempty.length === 0) return { error: null, expression: "", selectedCount: 0 };
  const indices = new Set<number>();
  for (const [index, segment] of segments.entries()) {
    if (!segment.start) {
      return { error: `第 ${index + 1} 个区段缺少起始轨道`, expression: "", selectedCount: 0 };
    }
    const start = Number(segment.start);
    const end = Number(segment.end || segment.start);
    if (!Number.isInteger(start) || !Number.isInteger(end) || start < 1 || end < start) {
      return { error: `第 ${index + 1} 个区段范围无效`, expression: "", selectedCount: 0 };
    }
    if (maxTrack > 0 && end > maxTrack) {
      return { error: `A${end} 超出当前时间线的 A1~A${maxTrack}`, expression: "", selectedCount: 0 };
    }
    for (let track = start; track <= end; track += 1) indices.add(track);
  }
  const ordered = [...indices].sort((left, right) => left - right);
  const ranges: Array<{ start: number; end: number }> = [];
  for (const track of ordered) {
    const current = ranges.at(-1);
    if (current && track === current.end + 1) current.end = track;
    else ranges.push({ start: track, end: track });
  }
  return {
    error: null,
    expression: ranges.map((range) => (
      range.start === range.end ? `A${range.start}` : `A${range.start}~A${range.end}`
    )).join(","),
    selectedCount: ordered.length,
  };
}

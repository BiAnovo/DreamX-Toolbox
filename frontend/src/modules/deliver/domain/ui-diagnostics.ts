export type DiagnosticCode =
  | "UI-LIFECYCLE-001"
  | "UI-RENDER-001"
  | "UI-RUNTIME-001"
  | "UI-WATCH-001";

const lifecycleProductionCodes = new Set([
  "sp", "bc", "c", "bm", "m", "bu", "u", "bum", "um", "a", "da", "ec", "rtc", "rtg",
  "7", "8", "9", "15", "16",
]);
const watchProductionCodes = new Set(["2", "3", "4"]);

export function classifyUiFailure(info: string): DiagnosticCode {
  const normalized = info.toLowerCase();
  const productionCode = normalized.match(/#runtime-([a-z\d]+)$/u)?.[1];
  if (productionCode === "1") return "UI-RENDER-001";
  if (productionCode && watchProductionCodes.has(productionCode)) return "UI-WATCH-001";
  if (productionCode && lifecycleProductionCodes.has(productionCode)) return "UI-LIFECYCLE-001";
  if (normalized.includes("render")) return "UI-RENDER-001";
  if (normalized.includes("watch")) return "UI-WATCH-001";
  if (
    normalized.includes("hook")
    || normalized.includes("mounted")
    || normalized.includes("updated")
    || normalized.includes("unmounted")
  ) {
    return "UI-LIFECYCLE-001";
  }
  return "UI-RUNTIME-001";
}

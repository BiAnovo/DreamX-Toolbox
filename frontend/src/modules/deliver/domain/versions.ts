export const deliveryNames: Readonly<Record<string, string>> = {
  "0_\u6210\u7247": "\u6210\u7247",
  "1_\u7eaf\u51c0\u7248": "1\u3001\u65e0BGM\u3001\u65e0\u5b57\u5e55\u3001\u7eaf\u51c0\u7248",
  "2_\u6709\u5b57\u5e55\u7248": "2\u3001\u65e0BGM\u3001\u6709\u5b57\u5e55",
  "3_\u65e0\u5b57\u5e55\u5b8c\u6574\u7248": "3\u3001\u6709BGM\u3001\u65e0\u5b57\u5e55",
  "4_\u4eba\u58f0\u97f3\u6548\u7248": "4\u3001\u65e0BGM\u3001\u6709\u97f3\u6548\u3001\u65e0\u5b57\u5e55",
  "5_SRT": "5\u3001SRT\u6587\u6863",
};

export const deliveryOrder = [
  "1_\u7eaf\u51c0\u7248",
  "2_\u6709\u5b57\u5e55\u7248",
  "3_\u65e0\u5b57\u5e55\u5b8c\u6574\u7248",
  "4_\u4eba\u58f0\u97f3\u6548\u7248",
  "5_SRT",
  "0_\u6210\u7247",
] as const;

export const deliveryDisplayOrder = [
  "0_\u6210\u7247",
  "1_\u7eaf\u51c0\u7248",
  "2_\u6709\u5b57\u5e55\u7248",
  "3_\u65e0\u5b57\u5e55\u5b8c\u6574\u7248",
  "4_\u4eba\u58f0\u97f3\u6548\u7248",
  "5_SRT",
] as const;

export type DeliveryId = typeof deliveryOrder[number];

export function deliveryName(id: string): string {
  return deliveryNames[id] ?? id;
}

/** Short business label for dense version headers. */
export function deliveryShortName(id: string): string {
  const name = deliveryName(id);
  if (id === "0_成片") return "成片";
  return name.replace(/^\d+、/u, "").replace(/^\d+[.]\s*/u, "");
}

/** Returns the concise business-facing version label for dense tables. */
export function deliveryVersion(id: string): string {
  if (id === "0_成片") return "成片";
  return id.match(/^([0-9]+)/u)?.[1] ?? id;
}

export function orderDeliveryIds(ids: readonly string[]): string[] {
  const rank = new Map<string, number>(deliveryOrder.map((id, index) => [id, index]));
  return [...ids].sort((left, right) => (rank.get(left) ?? Number.MAX_SAFE_INTEGER) - (rank.get(right) ?? Number.MAX_SAFE_INTEGER));
}

export function orderDeliveryDisplayIds(ids: readonly string[]): string[] {
  const rank = new Map<string, number>(deliveryDisplayOrder.map((id, index) => [id, index]));
  return [...ids].sort((left, right) => (rank.get(left) ?? Number.MAX_SAFE_INTEGER) - (rank.get(right) ?? Number.MAX_SAFE_INTEGER));
}

export function deliveryCode(id: string): string {
  const index = deliveryDisplayOrder.indexOf(id as DeliveryId);
  return index === -1 ? id : `S${index + 1}`;
}

export function isDeliveryId(value: string): value is DeliveryId {
  return deliveryOrder.some((id) => id === value);
}

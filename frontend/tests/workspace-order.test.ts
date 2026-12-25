import { describe, expect, it } from "vitest";

import {
  DEFAULT_WORKSPACE_ORDER,
  normalizeHiddenWorkspaceIds,
  normalizeWorkspaceOrder,
  reorderWorkspaceList,
  stepWorkspaceItem,
} from "../src/shell/useWorkspaceOrder";

describe("workspace order helpers", () => {
  it("normalizes corrupted, duplicate, unknown, or partial saved lists", () => {
    expect(normalizeWorkspaceOrder(null)).toEqual(DEFAULT_WORKSPACE_ORDER);
    expect(normalizeWorkspaceOrder("invalid")).toEqual(DEFAULT_WORKSPACE_ORDER);
    expect(normalizeWorkspaceOrder(["ncm", "unknown", "ncm", "compress"])).toEqual([
      "ncm",
      "compress",
      "deliver",
      "audio",
      "camera",
    ]);
  });

  it("reorders items accurately before or after a target", () => {
    expect(
      reorderWorkspaceList(DEFAULT_WORKSPACE_ORDER, "ncm", "deliver", "before"),
    ).toEqual(["ncm", "deliver", "audio", "camera", "compress"]);

    expect(
      reorderWorkspaceList(DEFAULT_WORKSPACE_ORDER, "deliver", "ncm", "after"),
    ).toEqual(["audio", "ncm", "deliver", "camera", "compress"]);

    expect(
      reorderWorkspaceList(DEFAULT_WORKSPACE_ORDER, "compress", "audio", "before"),
    ).toEqual(["deliver", "compress", "audio", "ncm", "camera"]);
  });

  it("supports stepping an item up or down without going out of bounds", () => {
    expect(stepWorkspaceItem(DEFAULT_WORKSPACE_ORDER, "deliver", -1)).toEqual(
      DEFAULT_WORKSPACE_ORDER,
    );
    expect(stepWorkspaceItem(DEFAULT_WORKSPACE_ORDER, "compress", 1)).toEqual(
      DEFAULT_WORKSPACE_ORDER,
    );
    expect(stepWorkspaceItem(DEFAULT_WORKSPACE_ORDER, "ncm", -1)).toEqual([
      "deliver",
      "ncm",
      "audio",
      "camera",
      "compress",
    ]);
    expect(stepWorkspaceItem(DEFAULT_WORKSPACE_ORDER, "ncm", 1)).toEqual([
      "deliver",
      "audio",
      "camera",
      "ncm",
      "compress",
    ]);
  });

  it("normalizes hidden workspace IDs and never allows hiding all modules", () => {
    expect(normalizeHiddenWorkspaceIds(null)).toEqual([]);
    expect(normalizeHiddenWorkspaceIds(["camera", "unknown", "camera"])).toEqual(["camera"]);
    expect(normalizeHiddenWorkspaceIds([...DEFAULT_WORKSPACE_ORDER])).toEqual([]);
  });
});

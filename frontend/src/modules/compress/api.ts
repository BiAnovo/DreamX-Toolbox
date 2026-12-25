import type {
  CompressCapabilities,
  CompressJobSnapshot,
  CompressOptions,
  MediaItemMeta,
} from "./types";

interface DreamXDesktopBridge {
  pickDirectory?: (initialDir?: string) => Promise<{ cancelled: boolean; path: string | null }>;
  pickVideoFiles?: () => Promise<{ cancelled: boolean; paths: string[] }>;
}

function getDesktopBridge(): DreamXDesktopBridge | undefined {
  return (window as Window & { dreamxDesktop?: DreamXDesktopBridge }).dreamxDesktop;
}

async function parseResponse<T>(res: Response): Promise<T> {
  const payload = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(payload?.detail || `请求失败（HTTP ${res.status}）`);
  }
  return payload as T;
}

export async function fetchCompressCapabilities(): Promise<CompressCapabilities> {
  const res = await fetch("/api/compress/capabilities");
  return parseResponse<CompressCapabilities>(res);
}

export async function pickVideoFilesDialog(): Promise<{ cancelled: boolean; paths: string[] }> {
  const bridge = getDesktopBridge();
  if (bridge?.pickVideoFiles) {
    return bridge.pickVideoFiles();
  }
  const res = await fetch("/api/compress/pick-files", { method: "POST" });
  return parseResponse<{ cancelled: boolean; paths: string[] }>(res);
}

export async function pickFolderDialog(
  initialDir?: string,
): Promise<{ cancelled: boolean; path: string | null }> {
  const bridge = getDesktopBridge();
  if (bridge?.pickDirectory) {
    return bridge.pickDirectory(initialDir || "");
  }
  const res = await fetch("/api/directories/pick", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ initial_directory: initialDir || null }),
  });
  return parseResponse<{ cancelled: boolean; path: string | null }>(res);
}

export async function openPathInExplorer(path: string): Promise<void> {
  const res = await fetch("/api/directories/open", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ path }),
  });
  await parseResponse<unknown>(res);
}

export async function scanCompressPaths(
  paths: string[],
  recursive = true,
): Promise<{ items: MediaItemMeta[]; errors: Array<{ path: string; error: string }>; total_size_bytes: number }> {
  const res = await fetch("/api/compress/scan", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ paths, recursive }),
  });
  return parseResponse(res);
}

export async function startCompressJob(payload: {
  items: Array<{ path: string; root_dir: string; relative_path: string; force_compress: boolean }>;
  options: CompressOptions;
  test_single: boolean;
}): Promise<CompressJobSnapshot> {
  const res = await fetch("/api/compress/jobs", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload),
  });
  return parseResponse<CompressJobSnapshot>(res);
}

export async function fetchCompressJob(jobId: string): Promise<CompressJobSnapshot> {
  const res = await fetch(`/api/compress/jobs/${encodeURIComponent(jobId)}`);
  return parseResponse<CompressJobSnapshot>(res);
}

export async function cancelCompressJob(jobId: string): Promise<CompressJobSnapshot> {
  const res = await fetch(`/api/compress/jobs/${encodeURIComponent(jobId)}/cancel`, {
    method: "POST",
  });
  return parseResponse<CompressJobSnapshot>(res);
}

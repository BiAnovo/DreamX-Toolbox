import type {
  BatchCreateRequest,
  BatchEvent,
  BatchInfo,
  BatchPreflightRequest,
  BatchPreflightResult,
  BatchRetryFailedRequest,
  DeliveryProfile,
  DeliveryProfileCreate,
  DeliveryProfileUpdate,
  DirectoryLayoutResult,
  DirectoryOpenResult,
  DirectoryPickResult,
  InitializationStatus,
  MaintenanceQuiesceRequest,
  MaintenanceQuiesceResult,
  MaintenanceResumeRequest,
  MaintenanceStatus,
  RenderPresetCatalog,
  StructuredApiError,
  ApplyAudioRoleMappingRequest,
  ApplyAudioRoleMappingsRequest,
  TimelineSummary,
  TimelineListResult,
  VersionContract,
} from "./types";
import { localizeUserMessage } from "@/domain/log-localization";

export class ApiError extends Error {
  readonly status: number;
  readonly code?: string;
  readonly preflight?: BatchPreflightResult;
  readonly maintenance?: MaintenanceStatus;

  constructor(status: number, payload: StructuredApiError, path = "") {
    const resource = apiResourceName(path);
    const fallback = status === 404
      ? `无法读取${resource}：当前后端没有提供对应接口，请重新启动与当前版本配套的后端服务。`
      : `读取${resource}失败（HTTP ${status}），请查看日志并重试。`;
    super(status === 404 ? fallback : localizeUserMessage(payload.detail ?? "", fallback));
    this.name = "ApiError";
    this.status = status;
    if (payload.code !== undefined) this.code = payload.code;
    if (payload.preflight !== undefined) this.preflight = payload.preflight;
    if (payload.maintenance !== undefined) this.maintenance = payload.maintenance;
  }
}

const API_RESOURCE_NAMES: Readonly<Record<string, string>> = {
  "/api/initialization": "初始化状态",
  "/api/initialization/refresh": "最新运行状态",
  "/api/timelines": "时间线清单",
  "/api/versions": "交付版本配置",
  "/api/render-presets": "渲染预设",
  "/api/delivery-profiles": "交付目录预设",
  "/api/directories/open": "交付目录",
  "/api/batches": "批次信息",
};

function apiResourceName(path: string): string {
  const pathname = path.split("?", 1)[0] ?? path;
  return API_RESOURCE_NAMES[pathname] ?? "请求资源";
}

async function requestJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body !== undefined && !headers.has("content-type")) {
    headers.set("content-type", "application/json");
  }
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      headers,
      credentials: "same-origin",
    });
  } catch {
    throw new Error("无法连接本机服务，请确认自动化服务正在运行，然后点击“刷新状态”。");
  }
  const contentType = response.headers.get("content-type") ?? "";
  const payload: unknown = contentType.includes("application/json") ? await response.json() : null;
  if (!response.ok) {
    const errorPayload = payload && typeof payload === "object" ? payload as StructuredApiError : {};
    throw new ApiError(response.status, errorPayload, path);
  }
  return payload as T;
}

function jsonBody(value: unknown): string {
  return JSON.stringify(value);
}

async function requestBlob(path: string, init: RequestInit): Promise<Blob> {
  let response: Response;
  try {
    response = await fetch(path, {
      ...init,
      credentials: "same-origin",
    });
  } catch {
    throw new Error("无法连接本机服务，请确认自动化服务正在运行，然后点击“刷新状态”。");
  }
  if (!response.ok) {
    const payload: unknown = await response.json().catch(() => ({}));
    throw new ApiError(response.status, payload && typeof payload === "object" ? payload as StructuredApiError : {}, path);
  }
  return response.blob();
}

function withSignal(signal?: AbortSignal, init: RequestInit = {}): RequestInit {
  return signal ? { ...init, signal } : init;
}

export const api = {
  initialization: (signal?: AbortSignal) => requestJson<InitializationStatus>("/api/initialization", withSignal(signal)),
  maintenanceStatus: (signal?: AbortSignal) => requestJson<MaintenanceStatus>("/api/maintenance/status", withSignal(signal)),
  quiesceMaintenance: (payload: MaintenanceQuiesceRequest) => requestJson<MaintenanceQuiesceResult>("/api/maintenance/quiesce", { method: "POST", body: jsonBody(payload) }),
  resumeMaintenance: (payload: MaintenanceResumeRequest) => requestJson<MaintenanceStatus>("/api/maintenance/resume", { method: "POST", body: jsonBody(payload) }),
  refreshInitialization: (signal?: AbortSignal) => requestJson<InitializationStatus>("/api/initialization/refresh", withSignal(signal, { method: "POST" })),
  timelines: (
    signal?: AbortSignal,
    options: { authoritative?: boolean; timelineIds?: readonly string[] } = {},
  ) => {
    const params = new URLSearchParams("include_internal=true");
    if (options.authoritative) params.set("authoritative", "true");
    for (const timelineId of options.timelineIds ?? []) {
      params.append("timeline_ids", timelineId);
    }
    return requestJson<TimelineListResult>(
      `/api/timelines?${params.toString()}`,
      withSignal(signal),
    );
  },
  applyAudioRoleMapping: (timelineId: string, payload: ApplyAudioRoleMappingRequest) => requestJson<TimelineSummary>(`/api/timelines/${encodeURIComponent(timelineId)}/audio-role-mapping`, { method: "POST", body: jsonBody(payload) }),
  applyAudioRoleMappings: (payload: ApplyAudioRoleMappingsRequest) => requestJson<TimelineSummary[]>("/api/audio-role-mappings/apply", { method: "POST", body: jsonBody(payload) }),
  profiles: (signal?: AbortSignal) => requestJson<DeliveryProfile[]>("/api/delivery-profiles", withSignal(signal)),
  createProfile: (payload: DeliveryProfileCreate) => requestJson<DeliveryProfile>("/api/delivery-profiles", { method: "POST", body: jsonBody(payload) }),
  updateProfile: (id: string, payload: DeliveryProfileUpdate) => requestJson<DeliveryProfile>(`/api/delivery-profiles/${encodeURIComponent(id)}`, { method: "PUT", body: jsonBody(payload) }),
  deleteProfile: (id: string) => requestJson<DeliveryProfile>(`/api/delivery-profiles/${encodeURIComponent(id)}`, { method: "DELETE" }),
  pickDirectory: async (initialDirectory?: string): Promise<DirectoryPickResult> => {
    const desktopBridge = (
      window as Window & {
        dreamxDesktop?: {
          pickDirectory?: (initialDir?: string) => Promise<{ cancelled: boolean; path: string | null }>;
        };
      }
    ).dreamxDesktop;
    if (desktopBridge?.pickDirectory) {
      return desktopBridge.pickDirectory(initialDirectory);
    }
    return requestJson<DirectoryPickResult>("/api/directories/pick", {
      method: "POST",
      body: jsonBody(initialDirectory ? { initial_directory: initialDirectory } : {}),
    });
  },
  openDirectory: (path: string) => requestJson<DirectoryOpenResult>("/api/directories/open", {
    method: "POST",
    body: jsonBody({ path }),
  }),
  expandDirectoryRoot: (rootDirectory: string) => requestJson<DirectoryLayoutResult>("/api/directories/expand", {
    method: "POST",
    body: jsonBody({ root_directory: rootDirectory }),
  }),
  versions: (signal?: AbortSignal) => requestJson<VersionContract[]>("/api/versions", withSignal(signal)),
  renderPresets: (signal?: AbortSignal) => requestJson<RenderPresetCatalog>("/api/render-presets", withSignal(signal)),
  preflightBatch: (payload: BatchPreflightRequest, signal?: AbortSignal) => requestJson<BatchPreflightResult>("/api/batches/preflight", withSignal(signal, { method: "POST", body: jsonBody(payload) })),
  batches: (signal?: AbortSignal) => requestJson<BatchInfo[]>("/api/batches", withSignal(signal)),
  createBatch: (payload: BatchCreateRequest, signal?: AbortSignal) => requestJson<BatchInfo>("/api/batches", withSignal(signal, { method: "POST", body: jsonBody(payload) })),
  batch: (id: string, signal?: AbortSignal) => requestJson<BatchInfo>(`/api/batches/${encodeURIComponent(id)}`, withSignal(signal)),
  cancelBatch: (id: string) => requestJson<BatchInfo>(`/api/batches/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
  retryFailed: (id: string, payload: BatchRetryFailedRequest) => requestJson<BatchInfo>(`/api/batches/${encodeURIComponent(id)}/retry-failed`, { method: "POST", body: jsonBody(payload) }),
  batchEvents: (id: string, afterSeq: number, signal?: AbortSignal) => requestJson<BatchEvent[]>(`/api/batches/${encodeURIComponent(id)}/events?after_seq=${afterSeq}&limit=1000`, withSignal(signal)),
  logDownloadUrl: (id: string) => `/api/batches/${encodeURIComponent(id)}/logs/download`,
  exportSupportLogs: (consoleLog: string) => requestBlob("/api/support/logs/download", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: jsonBody({ console_log: consoleLog }),
  }),
};

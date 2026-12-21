import type { components } from "./schema";

export type InitializationStatus = components["schemas"]["InitializationStatus"];
export type TimelineListResult = components["schemas"]["TimelineListResult"];
export type TimelineSummary = components["schemas"]["TimelineSummary-Output"];
export type TimelineSnapshot = components["schemas"]["TimelineSummary-Input"];
export interface DeliveryEntry {
  id: string;
  number: number;
  name: string;
  folder_name?: string | null;
  directory: string;
  render_preset?: string | null;
  include_dia: boolean;
  include_bgm: boolean;
  include_ots: boolean;
  include_raw: boolean;
  artifact?: "video" | "video_srt" | "srt";
}
export type DeliveryProfile = Omit<components["schemas"]["DeliveryProfile"], "entries"> & {
  entries?: DeliveryEntry[];
};
export type DeliveryProfileCreate = Omit<components["schemas"]["DeliveryProfileCreate"], "entries"> & {
  entries?: DeliveryEntry[];
};
export type DeliveryProfileUpdate = Omit<components["schemas"]["DeliveryProfileUpdate"], "entries"> & {
  entries?: DeliveryEntry[] | null;
};
export type DirectoryPickResult = components["schemas"]["DirectoryPickResult"];
export type DirectoryOpenResult = components["schemas"]["DirectoryOpenResult"];
export type DirectoryLayoutResult = components["schemas"]["DirectoryLayoutResult"];
export type VersionContract = components["schemas"]["VersionContract"];
export type RenderPresetCatalog = components["schemas"]["RenderPresetCatalog"];
type GeneratedBatchPreflightRequest = components["schemas"]["BatchPreflightRequest"];
type GeneratedBatchItemRequest = components["schemas"]["BatchItemRequest"];
export type BatchPreflightRequest = Omit<GeneratedBatchPreflightRequest, "directories" | "render_presets" | "items"> & {
  directories: Record<string, string>;
  render_presets?: Record<string, string>;
  delivery_entries?: DeliveryEntry[];
  items: Array<Omit<GeneratedBatchItemRequest, "versions"> & { versions: string[] }>;
};
export type BatchPreflightResult = components["schemas"]["BatchPreflightResult"];
export type BatchCreateRequest = components["schemas"]["BatchCreateRequest"];
export type BatchRetryFailedRequest = components["schemas"]["BatchRetryFailedRequest"];
export type BatchInfo = Omit<components["schemas"]["BatchInfo"], "directories" | "render_presets" | "items"> & {
  directories: Record<string, string>;
  render_presets?: Record<string, string>;
  items: Array<Omit<components["schemas"]["BatchItemInfo"], "versions"> & { versions: string[] }>;
};
export type BatchItemInfo = components["schemas"]["BatchItemInfo"];
export type BatchEvent = components["schemas"]["BatchEvent"];
export type MaintenanceStatus = components["schemas"]["MaintenanceStatus"];
export type MaintenanceQuiesceRequest = components["schemas"]["MaintenanceQuiesceRequest"];
export type MaintenanceQuiesceResult = components["schemas"]["MaintenanceQuiesceResult"];
export type MaintenanceResumeRequest = components["schemas"]["MaintenanceResumeRequest"];
export type OutputConflict = components["schemas"]["OutputConflict"];
export type VersionId = components["schemas"]["VersionId"];
export type AudioRoleMapping = components["schemas"]["AudioRoleMapping"];
export type ApplyAudioRoleMappingRequest = components["schemas"]["ApplyAudioRoleMappingRequest"];
export type ApplyAudioRoleMappingsRequest = components["schemas"]["ApplyAudioRoleMappingsRequest"];

export interface StructuredApiError {
  detail?: unknown;
  code?: string;
  preflight?: BatchPreflightResult;
  maintenance?: MaintenanceStatus;
}

export type ConsoleLogLevel = "info" | "success" | "warning" | "error";

export interface ConsoleLogEvent {
  id: string;
  timestamp: number;
  level: ConsoleLogLevel;
  message: string;
  context?: string;
  code?: string;
  hint?: string;
  technicalDetail?: string;
}

export interface ConsoleErrorCatalogEntry {
  code: string;
  meaning: string;
  action: string;
}

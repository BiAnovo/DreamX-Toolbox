export type ItemStatus = 'ok' | 'cf' | 'wn'

export type WorkbenchStage = 'pending' | 'processed'

export type ImportMode = 'flat' | 'recursive'

export type SegmentType = 'category' | 'desc' | 'num' | 'datetime'

export type ProcessedNamePartType = SegmentType | 'separator'

export interface SelectOption {
  label: string
  value: string | number
  disabled?: boolean
}

export interface WorkbenchItem {
  id: number
  l1: string
  l2: string
  l3: string
  desc: string
  descValues?: Record<string, string>
  num: string
  status: ItemStatus
  audioName: string
  ext: string
  durationSec: number
  sizeBytes: number
  workbenchStage: WorkbenchStage
  checkedPending: boolean
  checkedProcessed: boolean
  processedName: string
  processedMarkup: string
  processedGroupKey: string
  processedBaseStatus: ItemStatus
  processedSequence: number
  processedTouchedAt: number
  importedAt: string
  processedParts: ProcessedNamePart[]
  processedStatus: ItemStatus
  sourceRelativePath: string
  sourceHash: string
  sourcePath: string
  sourceDirPath: string
  targetDirPath: string
  targetFileName: string
  targetRelativePath: string
  outputPath: string
  executionStatus: 'idle' | 'running' | 'succeeded' | 'failed'
  executedAt: string
  executionBatchId: string
  executionError: string
  fileHandle: FileSystemFileHandle | File | null
  playable: boolean
}

export interface ProcessedNamePart {
  key: string
  segmentId?: string
  type: ProcessedNamePartType
  label: string
  value: string
  editValue?: string
  editable: boolean
}

export interface BatchMeta {
  batchName: string
  note: string
}

export interface ExportLogDraft {
  batchName: string
  note: string
}

export interface SegmentConfig {
  id: string
  type: SegmentType
  title: string
  assignMode: string
  assignValue: string
  connector: string
  connectorCustom: string
  wrap: string
  wrapCustom: string
  primaryDescription?: boolean
  numberFormat: string
  datetimeFormat: string
  datetimeFormatCustom: string
}

export interface RuleCalibrationEntry {
  id: string
  term: string
  segmentId: string
}

export interface SegmentTypeMeta {
  label: string
  defaultTitle: string
  defaultValue: string
}

export interface PresetEntry {
  id: number
  name: string
  snapshot: {
    name: string
    segments: SegmentConfig[]
    calibrations: RuleCalibrationEntry[]
  }
}

export interface ConsoleLogEntry {
  id: number
  timestamp: string
  level: 'info' | 'warn' | 'error' | 'success'
  action: string
  message: string
  code?: string
  payload: Record<string, unknown> | null
}

export interface ModalState {
  addSegment: boolean
  import: boolean
  execute: boolean
  consoleMenu: boolean
  errorCodes: boolean
  presetMenu: boolean
  calibration: boolean
  savePresetAs: boolean
  duplicateImport: boolean
  preserveStructure: boolean
  moveOriginalsToBackup: boolean
}

export interface WorkspaceSummary {
  pending: WorkbenchItem[]
  processed: WorkbenchItem[]
  checkedPending: WorkbenchItem[]
  processedConflict: number
  processedUnclassified: number
  processedOk: number
  totalDuration: number
  totalSize: number
}

export interface ExportBundle {
  createdAt: string
  batchId: string
  batchName: string
  note: string
  importMode: ImportMode
  rootName: string
  exportMode: 'local-service' | 'browser' | 'log-only'
  outputPath: string
  logFilenames: string[]
  executionSummary: {
    total: number
    succeeded: number
    failed: number
  }
  summary: {
    pendingCount: number
    processedCount: number
    checkedPendingCount: number
    conflictCount: number
    warningCount: number
    okCount: number
    totalDuration: string
    totalSize: string
  }
  logs: ConsoleLogEntry[]
  items: WorkbenchItem[]
}

export interface ImportedFileRecord {
  id: string
  sourcePath: string
  sourceRelativePath: string
  sourceHash: string
  sourceDirPath: string
  audioName: string
  ext: string
  sizeBytes: number
  modifiedAt: string
  importedAt: string
  playable: boolean
}

export interface DuplicateImportCandidate {
  id: string
  item: WorkbenchItem
  existingItems: WorkbenchItem[]
  action: 'keep' | 'skip'
}

export interface ExecutionPlanItem {
  itemId: number
  sourcePath: string
  targetFileName: string
  targetRelativePath: string
}

export interface ExecutionResultItem {
  itemId: number
  status: 'succeeded' | 'failed'
  outputPath: string
  error: RuntimeErrorPayload | null
}

export interface ExecutionRecord {
  ok: true
  executionId: string
  batchId: string
  status: 'succeeded' | 'failed'
  executedAt: string
  outputPath: string
  summary: {
    total: number
    succeeded: number
    failed: number
  }
  results: ExecutionResultItem[]
}

export interface RuntimeErrorPayload {
  code: string
  message: string
  details?: Record<string, unknown> | null
}

export interface StartupCheckItem {
  key: 'rules' | 'presets' | 'runtime'
  label: string
  status: 'idle' | 'running' | 'success' | 'error'
  detail: string
}

import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

import {
  addConsoleLog,
  applyWrapChoice,
  batchMetaSeed,
  buildExportBundle,
  bundleToMarkdown,
  computeBatchSummary,
  createBatchId,
  createImportedItems,
  createInitialPresets,
  defaultSegments,
  exportLogDraftSeed,
  formatBytes,
  formatDateTime,
  formatDuration,
  getSegmentDatetimeFormat,
  getImportModeLabel,
  getSummaryFilterLabel,
  hasUnsafeConnectorChars,
  DEFAULT_DATETIME_FORMAT,
  recomputeProcessedTargetsAndStatuses,
  resolveSegmentDatetimeValue,
  resolveOriginalNameField,
  sanitizeConnectorInput,
  sanitizeDatetimeFormat,
  sanitizeFilePart,
  segmentTypeConfig,
  updateProcessedItemEditableDescription,
} from '../services/workspacePrototype'
import {
  checkRuntimeHealth,
  executeCopyPlan,
  fetchAudioBlob,
  fetchTranscodedAudioBlob,
  pickImportDirectory,
  pickOutputDirectory,
  scanImportDirectory,
  transcodeAudioFile,
} from '../services/localRuntime'
import type {
  BatchMeta,
  ConsoleLogEntry,
  DuplicateImportCandidate,
  ExportBundle,
  ExportLogDraft,
  ExecutionPlanItem,
  ImportMode,
  ModalState,
  PresetEntry,
  RuleCalibrationEntry,
  RuntimeErrorPayload,
  ImportedFileRecord,
  ProcessedNamePart,
  SegmentConfig,
  SegmentType,
  StartupCheckItem,
  WorkbenchItem,
} from '../types/workspace'

const RULE_STORAGE_KEY = 'workbench.ruleState.v2'
const AUDIO_EXTENSIONS = ['wav', 'mp3', 'ogg', 'flac', 'aif', 'aiff', 'm4a', 'aac'] as const
const AUDIO_EXTENSION_SET = new Set<string>(AUDIO_EXTENSIONS)
const TRANSCODE_FIRST_EXTENSIONS = new Set(['aif', 'aiff'])
const MAX_BROWSER_HASH_BYTES = 256 * 1024 * 1024

interface BrowserDirectoryPickerOptions {
  id?: string
  mode?: 'read' | 'readwrite'
}

interface BrowserDirectoryHandle {
  name: string
  entries?: () => AsyncIterable<[string, BrowserFileSystemHandle]>
  getDirectoryHandle(name: string, options?: { create?: boolean }): Promise<BrowserDirectoryHandle>
  getFileHandle(name: string, options?: { create?: boolean }): Promise<BrowserFileHandle>
  removeEntry?: (name: string, options?: { recursive?: boolean }) => Promise<void>
}

interface BrowserFileHandle {
  name: string
  kind: 'file'
  getFile(): Promise<File>
  createWritable(): Promise<FileSystemWritableFileStream>
}

interface BrowserFileSystemHandle {
  name: string
  kind: 'file' | 'directory'
}

interface BrowserBackupSource {
  rootHandle: BrowserDirectoryHandle
  rootName: string
  sourceParentHandle: BrowserDirectoryHandle
  fileName: string
  relativePath: string
}

type ImportFile = File & {
  webkitRelativePath?: string
  __workbenchBackupSource?: BrowserBackupSource
}

type BrowserWindowWithDirectoryPicker = Window & {
  showDirectoryPicker?: (options?: BrowserDirectoryPickerOptions) => Promise<BrowserDirectoryHandle>
}

function normalizeTargetRelativePath(value: string) {
  return value.replace(/\\/g, '/').replace(/^\/+/, '')
}

function toHex(buffer: ArrayBuffer) {
  return Array.from(new Uint8Array(buffer))
    .map((byte) => byte.toString(16).padStart(2, '0'))
    .join('')
}

async function getBrowserDirectoryHandle(root: BrowserDirectoryHandle, parts: string[]) {
  let current = root
  for (const part of parts) {
    if (!part) continue
    current = await current.getDirectoryHandle(part, { create: true })
  }
  return current
}

function attachImportMetadata(file: File, relativePath: string, backupSource?: BrowserBackupSource) {
  const nextFile = file as ImportFile
  try {
    Object.defineProperty(nextFile, 'webkitRelativePath', {
      value: relativePath,
      configurable: true,
    })
  } catch {
    // Browser File objects can reject property definition; the fallback importer still handles file.name.
  }
  if (backupSource) {
    Object.defineProperty(nextFile, '__workbenchBackupSource', {
      value: backupSource,
      configurable: true,
    })
  }
  return nextFile
}

function isBrowserFileHandle(handle: BrowserFileSystemHandle): handle is BrowserFileHandle {
  return handle.kind === 'file'
}

function getFileExtension(fileName: string) {
  const dotIndex = fileName.lastIndexOf('.')
  return dotIndex >= 0 ? fileName.slice(dotIndex + 1).toLowerCase() : ''
}

function isSupportedAudioFile(file: File) {
  return AUDIO_EXTENSION_SET.has(getFileExtension(file.name))
}

function getImportRootName(file: File) {
  const path = ((file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name).replace(/\\/g, '/')
  return path.split('/')[0] || '导入项目'
}

export const useWorkspaceStore = defineStore('audioWorkspace', () => {
  const appTitle = ref('批量命名工作台')
  const items = ref<WorkbenchItem[]>([])
  const segments = ref<SegmentConfig[]>([])
  const batchMeta = ref<BatchMeta>({ ...batchMetaSeed })
  const exportLogDraft = ref<ExportLogDraft>({ ...exportLogDraftSeed })
  const presets = ref<PresetEntry[]>([])
  const ruleCalibrations = ref<RuleCalibrationEntry[]>([])
  const calibrationDrafts = ref<RuleCalibrationEntry[]>([])
  const calibrationValidationMessage = ref('')
  const activePresetId = ref<number | null>(null)
  const nextPresetId = ref(4)
  const nextSegmentLinkId = ref(4)
  const nextCalibrationId = ref(1)
  const activeSummaryFilter = ref<string | null>(null)
  const consoleLogs = ref<ConsoleLogEntry[]>([])
  const nextConsoleLogId = ref(1)
  const currentImportMode = ref<ImportMode>('flat')
  const currentRootName = ref('未导入项目')
  const currentBatchId = ref(createBatchId())
  const runtimeConnected = ref(true)
  const lastOutputPath = ref('')
  const lastExportBundle = ref<ExportBundle | null>(null)
  const livePreviewItemId = ref<number | null>(null)
  const presetNameDraft = ref('')
  const duplicateImportCandidates = ref<DuplicateImportCandidate[]>([])
  const duplicateImportScope = ref<ImportMode>('recursive')
  const duplicateImportRootName = ref('导入项目')
  const startupChecks = ref<StartupCheckItem[]>([])
  const startupReady = ref(false)
  const playingPendingId = ref<number | null>(null)
  const playingProcessedId = ref<number | null>(null)
  const playingProgress = ref(0)
  const isExporting = ref(false)
  const isImporting = ref(false)
  const exportProgressPercent = ref(0)
  const exportProgressLabel = ref('')
  const importProgressPercent = ref(0)
  const importProgressLabel = ref('')
  const exportOutputPath = ref('')
  const lastExportLogFilenames = ref<string[]>([])
  const audioPlayer = typeof Audio !== 'undefined' ? new Audio() : null
  let activeAudioObjectUrl: string | null = null
  const modalState = ref<ModalState>({
    addSegment: false,
    import: false,
    execute: false,
    consoleMenu: false,
    errorCodes: false,
    presetMenu: false,
    calibration: false,
    savePresetAs: false,
    duplicateImport: false,
    preserveStructure: true,
    moveOriginalsToBackup: false,
  })

  const summary = computed(() => computeBatchSummary(items.value))
  const isBusy = computed(() => isExporting.value || isImporting.value)
  const pendingItems = computed(() => items.value.filter((item) => item.workbenchStage === 'pending'))
  const processedItems = computed(() =>
    items.value
      .filter((item) => item.workbenchStage === 'processed')
      .sort((a, b) => {
        const groupDelta = (a.processedGroupKey || '').localeCompare(b.processedGroupKey || '', 'zh-CN')
        if (groupDelta !== 0) return groupDelta
        const sequenceDelta = (a.processedSequence || 0) - (b.processedSequence || 0)
        if (sequenceDelta !== 0) return sequenceDelta
        return (a.processedTouchedAt || 0) - (b.processedTouchedAt || 0)
      }),
  )
  const visiblePendingItems = computed(() =>
    pendingItems.value.filter((item) => matchesSummaryFilter(item, 'pending')),
  )
  const visibleProcessedItems = computed(() => processedItems.value)
  const checkedPendingItems = computed(() => pendingItems.value.filter((item) => item.checkedPending))
  const checkedProcessedItems = computed(() => processedItems.value.filter((item) => item.checkedProcessed))
  const activePreset = computed(() => presets.value.find((entry) => entry.id === activePresetId.value) ?? null)
  const activePresetDirty = computed(() => {
    if (!activePreset.value) return false
    return (
      activePreset.value.name !== (activePreset.value.snapshot.name || '') ||
      JSON.stringify(activePreset.value.snapshot.segments) !== JSON.stringify(getSegmentsSnapshot()) ||
      JSON.stringify(activePreset.value.snapshot.calibrations ?? []) !== JSON.stringify(getCalibrationSnapshot())
    )
  })
  const usesPerItemDescription = computed(() =>
    segments.value.some((segment) => segment.type === 'desc' && segment.assignMode === '各自描述'),
  )
  const complianceRate = computed(() =>
    summary.value.processed.length
      ? `${Math.round((summary.value.processedOk / summary.value.processed.length) * 100)}%`
      : '--',
  )
  const presetSelectOptions = computed(() =>
    presets.value.map((preset) => ({
      ...preset,
      displayName:
        preset.id === activePresetId.value && activePresetDirty.value ? `${preset.name} *` : preset.name,
    })),
  )
  const presetStatusText = computed(() => {
    if (!activePreset.value) return ''
    return activePresetDirty.value
      ? `当前配置已修改，尚未保存到“${activePreset.value.name}”。`
      : `当前预设“${activePreset.value.name}”已保存。`
  })
  const canResetActivePreset = computed(() => Boolean(activePreset.value) && activePresetDirty.value)
  const selectedPreviewItem = computed(() => {
    if (livePreviewItemId.value === null) return null
    const item = items.value.find((entry) => entry.id === livePreviewItemId.value)
    if (!item) return null
    const selected = item.workbenchStage === 'pending' ? item.checkedPending : item.checkedProcessed
    return selected ? item : null
  })
  const previewNameParts = computed(() => {
    const sample = selectedPreviewItem.value
    return sample ? buildLivePreviewParts(sample) : buildRuleNamePreviewParts()
  })

  function normalizeSegmentConfig(segment: SegmentConfig): SegmentConfig {
    const type = segment.type ?? 'desc'
    return {
      ...segment,
      type,
      title: segment.title || segmentTypeConfig[type]?.defaultTitle || '命名单元',
      assignMode:
        segment.assignMode ||
        (type === 'category' ? '统一填写' : type === 'desc' ? '各自描述' : type === 'num' ? '起始编号' : '导入时间'),
      assignValue: segment.assignValue || (type === 'num' ? '01' : segmentTypeConfig[type]?.defaultValue || ''),
      connector: segment.connector || (type === 'desc' ? '无' : '_'),
      connectorCustom: segment.connectorCustom || '',
      wrap: segment.wrap || (type === 'desc' ? '[]' : '无'),
      wrapCustom: segment.wrapCustom || '',
      primaryDescription: segment.primaryDescription,
      numberFormat: segment.numberFormat || '两位 01',
      datetimeFormat: segment.datetimeFormat || DEFAULT_DATETIME_FORMAT,
      datetimeFormatCustom: segment.datetimeFormatCustom || '',
    }
  }

  function normalizeWorkbenchItem(item: WorkbenchItem): WorkbenchItem {
    return {
      ...item,
      importedAt: item.importedAt || new Date().toISOString(),
    }
  }

  function matchesSummaryFilter(item: WorkbenchItem, stage: 'pending' | 'processed') {
    const filter = activeSummaryFilter.value
    if (!filter) return true
    if (filter === 'pending') return stage === 'pending'
    if (filter === 'selected') return stage === 'pending' && item.checkedPending
    if (filter === 'processed') return stage === 'processed'
    if (filter === 'cf') return stage === 'processed' && item.processedStatus === 'cf'
    if (filter === 'wn') return stage === 'processed' && item.processedStatus === 'wn'
    if (filter === 'ok') return stage === 'processed' && item.processedStatus === 'ok'
    return true
  }

  function getSegmentsSnapshot() {
    return segments.value.map((segment) => ({ ...segment }))
  }

  function getCalibrationSnapshot() {
    const knownSegmentIds = new Set(segments.value.filter((segment) => segment.type !== 'datetime').map((segment) => segment.id))
    return ruleCalibrations.value
      .map((entry) => ({
        id: entry.id,
        term: entry.term.trim(),
        segmentId: entry.segmentId,
      }))
      .filter((entry) => entry.term && knownSegmentIds.has(entry.segmentId))
  }

  function persistRuleState() {
    if (typeof localStorage === 'undefined') return
    const payload = {
      segments: getSegmentsSnapshot(),
      calibrations: getCalibrationSnapshot(),
      presets: presets.value,
      activePresetId: activePresetId.value,
      nextPresetId: nextPresetId.value,
      nextSegmentLinkId: nextSegmentLinkId.value,
      nextCalibrationId: nextCalibrationId.value,
    }
    localStorage.setItem(RULE_STORAGE_KEY, JSON.stringify(payload))
  }

  function restoreRuleState() {
    if (typeof localStorage === 'undefined') return false
    const raw = localStorage.getItem(RULE_STORAGE_KEY)
    if (!raw) return false

    try {
      const parsed = JSON.parse(raw) as {
        segments?: SegmentConfig[]
        calibrations?: RuleCalibrationEntry[]
        presets?: PresetEntry[]
        activePresetId?: number | null
        nextPresetId?: number
        nextSegmentLinkId?: number
        nextCalibrationId?: number
      }

      if (parsed.segments?.length) {
        segments.value = parsed.segments.map((segment) => normalizeSegmentConfig(segment))
      }
      if (parsed.calibrations?.length) {
        ruleCalibrations.value = parsed.calibrations.map((entry) => ({ ...entry }))
      }
      if (parsed.presets?.length) {
        presets.value = parsed.presets.map((preset) => ({
          ...preset,
          snapshot: {
            name: preset.snapshot.name ?? preset.name,
            segments: preset.snapshot.segments.map((segment) => normalizeSegmentConfig(segment)),
            calibrations: (preset.snapshot.calibrations ?? []).map((entry) => ({ ...entry })),
          },
        }))
      }
      activePresetId.value = parsed.activePresetId ?? presets.value[0]?.id ?? null
      nextPresetId.value = parsed.nextPresetId ?? presets.value.length + 1
      nextSegmentLinkId.value = parsed.nextSegmentLinkId ?? segments.value.length
      nextCalibrationId.value = Math.max(parsed.nextCalibrationId ?? 1, getNextCalibrationId())
      normalizeSegments()
      return true
    } catch {
      localStorage.removeItem(RULE_STORAGE_KEY)
      return false
    }
  }

  function appendConsoleLog(
    level: ConsoleLogEntry['level'],
    action: string,
    message: string,
    payload: Record<string, unknown> | null = null,
    code?: string,
  ) {
    consoleLogs.value = addConsoleLog(
      consoleLogs.value,
      nextConsoleLogId.value,
      level,
      action,
      message,
      payload,
      code,
    )
    nextConsoleLogId.value += 1
  }

  function getNextItemId() {
    return items.value.reduce((maxId, item) => Math.max(maxId, item.id), 0) + 1
  }

  function getNextCalibrationId() {
    const ids = [
      ...ruleCalibrations.value.map((entry) => Number(entry.id.replace(/^cal-/, ''))),
      ...presets.value.flatMap((preset) =>
        (preset.snapshot.calibrations ?? []).map((entry) => Number(entry.id.replace(/^cal-/, ''))),
      ),
    ].filter((id) => Number.isFinite(id))

    return ids.length ? Math.max(...ids) + 1 : 1
  }

  async function hashFile(file: File) {
    if (!globalThis.crypto?.subtle) {
      throw new Error('当前浏览器不支持 SHA-256 指纹计算。')
    }
    return toHex(await globalThis.crypto.subtle.digest('SHA-256', await file.arrayBuffer()))
  }

  function appendImportedItems(importedItems: WorkbenchItem[], scope: ImportMode, rootName: string) {
    if (!importedItems.length) return
    items.value = [...items.value, ...importedItems.map((item) => normalizeWorkbenchItem(item))]
    currentImportMode.value = scope
    currentRootName.value = rootName
    if (!items.value.length || !currentBatchId.value) {
      currentBatchId.value = createBatchId()
    }
    batchMeta.value = {
      batchName: `${rootName} 执行批次`,
      note: `已追加导入 ${importedItems.length} 个文件，模式：${getImportModeLabel(scope)}。`,
    }
    exportLogDraft.value = {
      batchName: batchMeta.value.batchName,
      note: batchMeta.value.note,
    }
    activeSummaryFilter.value = null
    recomputeAll()
  }

  function getRuntimeError(error: unknown) {
    if (error && typeof error === 'object' && 'runtimeError' in error) {
      return (error as Error & { runtimeError?: RuntimeErrorPayload }).runtimeError ?? null
    }
    return null
  }

  function resetExecutionState(item: WorkbenchItem) {
    item.executionStatus = 'idle'
    item.executedAt = ''
    item.executionBatchId = ''
    item.outputPath = ''
    item.executionError = ''
  }

  function clearPlayingState() {
    playingPendingId.value = null
    playingProcessedId.value = null
    playingProgress.value = 0
  }

  function revokeActiveAudioObjectUrl() {
    if (!activeAudioObjectUrl) return
    URL.revokeObjectURL(activeAudioObjectUrl)
    activeAudioObjectUrl = null
  }

  function getAudioErrorCode(error: unknown, fallbackCode = 'PLAY_BROWSER_UNSUPPORTED_SOURCE') {
    const runtimeError = getRuntimeError(error)
    if (runtimeError?.code) return runtimeError.code
    if (error instanceof DOMException && error.name === 'NotSupportedError') return 'PLAY_BROWSER_UNSUPPORTED_SOURCE'
    if (
      typeof MediaError !== 'undefined' &&
      audioPlayer?.error?.code === MediaError.MEDIA_ERR_SRC_NOT_SUPPORTED
    ) {
      return 'PLAY_BROWSER_UNSUPPORTED_SOURCE'
    }
    return fallbackCode
  }

  function isUnsupportedAudioSourceError(error: unknown) {
    return getAudioErrorCode(error) === 'PLAY_BROWSER_UNSUPPORTED_SOURCE'
  }

  async function getDirectAudioBlob(item: WorkbenchItem, browserFile: File | null) {
    if (browserFile) return browserFile
    if (item.sourcePath) return fetchAudioBlob(item.sourcePath)
    const error = new Error('当前素材缺少可用的音频源，无法试听。')
    ;(error as Error & { runtimeError?: RuntimeErrorPayload }).runtimeError = {
      code: 'PLAY_SOURCE_MISSING',
      message: error.message,
    }
    throw error
  }

  async function getTranscodedAudioBlob(item: WorkbenchItem, browserFile: File | null) {
    if (browserFile) return transcodeAudioFile(browserFile, item.ext)
    if (item.sourcePath) return fetchTranscodedAudioBlob(item.sourcePath)
    const error = new Error('当前素材缺少可用的音频源，无法试听。')
    ;(error as Error & { runtimeError?: RuntimeErrorPayload }).runtimeError = {
      code: 'PLAY_SOURCE_MISSING',
      message: error.message,
    }
    throw error
  }

  async function playBlob(blob: Blob, stage: 'pending' | 'processed', id: number) {
    if (!audioPlayer) return
    revokeActiveAudioObjectUrl()
    activeAudioObjectUrl = URL.createObjectURL(blob)
    audioPlayer.src = activeAudioObjectUrl
    audioPlayer.currentTime = 0
    clearPlayingState()
    if (stage === 'pending') {
      playingPendingId.value = id
    } else {
      playingProcessedId.value = id
    }
    await audioPlayer.play()
  }

  function initializeWorkspace() {
    items.value = []
    segments.value = defaultSegments.map((segment) => normalizeSegmentConfig(segment))
    ruleCalibrations.value = []
    calibrationDrafts.value = []
    presets.value = createInitialPresets()
    activePresetId.value = presets.value[0]?.id ?? null
    nextPresetId.value = presets.value.length + 1
    nextSegmentLinkId.value = segments.value.length
    nextCalibrationId.value = 1
    restoreRuleState()
    currentImportMode.value = 'flat'
    currentRootName.value = '演示批次'
    currentBatchId.value = createBatchId()
    batchMeta.value = { ...batchMetaSeed }
    exportLogDraft.value = { ...exportLogDraftSeed }
    activeSummaryFilter.value = null
    clearPlayingState()
    consoleLogs.value = []
    nextConsoleLogId.value = 1
    runtimeConnected.value = true
    startupReady.value = false
    startupChecks.value = [
      { key: 'rules', label: '规则引擎', status: 'idle', detail: '等待检查' },
      { key: 'presets', label: '预设加载', status: 'idle', detail: '等待检查' },
      { key: 'runtime', label: '试听服务', status: 'idle', detail: '等待检查' },
    ]
    lastOutputPath.value = ''
    lastExportBundle.value = null
    livePreviewItemId.value = null
    duplicateImportCandidates.value = []
    duplicateImportScope.value = 'recursive'
    duplicateImportRootName.value = '导入项目'
    modalState.value.duplicateImport = false
    modalState.value.errorCodes = false
    modalState.value.calibration = false
    modalState.value.moveOriginalsToBackup = false
    appendConsoleLog('info', 'INIT', '已初始化工作台，并恢复本地规则配置。')
    recomputeAll()
    persistRuleState()
  }

  function updateStartupCheck(
    key: StartupCheckItem['key'],
    patch: Partial<Pick<StartupCheckItem, 'status' | 'detail'>>,
  ) {
    const target = startupChecks.value.find((item) => item.key === key)
    if (!target) return
    Object.assign(target, patch)
  }

  async function runStartupChecks() {
    startupReady.value = false
    appendConsoleLog('info', 'BOOT', '开始初始化自检。')

    updateStartupCheck('rules', { status: 'running', detail: '正在校验命名规则…' })
    normalizeSegments()
    recomputeAll()
    updateStartupCheck('rules', {
      status: segments.value.length ? 'success' : 'error',
      detail: segments.value.length ? `已载入 ${segments.value.length} 个命名片段` : '未发现可用命名规则',
    })
    appendConsoleLog(
      segments.value.length ? 'success' : 'error',
      'BOOT',
      segments.value.length ? `规则引擎正常：已载入 ${segments.value.length} 个命名片段。` : '规则引擎异常：未发现可用命名规则。',
    )

    updateStartupCheck('presets', { status: 'running', detail: '正在校验预设…' })
    updateStartupCheck('presets', {
      status: presets.value.length ? 'success' : 'error',
      detail: presets.value.length ? `已载入 ${presets.value.length} 组预设` : '预设加载失败',
    })
    appendConsoleLog(
      presets.value.length ? 'success' : 'error',
      'BOOT',
      presets.value.length ? `预设加载正常：已载入 ${presets.value.length} 组预设。` : '预设加载异常：没有可用预设。',
    )

    updateStartupCheck('runtime', { status: 'running', detail: '正在检查试听服务…' })
    try {
      await checkRuntimeHealth()
      runtimeConnected.value = true
      updateStartupCheck('runtime', {
        status: 'success',
        detail: '试听服务已连接',
      })
      appendConsoleLog('success', 'BOOT', window.workbenchDesktop ? '试听服务正常：桌面运行时已连接。' : '试听服务正常：本地运行时已连接。')
    } catch (error) {
      runtimeConnected.value = false
      const runtimeDetail = error instanceof Error ? error.message : '试听服务不可用'
      updateStartupCheck('runtime', {
        status: 'success',
        detail: `试听不可用，不影响导入导出：${runtimeDetail}`,
      })
      appendConsoleLog('warn', 'BOOT', `试听服务不可用，不影响导入导出：${runtimeDetail}`, null, 'SYSTEM_RUNTIME_UNAVAILABLE')
    }

    startupReady.value = startupChecks.value.every((item) => item.status === 'success')
    appendConsoleLog(
      startupReady.value ? 'success' : 'warn',
      'BOOT',
      startupReady.value ? '初始化自检已通过。' : '初始化自检完成，但仍有项目需要处理。',
    )
  }

  function recomputeAll() {
    recomputeProcessedTargetsAndStatuses(
      items.value,
      segments.value,
      modalState.value.preserveStructure,
      ruleCalibrations.value,
    )
  }

  function toggleStageSelection(stage: 'pending' | 'processed', id: number) {
    if (isBusy.value) return
    const item = items.value.find((entry) => entry.id === id)
    if (!item) return
    if (stage === 'pending') item.checkedPending = !item.checkedPending
    else item.checkedProcessed = !item.checkedProcessed
    const selected = stage === 'pending' ? item.checkedPending : item.checkedProcessed
    livePreviewItemId.value = selected ? item.id : livePreviewItemId.value === item.id ? null : livePreviewItemId.value
  }

  function toggleAllInStage(stage: 'pending' | 'processed') {
    if (isExporting.value) return
    const stageItems = stage === 'pending' ? visiblePendingItems.value : visibleProcessedItems.value
    const prop = stage === 'pending' ? 'checkedPending' : 'checkedProcessed'
    const allChecked = stageItems.length > 0 && stageItems.every((item) => item[prop])
    stageItems.forEach((item) => {
      item[prop] = !allChecked
    })
  }

  async function togglePlay(stage: 'pending' | 'processed', id: number) {
    if (isExporting.value) return
    const item = items.value.find((entry) => entry.id === id)
    if (!item || !item.playable) return

    const activeId = stage === 'pending' ? playingPendingId.value : playingProcessedId.value
    if (activeId === id) {
      audioPlayer?.pause()
      if (audioPlayer) {
        audioPlayer.currentTime = 0
      }
      revokeActiveAudioObjectUrl()
      clearPlayingState()
      return
    }

    const browserFile =
      item.fileHandle instanceof File
        ? await getExecutionSourceFile(item).catch(() => item.fileHandle as File)
        : null
    const hasBrowserFile = Boolean(browserFile)
    const hasLocalPath = Boolean(item.sourcePath)
    if (!hasBrowserFile && !hasLocalPath) {
      appendConsoleLog('warn', 'PLAY', '当前素材缺少可用的音频源，无法试听。', null, 'PLAY_SOURCE_MISSING')
      return
    }

    if (!audioPlayer) {
      appendConsoleLog('error', 'PLAY', '当前环境不支持 HTML 音频播放。', null, 'PLAY_BROWSER_AUDIO_UNAVAILABLE')
      return
    }

    try {
      audioPlayer.pause()
      revokeActiveAudioObjectUrl()
      const shouldTranscodeFirst = TRANSCODE_FIRST_EXTENSIONS.has(item.ext.toLowerCase())
      if (shouldTranscodeFirst) {
        await playBlob(await getTranscodedAudioBlob(item, browserFile), stage, id)
      } else {
        try {
          await playBlob(await getDirectAudioBlob(item, browserFile), stage, id)
        } catch (error) {
          if (!isUnsupportedAudioSourceError(error)) throw error
          appendConsoleLog('warn', 'PLAY', '浏览器无法直接解码当前音频，正在尝试转 WAV 试听。', {
            sourcePath: item.sourcePath,
            sourceName: `${item.audioName}.${item.ext}`,
          }, 'PLAY_BROWSER_UNSUPPORTED_SOURCE')
          await playBlob(await getTranscodedAudioBlob(item, browserFile), stage, id)
        }
      }
      runtimeConnected.value = true
    } catch (error) {
      clearPlayingState()
      const runtimeError = getRuntimeError(error)
      const code = getAudioErrorCode(error, runtimeError?.code || 'PLAY_BROWSER_UNSUPPORTED_SOURCE')
      appendConsoleLog('error', 'PLAY', runtimeError?.message || (error instanceof Error ? error.message : '试听失败。'), {
        sourcePath: item.sourcePath,
        sourceName: `${item.audioName}.${item.ext}`,
      }, code)
    }
  }

  function refreshPreview() {
    recomputeAll()
  }

  function normalizeSegmentConnector(segment: SegmentConfig, isLastSegment: boolean) {
    if (isLastSegment) {
      segment.connector = '无'
      segment.connectorCustom = ''
      return
    }
    if (segment.connector === '自定义') {
      segment.connectorCustom = sanitizeConnectorInput(segment.connectorCustom)
      return
    }
    segment.connectorCustom = ''
  }

  function normalizeSegments() {
    segments.value.forEach((segment, index) => {
      normalizeSegmentConnector(segment, index === segments.value.length - 1)
    })
    const descSegments = segments.value.filter((segment) => segment.type === 'desc')
    const explicitPrimary = descSegments.find((segment) => segment.primaryDescription)
    descSegments.forEach((segment, index) => {
      segment.primaryDescription = explicitPrimary ? segment.id === explicitPrimary.id : index === 0
    })
    segments.value.forEach((segment) => {
      if (segment.type !== 'desc') {
        segment.primaryDescription = undefined
      }
    })
  }

  function getPrimaryDescriptionSegmentId() {
    return (
      segments.value.find((segment) => segment.type === 'desc' && segment.primaryDescription)?.id
      ?? segments.value.find((segment) => segment.type === 'desc')?.id
      ?? ''
    )
  }

  function isPrimaryDescriptionSegmentId(segmentId: string) {
    return Boolean(segmentId) && segmentId === getPrimaryDescriptionSegmentId()
  }

  function applySelectedPending() {
    if (isExporting.value) return
    const checked = checkedPendingItems.value
    if (!checked.length) return
    const checkedIds = new Set(checked.map((item) => item.id))
    const playingItemIds = new Set<number>()
    if (playingPendingId.value !== null) {
      playingItemIds.add(playingPendingId.value)
    }
    const touchedBase = Date.now()

    checked.forEach((item, index) => {
      item.workbenchStage = 'processed'
      item.checkedPending = false
      item.checkedProcessed = false
      item.processedTouchedAt = item.processedTouchedAt || touchedBase + index
      resetExecutionState(item)
    })
    if (playingPendingId.value !== null && checkedIds.has(playingPendingId.value)) {
      playingItemIds.add(playingPendingId.value)
      playingPendingId.value = null
    }
    if (playingItemIds.size) {
      const migratedPlayingId = checked.find((item) => playingItemIds.has(item.id))?.id ?? null
      playingProcessedId.value = migratedPlayingId
    }
    if (livePreviewItemId.value !== null && checkedIds.has(livePreviewItemId.value)) {
      livePreviewItemId.value = null
    }

    recomputeAll()
    appendConsoleLog('info', 'APPLY', `已应用 ${checked.length} 条待处理项到右侧结果池。`, {
      count: checked.length,
    })
  }

  function clearPendingItems() {
    if (isExporting.value) return
    const pending = pendingItems.value
    if (!pending.length) return

    const pendingIds = new Set(pending.map((item) => item.id))
    items.value = items.value.filter((item) => item.workbenchStage !== 'pending')
    if (playingPendingId.value !== null && pendingIds.has(playingPendingId.value)) {
      audioPlayer?.pause()
      revokeActiveAudioObjectUrl()
      clearPlayingState()
    }
    if (livePreviewItemId.value !== null && pendingIds.has(livePreviewItemId.value)) {
      livePreviewItemId.value = null
    }
    if (activeSummaryFilter.value === 'pending' || activeSummaryFilter.value === 'selected') {
      activeSummaryFilter.value = null
    }

    recomputeAll()
    appendConsoleLog('warn', 'CLEAR', `已清空 ${pending.length} 条待处理项。`, {
      count: pending.length,
    })
  }

  function returnSelectedProcessed() {
    if (isExporting.value) return
    const checked = checkedProcessedItems.value
    if (!checked.length) return
    const checkedIds = new Set(checked.map((item) => item.id))
    const playingItemIds = new Set<number>()
    if (playingProcessedId.value !== null) {
      playingItemIds.add(playingProcessedId.value)
    }

    checked.forEach((item) => {
      item.workbenchStage = 'pending'
      item.checkedPending = false
      item.checkedProcessed = false
      item.processedName = ''
      item.processedMarkup = ''
      item.processedGroupKey = ''
      item.processedBaseStatus = item.status
      item.processedSequence = 0
      item.processedTouchedAt = 0
      item.processedParts = []
      item.targetDirPath = item.sourceDirPath || ''
      item.targetFileName = ''
      item.targetRelativePath = ''
      resetExecutionState(item)
    })
    if (playingProcessedId.value !== null && checkedIds.has(playingProcessedId.value)) {
      playingItemIds.add(playingProcessedId.value)
      playingProcessedId.value = null
    }
    if (playingItemIds.size) {
      const migratedPlayingId = checked.find((item) => playingItemIds.has(item.id))?.id ?? null
      playingPendingId.value = migratedPlayingId
    }
    if (livePreviewItemId.value !== null && checkedIds.has(livePreviewItemId.value)) {
      livePreviewItemId.value = null
    }

    recomputeAll()
    appendConsoleLog('info', 'RETURN', `已退回 ${checked.length} 条已处理项到左侧待处理池。`, {
      count: checked.length,
    })
  }

  function addSegment(type: SegmentType) {
    if (isExporting.value) return
    nextSegmentLinkId.value += 1
    const count = segments.value.filter((segment) => segment.type === type).length + 1
    const title =
      type === 'category'
        ? `${segmentTypeConfig[type].defaultTitle}${count}`
        : count === 1
          ? segmentTypeConfig[type].defaultTitle
          : `${segmentTypeConfig[type].defaultTitle}${count}`
    segments.value.push({
      id: String(nextSegmentLinkId.value),
      type,
      title,
      assignMode: type === 'category' ? '统一填写' : type === 'desc' ? '各自描述' : type === 'num' ? '起始编号' : '导入时间',
      assignValue: type === 'num' ? '01' : segmentTypeConfig[type].defaultValue,
      connector: '_',
      connectorCustom: '',
      wrap: type === 'desc' ? '[]' : '无',
      wrapCustom: '',
      primaryDescription: type === 'desc' && !segments.value.some((segment) => segment.type === 'desc'),
      numberFormat: '两位 01',
      datetimeFormat: DEFAULT_DATETIME_FORMAT,
      datetimeFormatCustom: '',
    })
    normalizeSegments()
    modalState.value.addSegment = false
    recomputeAll()
    persistRuleState()
  }

  function removeSegment(segmentId: string) {
    if (isExporting.value) return
    segments.value = segments.value.filter((segment) => segment.id !== segmentId)
    normalizeSegments()
    recomputeAll()
    persistRuleState()
  }

  function reorderSegments(from: number, to: number) {
    if (isExporting.value) return
    const nextSegments = [...segments.value]
    const [moved] = nextSegments.splice(from, 1)
    if (!moved) return
    nextSegments.splice(to, 0, moved)
    segments.value = nextSegments
    normalizeSegments()
    recomputeAll()
    persistRuleState()
  }

  function commitSegmentTitleEdit(segmentId: string, title: string) {
    if (isExporting.value) return
    const segment = segments.value.find((entry) => entry.id === segmentId)
    if (!segment) return
    segment.title = title.trim() || segment.title
    recomputeAll()
    persistRuleState()
  }

  function updateSegmentField(segmentId: string, patch: Partial<SegmentConfig>) {
    if (isExporting.value) return
    const segment = segments.value.find((entry) => entry.id === segmentId)
    if (!segment) return
    const nextPatch = { ...patch }
    if (typeof nextPatch.datetimeFormatCustom === 'string') {
      nextPatch.datetimeFormatCustom = sanitizeDatetimeFormat(nextPatch.datetimeFormatCustom)
    }
    if (nextPatch.datetimeFormat && nextPatch.datetimeFormat !== '自定义') {
      nextPatch.datetimeFormatCustom = ''
    }
    Object.assign(segment, nextPatch)
    normalizeSegments()
    recomputeAll()
    persistRuleState()
  }

  function setPrimaryDescriptionSegment(segmentId: string) {
    if (isExporting.value) return
    const target = segments.value.find((entry) => entry.id === segmentId)
    if (!target || target.type !== 'desc') return
    segments.value.forEach((entry) => {
      if (entry.type === 'desc') {
        entry.primaryDescription = entry.id === segmentId
      }
    })
    normalizeSegments()
    recomputeAll()
    persistRuleState()
  }

  function updateItemDescription(itemId: number, segmentId: string, nextValue: string) {
    if (isExporting.value) return
    const item = items.value.find((entry) => entry.id === itemId)
    if (!item) return
    if (segmentId) {
      if (!item.descValues) item.descValues = {}
      item.descValues[segmentId] = nextValue
    }
    if (!segmentId || isPrimaryDescriptionSegmentId(segmentId)) {
      item.desc = nextValue
    }
    if (item.workbenchStage === 'pending') {
      item.checkedPending = true
    }
    resetExecutionState(item)
    recomputeAll()
  }

  function updateProcessedDescription(itemId: number, segmentId: string, nextValue: string) {
    if (isExporting.value) return
    const item = items.value.find((entry) => entry.id === itemId)
    if (!item || item.workbenchStage !== 'processed') return
    if (segmentId) {
      if (!item.descValues) item.descValues = {}
      item.descValues[segmentId] = nextValue
    }
    if (!segmentId || isPrimaryDescriptionSegmentId(segmentId)) {
      item.desc = nextValue
    }
    item.processedTouchedAt = Date.now()
    updateProcessedItemEditableDescription(item, segmentId, nextValue, segments.value)
    resetExecutionState(item)
    recomputeAll()
  }

  function setSegmentConnector(segmentId: string, nextValue: string) {
    if (isExporting.value) return
    const segment = segments.value.find((entry) => entry.id === segmentId)
    if (!segment) return
    const isLastSegment = segments.value[segments.value.length - 1]?.id === segmentId
    if (isLastSegment) return
    if (nextValue === '自定义') {
      segment.connector = '自定义'
      if (!segment.connectorCustom.trim()) segment.connectorCustom = ''
    } else {
      segment.connector = nextValue
      segment.connectorCustom = ''
    }
    normalizeSegments()
    recomputeAll()
    persistRuleState()
  }

  function updateSegmentCustomConnector(segmentId: string, nextValue: string) {
    if (isExporting.value) return false
    const segment = segments.value.find((entry) => entry.id === segmentId)
    if (!segment) return false
    const invalid = hasUnsafeConnectorChars(nextValue)
    segment.connector = '自定义'
    segment.connectorCustom = sanitizeConnectorInput(nextValue)
    normalizeSegments()
    recomputeAll()
    persistRuleState()
    return invalid
  }

  function updateSegmentCustomWrap(segmentId: string, nextValue: string) {
    if (isExporting.value) return
    const segment = segments.value.find((entry) => entry.id === segmentId)
    if (!segment) return
    segment.wrap = '自定义'
    segment.wrapCustom = nextValue
    recomputeAll()
    persistRuleState()
  }

  function toggleSummaryFilter(filter: string) {
    if (isExporting.value) return
    activeSummaryFilter.value = activeSummaryFilter.value === filter ? null : filter
  }

  function openAddSegmentModal() {
    if (isExporting.value) return
    modalState.value.addSegment = true
  }

  function closeAddSegmentModal() {
    modalState.value.addSegment = false
  }

  function openImportModal() {
    if (isExporting.value) return
    modalState.value.import = true
  }

  function closeImportModal() {
    if (isExporting.value) return
    modalState.value.import = false
  }

  function closeDuplicateImportModal() {
    if (isExporting.value) return
    modalState.value.duplicateImport = false
    duplicateImportCandidates.value = []
    duplicateImportScope.value = 'recursive'
    duplicateImportRootName.value = '导入项目'
  }

  function openExecuteModal() {
    if (isExporting.value) return
    if (!processedItems.value.length) return
    modalState.value.execute = true
  }

  function closeExecuteModal() {
    if (isExporting.value) return
    modalState.value.execute = false
  }

  function setPreserveStructure(nextValue: boolean) {
    if (isExporting.value) return
    modalState.value.preserveStructure = nextValue
    recomputeAll()
  }

  function setMoveOriginalsToBackup(nextValue: boolean) {
    if (isExporting.value) return
    modalState.value.moveOriginalsToBackup = nextValue
  }

  function setDuplicateImportAction(candidateId: string, action: DuplicateImportCandidate['action']) {
    if (isExporting.value) return
    const candidate = duplicateImportCandidates.value.find((entry) => entry.id === candidateId)
    if (!candidate) return
    candidate.action = action
  }

  function setAllDuplicateImportActions(action: DuplicateImportCandidate['action']) {
    if (isExporting.value) return
    duplicateImportCandidates.value.forEach((candidate) => {
      candidate.action = action
    })
  }

  async function confirmDuplicateImports() {
    if (isExporting.value) return
    const kept = duplicateImportCandidates.value.filter((candidate) => candidate.action === 'keep')
    const skipped = duplicateImportCandidates.value.length - kept.length
    if (kept.length) {
      appendImportedItems(
        kept.map((candidate) => candidate.item),
        duplicateImportScope.value,
        duplicateImportRootName.value,
      )
      await moveImportedOriginalsToBackup(kept.map((candidate) => candidate.item))
    }
    appendConsoleLog(skipped ? 'warn' : 'success', 'DUPLICATE', `重复素材校验完成：保留 ${kept.length} 条，跳过 ${skipped} 条。`, {
      kept: kept.length,
      skipped,
    })
    closeDuplicateImportModal()
  }

  function toggleConsoleMenu() {
    if (isExporting.value) return
    modalState.value.consoleMenu = !modalState.value.consoleMenu
  }

  function closeConsoleMenu() {
    modalState.value.consoleMenu = false
  }

  function openErrorCodesModal() {
    if (isExporting.value) return
    closeConsoleMenu()
    modalState.value.errorCodes = true
  }

  function closeErrorCodesModal() {
    modalState.value.errorCodes = false
  }

  function togglePresetMenu() {
    if (isExporting.value) return
    modalState.value.presetMenu = !modalState.value.presetMenu
  }

  function closePresetMenu() {
    modalState.value.presetMenu = false
  }

  function openSavePresetAsModal() {
    if (isExporting.value) return
    const baseName = activePreset.value?.name || '命名预设'
    presetNameDraft.value = `${baseName} 副本`
    closePresetMenu()
    modalState.value.savePresetAs = true
  }

  function closeSavePresetAsModal() {
    modalState.value.savePresetAs = false
  }

  function createCalibrationDraft(term = '', segmentId = segments.value.find((segment) => segment.type !== 'datetime')?.id ?? ''): RuleCalibrationEntry {
    const id = `cal-${nextCalibrationId.value}`
    nextCalibrationId.value += 1
    return { id, term, segmentId }
  }

  function validateCalibrationDrafts(entries: RuleCalibrationEntry[]) {
    const exactTerms = new Map<string, string>()
    const numericPlaceholders = new Map<string, string>()
    const segmentById = new Map(segments.value.map((segment) => [segment.id, segment]))

    for (const entry of entries) {
      const term = entry.term.trim()
      const segment = segmentById.get(entry.segmentId)
      if (!term || !segment) continue

      if (segment.type === 'num' && /^x+$/i.test(term)) {
        const placeholderKey = term.toLocaleLowerCase()
        const previousSegmentTitle = numericPlaceholders.get(placeholderKey)
        if (previousSegmentTitle) {
          return `数字占位“${term}”已重复绑定，请保留一个编号模块使用它。`
        }
        numericPlaceholders.set(placeholderKey, segment.title)
        continue
      }

      const normalizedTerm = term.toLocaleLowerCase()
      const previousSegmentTitle = exactTerms.get(normalizedTerm)
      if (previousSegmentTitle) {
        return `词条“${term}”已重复绑定到多个模块，请合并或改成更具体的词条。`
      }
      exactTerms.set(normalizedTerm, segment.title)
    }

    return ''
  }

  function openCalibrationModal() {
    if (isExporting.value) return
    calibrationValidationMessage.value = ''
    calibrationDrafts.value = ruleCalibrations.value.length
      ? ruleCalibrations.value.map((entry) => ({ ...entry }))
      : [createCalibrationDraft()]
    closePresetMenu()
    modalState.value.calibration = true
  }

  function closeCalibrationModal() {
    modalState.value.calibration = false
    calibrationDrafts.value = []
    calibrationValidationMessage.value = ''
  }

  function addCalibrationDraft() {
    if (isExporting.value) return
    calibrationValidationMessage.value = ''
    calibrationDrafts.value.push(createCalibrationDraft())
  }

  function removeCalibrationDraft(entryId: string) {
    if (isExporting.value) return
    calibrationValidationMessage.value = ''
    calibrationDrafts.value = calibrationDrafts.value.filter((entry) => entry.id !== entryId)
  }

  function updateCalibrationDraft(entryId: string, patch: Partial<RuleCalibrationEntry>) {
    if (isExporting.value) return
    const draft = calibrationDrafts.value.find((entry) => entry.id === entryId)
    if (!draft) return
    calibrationValidationMessage.value = ''
    Object.assign(draft, patch)
  }

  function saveCalibrationDrafts() {
    if (isExporting.value) return
    const knownSegmentIds = new Set(segments.value.map((segment) => segment.id))
    const nextCalibrations = calibrationDrafts.value
      .map((entry) => ({
        id: entry.id,
        term: entry.term.trim(),
        segmentId: entry.segmentId,
      }))
      .filter((entry) => entry.term && knownSegmentIds.has(entry.segmentId))
    const validationMessage = validateCalibrationDrafts(nextCalibrations)
    if (validationMessage) {
      calibrationValidationMessage.value = validationMessage
      appendConsoleLog('warn', 'CALIBRATION', validationMessage, {
        calibrationCount: nextCalibrations.length,
      }, 'CALIBRATION_CONFLICT')
      return
    }
    calibrationValidationMessage.value = ''
    ruleCalibrations.value = nextCalibrations
    closeCalibrationModal()
    recomputeAll()
    persistRuleState()
    appendConsoleLog('success', 'CALIBRATION', `已保存 ${nextCalibrations.length} 条词条校准。`, {
      calibrationCount: nextCalibrations.length,
    })
  }

  function setPresetNameDraft(name: string) {
    presetNameDraft.value = name
  }

  function applyPresetSnapshot(snapshot: { name?: string; segments: SegmentConfig[]; calibrations?: RuleCalibrationEntry[] }) {
    if (isExporting.value) return
    segments.value = snapshot.segments.map((segment) => normalizeSegmentConfig(segment))
    ruleCalibrations.value = (snapshot.calibrations ?? []).map((entry) => ({ ...entry }))
    nextSegmentLinkId.value = segments.value.length
    nextCalibrationId.value = getNextCalibrationId()
    normalizeSegments()
    recomputeAll()
    persistRuleState()
  }

  function handlePresetSelectionChange(presetId: number) {
    if (isExporting.value) return
    const preset = presets.value.find((entry) => entry.id === presetId)
    if (!preset) return
    activePresetId.value = presetId
    applyPresetSnapshot(preset.snapshot)
    closePresetMenu()
    persistRuleState()
  }

  function saveActivePreset() {
    if (isExporting.value) return
    const active = presets.value.find((entry) => entry.id === activePresetId.value)
    if (!active) return
    active.snapshot = { name: active.name, segments: getSegmentsSnapshot(), calibrations: getCalibrationSnapshot() }
    appendConsoleLog('success', 'PRESET', `已保存预设“${active.name}”。`)
    closePresetMenu()
    persistRuleState()
  }

  function saveAsNewPreset(name = presetNameDraft.value) {
    if (isExporting.value) return
    const trimmedName = name.trim()
    if (!trimmedName) return
    const preset = {
      id: nextPresetId.value,
      name: trimmedName,
      snapshot: { name: trimmedName, segments: getSegmentsSnapshot(), calibrations: getCalibrationSnapshot() },
    }
    presets.value.push(preset)
    activePresetId.value = preset.id
    nextPresetId.value += 1
    appendConsoleLog('success', 'PRESET', `已另存为新预设“${preset.name}”。`)
    closePresetMenu()
    closeSavePresetAsModal()
    persistRuleState()
  }

  function createNewRulePreset() {
    if (isExporting.value) return
    const presetName = `新规则 ${nextPresetId.value}`
    const snapshotSegments = defaultSegments.map((segment) => normalizeSegmentConfig(segment))
    const preset = {
      id: nextPresetId.value,
      name: presetName,
      snapshot: { name: presetName, segments: snapshotSegments, calibrations: [] },
    }
    presets.value.push(preset)
    activePresetId.value = preset.id
    nextPresetId.value += 1
    segments.value = snapshotSegments.map((segment) => normalizeSegmentConfig(segment))
    ruleCalibrations.value = []
    nextSegmentLinkId.value = segments.value.length
    nextCalibrationId.value = getNextCalibrationId()
    normalizeSegments()
    recomputeAll()
    appendConsoleLog('success', 'PRESET', `已新增规则“${preset.name}”。`)
    closePresetMenu()
    persistRuleState()
  }

  function exportActiveRulePreset() {
    if (isExporting.value) return
    const active = activePreset.value
    const createdAt = new Date().toISOString()
    const ruleName = active?.name || '命名规则'
    const stamp = createdAt.replace(/[:]/g, '-')
    const filename = `${sanitizeFilePart(ruleName) || 'rule'}_rule_${stamp}.json`
    const payload = {
      type: 'workbench-rule-preset',
      version: 1,
      createdAt,
      preset: {
        id: active?.id ?? null,
        name: ruleName,
        dirty: activePresetDirty.value,
        segments: getSegmentsSnapshot(),
        calibrations: getCalibrationSnapshot(),
      },
    }

    downloadTextFile(filename, JSON.stringify(payload, null, 2), 'application/json')
    appendConsoleLog('success', 'PRESET', `已导出规则“${ruleName}”。`, {
      filename,
      segmentCount: segments.value.length,
      dirty: activePresetDirty.value,
    })
    closePresetMenu()
  }

  function renameActivePreset(name: string) {
    if (isExporting.value) return false
    const active = presets.value.find((entry) => entry.id === activePresetId.value)
    if (!active) return false
    const trimmedName = name.trim()
    if (!trimmedName || trimmedName === active.name) return false
    active.name = trimmedName
    appendConsoleLog('info', 'PRESET', `已更新预设名称为“${active.name}”，待保存。`)
    return true
  }

  function resetActivePreset() {
    if (isExporting.value) return
    const active = presets.value.find((entry) => entry.id === activePresetId.value)
    if (!active) return
    applyPresetSnapshot(active.snapshot)
    appendConsoleLog('info', 'PRESET', `已重置预设“${active.name}”。`)
    closePresetMenu()
    persistRuleState()
  }

  function deleteActivePreset() {
    if (isExporting.value) return
    if (presets.value.length <= 1) return
    const activeId = activePresetId.value
    const active = presets.value.find((entry) => entry.id === activeId)
    presets.value = presets.value.filter((entry) => entry.id !== activeId)
    activePresetId.value = presets.value[0]?.id ?? null
    if (presets.value[0]) applyPresetSnapshot(presets.value[0].snapshot)
    appendConsoleLog('warn', 'PRESET', `已删除预设“${active?.name || ''}”。`)
    closePresetMenu()
    persistRuleState()
  }

  async function collectFilesFromBrowserDirectory(
    rootHandle: BrowserDirectoryHandle,
    directoryHandle: BrowserDirectoryHandle,
    scope: ImportMode,
    parentPath = '',
  ): Promise<File[]> {
    if (!directoryHandle.entries) {
      throw new Error('当前浏览器不支持可写目录枚举，请取消 backup 选项后使用普通导入。')
    }

    const files: File[] = []
    const backupDirectoryName = `${rootHandle.name}_backup`

    for await (const [, handle] of directoryHandle.entries()) {
      const relativePath = parentPath ? `${parentPath}/${handle.name}` : handle.name
      if (handle.kind === 'directory') {
        if (!parentPath && handle.name === backupDirectoryName) continue
        if (scope === 'recursive') {
          files.push(
            ...(await collectFilesFromBrowserDirectory(
              rootHandle,
              handle as unknown as BrowserDirectoryHandle,
              scope,
              relativePath,
            )),
          )
        }
        continue
      }

      if (!isBrowserFileHandle(handle)) continue
      const file = await handle.getFile()
      files.push(
        attachImportMetadata(file, `${rootHandle.name}/${relativePath}`, {
          rootHandle,
          rootName: rootHandle.name,
          sourceParentHandle: directoryHandle,
          fileName: handle.name,
          relativePath,
        }),
      )
    }

    return files
  }

  async function moveImportedOriginalsToBackup(importedItems: WorkbenchItem[]) {
    const backupCandidates = importedItems
      .map((item) => {
        const sourceFile = item.fileHandle as ImportFile | null
        return sourceFile?.__workbenchBackupSource ? { item, sourceFile, backup: sourceFile.__workbenchBackupSource } : null
      })
      .filter((entry): entry is { item: WorkbenchItem; sourceFile: ImportFile; backup: BrowserBackupSource } => Boolean(entry))

    if (!backupCandidates.length) return

    let moved = 0
    let failed = 0

    for (const { item, sourceFile, backup } of backupCandidates) {
      try {
        if (!backup.sourceParentHandle.removeEntry) {
          throw new Error('当前浏览器不支持删除源文件，无法完成移动。')
        }

        const backupRoot = await backup.rootHandle.getDirectoryHandle(`${backup.rootName}_backup`, { create: true })
        const parts = backup.relativePath.split('/').filter(Boolean)
        const fileName = parts.pop() || backup.fileName
        const targetDirectory = await getBrowserDirectoryHandle(backupRoot, parts)
        const targetFile = await targetDirectory.getFileHandle(fileName, { create: true })
        const writable = await targetFile.createWritable()
        await writable.write(sourceFile)
        await writable.close()
        await backup.sourceParentHandle.removeEntry(backup.fileName)
        item.fileHandle = attachImportMetadata(
          await targetFile.getFile(),
          `${backup.rootName}/${backup.relativePath}`,
          backup,
        )
        moved += 1
      } catch (error) {
        failed += 1
        appendConsoleLog('warn', 'BACKUP', `原片段移动到 backup 失败：${item.sourceRelativePath}`, {
          sourceRelativePath: item.sourceRelativePath,
          error: error instanceof Error ? error.message : '未知错误',
        }, 'IMPORT_BACKUP_MOVE_FAILED')
      }
    }

    appendConsoleLog(
      failed ? 'warn' : 'success',
      'BACKUP',
      `原片段 backup 移动完成：成功 ${moved} 条，失败 ${failed} 条。`,
      { moved, failed },
    )
  }

  async function getBackupSourceFile(backup: BrowserBackupSource) {
    const backupRoot = await backup.rootHandle.getDirectoryHandle(`${backup.rootName}_backup`, { create: false })
    const parts = backup.relativePath.split('/').filter(Boolean)
    const fileName = parts.pop() || backup.fileName
    const backupDirectory = await getBrowserDirectoryHandle(backupRoot, parts)
    const backupFileHandle = await backupDirectory.getFileHandle(fileName, { create: false })
    return attachImportMetadata(await backupFileHandle.getFile(), `${backup.rootName}/${backup.relativePath}`, backup)
  }

  async function getExecutionSourceFile(item: WorkbenchItem) {
    const sourceFile = item.fileHandle as ImportFile | null
    if (!(sourceFile instanceof File)) {
      throw new Error('当前素材缺少可导出的源文件。')
    }

    const backup = sourceFile.__workbenchBackupSource
    if (!backup) return sourceFile

    try {
      const backupFile = await getBackupSourceFile(backup)
      item.fileHandle = backupFile
      return backupFile
    } catch {
      return sourceFile
    }
  }

  async function importFromWritableDirectory(scope: ImportMode = 'recursive') {
    if (isBusy.value) return
    const directoryPicker = (window as BrowserWindowWithDirectoryPicker).showDirectoryPicker
    if (!directoryPicker) {
      appendConsoleLog('error', 'IMPORT', '当前浏览器不支持可写目录导入，请取消 backup 选项后使用普通导入。', null, 'IMPORT_WRITABLE_DIRECTORY_UNSUPPORTED')
      return
    }

    try {
      const rootHandle = await directoryPicker({ id: 'workbench-import', mode: 'readwrite' })
      isImporting.value = true
      closeImportModal()
      setImportProgress(4, '正在扫描项目文件夹...')
      const files = await collectFilesFromBrowserDirectory(rootHandle, rootHandle, scope)
      if (!files.length) {
        appendConsoleLog('warn', 'IMPORT', '所选项目文件夹内没有可导入文件。')
        setImportProgress(100, '未发现可导入文件')
        await waitForExportNotice(700)
        resetImportProgress()
        isImporting.value = false
        return
      }
      setImportProgress(10, `扫描完成：${files.length} 个文件`)
      await importFromFileList(files, scope, { continueImportProgress: true })
    } catch (error) {
      resetImportProgress()
      isImporting.value = false
      if (error instanceof DOMException && error.name === 'AbortError') {
        appendConsoleLog('warn', 'IMPORT', '已取消项目文件夹选择。', null, 'IMPORT_PICKER_CANCELLED')
        return
      }
      appendConsoleLog('error', 'IMPORT', error instanceof Error ? error.message : '可写目录导入失败。', null, 'IMPORT_WRITABLE_DIRECTORY_FAILED')
    }
  }

  async function importFromLocalDirectory(scope: ImportMode = 'recursive') {
    if (isBusy.value) return

    try {
      isImporting.value = true
      closeImportModal()
      setImportProgress(5, '正在选择项目文件夹...')

      const picked = await pickImportDirectory()
      setImportProgress(18, '正在扫描项目文件夹...')

      const scanned = await scanImportDirectory(picked.rootPath, scope)
      if (!scanned.files.length) {
        appendConsoleLog('warn', 'IMPORT', '所选项目文件夹内没有可导入音频文件。', {
          rootPath: picked.rootPath,
          scope,
        }, 'IMPORT_NO_SUPPORTED_AUDIO')
        setImportProgress(100, '未发现可导入音频文件')
        await waitForExportNotice(700)
        resetImportProgress()
        isImporting.value = false
        return
      }

      setImportProgress(72, `扫描完成：${scanned.files.length} 个音频文件`)
      const importedItems = createImportedItems(scanned.files)
      appendImportedItems(importedItems, scope, scanned.rootName)
      currentBatchId.value = scanned.batchId
      appendConsoleLog('success', 'IMPORT', `已从本地目录导入 ${scanned.files.length} 个音频文件。`, {
        rootPath: scanned.rootPath,
        rootName: scanned.rootName,
        scope,
        fileCount: scanned.files.length,
      })

      setImportProgress(100, '导入完成')
      await waitForExportNotice()
      resetImportProgress()
      isImporting.value = false
    } catch (error) {
      resetImportProgress()
      isImporting.value = false
      const runtimeError = getRuntimeError(error)
      if (runtimeError?.code === 'DIRECTORY_PICK_CANCELLED') {
        appendConsoleLog('warn', 'IMPORT', '已取消项目文件夹选择。', null, 'IMPORT_PICKER_CANCELLED')
        return
      }
      appendConsoleLog('error', 'IMPORT', runtimeError?.message || (error instanceof Error ? error.message : '本地目录导入失败。'), null, runtimeError?.code || 'IMPORT_SCAN_FAILED')
    }
  }

  async function importFromFileList(
    fileList: FileList | File[],
    scope: ImportMode = 'recursive',
    options: { continueImportProgress?: boolean } = {},
  ) {
    if (isExporting.value || (isImporting.value && !options.continueImportProgress)) return
    const rawFiles = Array.from(fileList)
    if (!rawFiles.length) return

    if (!isImporting.value) {
      isImporting.value = true
      setImportProgress(2, '准备导入...')
    }
    closeImportModal()

    const scopedFiles = rawFiles.filter((file) => {
      if (scope === 'recursive') return true
      const webkitPath = (file as File & { webkitRelativePath?: string }).webkitRelativePath || ''
      return !webkitPath || webkitPath.replace(/\\/g, '/').split('/').length <= 2
    })
    const skippedByScopeCount = rawFiles.length - scopedFiles.length
    const files: File[] = []
    const skippedNonAudioNames: string[] = []

    scopedFiles.forEach((file) => {
      if (isSupportedAudioFile(file)) {
        files.push(file)
        return
      }
      if (skippedNonAudioNames.length < 5) skippedNonAudioNames.push(file.name)
    })

    const skippedNonAudioCount = scopedFiles.length - files.length

    try {
      if (!scopedFiles.length) {
        const message = skippedByScopeCount
          ? `当前导入模式仅读取当前层，已跳过 ${skippedByScopeCount} 个子文件夹内文件。请切换为“包含子文件夹”后重试。`
          : '当前导入模式下没有可导入文件。'
        appendConsoleLog('warn', 'IMPORT', message, {
          mode: scope,
          skippedByScopeCount,
        }, 'IMPORT_NO_FILES_IN_SCOPE')
        setImportProgress(100, skippedByScopeCount ? '请切换为包含子文件夹后重试' : '未发现可导入文件')
        await waitForExportNotice(700)
        return
      }
      if (!files.length && scopedFiles.length) {
        appendConsoleLog('warn', 'IMPORT', `当前导入内容没有可导入音频文件，已跳过 ${skippedNonAudioCount} 个非音频文件。`, {
          skippedNonAudioCount,
          skippedByScopeCount,
          supportedFormats: AUDIO_EXTENSIONS.join(', '),
          samples: skippedNonAudioNames,
        }, 'IMPORT_UNSUPPORTED_FILE_TYPE')
        setImportProgress(100, `未发现可导入音频文件：已跳过 ${skippedNonAudioCount} 个非音频文件`)
        await waitForExportNotice(900)
        return
      }
      if (!files.length) {
        appendConsoleLog('warn', 'IMPORT', '当前导入模式下没有可导入文件。')
        setImportProgress(100, '未发现可导入文件')
        await waitForExportNotice(700)
        return
      }

      const firstPath = getImportRootName(scopedFiles[0])
      const rootName = firstPath.split('/')[0] || '导入项目'
      let nextId = getNextItemId()
      let hashFailureCount = 0
      const importedAt = new Date().toISOString()
      const importedRecords: ImportedFileRecord[] = []

      appendConsoleLog('info', 'IMPORT', `导入任务已开始：${files.length} 个文件等待读取。`, {
        mode: scope,
        rootName,
        fileCount: files.length,
        skippedNonAudioCount,
        skippedByScopeCount,
        skippedNonAudioSamples: skippedNonAudioNames,
      })
      if (skippedNonAudioCount) {
        appendConsoleLog('warn', 'IMPORT', `已跳过 ${skippedNonAudioCount} 个非音频文件。`, {
          skippedNonAudioCount,
          skippedNonAudioSamples: skippedNonAudioNames,
          supportedFormats: AUDIO_EXTENSIONS.join(', '),
        }, 'IMPORT_UNSUPPORTED_FILE_TYPE')
      }

      for (const [index, file] of files.entries()) {
        const webkitPath = (file as File & { webkitRelativePath?: string }).webkitRelativePath || ''
        const normalizedRelative = (webkitPath || file.name).replace(/\\/g, '/').replace(/^\/+/, '')
        const relativeParts = normalizedRelative.split('/')
        const sourceDirPath = relativeParts.length > 1 ? relativeParts.slice(1, -1).join('/') : ''
        const dotIndex = file.name.lastIndexOf('.')
        const ext = getFileExtension(file.name)
        const audioName = dotIndex >= 0 ? file.name.slice(0, dotIndex) : file.name
        let sourceHash = ''
        if (file.size <= MAX_BROWSER_HASH_BYTES) {
          try {
            sourceHash = await hashFile(file)
          } catch {
            hashFailureCount += 1
          }
        } else {
          hashFailureCount += 1
        }

        importedRecords.push({
          id: String(nextId++),
          sourcePath: '',
          sourceRelativePath: normalizedRelative,
          sourceHash,
          sourceDirPath,
          audioName,
          ext,
          sizeBytes: file.size,
          modifiedAt: new Date(file.lastModified || Date.now()).toISOString(),
          importedAt,
          playable: true,
        })

        const percent = 10 + ((index + 1) / files.length) * 62
        setImportProgress(percent, `正在读取 ${index + 1}/${files.length}：${file.name}`)
      }

      setImportProgress(76, '正在生成导入记录...')
      const imported = createImportedItems(importedRecords)

      imported.forEach((item, index) => {
        item.fileHandle = files[index] ?? null
      })

      const exactDuplicateItems: WorkbenchItem[] = []
      const duplicateCandidates: DuplicateImportCandidate[] = []
      const uniqueItems: WorkbenchItem[] = []
      const acceptedHashItems = new Map<string, WorkbenchItem[]>()

      setImportProgress(82, '正在检查重复文件...')
      imported.forEach((item) => {
        if (!item.sourceHash) {
          uniqueItems.push(item)
          return
        }

        const sameHashItems = [
          ...items.value.filter((existing) => existing.sourceHash === item.sourceHash),
          ...(acceptedHashItems.get(item.sourceHash) ?? []),
        ]
        const exactDuplicate = sameHashItems.find((existing) => existing.sourceRelativePath === item.sourceRelativePath)
        if (exactDuplicate) {
          exactDuplicateItems.push(item)
          return
        }
        if (sameHashItems.length) {
          duplicateCandidates.push({
            id: `${item.id}`,
            item,
            existingItems: sameHashItems,
            action: 'skip',
          })
          return
        }
        uniqueItems.push(item)
        acceptedHashItems.set(item.sourceHash, [...(acceptedHashItems.get(item.sourceHash) ?? []), item])
      })

      setImportProgress(88, '正在写入待处理列表...')
      appendImportedItems(uniqueItems, scope, rootName)
      setImportProgress(93, '正在处理 backup 选项...')
      await moveImportedOriginalsToBackup(uniqueItems)
      if (duplicateCandidates.length) {
        currentImportMode.value = scope
        currentRootName.value = rootName
        duplicateImportScope.value = scope
        duplicateImportRootName.value = rootName
        duplicateImportCandidates.value = duplicateCandidates
        modalState.value.duplicateImport = true
      }
      appendConsoleLog(uniqueItems.length ? 'success' : 'warn', 'IMPORT', `已追加导入 ${uniqueItems.length} 个文件，跳过精确重复 ${exactDuplicateItems.length} 个。`, {
        mode: scope,
        rootName,
        fileCount: uniqueItems.length,
        exactDuplicateCount: exactDuplicateItems.length,
        duplicateCandidateCount: duplicateCandidates.length,
        skippedNonAudioCount,
        skippedNonAudioSamples: skippedNonAudioNames,
        hashFailureCount,
      })
      if (hashFailureCount) {
        appendConsoleLog('warn', 'IMPORT', `有 ${hashFailureCount} 个文件无法计算指纹，已按普通素材导入。`, {
          hashFailureCount,
        }, 'IMPORT_HASH_FAILED')
      }

      setImportProgress(100, `导入完成：新增 ${uniqueItems.length} 个，重复 ${exactDuplicateItems.length} 个`)
      await waitForExportNotice(800)
    } catch (error) {
      appendConsoleLog('error', 'IMPORT', error instanceof Error ? error.message : '导入失败。', null, 'IMPORT_FAILED')
      setImportProgress(100, '导入失败')
      await waitForExportNotice(900)
    } finally {
      resetImportProgress()
      isImporting.value = false
    }
  }

  function setExportProgress(percent: number, label: string) {
    exportProgressPercent.value = Math.min(100, Math.max(0, Math.round(percent)))
    exportProgressLabel.value = label
  }

  function setImportProgress(percent: number, label: string) {
    importProgressPercent.value = Math.min(100, Math.max(0, Math.round(percent)))
    importProgressLabel.value = label
  }

  function resetExportProgress() {
    exportProgressPercent.value = 0
    exportProgressLabel.value = ''
    exportOutputPath.value = ''
  }

  function resetImportProgress() {
    importProgressPercent.value = 0
    importProgressLabel.value = ''
  }

  function waitForExportNotice(ms = 900) {
    return new Promise((resolve) => window.setTimeout(resolve, ms))
  }

  function closeTransientUiForExport() {
    modalState.value.addSegment = false
    modalState.value.import = false
    modalState.value.consoleMenu = false
    modalState.value.errorCodes = false
    modalState.value.presetMenu = false
    modalState.value.calibration = false
    modalState.value.savePresetAs = false
    modalState.value.duplicateImport = false
    modalState.value.execute = true
  }

  function buildLogFilenames(batchName: string, createdAt: string) {
    const stamp = createdAt.replace(/[:]/g, '-')
    const safeName = sanitizeFilePart(batchName || 'batch_log') || 'batch_log'
    return {
      safeName,
      stamp,
      filenames: [`${safeName}_${stamp}.md`],
    }
  }

  function getExecutionSummarySnapshot() {
    const executedItems = items.value.filter((item) => item.executedAt || item.executionStatus !== 'idle')
    return {
      total: executedItems.length,
      succeeded: executedItems.filter((item) => item.executionStatus === 'succeeded').length,
      failed: executedItems.filter((item) => item.executionStatus === 'failed').length,
    }
  }

  function buildCurrentExportBundle(options: {
    createdAt?: string
    exportMode?: ExportBundle['exportMode']
    outputPath?: string
    logFilenames?: string[]
    executionSummary?: ExportBundle['executionSummary']
    logs?: ConsoleLogEntry[]
  } = {}) {
    return buildExportBundle({
      createdAt: options.createdAt,
      batchId: currentBatchId.value,
      batchMeta: batchMeta.value,
      importMode: currentImportMode.value,
      rootName: currentRootName.value,
      items: items.value,
      logs: options.logs || consoleLogs.value,
      exportMode: options.exportMode,
      outputPath: options.outputPath ?? lastOutputPath.value,
      logFilenames: options.logFilenames ?? lastExportLogFilenames.value,
      executionSummary: options.executionSummary ?? getExecutionSummarySnapshot(),
    })
  }

  async function executeRename() {
    if (isExporting.value) return
    if (!processedItems.value.length) {
      closeExecuteModal()
      return
    }

    if (summary.value.processedConflict > 0) {
      appendConsoleLog('error', 'EXECUTE', '当前仍有未解决的重名冲突，执行已阻止。', {
        conflictCount: summary.value.processedConflict,
      }, 'EXECUTE_CONFLICT_BLOCKED')
      closeExecuteModal()
      return
    }

    const executionCandidates = processedItems.value.filter((item) => item.executionStatus !== 'succeeded')
    if (!executionCandidates.length) {
      appendConsoleLog('info', 'EXECUTE', '当前没有待执行的结果项。')
      closeExecuteModal()
      return
    }

    isExporting.value = true
    closeTransientUiForExport()
    exportOutputPath.value = ''
    setExportProgress(5, '准备导出任务...')

    try {
      const hasLocalPaths = executionCandidates.every((item) => Boolean(item.sourcePath))
      const hasBrowserFiles = executionCandidates.every((item) => item.fileHandle instanceof File)
      let outputPath = ''
      let exportMode: ExportBundle['exportMode'] = 'browser'

      executionCandidates.forEach((item) => {
        item.executionStatus = 'running'
        item.executionError = ''
        item.outputPath = ''
      })

      let succeeded = 0
      let failed = 0
      let executionId = ''
      const succeededItemIds = new Set<number>()
      const plannedFiles = executionCandidates.map((item) => ({
        sourceName: `${item.audioName}.${item.ext}`,
        sourcePath: item.sourcePath,
        sourceRelativePath: item.sourceRelativePath,
        targetFileName: item.targetFileName,
        targetRelativePath: normalizeTargetRelativePath(item.targetRelativePath || item.targetFileName),
      }))

      appendConsoleLog('info', 'EXECUTE', `导出任务已开始，界面已锁定：${executionCandidates.length} 个文件等待写入。`, {
        batchId: currentBatchId.value,
        preserveStructure: modalState.value.preserveStructure,
        files: plannedFiles,
      })

      if (hasLocalPaths) {
        setExportProgress(15, '选择输出目录...')
        const picked = await pickOutputDirectory()
        outputPath = picked.outputPath
        exportMode = 'local-service'
        lastOutputPath.value = outputPath
        exportOutputPath.value = outputPath
        appendConsoleLog('info', 'EXECUTE', `已选择导出地址：${outputPath}`, {
          outputPath,
          exportMode,
          fileCount: executionCandidates.length,
        })
        setExportProgress(35, '正在通过本地服务写入文件...')

        const planItems: ExecutionPlanItem[] = executionCandidates.map((item) => ({
          itemId: item.id,
          sourcePath: item.sourcePath,
          targetFileName: item.targetFileName,
          targetRelativePath: normalizeTargetRelativePath(item.targetRelativePath || item.targetFileName),
        }))
        const record = await executeCopyPlan(currentBatchId.value, outputPath, planItems)
        executionId = record.executionId
        succeeded = record.summary.succeeded
        failed = record.summary.failed

        const resultById = new Map(record.results.map((result) => [result.itemId, result]))
        executionCandidates.forEach((item) => {
          const result = resultById.get(item.id)
          item.executedAt = record.executedAt
          item.executionBatchId = executionId
          item.executionStatus = result?.status || 'failed'
          item.outputPath = result?.outputPath || item.targetRelativePath
          item.executionError = result?.error?.message || ''
          if (item.executionStatus === 'succeeded') succeededItemIds.add(item.id)
        })
        setExportProgress(85, '正在整理导出记录...')
      } else if (hasBrowserFiles) {
        const directoryPicker = (window as BrowserWindowWithDirectoryPicker).showDirectoryPicker
        if (!directoryPicker) {
          throw new Error('当前浏览器不支持页面内目录导出，请使用 Chrome 或 Edge。')
        }

        setExportProgress(15, '选择输出目录...')
        const outputDirectory = await directoryPicker({ id: 'workbench-export', mode: 'readwrite' })
        outputPath = outputDirectory.name
        exportMode = 'browser'
        lastOutputPath.value = outputPath
        exportOutputPath.value = outputPath
        appendConsoleLog('info', 'EXECUTE', `已选择导出地址：${outputPath}`, {
          outputPath,
          exportMode,
          fileCount: executionCandidates.length,
        })
        executionId = `browser-${Date.now()}`
        const executedAt = new Date().toISOString()

        for (const [index, item] of executionCandidates.entries()) {
          setExportProgress(20 + (index / executionCandidates.length) * 65, `正在写入 ${index + 1}/${executionCandidates.length}：${item.targetFileName}`)
          item.executedAt = executedAt
          item.executionBatchId = executionId
          try {
            const sourceFile = await getExecutionSourceFile(item)
            const targetRelativePath = normalizeTargetRelativePath(item.targetRelativePath || item.targetFileName)
            const parts = targetRelativePath.split('/').filter(Boolean)
            const targetFileName = parts.pop() || item.targetFileName
            const targetDirectory = await getBrowserDirectoryHandle(outputDirectory, parts)
            const targetFile = await targetDirectory.getFileHandle(targetFileName, { create: true })
            const writable = await targetFile.createWritable()
            await writable.write(sourceFile)
            await writable.close()
            item.executionStatus = 'succeeded'
            item.outputPath = targetRelativePath
            item.executionError = ''
            succeeded += 1
            succeededItemIds.add(item.id)
          } catch (error) {
            item.executionStatus = 'failed'
            item.outputPath = item.targetRelativePath
            item.executionError = error instanceof Error ? error.message : '浏览器导出失败。'
            failed += 1
          }
        }
      } else {
        throw new Error('当前批次缺少可导出的源文件路径，请重新导入后再导出。')
      }

      setExportProgress(95, '正在生成导出日志快照...')
      appendConsoleLog(
        failed > 0 ? 'warn' : 'success',
        'EXECUTE',
        `导出完成：成功 ${succeeded} 条，失败 ${failed} 条。`,
        {
          batchId: currentBatchId.value,
          executionId,
          outputPath,
          exportMode,
          files: executionCandidates.map((item) => ({
            source: item.sourceRelativePath || item.sourcePath || `${item.audioName}.${item.ext}`,
            target: item.targetRelativePath,
            output: item.outputPath,
            status: item.executionStatus,
          })),
        },
      )

      const exportBundle = buildCurrentExportBundle({
        exportMode,
        outputPath,
        executionSummary: {
          total: executionCandidates.length,
          succeeded,
          failed,
        },
      })

      if (succeededItemIds.size) {
        lastExportBundle.value = exportBundle
        items.value = items.value.filter((item) => !succeededItemIds.has(item.id))
        if (playingProcessedId.value !== null && succeededItemIds.has(playingProcessedId.value)) {
          audioPlayer?.pause()
          revokeActiveAudioObjectUrl()
          clearPlayingState()
        }
        if (livePreviewItemId.value !== null && succeededItemIds.has(livePreviewItemId.value)) {
          livePreviewItemId.value = null
        }
        recomputeAll()
      } else {
        lastExportBundle.value = exportBundle
      }

      setExportProgress(100, '导出完成')
      await waitForExportNotice()
      isExporting.value = false
      closeExecuteModal()
      resetExportProgress()
    } catch (error) {
      executionCandidates.forEach((item) => {
        if (item.executionStatus === 'running') {
          item.executionStatus = 'idle'
        }
      })
      const runtimeError = getRuntimeError(error)
      if (runtimeError?.code === 'DIRECTORY_PICK_CANCELLED') {
        appendConsoleLog('warn', 'EXECUTE', '已取消输出目录选择，本次执行未开始。', null, 'EXECUTE_PICKER_CANCELLED')
        isExporting.value = false
        closeExecuteModal()
        resetExportProgress()
        return
      }
      if (error instanceof DOMException && error.name === 'AbortError') {
        appendConsoleLog('warn', 'EXECUTE', '已取消输出目录选择，本次导出未开始。', null, 'EXECUTE_PICKER_CANCELLED')
        isExporting.value = false
        closeExecuteModal()
        resetExportProgress()
        return
      }
      appendConsoleLog('error', 'EXECUTE', runtimeError?.message || (error instanceof Error ? error.message : '执行失败。'), null, runtimeError?.code || 'EXECUTE_WRITE_FAILED')
      isExporting.value = false
      closeExecuteModal()
      resetExportProgress()
    }
  }

  function exportLogs(trigger: 'manual' | 'execute' = 'manual') {
    if (isExporting.value) return

    const createdAt = new Date().toISOString()
    const baseBundle = !processedItems.value.length && lastExportBundle.value ? lastExportBundle.value : null
    const outputPath = baseBundle?.outputPath || lastOutputPath.value
    const exportMode = baseBundle?.exportMode || 'log-only'
    const { filenames } = buildLogFilenames(baseBundle?.batchName || batchMeta.value.batchName, createdAt)
    lastExportLogFilenames.value = filenames

    appendConsoleLog('info', 'EXPORT', `已导出批次日志 (${trigger})。`, {
      trigger,
      outputPath,
      logFilenames: filenames,
      files: (baseBundle?.items || items.value).map((item) => ({
        source: item.sourceRelativePath || item.sourcePath || `${item.audioName}.${item.ext}`,
        target: item.targetRelativePath,
        output: item.outputPath,
        status: item.executionStatus,
      })),
    })

    const bundle = baseBundle
      ? {
          ...baseBundle,
          createdAt,
          outputPath,
          logFilenames: filenames,
          logs: consoleLogs.value.map((entry) => ({ ...entry })),
        }
      : buildCurrentExportBundle({
          createdAt,
          exportMode,
          outputPath,
          logFilenames: filenames,
          logs: consoleLogs.value,
        })
    lastExportBundle.value = bundle

    const markdown = bundleToMarkdown(bundle)

    downloadTextFile(filenames[0], markdown, 'text/markdown;charset=utf-8')
  }

  function downloadTextFile(filename: string, content: string, mimeType: string) {
    const blob = new Blob([content], { type: mimeType })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = filename
    anchor.click()
    URL.revokeObjectURL(url)
  }

  function clearLogs() {
    if (isExporting.value) return
    consoleLogs.value = []
    nextConsoleLogId.value = 1
    appendConsoleLog('info', 'LOG', '控制台会话日志已清空。')
  }

  if (audioPlayer) {
    audioPlayer.addEventListener('timeupdate', () => {
      const duration = Number.isFinite(audioPlayer.duration) ? audioPlayer.duration : 0
      if (!duration || duration <= 0) {
        playingProgress.value = 0
        return
      }
      playingProgress.value = Math.min(100, Math.max(0, (audioPlayer.currentTime / duration) * 100))
    })
    audioPlayer.addEventListener('ended', () => {
      revokeActiveAudioObjectUrl()
      clearPlayingState()
    })
    audioPlayer.addEventListener('pause', () => {
      if (audioPlayer.currentTime === 0 || audioPlayer.ended) {
        revokeActiveAudioObjectUrl()
        clearPlayingState()
      }
    })
    audioPlayer.addEventListener('error', () => {
      appendConsoleLog('error', 'PLAY', '本地音频播放失败，浏览器无法解码当前音频源。', null, 'PLAY_BROWSER_UNSUPPORTED_SOURCE')
      revokeActiveAudioObjectUrl()
      clearPlayingState()
    })
  }

  function resolveSegmentPreviewValue(segment: SegmentConfig, item: WorkbenchItem, index: number) {
    if (segment.type === 'datetime') {
      return resolveSegmentDatetimeValue(item, segment)
    }

    if (segment.type === 'num') {
      return segment.assignValue.trim() || '01'
    }

    if (segment.assignMode === '映射原始文件名') {
      return resolveOriginalNameField(item, index, segments.value, ruleCalibrations.value)
    }

    if (segment.type === 'desc' && segment.assignMode === '各自描述') {
      const savedValue = item.descValues?.[segment.id]?.trim()
      const fallbackValue = resolveOriginalNameField(item, index, segments.value, ruleCalibrations.value)
      const value = savedValue || (isPrimaryDescriptionSegmentId(segment.id) ? item.desc.trim() || fallbackValue : fallbackValue)
      return applyWrapChoice(value.trim(), segment.wrap, segment.wrapCustom)
    }

    const assigned = segment.assignValue.trim()
    if (segment.type !== 'desc') return assigned
    return applyWrapChoice(assigned, segment.wrap, segment.wrapCustom)
  }

  function buildLivePreviewParts(item: WorkbenchItem) {
    const parts: (ProcessedNamePart & { segmentId?: string })[] = []

    segments.value.forEach((segment, index) => {
      const value = resolveSegmentPreviewValue(segment, item, index)
      if (value) {
        parts.push({
          key: `${segment.id}-${index}`,
          segmentId: segment.id,
          type: segment.type,
          label: segment.title,
          value,
          editable: false,
        })
      }

      const isLastSegment = index === segments.value.length - 1
      if (isLastSegment) return

      const connector =
        segment.connector === '自定义'
          ? sanitizeConnectorInput(segment.connectorCustom)
          : segment.connector

      if (connector && connector !== '无') {
        parts.push({
          key: `${segment.id}-${index}-sep`,
          type: 'separator',
          label: '连接符',
          value: sanitizeConnectorInput(connector),
          editable: false,
        })
      }
    })

    if (!parts.length) {
      parts.push({
        key: 'empty-preview',
        type: 'desc',
        label: '预览',
        value: '当前暂无命名结果',
        editable: false,
      })
    }

    if (item.ext) {
      parts.push({
        key: 'preview-ext',
        type: 'desc',
        label: '扩展名',
        value: `.${item.ext}`,
        editable: false,
      })
    }

    return parts
  }

  function buildRuleNamePreviewParts() {
    const parts: (ProcessedNamePart & { segmentId?: string })[] = []

    segments.value.forEach((segment, index) => {
      const fallback =
        segment.type === 'datetime'
          ? getSegmentDatetimeFormat(segment)
          : segment.type === 'desc' && segment.assignMode === '各自描述'
          ? '各自描述'
          : segment.assignValue.trim() || segment.title.trim()

      if (fallback) {
        parts.push({
          key: `${segment.id}-${index}`,
          segmentId: segment.id,
          type: segment.type,
          label: segment.title,
          value: segment.type === 'desc' ? applyWrapChoice(fallback, segment.wrap, segment.wrapCustom) : fallback,
          editable: false,
        })
      }

      const isLastSegment = index === segments.value.length - 1
      if (isLastSegment) return

      const connector =
        segment.connector === '自定义'
          ? sanitizeConnectorInput(segment.connectorCustom)
          : segment.connector

      if (connector && connector !== '无') {
        parts.push({
          key: `${segment.id}-${index}-sep`,
          type: 'separator',
          label: '连接符',
          value: sanitizeConnectorInput(connector),
          editable: false,
        })
      }
    })

    if (!parts.length) {
      parts.push({
        key: 'empty-rule-preview',
        type: 'desc',
        label: '预览',
        value: '当前暂无规则片段',
        editable: false,
      })
    }

    return parts
  }

  return {
    appTitle,
    items,
    segments,
    batchMeta,
    exportLogDraft,
    presets,
    ruleCalibrations,
    calibrationDrafts,
    calibrationValidationMessage,
    activePresetId,
    nextPresetId,
    nextSegmentLinkId,
    activeSummaryFilter,
    consoleLogs,
    currentImportMode,
    currentRootName,
    currentBatchId,
    runtimeConnected,
    startupChecks,
    startupReady,
    lastOutputPath,
    lastExportBundle,
    presetNameDraft,
    playingPendingId,
    playingProcessedId,
    playingProgress,
    isExporting,
    isImporting,
    isBusy,
    exportProgressPercent,
    exportProgressLabel,
    importProgressPercent,
    importProgressLabel,
    exportOutputPath,
    lastExportLogFilenames,
    duplicateImportCandidates,
    modalState,
    summary,
    pendingItems,
    processedItems,
    visiblePendingItems,
    visibleProcessedItems,
    checkedPendingItems,
    checkedProcessedItems,
    activePreset,
    activePresetDirty,
    usesPerItemDescription,
    complianceRate,
    presetSelectOptions,
    presetStatusText,
    canResetActivePreset,
    previewNameParts,
    getImportModeLabel,
    getSummaryFilterLabel,
    formatDuration,
    formatBytes,
    formatDateTime,
    initializeWorkspace,
    runStartupChecks,
    toggleStageSelection,
    toggleAllInStage,
    togglePlay,
    applySelectedPending,
    clearPendingItems,
    returnSelectedProcessed,
    refreshPreview,
    recomputeProcessedTargetsAndStatuses: recomputeAll,
    addSegment,
    removeSegment,
    reorderSegments,
    commitSegmentTitleEdit,
    updateSegmentField,
    setPrimaryDescriptionSegment,
    updateItemDescription,
    updateProcessedDescription,
    setSegmentConnector,
    updateSegmentCustomConnector,
    updateSegmentCustomWrap,
    toggleSummaryFilter,
    openAddSegmentModal,
    closeAddSegmentModal,
    openImportModal,
    closeImportModal,
    closeDuplicateImportModal,
    openExecuteModal,
    closeExecuteModal,
    setPreserveStructure,
    setMoveOriginalsToBackup,
    setDuplicateImportAction,
    setAllDuplicateImportActions,
    confirmDuplicateImports,
    toggleConsoleMenu,
    closeConsoleMenu,
    openErrorCodesModal,
    closeErrorCodesModal,
    togglePresetMenu,
    closePresetMenu,
    openSavePresetAsModal,
    closeSavePresetAsModal,
    openCalibrationModal,
    closeCalibrationModal,
    addCalibrationDraft,
    removeCalibrationDraft,
    updateCalibrationDraft,
    saveCalibrationDrafts,
    setPresetNameDraft,
    handlePresetSelectionChange,
    saveActivePreset,
    saveAsNewPreset,
    createNewRulePreset,
    exportActiveRulePreset,
    renameActivePreset,
    resetActivePreset,
    deleteActivePreset,
    importFromFileList,
    importFromWritableDirectory,
    importFromLocalDirectory,
    executeRename,
    exportLogs,
    clearLogs,
  }
})

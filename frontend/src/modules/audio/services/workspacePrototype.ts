import type {
  BatchMeta,
  ConsoleLogEntry,
  ImportedFileRecord,
  ExportBundle,
  ExportLogDraft,
  ImportMode,
  PresetEntry,
  RuleCalibrationEntry,
  SegmentConfig,
  SegmentType,
  SegmentTypeMeta,
  ProcessedNamePart,
  WorkbenchItem,
  WorkspaceSummary,
} from '../types/workspace'

const demoData = [
  { l1: '设计', l2: '风格可爱', l3: '萌感', desc: '爆炸重击', num: '01', status: 'cf', selected: true },
  { l1: '设计', l2: '风格可爱', l3: '萌感', desc: '碎片散落', num: '02', status: 'ok', selected: true },
  { l1: '设计', l2: '风格可爱', l3: '萌感', desc: '尾音混响', num: '03', status: 'cf', selected: true },
  { l1: '设计', l2: '风格可爱', l3: '萌感', desc: '室内小爆', num: '04', status: 'ok', selected: true },
  { l1: '事件', l2: '人体', l3: '走路（高跟鞋）', desc: '挥击', num: '05', status: 'cf', selected: true },
  { l1: '事件', l2: '人体', l3: '走路（高跟鞋）', desc: '格挡', num: '06', status: 'ok', selected: true },
  { l1: '', l2: '', l3: '', desc: '玻璃破碎', num: '', status: 'wn', selected: true },
  { l1: '环境', l2: '自然', l3: '鸟鸣', desc: '清晨森林', num: '01', status: 'ok', selected: false },
  { l1: '界面', l2: '反馈', l3: '点击', desc: '轻柔确认', num: '03', status: 'ok', selected: false },
  { l1: '事件', l2: '人体', l3: '跑步', desc: '急停刹车', num: '02', status: 'ok', selected: false },
  { l1: '环境', l2: '室内', l3: '雨声', desc: '室内暴雨', num: '04', status: 'ok', selected: false },
  { l1: '界面', l2: '反馈', l3: '错误', desc: '系统告警', num: '01', status: 'cf', selected: false },
  { l1: '设计', l2: '风格科技', l3: '扫描', desc: '能量充能', num: '02', status: 'ok', selected: false },
  { l1: '', l2: '', l3: '', desc: '引擎怠速', num: '', status: 'wn', selected: false },
  { l1: '', l2: '', l3: '', desc: '魔法释放', num: '', status: 'wn', selected: false },
] as const

const demoFormats = ['wav', 'wav', 'wav', 'aif', 'wav', 'wav', 'mp3', 'wav', 'ogg', 'wav', 'wav', 'wav', 'flac', 'wav', 'wav']
const demoDurations = [18, 23, 16, 12, 31, 28, 9, 42, 7, 14, 37, 11, 20, 46, 53]
const demoSizesMb = [3.6, 4.2, 3.1, 2.4, 5.3, 4.8, 1.6, 7.4, 1.2, 2.8, 6.1, 1.9, 3.7, 8.6, 9.1]

export const batchMetaSeed: BatchMeta = {
  batchName: '手游战斗音效补录批次 A-12',
  note: '本批次以战斗反馈和环境补充为主，需优先清理冲突项后再统一导出。',
}

export const exportLogDraftSeed: ExportLogDraft = {
  batchName: batchMetaSeed.batchName,
  note: batchMetaSeed.note,
}

export const segmentTypeConfig: Record<SegmentType, SegmentTypeMeta> = {
  category: { label: '分类', defaultTitle: '分类', defaultValue: '自定义分类' },
  desc: { label: '描述', defaultTitle: '内容描述', defaultValue: '补充描述' },
  num: { label: '编号', defaultTitle: '编号', defaultValue: '01' },
  datetime: { label: '时间戳', defaultTitle: '时间戳', defaultValue: 'YYMMDD' },
}

export const DEFAULT_DATETIME_FORMAT = 'YYMMDD'

export const defaultSegments: SegmentConfig[] = [
  {
    id: '1',
    type: 'category',
    title: '大类',
    assignMode: '统一填写',
    assignValue: '设计',
    connector: '_',
    connectorCustom: '',
    wrap: '无',
    wrapCustom: '',
    numberFormat: '两位 01',
    datetimeFormat: DEFAULT_DATETIME_FORMAT,
    datetimeFormatCustom: '',
  },
  {
    id: '2',
    type: 'category',
    title: '风格组',
    assignMode: '统一填写',
    assignValue: '风格可爱+萌感',
    connector: '_',
    connectorCustom: '',
    wrap: '无',
    wrapCustom: '',
    numberFormat: '两位 01',
    datetimeFormat: DEFAULT_DATETIME_FORMAT,
    datetimeFormatCustom: '',
  },
  {
    id: '3',
    type: 'desc',
    title: '内容描述',
    assignMode: '各自描述',
    assignValue: '爆炸重击',
    connector: '无',
    connectorCustom: '',
    wrap: '[]',
    wrapCustom: '',
    primaryDescription: true,
    numberFormat: '两位 01',
    datetimeFormat: DEFAULT_DATETIME_FORMAT,
    datetimeFormatCustom: '',
  },
  {
    id: '4',
    type: 'num',
    title: '编号',
    assignMode: '起始编号',
    assignValue: '01',
    connector: '_',
    connectorCustom: '',
    wrap: '无',
    wrapCustom: '',
    numberFormat: '两位 01',
    datetimeFormat: DEFAULT_DATETIME_FORMAT,
    datetimeFormatCustom: '',
  },
]

export function applyWrapChoice(value: string, wrap: string, wrapCustom = '') {
  const safeValue = String(value ?? '')
  if (wrap === '[]') return `[${safeValue}]`
  if (wrap === '()') return `(${safeValue})`
  if (wrap === '【】') return `【${safeValue}】`
  if (wrap === '<>') return `<${safeValue}>`
  if (wrap === '自定义') {
    const custom = String(wrapCustom ?? '')
    if (!custom) return safeValue
    const [left = '', right = ''] = custom.split('|')
    return `${left}${safeValue}${right}`
  }
  return safeValue
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

export function createBatchId() {
  return `batch-${Date.now()}`
}

function padDatePart(value: number) {
  return String(value).padStart(2, '0')
}

export function sanitizeDatetimeFormat(value: string) {
  return String(value ?? '')
    .replace(/[\\/:*?"<>|]/g, '')
    .replace(/\s+/g, '')
    .trim()
}

export function getSegmentDatetimeFormat(segment: SegmentConfig) {
  const format =
    segment.datetimeFormat === '自定义'
      ? sanitizeDatetimeFormat(segment.datetimeFormatCustom)
      : sanitizeDatetimeFormat(segment.datetimeFormat)

  return format || DEFAULT_DATETIME_FORMAT
}

export function formatDatetimeValue(isoString: string, format = DEFAULT_DATETIME_FORMAT) {
  const date = new Date(isoString || Date.now())
  const safeDate = Number.isNaN(date.getTime()) ? new Date() : date
  const year = safeDate.getFullYear()
  const tokens: Record<string, string> = {
    YYYY: String(year),
    YY: String(year).slice(-2),
    MM: padDatePart(safeDate.getMonth() + 1),
    DD: padDatePart(safeDate.getDate()),
    HH: padDatePart(safeDate.getHours()),
    mm: padDatePart(safeDate.getMinutes()),
    ss: padDatePart(safeDate.getSeconds()),
  }

  return sanitizeFilePart(
    sanitizeDatetimeFormat(format || DEFAULT_DATETIME_FORMAT).replace(/YYYY|YY|MM|DD|HH|mm|ss/g, (token) => tokens[token] ?? token),
  )
}

export function resolveSegmentDatetimeValue(item: WorkbenchItem, segment: SegmentConfig) {
  return formatDatetimeValue(item.importedAt, getSegmentDatetimeFormat(segment))
}

export function createDemoItems(): WorkbenchItem[] {
  const importedAt = new Date().toISOString()
  return demoData.map((item, index) => ({
    id: index,
    l1: item.l1,
    l2: item.l2,
    l3: item.l3,
    desc: item.desc,
    num: item.num,
    status: item.status,
    audioName: item.desc || `素材${String(index + 1).padStart(2, '0')}`,
    ext: demoFormats[index] || 'wav',
    durationSec: demoDurations[index] || 0,
    sizeBytes: Math.round((demoSizesMb[index] || 0.8) * 1024 * 1024),
    workbenchStage: 'pending',
    checkedPending: Boolean(item.selected),
    checkedProcessed: false,
    processedName: '',
    processedMarkup: '',
    processedGroupKey: '',
    processedBaseStatus: item.status,
    processedSequence: 0,
    processedTouchedAt: 0,
    importedAt,
    processedParts: [],
    processedStatus: item.status,
    sourceRelativePath: `${item.desc || `素材${String(index + 1).padStart(2, '0')}`}.${demoFormats[index] || 'wav'}`,
    sourceHash: '',
    sourcePath: '',
    sourceDirPath: '',
    targetDirPath: '',
    targetFileName: '',
    targetRelativePath: '',
    outputPath: '',
    executionStatus: 'idle',
    executedAt: '',
    executionBatchId: '',
    executionError: '',
    fileHandle: null,
    playable: ['wav', 'mp3', 'ogg', 'flac', 'aif', 'aiff', 'm4a', 'aac'].includes(
      (demoFormats[index] || '').toLowerCase(),
    ),
  }))
}

export function createImportedItems(files: ImportedFileRecord[]): WorkbenchItem[] {
  const fallbackImportedAt = new Date().toISOString()
  return files.map((file, index) => ({
    id: Number(file.id || index + 1),
    l1: '',
    l2: '',
    l3: '',
    desc: file.audioName,
    num: '',
    status: 'wn',
    audioName: file.audioName,
    ext: file.ext,
    durationSec: 0,
    sizeBytes: file.sizeBytes,
    workbenchStage: 'pending',
    checkedPending: false,
    checkedProcessed: false,
    processedName: '',
    processedMarkup: '',
    processedGroupKey: '',
    processedBaseStatus: 'wn',
    processedSequence: 0,
    processedTouchedAt: 0,
    importedAt: file.importedAt || fallbackImportedAt,
    processedParts: [],
    processedStatus: 'wn',
    sourceRelativePath: file.sourceRelativePath,
    sourceHash: file.sourceHash,
    sourcePath: file.sourcePath,
    sourceDirPath: file.sourceDirPath,
    targetDirPath: file.sourceDirPath,
    targetFileName: '',
    targetRelativePath: '',
    outputPath: '',
    executionStatus: 'idle',
    executedAt: '',
    executionBatchId: '',
    executionError: '',
    fileHandle: null,
    playable: file.playable,
  }))
}

export function sanitizeFilePart(value: string) {
  return String(value ?? '')
    .replace(/[\\/:*?"<>|]/g, '')
    .replace(/\s+/g, ' ')
    .trim()
}

export function formatDuration(totalSeconds: number) {
  const safe = Math.max(0, Math.floor(totalSeconds || 0))
  const hours = String(Math.floor(safe / 3600)).padStart(2, '0')
  const minutes = String(Math.floor((safe % 3600) / 60)).padStart(2, '0')
  const seconds = String(safe % 60).padStart(2, '0')
  return `${hours}:${minutes}:${seconds}`
}

export function formatBytes(totalBytes: number) {
  const safe = Math.max(0, Number(totalBytes) || 0)
  if (safe >= 1024 * 1024 * 1024) return `${(safe / (1024 * 1024 * 1024)).toFixed(1)} GB`
  if (safe >= 1024 * 1024) return `${(safe / (1024 * 1024)).toFixed(1)} MB`
  if (safe >= 1024) return `${Math.round(safe / 1024)} KB`
  return `${safe} B`
}

export function formatClock(isoString: string) {
  if (!isoString) return '--:--:--'
  return new Date(isoString).toLocaleTimeString('zh-CN', { hour12: false })
}

export function formatDateTime(isoString: string) {
  if (!isoString) return ''
  return new Date(isoString).toLocaleString('zh-CN', { hour12: false })
}

export function getItemExt(name: string) {
  const idx = String(name || '').lastIndexOf('.')
  return idx >= 0 ? String(name).slice(idx + 1).toLowerCase() : ''
}

export function getItemStem(name: string) {
  const idx = String(name || '').lastIndexOf('.')
  return idx >= 0 ? String(name).slice(0, idx) : String(name || '')
}

export function getImportModeLabel(mode: ImportMode) {
  if (mode === 'recursive') return '包含子文件夹'
  if (mode === 'flat') return '仅当前层'
  return '演示数据'
}

export function getSummaryFilterLabel(filter: string | null) {
  if (filter === 'pending') return '待处理'
  if (filter === 'processed') return '已处理'
  if (filter === 'selected') return '选中'
  if (filter === 'cf') return '冲突'
  if (filter === 'wn') return '未分类'
  if (filter === 'ok') return '正常'
  return ''
}

export function sanitizeConnectorInput(value: string) {
  return String(value ?? '').replace(/[\\/:*?"<>|]/g, '').replace(/\s+/g, ' ')
}

export function hasUnsafeConnectorChars(value: string) {
  return /[\\/:*?"<>|]/.test(String(value ?? ''))
}

function getPrimaryDescriptionSegmentId(segments: SegmentConfig[]) {
  return segments.find((segment) => segment.type === 'desc' && segment.primaryDescription)?.id
    ?? segments.find((segment) => segment.type === 'desc')?.id
    ?? null
}

function getSegmentDescriptionValue(item: WorkbenchItem, segment: SegmentConfig, segmentIndex: number, segments: SegmentConfig[], calibrations: RuleCalibrationEntry[] = []) {
  const savedValue = item.descValues?.[segment.id]?.trim()
  if (savedValue) return savedValue

  const primaryDescriptionSegmentId = getPrimaryDescriptionSegmentId(segments)
  if (segment.assignMode === '各自描述') {
    if (segment.id === primaryDescriptionSegmentId) {
      return item.desc && item.desc !== item.audioName
        ? item.desc
        : resolveOriginalNameField(item, segmentIndex, segments, calibrations)
    }
    return resolveOriginalNameField(item, segmentIndex, segments, calibrations)
  }

  if (segment.assignMode === '映射原始文件名') {
    return resolveOriginalNameField(item, segmentIndex, segments, calibrations)
  }

  return segment.assignValue.trim() || segment.title.trim()
}

function isPrimaryDescriptionSegment(segment: SegmentConfig | undefined, segments: SegmentConfig[]) {
  if (!segment) return false
  return segment.type === 'desc' && segment.id === getPrimaryDescriptionSegmentId(segments)
}

export function getNormalizedConnector(segment: SegmentConfig, isLastSegment: boolean) {
  if (isLastSegment) return ''
  if (segment.connector === '无') return ''
  if (segment.connector === '自定义') return sanitizeConnectorInput(segment.connectorCustom)
  return segment.connector
}

export function computeBatchSummary(items: WorkbenchItem[]): WorkspaceSummary {
  const pending = items.filter((item) => item.workbenchStage === 'pending')
  const processed = items.filter((item) => item.workbenchStage === 'processed')
  const checkedPending = pending.filter((item) => item.checkedPending)
  const processedConflict = processed.filter((item) => item.processedStatus === 'cf').length
  const processedUnclassified = processed.filter((item) => item.processedStatus === 'wn').length
  const processedOk = processed.filter((item) => item.processedStatus === 'ok').length
  const totalDuration = items.reduce((sum, item) => sum + (item.durationSec || 0), 0)
  const totalSize = items.reduce((sum, item) => sum + (item.sizeBytes || 0), 0)

  return {
    pending,
    processed,
    checkedPending,
    processedConflict,
    processedUnclassified,
    processedOk,
    totalDuration,
    totalSize,
  }
}

interface BuildNameOptions {
  numberOffset?: number
  omitNumberSegments?: boolean
  omitSecondaryDescriptionSegments?: boolean
  calibrations?: RuleCalibrationEntry[]
}

const fallbackNameConnectors = ['_', '-', ' ']

function getOriginalNameConnectors(segments: SegmentConfig[]) {
  const ruleConnectors = segments
    .map((segment, index) => getNormalizedConnector(segment, index === segments.length - 1))
    .filter((connector) => connector.length > 0)

  return [...new Set([...ruleConnectors, ...fallbackNameConnectors])].sort((a, b) => b.length - a.length)
}

function escapeRegExp(value: string) {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function splitOriginalNameByRule(audioName: string, segments: SegmentConfig[]) {
  const stem = String(audioName ?? '').trim()
  if (!stem) return { parts: [] as string[], connector: '_' }

  for (const connector of getOriginalNameConnectors(segments)) {
    const parts = stem
      .split(connector)
      .map((part) => part.trim())
      .filter(Boolean)

    if (parts.length > 1) return { parts, connector }
  }

  return { parts: [stem], connector: '_' }
}

function splitOriginalNameIntoTokens(audioName: string, segments: SegmentConfig[]) {
  const stem = String(audioName ?? '').trim()
  if (!stem) return [] as string[]

  const connectors = getOriginalNameConnectors(segments)
    .filter((connector) => connector.length > 0)
    .map(escapeRegExp)

  if (!connectors.length) return [stem]

  return stem
    .split(new RegExp(connectors.join('|')))
    .map((part) => part.trim())
    .filter(Boolean)
}

function normalizeCalibrationTerm(value: string) {
  return String(value ?? '').trim().toLocaleLowerCase()
}

function isNumericPlaceholder(value: string) {
  return /^x+$/i.test(String(value ?? '').trim())
}

function matchesNumericPlaceholder(value: string, placeholder: string) {
  return new RegExp(`^\\d{${placeholder.trim().length}}$`).test(value.trim())
}

function buildResolvedSegmentValueMap(
  parts: string[],
  connector: string,
  segments: SegmentConfig[],
  calibratedValues: Map<string, string[]> = new Map(),
) {
  const resolvedValues = new Map<string, string>()

  calibratedValues.forEach((values, segmentId) => {
    const joined = values.join(connector).trim()
    if (joined) resolvedValues.set(segmentId, joined)
  })

  const unresolvedSegments = segments.filter((segment) => !resolvedValues.has(segment.id))
  let cursor = 0

  unresolvedSegments.forEach((segment, index) => {
    if (cursor >= parts.length) return
    const remainingPartCount = parts.length - cursor
    const laterUnresolvedCount = unresolvedSegments.length - index - 1
    const takeCount =
      segment.type === 'desc' && remainingPartCount > laterUnresolvedCount + 1
        ? remainingPartCount - laterUnresolvedCount
        : 1
    const value = parts.slice(cursor, cursor + takeCount).join(connector).trim()
    if (value) resolvedValues.set(segment.id, value)
    cursor += takeCount
  })

  return resolvedValues
}

function resolveCalibratedOriginalName(
  item: WorkbenchItem,
  segments: SegmentConfig[],
  calibrations: RuleCalibrationEntry[] = [],
) {
  const baseSplit = splitOriginalNameByRule(item.audioName, segments)
  const segmentValues = new Map<string, string[]>()
  const calibrationByTerm = new Map<string, RuleCalibrationEntry>()
  const numericPlaceholderCalibrations: RuleCalibrationEntry[] = []
  const segmentById = new Map(segments.map((segment) => [segment.id, segment]))
  let matchedCalibration = false

  calibrations.forEach((entry) => {
    const term = normalizeCalibrationTerm(entry.term)
    const segment = segmentById.get(entry.segmentId)
    if (!term || !segment) return
    if (segment.type === 'num' && isNumericPlaceholder(term)) {
      numericPlaceholderCalibrations.push(entry)
      return
    }
    calibrationByTerm.set(term, entry)
  })

  const split = numericPlaceholderCalibrations.length
    ? { ...baseSplit, parts: splitOriginalNameIntoTokens(item.audioName, segments) }
    : baseSplit

  const remainingParts = split.parts.filter((part) => {
    const exactCalibration = calibrationByTerm.get(normalizeCalibrationTerm(part))
    const numericCalibration = numericPlaceholderCalibrations.find((entry) => matchesNumericPlaceholder(part, entry.term))
    const calibration = exactCalibration ?? numericCalibration
    if (!calibration) return true
    matchedCalibration = true
    segmentValues.set(calibration.segmentId, [...(segmentValues.get(calibration.segmentId) ?? []), part])
    return false
  })

  return { ...split, segmentValues, remainingParts, matchedCalibration }
}

export function resolveOriginalNameField(
  item: WorkbenchItem,
  segmentIndex: number,
  segments: SegmentConfig[],
  calibrations: RuleCalibrationEntry[] = [],
) {
  const fallback = item.audioName.trim()
  const { parts, connector, segmentValues, remainingParts, matchedCalibration } = resolveCalibratedOriginalName(
    item,
    segments,
    calibrations,
  )
  if (!parts.length) return fallback

  const segment = segments[segmentIndex]
  const sourceParts = matchedCalibration ? remainingParts : parts
  const resolvedValues = buildResolvedSegmentValueMap(
    sourceParts,
    connector,
    segments,
    matchedCalibration ? segmentValues : undefined,
  )
  const resolvedValue = segment ? resolvedValues.get(segment.id)?.trim() : ''
  if (resolvedValue) return resolvedValue

  return parts[segmentIndex] || fallback
}

export function buildNameForItem(
  item: WorkbenchItem,
  indexInStage: number,
  segments: SegmentConfig[],
  options: BuildNameOptions = {},
) {
  let html = ''
  let text = ''
  const parts: ProcessedNamePart[] = []
  const primaryDescriptionSegmentId = getPrimaryDescriptionSegmentId(segments)
  const includedSegments = segments
    .map((segment, index) => ({ segment, index }))
    .filter(({ segment }) => {
      if (options.omitNumberSegments && segment.type === 'num') return false
      if (options.omitSecondaryDescriptionSegments && segment.type === 'desc' && segment.id !== primaryDescriptionSegmentId) {
        return false
      }
      return true
    })

  includedSegments.forEach(({ segment, index }, includedIndex) => {
    const isDesc = segment.type === 'desc'
    const isNum = segment.type === 'num'
    const isDatetime = segment.type === 'datetime'
    const wrapChoice = isDesc ? segment.wrap : '无'
    const isLastSegment = includedIndex === includedSegments.length - 1
    const joiner = getNormalizedConnector(segment, isLastSegment)
    let value = segment.assignValue?.trim() || segment.title
    let editValue: string | undefined
    let className = 'nf-desc'

    if (segment.type === 'category') {
      if (segment.assignMode === '映射原始文件名') {
        value = resolveOriginalNameField(item, index, segments, options.calibrations)
      }
      className = index === 0 ? 'nf-l1' : 'nf-l2'
    } else if (segment.type === 'desc') {
      value = getSegmentDescriptionValue(item, segment, index, segments, options.calibrations)
      editValue = value
      value = applyWrapChoice(value, wrapChoice, segment.wrapCustom)
      className = 'nf-desc'
    } else if (isNum) {
      const numberStart = (segment.assignValue || '01').replace(/[^\d]/g, '')
      const parsedStart = Number(numberStart || '1')
      const digits = segment.numberFormat.includes('0001') ? 4 : segment.numberFormat.includes('001') ? 3 : 2
      const calibratedNumber = resolveOriginalNameField(item, index, segments, options.calibrations)
      const currentNum = /^\d+$/.test(calibratedNumber)
        ? calibratedNumber
        : (() => {
            const numberOffset = options.numberOffset ?? indexInStage
            return options.numberOffset === undefined
              ? String(item.num || parsedStart + numberOffset).replace(/[^\d]/g, '') || String(parsedStart + numberOffset)
              : String(parsedStart + numberOffset)
          })()
      value = currentNum.padStart(digits, '0')
      className = 'nf-num'
    } else if (isDatetime) {
      value = resolveSegmentDatetimeValue(item, segment)
      className = 'nf-datetime'
    }

    const safeValue = sanitizeFilePart(value) || '未命名'
    html += `<span class="${className}">${safeValue}</span>`
    text += safeValue
    parts.push({
      key: `${segment.id}-${index}`,
      segmentId: segment.id,
      type: segment.type,
      label: segment.title,
      value: safeValue,
      editValue: segment.type === 'desc' && segment.assignMode === '各自描述' ? editValue : undefined,
      editable: segment.type === 'desc' && segment.assignMode === '各自描述',
    })

    if (!isLastSegment && joiner) {
      const safeJoiner = sanitizeConnectorInput(joiner)
      html += `<span class="nf-sep">${safeJoiner}</span>`
      text += joiner
      parts.push({
        key: `${segment.id}-${index}-sep`,
        type: 'separator',
        label: '连接符',
        value: safeJoiner,
        editable: false,
      })
    }
  })

  return { html, text, parts }
}

export function buildNameGroupKeyForItem(
  item: WorkbenchItem,
  segments: SegmentConfig[],
  calibrations: RuleCalibrationEntry[] = [],
) {
  const built = buildNameForItem(item, 0, segments, {
    omitNumberSegments: true,
    omitSecondaryDescriptionSegments: true,
    calibrations,
  })
  return built.text || '__empty-name__'
}

export function rebuildProcessedItemFromParts(item: WorkbenchItem, segments: SegmentConfig[] = []) {
  const text = item.processedParts.map((part) => part.value).join('')
  item.processedName = text
  item.processedMarkup = item.processedParts
    .map((part) =>
      part.type === 'separator'
        ? `<span class="nf-sep">${part.value}</span>`
        : `<span class="${part.type === 'category' ? 'nf-l1' : part.type === 'num' ? 'nf-num' : part.type === 'datetime' ? 'nf-datetime' : 'nf-desc'}">${part.value}</span>`,
    )
    .join('')
  const primaryDescriptionSegmentId = getPrimaryDescriptionSegmentId(segments)
  item.processedGroupKey =
    item.processedParts
      .filter((part) => part.type !== 'num' && (part.type !== 'desc' || !segments.length || part.segmentId === primaryDescriptionSegmentId))
      .map((part) => part.value)
      .join('') || item.processedName || '__empty-name__'
}

export function updateProcessedItemEditableDescription(item: WorkbenchItem, segmentId: string, nextValue: string, segments: SegmentConfig[] = []) {
  const editablePart = item.processedParts.find((part) => part.editable && part.segmentId === segmentId)
  if (!editablePart) return

  const safeNextValue = sanitizeFilePart(nextValue) || 'untitled'
  const previousEditValue = sanitizeFilePart(editablePart.editValue ?? '')
  const previousDisplayValue = editablePart.value

  editablePart.editValue = nextValue
  editablePart.value =
    previousEditValue && previousDisplayValue.includes(previousEditValue)
      ? previousDisplayValue.replace(previousEditValue, safeNextValue)
      : safeNextValue

  const segment = segments.find((entry) => entry.id === segmentId)
  if (segment) {
    if (!item.descValues) item.descValues = {}
    item.descValues[segmentId] = nextValue
    if (isPrimaryDescriptionSegment(segment, segments)) {
      item.desc = nextValue
    }
  }

  rebuildProcessedItemFromParts(item, segments)
}

function resolveRequiredCategoryValue(
  item: WorkbenchItem,
  segment: SegmentConfig,
  categoryIndex: number,
  segments: SegmentConfig[],
  calibrations: RuleCalibrationEntry[],
) {
  if (segment.assignMode === '映射原始文件名') {
    const segmentIndex = segments.findIndex((entry) => entry.id === segment.id)
    return segmentIndex >= 0 ? resolveOriginalNameField(item, segmentIndex, segments, calibrations) : item.audioName.trim()
  }
  if (segment.assignMode === '统一填写') return segment.assignValue.trim()
  if (categoryIndex === 0) return item.l1.trim()
  if (categoryIndex === 1) return item.l2.trim()
  return item.l3.trim()
}

function hasRequiredRuleCategories(
  item: WorkbenchItem,
  segments: SegmentConfig[],
  calibrations: RuleCalibrationEntry[] = [],
) {
  let categoryIndex = 0
  let hasCategoryRule = false

  for (const segment of segments) {
    if (segment.type !== 'category') continue
    hasCategoryRule = true
    const value = resolveRequiredCategoryValue(item, segment, categoryIndex, segments, calibrations)
    categoryIndex += 1
    if (!value) return false
  }

  return hasCategoryRule ? true : [item.l1, item.l2, item.l3].some(Boolean)
}

export function recomputeProcessedTargetsAndStatuses(
  items: WorkbenchItem[],
  segments: SegmentConfig[],
  preserveStructure = true,
  calibrations: RuleCalibrationEntry[] = [],
) {
  const processed = items.filter((item) => item.workbenchStage === 'processed')
  const originalIndex = new Map<number, number>()
  processed.forEach((item, index) => {
    originalIndex.set(item.id, index)
  })
  const groups = new Map<string, WorkbenchItem[]>()

  processed
    .forEach((item) => {
      const groupKey = buildNameGroupKeyForItem(item, segments, calibrations)
      item.processedGroupKey = groupKey
      groups.set(groupKey, [...(groups.get(groupKey) ?? []), item])
    })

  groups.forEach((groupItems) => {
    groupItems
      .sort((a, b) => {
        const touchedDelta = (a.processedTouchedAt || 0) - (b.processedTouchedAt || 0)
        if (touchedDelta !== 0) return touchedDelta
        return (originalIndex.get(a.id) ?? 0) - (originalIndex.get(b.id) ?? 0)
      })
      .forEach((item, index) => {
        const numberOffset = index
        const built = buildNameForItem(item, numberOffset, segments, { numberOffset, calibrations })
        item.processedSequence = numberOffset + 1
        item.processedName = built.text
        item.processedMarkup = built.html
        item.processedParts = built.parts
        item.processedBaseStatus = hasRequiredRuleCategories(item, segments, calibrations) ? 'ok' : 'wn'
      })
  })

  const targetCount = new Map<string, number>()

  processed.forEach((item) => {
    const safeBase = sanitizeFilePart(item.processedName || item.audioName || '未命名文件') || '未命名文件'
    const extSuffix = item.ext ? `.${item.ext}` : ''
    item.targetDirPath = preserveStructure ? item.sourceDirPath || '' : ''
    item.targetFileName = `${safeBase}${extSuffix}`
    item.targetRelativePath = item.targetDirPath ? `${item.targetDirPath}/${item.targetFileName}` : item.targetFileName
    targetCount.set(item.targetRelativePath, (targetCount.get(item.targetRelativePath) || 0) + 1)
  })

  processed.forEach((item) => {
    const baseStatus =
      item.processedBaseStatus && item.processedBaseStatus !== 'cf'
        ? item.processedBaseStatus
        : item.processedStatus === 'wn'
          ? 'wn'
          : 'ok'
    item.processedStatus = baseStatus
    if (item.targetRelativePath && (targetCount.get(item.targetRelativePath) || 0) > 1) {
      item.processedStatus = 'cf'
    }
  })
}

export function createPresetEntry(
  id: number,
  name: string,
  snapshot: { name?: string; segments: SegmentConfig[]; calibrations?: RuleCalibrationEntry[] },
): PresetEntry {
  return { id, name, snapshot: clone({ name, calibrations: [], ...snapshot }) }
}

export function createInitialPresets(): PresetEntry[] {
  const currentConfig = { name: '标准四段', segments: clone(defaultSegments) }
  const shortConfig = {
    name: '短命名三段',
    segments: clone(defaultSegments).filter((segment) => segment.type !== 'category' || segment.id !== '2'),
  }
  const platformConfig = {
    name: '平台通用',
    segments: clone(defaultSegments).map((segment) =>
      segment.id === '2' ? { ...segment, assignValue: '平台通用' } : segment,
    ),
  }

  return [
    createPresetEntry(1, '标准四段', currentConfig),
    createPresetEntry(2, '短命名三段', shortConfig),
    createPresetEntry(3, '平台通用', platformConfig),
  ]
}

export function addConsoleLog(
  logs: ConsoleLogEntry[],
  nextId: number,
  level: ConsoleLogEntry['level'],
  action: string,
  message: string,
  payload: Record<string, unknown> | null = null,
  code?: string,
) {
  return [
    {
      id: nextId,
      timestamp: new Date().toISOString(),
      level,
      action,
      message,
      code,
      payload,
    },
    ...logs,
  ]
}

export function buildExportBundle(params: {
  createdAt?: string
  batchId: string
  batchMeta: BatchMeta
  importMode: ImportMode
  rootName: string
  items: WorkbenchItem[]
  logs: ConsoleLogEntry[]
  exportMode?: ExportBundle['exportMode']
  outputPath?: string
  logFilenames?: string[]
  executionSummary?: ExportBundle['executionSummary']
}): ExportBundle {
  const summary = computeBatchSummary(params.items)

  return {
    createdAt: params.createdAt || new Date().toISOString(),
    batchId: params.batchId,
    batchName: params.batchMeta.batchName,
    note: params.batchMeta.note,
    importMode: params.importMode,
    rootName: params.rootName,
    exportMode: params.exportMode || 'log-only',
    outputPath: params.outputPath || '',
    logFilenames: [...(params.logFilenames || [])],
    executionSummary: params.executionSummary || {
      total: 0,
      succeeded: 0,
      failed: 0,
    },
    summary: {
      pendingCount: summary.pending.length,
      processedCount: summary.processed.length,
      checkedPendingCount: summary.checkedPending.length,
      conflictCount: summary.processedConflict,
      warningCount: summary.processedUnclassified,
      okCount: summary.processedOk,
      totalDuration: formatDuration(summary.totalDuration),
      totalSize: formatBytes(summary.totalSize),
    },
    logs: clone(params.logs),
    items: clone(params.items),
  }
}

export function bundleToCsv(bundle: ExportBundle) {
  const rows = [
    [
      'sourceName',
      'sourcePath',
      'sourceRelativePath',
      'targetDirPath',
      'targetFileName',
      'targetRelativePath',
      'outputPath',
      'processedStatus',
      'executionStatus',
      'executedAt',
      'executionBatchId',
      'executionError',
    ],
  ]

  bundle.items.forEach((item) => {
    rows.push([
      `${item.audioName}.${item.ext}`,
      item.sourcePath,
      item.sourceRelativePath,
      item.targetDirPath,
      item.targetFileName,
      item.targetRelativePath,
      item.outputPath,
      item.processedStatus,
      item.executionStatus,
      item.executedAt,
      item.executionBatchId,
      item.executionError,
    ])
  })

  return rows.map((row) => row.map((value) => `"${String(value ?? '').replace(/"/g, '""')}"`).join(',')).join('\n')
}

export function bundleToMarkdown(bundle: ExportBundle) {
  const destination = bundle.outputPath || '(not available)'
  const logFiles = bundle.logFilenames.length ? bundle.logFilenames.join(', ') : '(none)'
  const lines = [
    `# ${bundle.batchName}`,
    '',
    '## Batch Summary',
    '',
    `- Batch ID: ${bundle.batchId}`,
    `- Root: ${bundle.rootName}`,
    `- Import mode: ${getImportModeLabel(bundle.importMode)}`,
    `- Export mode: ${bundle.exportMode}`,
    `- Output path: ${destination}`,
    `- Created at: ${formatDateTime(bundle.createdAt)}`,
    `- Pending: ${bundle.summary.pendingCount}`,
    `- Processed: ${bundle.summary.processedCount}`,
    `- Conflicts: ${bundle.summary.conflictCount}`,
    `- Warnings: ${bundle.summary.warningCount}`,
    `- OK: ${bundle.summary.okCount}`,
    `- Execution: ${bundle.executionSummary.succeeded}/${bundle.executionSummary.total} succeeded, ${bundle.executionSummary.failed} failed`,
    `- Console log entries: ${bundle.logs.length}`,
    `- File records: ${bundle.items.length}`,
    '',
    '## Export Destination',
    '',
    `- Output path: ${destination}`,
    `- Export mode: ${bundle.exportMode}`,
    `- Log files: ${logFiles}`,
    '',
    '## Log Files',
    '',
    ...(bundle.logFilenames.length ? bundle.logFilenames.map((filename) => `- ${filename}`) : ['- (none)']),
    '',
    '## Note',
    '',
    bundle.note || '(none)',
    '',
    '## File Name List',
    '',
    ...(bundle.items.length
      ? bundle.items.map((item, index) => {
          const source = item.sourceRelativePath || item.sourcePath || `${item.audioName}.${item.ext}`
          const target = item.targetRelativePath || item.targetFileName || '(not generated)'
          const output = item.outputPath || bundle.outputPath || '(not exported)'
          return `${index + 1}. ${source} -> ${target} -> ${output}`
        })
      : ['- (none)']),
    '',
    '## Files',
    '',
    '| Source file | Source relative path | Target file | Target relative path | Output path | Status | Error |',
    '| --- | --- | --- | --- | --- | --- | --- |',
    ...bundle.items
      .map((item) =>
        [
          `${item.audioName}.${item.ext}`,
          item.sourceRelativePath || item.sourcePath || '',
          item.targetFileName,
          item.targetRelativePath,
          item.outputPath,
          item.executionStatus,
          item.executionError,
        ]
          .map((value) => String(value || '').replace(/\|/g, '\\|'))
          .join(' | '),
      )
      .map((row) => `| ${row} |`),
    '',
    '## Console Logs',
    '',
    ...(bundle.logs.length
      ? bundle.logs.map((log) => {
          const payload = log.payload ? ` payload=${JSON.stringify(log.payload)}` : ''
          const code = log.code ? ` code=${log.code}` : ''
          return `- [${formatDateTime(log.timestamp)}] ${log.level.toUpperCase()} ${log.action}${code}: ${log.message}${payload}`
        })
      : ['- (none)']),
  ]

  return lines.join('\n')
}

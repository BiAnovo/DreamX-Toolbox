<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import ThemedSelect from '../components/ThemedSelect.vue'
import { errorCodeCatalog, errorCodeModules } from '../services/errorCodes'
import { resolveOriginalNameField, sanitizeConnectorInput } from '../services/workspacePrototype'
import type { ImportMode, RuleCalibrationEntry, SegmentConfig, SelectOption, WorkbenchItem } from '../types/workspace'

import { useWorkspaceStore } from '../stores/workspace'

const workspaceStore = useWorkspaceStore()

const processedConflictCount = computed(() => workspaceStore.summary.processedConflict)
const processedWarningCount = computed(() => workspaceStore.summary.processedUnclassified)
const processedOkCount = computed(() => workspaceStore.summary.processedOk)
const isBusy = computed(() => workspaceStore.isBusy)
const canExportLogs = computed(() =>
  Boolean(workspaceStore.summary.processed.length || workspaceStore.consoleLogs.length || workspaceStore.lastExportBundle),
)
const summaryProgressPercent = computed(() => {
  if (workspaceStore.isImporting) return workspaceStore.importProgressPercent
  if (workspaceStore.isExporting) return workspaceStore.exportProgressPercent
  return workspaceStore.items.length ? Math.round((workspaceStore.summary.processed.length / workspaceStore.items.length) * 100) : 0
})
const summaryProgressLabel = computed(() => {
  if (workspaceStore.isImporting) return workspaceStore.importProgressLabel || '导入中...'
  if (workspaceStore.isExporting) return workspaceStore.exportProgressLabel || '导出中...'
  return ''
})
const errorCodeGroups = computed(() =>
  errorCodeModules
    .map((module) => ({
      module,
      entries: errorCodeCatalog.filter((entry) => entry.module === module),
    }))
    .filter((group) => group.entries.length),
)

const pendingToggleAllState = computed(() => {
  const total = workspaceStore.visiblePendingItems.length
  const checked = workspaceStore.visiblePendingItems.filter((item: WorkbenchItem) => item.checkedPending).length
  return {
    on: total > 0 && checked === total,
    partial: checked > 0 && checked < total,
  }
})

const processedToggleAllState = computed(() => {
  const total = workspaceStore.visibleProcessedItems.length
  const checked = workspaceStore.visibleProcessedItems.filter((item: WorkbenchItem) => item.checkedProcessed).length
  return {
    on: total > 0 && checked === total,
    partial: checked > 0 && checked < total,
  }
})

const canDeletePreset = computed(() => workspaceStore.presets.length > 1)
const importScope = ref<ImportMode>('flat')
const filePickerRef = ref<HTMLInputElement | null>(null)
const pendingDropActive = ref(false)
const segmentFlowRef = ref<HTMLElement | null>(null)
const presetMenuButtonRef = ref<HTMLButtonElement | null>(null)
const presetMenuRef = ref<HTMLElement | null>(null)
const floatingTipRef = ref<HTMLElement | null>(null)
const canScrollSegmentsLeft = ref(false)
const canScrollSegmentsRight = ref(false)
const consoleDrawerOpen = ref(false)
const consoleDrawerHeight = ref(280)
const isResizingConsoleDrawer = ref(false)
const draggedSegmentIndex = ref<number | null>(null)
const activeSegmentId = ref<string | null>(null)
const segmentPopoverStyle = ref<Record<string, string>>({})
const presetMenuStyle = ref<Record<string, string>>({})
const floatingTip = ref('')
const floatingTipStyle = ref<Record<string, string>>({})
const editingSegmentId = ref<string | null>(null)
const presetRenameDraft = ref('')
const presetRenameInputRef = ref<HTMLInputElement | null>(null)
const editingPresetName = ref(false)
const droppedEntries = ref<DroppedFileSystemEntry[]>([])
const dropImportModalOpen = ref(false)
let dragPlaceholderEl: HTMLDivElement | null = null
let segmentDragHandleArmed: boolean = false
const CONSOLE_DRAWER_DEFAULT_HEIGHT = 280
const MIN_CONSOLE_DRAWER_HEIGHT = 140
const CONSOLE_DRAWER_CLOSE_THRESHOLD = 84
const MAX_CONSOLE_DRAWER_VIEWPORT_RATIO = 0.55
let consoleDrawerDragMode: 'resize' | 'restore' | null = null
let consoleDrawerDragStartY = 0
let consoleDrawerDragStartHeight = CONSOLE_DRAWER_DEFAULT_HEIGHT
let consoleDrawerMoved = false
let floatingTipAnchor: HTMLElement | null = null

interface DroppedFileSystemEntry extends FileSystemEntry {}

interface DroppedFileEntry extends DroppedFileSystemEntry {
  file(successCallback: (file: File) => void, errorCallback?: (error: unknown) => void): void
}

interface DroppedDirectoryReader {
  readEntries(successCallback: (entries: DroppedFileSystemEntry[]) => void, errorCallback?: (error: unknown) => void): void
}

interface DroppedDirectoryEntry extends DroppedFileSystemEntry {
  createReader(): DroppedDirectoryReader
}

type DroppedDataTransferItem = DataTransferItem & {
  webkitGetAsEntry?: () => DroppedFileSystemEntry | null
}

type FileWithRelativePath = File & {
  webkitRelativePath?: string
}

const presetOptions = computed<SelectOption[]>(() =>
  workspaceStore.presetSelectOptions.map((preset) => ({
    label: preset.displayName,
    value: preset.id,
  })),
)

const calibrationSegmentOptions = computed<SelectOption[]>(() =>
  workspaceStore.segments
    .filter((segment: SegmentConfig) => segment.type !== 'datetime')
    .map((segment: SegmentConfig) => ({
      label: `${segment.title} · ${getSegmentTypeLabel(segment.type)}`,
      value: segment.id,
    })),
)

const perItemDescriptionSegments = computed(() =>
  workspaceStore.segments.filter(
    (segment: SegmentConfig) => segment.type === 'desc' && segment.assignMode === '各自描述',
  ),
)

function getSegmentTypeLabel(type: SegmentConfig['type']) {
  if (type === 'category') return '分类'
  if (type === 'desc') return '描述'
  if (type === 'num') return '编号'
  return '时间戳'
}

function getSegmentTypeTip(type: SegmentConfig['type']) {
  if (type === 'category') {
    return '适合承载大类、风格组等稳定字段，通常配合统一填写或映射原始文件名使用。'
  }
  if (type === 'desc') {
    return '描述片段通常承载内容关键词，可包裹成 []、() 等格式，并支持直接映射原始文件名。'
  }
  if (type === 'num') {
    return '编号用于生成顺序序号，位数和起始值会参与预览与右侧已处理结果的命名计算。'
  }
  return '时间戳使用素材导入时间生成日期、时间或日期时间，可通过预设或自定义格式控制输出。'
}

function isPrimaryDescriptionSegment(segmentId: string) {
  return (
    workspaceStore.segments.find((segment: SegmentConfig) => segment.type === 'desc' && segment.primaryDescription)?.id
    ?? perItemDescriptionSegments.value[0]?.id
    ?? ''
  ) === segmentId
}

function isPrimaryDescriptionCapsule(segment: SegmentConfig) {
  return segment.type === 'desc' && isPrimaryDescriptionSegment(segment.id)
}

function getPerItemDescriptionValue(item: WorkbenchItem, segment: SegmentConfig) {
  const savedValue = item.descValues?.[segment.id]?.trim()
  if (savedValue) return savedValue

  const segmentIndex = workspaceStore.segments.findIndex((entry: SegmentConfig) => entry.id === segment.id)
  const fallbackValue =
    segmentIndex >= 0
      ? resolveOriginalNameField(item, segmentIndex, workspaceStore.segments, workspaceStore.ruleCalibrations)
      : item.audioName

  if (isPrimaryDescriptionSegment(segment.id)) {
    return item.desc?.trim() || fallbackValue
  }

  return fallbackValue
}

function getPendingDescriptionSeparator(segment: SegmentConfig, index: number) {
  if (index >= perItemDescriptionSegments.value.length - 1) return ''
  if (segment.connector === '无') return ''
  if (segment.connector === '自定义') return sanitizeConnectorInput(segment.connectorCustom)
  return segment.connector
}

const droppedDirectoryCount = computed(() => droppedEntries.value.filter((entry) => entry.isDirectory).length)
const categoryAssignModeOptions: SelectOption[] = [
  { label: '统一填写', value: '统一填写' },
  { label: '映射原始文件名', value: '映射原始文件名' },
]

const descAssignModeOptions: SelectOption[] = [
  { label: '各自描述', value: '各自描述' },
  { label: '映射原始文件名', value: '映射原始文件名' },
  { label: '统一填写', value: '统一填写' },
]

const numAssignModeOptions: SelectOption[] = [
  { label: '起始编号', value: '起始编号' },
]

const datetimeFormatOptions: SelectOption[] = [
  { label: 'YYMMDD', value: 'YYMMDD' },
  { label: 'YYYY-MM-DD', value: 'YYYY-MM-DD' },
  { label: 'HH-mm-ss', value: 'HH-mm-ss' },
  { label: 'YYMMDD_HHmmss', value: 'YYMMDD_HHmmss' },
  { label: '自定义', value: '自定义' },
]

const consoleDrawerStyle = computed(() => ({
  height: consoleDrawerOpen.value ? `${consoleDrawerHeight.value}px` : '0px',
}))

function clampNumber(value: number, min: number, max: number) {
  return Math.min(max, Math.max(min, value))
}

function getMaxConsoleDrawerHeight() {
  return Math.max(
    MIN_CONSOLE_DRAWER_HEIGHT,
    Math.round(window.innerHeight * MAX_CONSOLE_DRAWER_VIEWPORT_RATIO),
  )
}

function normalizeConsoleDrawerHeight(height: number) {
  return clampNumber(Math.round(height), MIN_CONSOLE_DRAWER_HEIGHT, getMaxConsoleDrawerHeight())
}

function updatePresetMenuPosition() {
  if (!workspaceStore.modalState.presetMenu) return
  const button = presetMenuButtonRef.value
  if (!button) return

  const rect = button.getBoundingClientRect()
  const margin = 12
  const menuWidth = Math.max(176, presetMenuRef.value?.offsetWidth || 176)
  const availableBelow = window.innerHeight - rect.bottom - margin
  const availableAbove = rect.top - margin
  const preferAbove = availableBelow < 190 && availableAbove > availableBelow
  const maxHeight = Math.max(120, Math.floor((preferAbove ? availableAbove : availableBelow) - 4))
  const left = clampNumber(rect.right - menuWidth, margin, window.innerWidth - menuWidth - margin)

  presetMenuStyle.value = {
    left: `${Math.round(left)}px`,
    top: preferAbove ? 'auto' : `${Math.round(rect.bottom + 8)}px`,
    bottom: preferAbove ? `${Math.round(window.innerHeight - rect.top + 8)}px` : 'auto',
    minWidth: `${Math.round(menuWidth)}px`,
    maxHeight: `${maxHeight}px`,
  }
}

function togglePresetMenuFromButton(event: Event) {
  event.stopPropagation()
  workspaceStore.togglePresetMenu()
  if (workspaceStore.modalState.presetMenu) void nextTick(updatePresetMenuPosition)
}

function handlePresetMenuOutsidePointer(event: PointerEvent) {
  if (!workspaceStore.modalState.presetMenu) return
  const target = event.target as Node | null
  if (target && presetMenuButtonRef.value?.contains(target)) return
  if (target && presetMenuRef.value?.contains(target)) return
  workspaceStore.closePresetMenu()
}

function getFloatingTipTarget(target: EventTarget | null) {
  if (!(target instanceof HTMLElement)) return null
  return target.closest<HTMLElement>('.console-icon-btn[data-tip], .console-drawer-resize-handle[data-tip], .console-drawer-restore[data-tip]')
}

function updateFloatingTipPosition(anchor = floatingTipAnchor) {
  if (!anchor || !floatingTip.value) return
  const tip = floatingTipRef.value
  if (!tip) return

  const rect = anchor.getBoundingClientRect()
  const margin = 8
  const gap = 8
  const tipWidth = tip.offsetWidth || 120
  const tipHeight = tip.offsetHeight || 28
  const availableBelow = window.innerHeight - rect.bottom - margin
  const availableAbove = rect.top - margin
  const placeBelow = availableBelow >= tipHeight + gap || availableBelow > availableAbove
  const left = clampNumber(rect.left + rect.width / 2 - tipWidth / 2, margin, window.innerWidth - tipWidth - margin)
  const top = placeBelow
    ? Math.min(window.innerHeight - tipHeight - margin, rect.bottom + gap)
    : Math.max(margin, rect.top - tipHeight - gap)

  floatingTipStyle.value = {
    left: `${Math.round(left)}px`,
    top: `${Math.round(top)}px`,
  }
}

function showFloatingTip(anchor: HTMLElement) {
  const tip = anchor.dataset.tip
  if (!tip || anchor.hasAttribute('disabled')) return
  floatingTipAnchor = anchor
  floatingTip.value = tip
  void nextTick(() => updateFloatingTipPosition(anchor))
}

function hideFloatingTip(anchor?: HTMLElement | null) {
  if (anchor && floatingTipAnchor && anchor !== floatingTipAnchor) return
  floatingTipAnchor = null
  floatingTip.value = ''
  floatingTipStyle.value = {}
}

function handleFloatingTipPointerOver(event: PointerEvent) {
  const anchor = getFloatingTipTarget(event.target)
  if (!anchor || (event.relatedTarget instanceof Node && anchor.contains(event.relatedTarget))) return
  showFloatingTip(anchor)
}

function handleFloatingTipPointerOut(event: PointerEvent) {
  const anchor = getFloatingTipTarget(event.target)
  if (!anchor || (event.relatedTarget instanceof Node && anchor.contains(event.relatedTarget))) return
  hideFloatingTip(anchor)
}

function handleFloatingTipFocusIn(event: FocusEvent) {
  const anchor = getFloatingTipTarget(event.target)
  if (anchor) showFloatingTip(anchor)
}

function handleFloatingTipFocusOut(event: FocusEvent) {
  const anchor = getFloatingTipTarget(event.target)
  if (anchor) hideFloatingTip(anchor)
}

function openConsoleDrawer(height = CONSOLE_DRAWER_DEFAULT_HEIGHT) {
  consoleDrawerOpen.value = true
  consoleDrawerHeight.value = normalizeConsoleDrawerHeight(height)
}

function closeConsoleDrawer() {
  consoleDrawerOpen.value = false
}

function handleConsoleDrawerPointerMove(event: PointerEvent) {
  if (!consoleDrawerDragMode) return
  const upwardDelta = consoleDrawerDragStartY - event.clientY
  if (Math.abs(upwardDelta) > 3) consoleDrawerMoved = true
  const nextHeight = consoleDrawerDragStartHeight + upwardDelta

  if (consoleDrawerDragMode === 'restore') {
    if (upwardDelta > 3) {
      consoleDrawerOpen.value = true
      consoleDrawerHeight.value = normalizeConsoleDrawerHeight(MIN_CONSOLE_DRAWER_HEIGHT + upwardDelta)
    }
    return
  }

  if (nextHeight <= CONSOLE_DRAWER_CLOSE_THRESHOLD) {
    consoleDrawerOpen.value = false
    return
  }

  consoleDrawerOpen.value = true
  consoleDrawerHeight.value = normalizeConsoleDrawerHeight(nextHeight)
}

function finishConsoleDrawerResize() {
  if (!consoleDrawerDragMode) return
  consoleDrawerDragMode = null
  isResizingConsoleDrawer.value = false
  document.body.classList.remove('is-console-drawer-resizing')
  window.removeEventListener('pointermove', handleConsoleDrawerPointerMove)
  window.removeEventListener('pointerup', finishConsoleDrawerResize)
  window.removeEventListener('pointercancel', finishConsoleDrawerResize)
}

function beginConsoleDrawerResize(event: PointerEvent) {
  if (event.button !== 0) return
  consoleDrawerDragMode = 'resize'
  consoleDrawerDragStartY = event.clientY
  consoleDrawerDragStartHeight = consoleDrawerHeight.value
  consoleDrawerMoved = false
  isResizingConsoleDrawer.value = true
  document.body.classList.add('is-console-drawer-resizing')
  window.addEventListener('pointermove', handleConsoleDrawerPointerMove)
  window.addEventListener('pointerup', finishConsoleDrawerResize)
  window.addEventListener('pointercancel', finishConsoleDrawerResize)
}

function beginConsoleDrawerRestoreDrag(event: PointerEvent) {
  if (event.button !== 0) return
  consoleDrawerDragMode = 'restore'
  consoleDrawerDragStartY = event.clientY
  consoleDrawerDragStartHeight = MIN_CONSOLE_DRAWER_HEIGHT
  consoleDrawerMoved = false
  isResizingConsoleDrawer.value = true
  document.body.classList.add('is-console-drawer-resizing')
  window.addEventListener('pointermove', handleConsoleDrawerPointerMove)
  window.addEventListener('pointerup', finishConsoleDrawerResize)
  window.addEventListener('pointercancel', finishConsoleDrawerResize)
}

function handleConsoleDrawerHandleClick() {
  if (consoleDrawerMoved) {
    consoleDrawerMoved = false
    return
  }
  openConsoleDrawer(consoleDrawerHeight.value || CONSOLE_DRAWER_DEFAULT_HEIGHT)
}

function handleWorkspaceWindowResize() {
  consoleDrawerHeight.value = normalizeConsoleDrawerHeight(consoleDrawerHeight.value)
  updateSegmentScrollButtons()
  updateSegmentPopoverPosition()
  updatePresetMenuPosition()
  updateFloatingTipPosition()
}

function updateSegmentScrollButtons() {
  const flow = segmentFlowRef.value
  if (!flow) return
  const maxScrollLeft = Math.max(0, flow.scrollWidth - flow.clientWidth)
  canScrollSegmentsLeft.value = flow.scrollLeft > 1
  canScrollSegmentsRight.value = flow.scrollLeft < maxScrollLeft - 1
}

function handleSegmentFlowScroll() {
  updateSegmentScrollButtons()
  updateSegmentPopoverPosition()
}

function scrollSegments(direction: 'left' | 'right') {
  const flow = segmentFlowRef.value
  if (!flow) return
  const delta = Math.max(180, flow.clientWidth * 0.7) * (direction === 'left' ? -1 : 1)
  flow.scrollBy({ left: delta, behavior: 'smooth' })
  window.setTimeout(updateSegmentScrollButtons, 180)
}

const wrapOptions: SelectOption[] = [
  { label: '[]', value: '[]' },
  { label: '()', value: '()' },
  { label: '【】', value: '【】' },
  { label: '<>', value: '<>' },
  { label: '无', value: '无' },
  { label: '自定义', value: '自定义' },
]

const descConnectorOptions: SelectOption[] = [
  { label: '无', value: '无' },
  { label: '_', value: '_' },
  { label: '-', value: '-' },
  { label: '空格', value: ' ' },
  { label: '自定义', value: '自定义' },
]

const standardConnectorOptions: SelectOption[] = [
  { label: '_', value: '_' },
  { label: '-', value: '-' },
  { label: '空格', value: ' ' },
  { label: '无', value: '无' },
  { label: '自定义', value: '自定义' },
]

const numberFormatOptions: SelectOption[] = [
  { label: '两位 01', value: '两位 01' },
  { label: '三位 001', value: '三位 001' },
  { label: '四位 0001', value: '四位 0001' },
]

function getCalibrationDraftKey(entry: RuleCalibrationEntry) {
  return entry.id
}

function ensureDragPlaceholder() {
  if (!dragPlaceholderEl) {
    dragPlaceholderEl = document.createElement('div')
    dragPlaceholderEl.className = 'segment-drop-line'
    dragPlaceholderEl.setAttribute('aria-hidden', 'true')
  }

  return dragPlaceholderEl
}

function clearDragPlaceholder() {
  dragPlaceholderEl?.parentNode?.removeChild(dragPlaceholderEl)
}

function setSegmentDragHandleArmed(value: boolean) {
  segmentDragHandleArmed = value
}

function getSegmentElements() {
  const flow = segmentFlowRef.value
  if (!flow) return []
  return Array.from(flow.querySelectorAll<HTMLElement>('.segment-capsule-item'))
}

function getSegmentDragAfterElement(clientX: number) {
  const elements = getSegmentElements().filter((element) => !element.classList.contains('dragging'))
  let closest: HTMLElement | null = null
  let closestOffset = Number.NEGATIVE_INFINITY

  elements.forEach((element) => {
    const box = element.getBoundingClientRect()
    const offset = clientX - box.left - box.width / 2
    if (offset < 0 && offset > closestOffset) {
      closestOffset = offset
      closest = element
    }
  })

  return closest
}

function moveSegmentByPointer(clientX: number) {
  const flow = segmentFlowRef.value
  if (!flow) return

  const draggingElement = flow.querySelector<HTMLElement>('.segment-capsule-item.dragging')
  if (!draggingElement) return

  const placeholder = ensureDragPlaceholder()
  const afterElement = getSegmentDragAfterElement(clientX)

  if (afterElement) {
    flow.insertBefore(placeholder, afterElement)
    flow.insertBefore(draggingElement, afterElement)
    return
  }

  flow.appendChild(placeholder)
  flow.appendChild(draggingElement)
}

function syncDraggedOrderToStore() {
  const flow = segmentFlowRef.value
  if (!flow) return

  const orderedIds = Array.from(flow.querySelectorAll<HTMLElement>('.segment-capsule-item'))
    .map((element) => element.dataset.segmentId)
    .filter((value): value is string => Boolean(value))

  const currentIds = workspaceStore.segments.map((segment: SegmentConfig) => segment.id)
  if (orderedIds.length !== currentIds.length) return
  if (orderedIds.every((id, index) => id === currentIds[index])) return

  orderedIds.forEach((segmentId, nextIndex) => {
    const currentIndex = workspaceStore.segments.findIndex((segment: SegmentConfig) => segment.id === segmentId)
    if (currentIndex !== -1 && currentIndex !== nextIndex) {
      workspaceStore.reorderSegments(currentIndex, nextIndex)
    }
  })
}

function handleSegmentDragStart(index: number, event: DragEvent) {
  const target = event.target as HTMLElement | null
  if (!segmentDragHandleArmed && !target?.closest('.seg-drag-handle')) {
    event.preventDefault()
    return
  }

  draggedSegmentIndex.value = index
  const card = target?.closest<HTMLElement>('.segment-capsule-item')
  card?.classList.add('dragging')
  event.dataTransfer?.setData('text/plain', String(index))
  if (event.dataTransfer) event.dataTransfer.effectAllowed = 'move'
}

function handleSegmentDragOver(event: DragEvent) {
  if (draggedSegmentIndex.value === null) return
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
  moveSegmentByPointer(event.clientX)
}

function handleSegmentDragEnd() {
  const draggingElement = segmentFlowRef.value?.querySelector<HTMLElement>('.segment-capsule-item.dragging')
  draggingElement?.classList.remove('dragging')
  clearDragPlaceholder()
  syncDraggedOrderToStore()
  draggedSegmentIndex.value = null
  segmentDragHandleArmed = false
  void nextTick(updateSegmentScrollButtons)
}

function updateSegmentPopoverPosition() {
  if (!activeSegmentId.value) return
  const trigger = segmentFlowRef.value?.querySelector<HTMLElement>(`[data-segment-id="${activeSegmentId.value}"]`)
  if (!trigger) return

  const rect = trigger.getBoundingClientRect()
  const margin = 12
  const width = window.innerWidth <= 1240 ? 148 : window.innerWidth <= 1360 ? 160 : 168
  const left = Math.min(Math.max(margin, rect.left), window.innerWidth - width - margin)
  const top = Math.min(rect.bottom + 10, window.innerHeight - margin)

  segmentPopoverStyle.value = {
    left: `${Math.round(left)}px`,
    top: `${Math.round(top)}px`,
    width: `${Math.round(width)}px`,
  }
}

function openSegmentPopover(segmentId: string, event: Event) {
  activeSegmentId.value = activeSegmentId.value === segmentId ? null : segmentId
  event.stopPropagation()
  if (activeSegmentId.value) void nextTick(updateSegmentPopoverPosition)
}

function closeSegmentPopover() {
  activeSegmentId.value = null
  editingSegmentId.value = null
}

function removeSegmentFromCapsule(segmentId: string) {
  if (activeSegmentId.value === segmentId) closeSegmentPopover()
  workspaceStore.removeSegment(segmentId)
}

function handleSegmentPopoverOutsidePointer(event: PointerEvent) {
  if (!activeSegmentId.value) return
  const target = event.target as HTMLElement | null
  if (target?.closest('.segment-popover') || target?.closest('.segment-capsule-item') || target?.closest('.themed-select-menu')) return
  closeSegmentPopover()
}

function handleSegmentPopoverKeydown(event: KeyboardEvent) {
  if (event.key !== 'Escape' || !activeSegmentId.value) return
  closeSegmentPopover()
}

watch(
  () => workspaceStore.modalState.presetMenu,
  (isOpen) => {
    if (!isOpen) {
      presetMenuStyle.value = {}
      return
    }
    void nextTick(updatePresetMenuPosition)
  },
)

function getPreviewPartForSegment(segmentId: string) {
  return workspaceStore.previewNameParts.find((part) => part.type !== 'separator' && part.segmentId === segmentId)
}

function beginSegmentTitleEdit(segmentId: string) {
  editingSegmentId.value = segmentId
  void nextTick(() => {
    const input = document.querySelector<HTMLInputElement>('.segment-popover .seg-title-edit')
    input?.focus()
    input?.select()
  })
}

function commitSegmentTitleEdit(segmentId: string, event: Event) {
  const target = event.target as HTMLInputElement
  workspaceStore.commitSegmentTitleEdit(segmentId, target.value)
  editingSegmentId.value = null
}

function cancelSegmentTitleEdit() {
  editingSegmentId.value = null
}

function beginPresetRename() {
  if (!workspaceStore.activePreset) return
  editingPresetName.value = true
  presetRenameDraft.value = workspaceStore.activePreset.name
  void nextTick(() => {
    presetRenameInputRef.value?.focus()
    presetRenameInputRef.value?.select()
  })
}

function commitPresetRename() {
  if (!editingPresetName.value) return
  workspaceStore.renameActivePreset(presetRenameDraft.value)
  editingPresetName.value = false
}

function cancelPresetRename() {
  editingPresetName.value = false
  presetRenameDraft.value = workspaceStore.activePreset?.name || ''
}

function isLastSegment(index: number) {
  return index === workspaceStore.segments.length - 1
}

function focusCustomConnectorInput(segmentId: string) {
  void nextTick(() => {
    const input = document.querySelector<HTMLInputElement>(`.segment-popover[data-segment-id="${segmentId}"] [data-field="connector-custom"]`)
    input?.focus()
  })
}

function handleConnectorChange(segmentId: string, nextValue: string) {
  workspaceStore.setSegmentConnector(segmentId, nextValue)
  if (nextValue === '自定义') {
    focusCustomConnectorInput(segmentId)
  }
}

function handleCustomConnectorBlur(segmentId: string, value: string) {
  const segment = workspaceStore.segments.find((entry: SegmentConfig) => entry.id === segmentId)
  if (!segment || !value.trim()) {
    workspaceStore.setSegmentConnector(segmentId, '无')
  }
}

function handleWrapChange(segmentId: string, nextValue: string) {
  workspaceStore.updateSegmentField(segmentId, { wrap: nextValue })
  if (nextValue === '自定义') {
    void nextTick(() => {
      const input = document.querySelector<HTMLInputElement>(`.segment-popover[data-segment-id="${segmentId}"] [data-field="wrap-custom"]`)
      input?.focus()
    })
  }
}

function handleCustomWrapBlur(segmentId: string, value: string) {
  const segment = workspaceStore.segments.find((entry: SegmentConfig) => entry.id === segmentId)
  if (!segment || !value.trim()) {
    workspaceStore.updateSegmentField(segmentId, { wrap: '无', wrapCustom: '' })
  }
}

function getDisplayStatus(stage: 'pending' | 'processed', itemId: number) {
  const item = workspaceStore.items.find((entry: WorkbenchItem) => entry.id === itemId)
  if (!item) return 'wn'
  return stage === 'processed' ? item.processedStatus : item.status
}

function getPillClass(status: string) {
  if (status === 'ok') return 'p-ok'
  if (status === 'cf') return 'p-cf'
  return 'p-wn'
}

function getStatusLabel(status: string) {
  if (status === 'ok') return '正常'
  if (status === 'cf') return '冲突'
  return '未分类'
}

function toggleStageSelectionWithStop(stage: 'pending' | 'processed', itemId: number, event: Event) {
  const target = event.target as HTMLElement
  if (target.closest('.pbtn') || target.closest('.pool-inline-input')) return
  workspaceStore.toggleStageSelection(stage, itemId)
}

function handlePendingDescriptionInput(itemId: number, segmentId: string, event: Event) {
  workspaceStore.updateItemDescription(itemId, segmentId, (event.target as HTMLInputElement).value)
}

function handleProcessedDescriptionInput(itemId: number, segmentId: string, event: Event) {
  workspaceStore.updateProcessedDescription(itemId, segmentId, (event.target as HTMLInputElement).value)
}

function shortHash(value: string) {
  return value ? value.slice(0, 12) : '--'
}

async function openFolderPicker() {
  if (window.workbenchDesktop && !workspaceStore.modalState.moveOriginalsToBackup) {
    await workspaceStore.importFromLocalDirectory(importScope.value)
    return
  }
  if (workspaceStore.modalState.moveOriginalsToBackup) {
    await workspaceStore.importFromWritableDirectory(importScope.value)
    return
  }
  filePickerRef.value?.click()
}

async function handleFolderSelection(event: Event) {
  const target = event.target as HTMLInputElement
  if (!target.files?.length) return
  await workspaceStore.importFromFileList(target.files, importScope.value)
  target.value = ''
}

function handlePendingDragEnter(event: DragEvent) {
  event.preventDefault()
  pendingDropActive.value = true
}

function handlePendingDragOver(event: DragEvent) {
  event.preventDefault()
  pendingDropActive.value = true
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy'
}

function handlePendingDragLeave(event: DragEvent) {
  const nextTarget = event.relatedTarget as Node | null
  if (nextTarget && (event.currentTarget as HTMLElement | null)?.contains(nextTarget)) return
  pendingDropActive.value = false
}

function getDroppedFileSystemEntries(dataTransfer: DataTransfer) {
  return Array.from(dataTransfer.items)
    .map((item) => (item as DroppedDataTransferItem).webkitGetAsEntry?.() ?? null)
    .filter((entry): entry is DroppedFileSystemEntry => Boolean(entry))
}

function attachRelativePath(file: File, relativePath: string) {
  const nextFile = file as FileWithRelativePath
  try {
    Object.defineProperty(nextFile, 'webkitRelativePath', {
      value: relativePath,
      configurable: true,
    })
  } catch {
    return file
  }
  return nextFile
}

function readDroppedFile(entry: DroppedFileEntry, relativePath: string) {
  return new Promise<File>((resolve, reject) => {
    entry.file(
      (file) => resolve(attachRelativePath(file, relativePath)),
      (error) => reject(error),
    )
  })
}

async function readDroppedDirectoryEntries(entry: DroppedDirectoryEntry) {
  const reader = entry.createReader()
  const entries: DroppedFileSystemEntry[] = []

  while (true) {
    const batch = await new Promise<DroppedFileSystemEntry[]>((resolve, reject) => {
      reader.readEntries(resolve, reject)
    })
    if (!batch.length) break
    entries.push(...batch)
  }

  return entries
}

async function collectFilesFromDroppedEntry(
  entry: DroppedFileSystemEntry,
  mode: ImportMode,
  parentPath = '',
): Promise<File[]> {
  const relativePath = parentPath ? `${parentPath}/${entry.name}` : entry.name
  if (entry.isFile) {
    return [await readDroppedFile(entry as DroppedFileEntry, relativePath)]
  }
  if (!entry.isDirectory) return []

  const children = await readDroppedDirectoryEntries(entry as DroppedDirectoryEntry)
  const files: File[] = []
  for (const child of children) {
    if (child.isFile) {
      files.push(...await collectFilesFromDroppedEntry(child, mode, relativePath))
      continue
    }
    if (mode === 'recursive' && child.isDirectory) {
      files.push(...await collectFilesFromDroppedEntry(child, mode, relativePath))
    }
  }
  return files
}

async function importDroppedEntries(mode: ImportMode) {
  const entries = [...droppedEntries.value]
  droppedEntries.value = []
  dropImportModalOpen.value = false
  if (!entries.length) return

  const files = (await Promise.all(entries.map((entry) => collectFilesFromDroppedEntry(entry, mode)))).flat()
  if (!files.length) return
  importScope.value = mode
  await workspaceStore.importFromFileList(files, mode)
}

async function confirmDroppedFolderImport() {
  const mode = importScope.value
  if (workspaceStore.modalState.moveOriginalsToBackup) {
    droppedEntries.value = []
    dropImportModalOpen.value = false
    await workspaceStore.importFromWritableDirectory(mode)
    return
  }

  await importDroppedEntries(mode)
}

function cancelDroppedFolderImport() {
  droppedEntries.value = []
  dropImportModalOpen.value = false
}

async function handlePendingDrop(event: DragEvent) {
  event.preventDefault()
  pendingDropActive.value = false
  const dataTransfer = event.dataTransfer
  if (!dataTransfer) return

  const entries = getDroppedFileSystemEntries(dataTransfer)
  if (entries.some((entry) => entry.isDirectory)) {
    droppedEntries.value = entries
    dropImportModalOpen.value = true
    return
  }
  if (entries.length) {
    droppedEntries.value = entries
    await importDroppedEntries('flat')
    return
  }

  const files = dataTransfer.files
  if (!files?.length) return
  await workspaceStore.importFromFileList(files, 'flat')
}

onMounted(() => {
  handleWorkspaceWindowResize()
  window.addEventListener('resize', handleWorkspaceWindowResize)
  document.addEventListener('pointerdown', handleSegmentPopoverOutsidePointer)
  document.addEventListener('pointerdown', handlePresetMenuOutsidePointer)
  document.addEventListener('pointerover', handleFloatingTipPointerOver)
  document.addEventListener('pointerout', handleFloatingTipPointerOut)
  document.addEventListener('focusin', handleFloatingTipFocusIn)
  document.addEventListener('focusout', handleFloatingTipFocusOut)
  document.addEventListener('keydown', handleSegmentPopoverKeydown)
  workspaceStore.initializeWorkspace()
  void workspaceStore.runStartupChecks()
  void nextTick(updateSegmentScrollButtons)
})

onUnmounted(() => {
  finishConsoleDrawerResize()
  window.removeEventListener('resize', handleWorkspaceWindowResize)
  document.removeEventListener('pointerdown', handleSegmentPopoverOutsidePointer)
  document.removeEventListener('pointerdown', handlePresetMenuOutsidePointer)
  document.removeEventListener('pointerover', handleFloatingTipPointerOver)
  document.removeEventListener('pointerout', handleFloatingTipPointerOut)
  document.removeEventListener('focusin', handleFloatingTipFocusIn)
  document.removeEventListener('focusout', handleFloatingTipFocusOut)
  document.removeEventListener('keydown', handleSegmentPopoverKeydown)
})
</script>

<template>
  <main
    class="app"
    :class="{
      'is-exporting': workspaceStore.isExporting,
      'is-importing': workspaceStore.isImporting,
      'is-busy': isBusy,
      'is-console-drawer-open': consoleDrawerOpen,
    }"
  >
    <header class="app-status-bar">
      <div class="summary-console-top">
        <div class="summary-console-top-left">
          <span class="summary-console-label">BATCH_CORE v3.1</span>
          <span class="summary-console-progress-text">
            {{ `${summaryProgressPercent}%` }}
          </span>
          <span v-if="isBusy" class="summary-console-export-label">
            {{ summaryProgressLabel }}
          </span>
        </div>
        <div class="summary-console-top-actions">
          <button class="console-toolbar-btn" id="pendingImportBtn" type="button" :disabled="isBusy" @click="workspaceStore.openImportModal()">导入</button>
          <button class="console-toolbar-btn primary" id="executeBtn" type="button" :disabled="isBusy || !workspaceStore.summary.processed.length" @click="workspaceStore.openExecuteModal()">导出</button>
        </div>
      </div>
    </header>

    <div class="workspace">
      <div class="workspace-top">
        <div class="summary-card" id="summaryCard">
          <div class="section-body">
            <div class="summary-console-row">
              <div class="summary-console">
                <div v-if="workspaceStore.isExporting || workspaceStore.exportOutputPath || workspaceStore.lastOutputPath" class="summary-export-status">
                  <span>{{ workspaceStore.isExporting ? '正在导出' : '最近导出' }}</span>
                  <strong>{{ workspaceStore.exportOutputPath || workspaceStore.lastOutputPath || '等待选择输出目录' }}</strong>
                </div>
                <div class="rule-section" id="ruleSection">
                  <div class="rule-section-top command-row">
                    <div class="rule-control-cluster">
                      <span class="section-micro-label">RULE</span>
                      <button class="info-tip" type="button" aria-label="命名规则说明">i<span class="info-tip-bubble">建议连接符只使用 <code>_</code>、<code>-</code> 或留空。Windows 文件名不能包含 <code>\</code>、<code>/</code>、<code>:</code>、<code>*</code>、<code>?</code>、<code>"</code>、<code>&lt;</code>、<code>&gt;</code>、<code>|</code>，本页预览默认按安全文件名规则处理。</span></button>
                      <div class="preset-combo-actions"><div class="preset-select-wrap"><span class="preset-inline-label">预设</span><input v-if="editingPresetName" ref="presetRenameInputRef" class="preset-rename-input" type="text" aria-label="编辑预设名称" :value="presetRenameDraft" @input="presetRenameDraft = ($event.target as HTMLInputElement).value" @blur="commitPresetRename()" @keydown.enter.prevent="commitPresetRename()" @keydown.esc.prevent="cancelPresetRename()"><ThemedSelect v-else trigger-id="presetSelect" class="preset-select" menu-class="preset-select-menu" ariaLabel="命名预设列表" :model-value="workspaceStore.activePresetId ?? null" :options="presetOptions" @dblclick.stop="beginPresetRename()" @update:model-value="workspaceStore.handlePresetSelectionChange(Number($event))" /></div><button class="rule-btn preset-save-btn" :class="{ 'is-dirty': workspaceStore.activePresetDirty }" id="savePresetBtn" type="button" :disabled="!workspaceStore.activePresetDirty" @click="workspaceStore.saveActivePreset()">保存</button><div class="preset-menu-wrap"><button ref="presetMenuButtonRef" class="rule-btn preset-menu-btn" id="presetMenuBtn" type="button" aria-label="更多预设操作" :aria-expanded="workspaceStore.modalState.presetMenu ? 'true' : 'false'" @click="togglePresetMenuFromButton($event)">…</button></div></div>
                      <button class="rule-btn" id="addSegmentBtn" type="button" @click="workspaceStore.openAddSegmentModal()">＋ 添加片段</button><button class="rule-btn" id="calibrationBtn" type="button" :disabled="isBusy" @click="workspaceStore.openCalibrationModal()">校准</button>
                    </div>
                    <div class="summary-preview-heading"><span class="section-micro-label live">LIVE PREVIEW OUTPUT</span><div class="summary-side-metrics"><div class="summary-meta-card"><span class="summary-meta-icon">🕒</span><span class="summary-meta-k">TIME</span><span class="summary-meta-v" id="summaryTotalDuration">{{ workspaceStore.formatDuration(workspaceStore.summary.totalDuration) }}</span></div><div class="summary-meta-card"><span class="summary-meta-icon">💾</span><span class="summary-meta-k">SIZE</span><span class="summary-meta-v" id="summaryTotalSize">{{ workspaceStore.formatBytes(workspaceStore.summary.totalSize) }}</span></div><div class="summary-meta-card"><span class="summary-meta-icon">🎯</span><span class="summary-meta-k">ACC</span><span class="summary-meta-v" id="summaryComplianceRate">{{ workspaceStore.complianceRate }}</span></div></div></div>
                  </div>
                  <div class="formula-bar">
                    <div class="capsule-flow-container">
                      <button class="segment-scroll-btn segment-scroll-btn-left" type="button" aria-label="向左滚动命名片段" title="向左滚动" :disabled="!canScrollSegmentsLeft" @click="scrollSegments('left')">
                        <span class="segment-scroll-btn-chevron" aria-hidden="true">&lt;</span>
                        <span class="segment-scroll-btn-divider" aria-hidden="true"></span>
                      </button>
                      <div class="segment-flow-shell">
                        <div ref="segmentFlowRef" class="segment-flow" id="segmentFlow" @scroll="handleSegmentFlowScroll()" @dragover="handleSegmentDragOver($event)" @drop.prevent>
                          <template v-for="(segment, index) in workspaceStore.segments" :key="segment.id">
                            <div
                              class="segment-capsule-item"
                              :class="{
                                dragging: draggedSegmentIndex === index,
                                active: activeSegmentId === segment.id,
                                'is-primary-desc': isPrimaryDescriptionCapsule(segment),
                              }"
                              :data-segment-id="segment.id"
                              :data-seg-type="segment.type"
                              draggable="true"
                              @dragstart="handleSegmentDragStart(index, $event)"
                              @dragend="handleSegmentDragEnd()"
                            >
                              <button
                                class="seg-drag-handle"
                                type="button"
                                title="拖拽排序"
                                aria-label="拖拽排序"
                                @pointerdown="setSegmentDragHandleArmed(true)"
                                @pointerup="setSegmentDragHandleArmed(false)"
                                @pointercancel="setSegmentDragHandleArmed(false)"
                              >⠿</button>
                            <div
                              class="processed-token"
                              :class="[
                                `processed-token-${segment.type}`,
                                {
                                  active: activeSegmentId === segment.id,
                                  'is-primary-desc': isPrimaryDescriptionCapsule(segment),
                                },
                              ]"
                              role="button"
                              tabindex="0"
                              :title="getPreviewPartForSegment(segment.id)?.label || segment.title"
                              @click="openSegmentPopover(segment.id, $event)"
                              @keydown.enter.prevent="openSegmentPopover(segment.id, $event)"
                              @keydown.space.prevent="openSegmentPopover(segment.id, $event)"
                            >
                              <span class="segment-capsule-label">{{ getPreviewPartForSegment(segment.id)?.value || segment.title }}</span>
                              <button
                                class="segment-capsule-delete"
                                type="button"
                                title="删除片段"
                                aria-label="删除片段"
                                @click.stop="removeSegmentFromCapsule(segment.id)"
                              >×</button>
                            </div>
                          </div>
                          </template>
                        </div>
                      </div>
                      <button class="segment-scroll-btn segment-scroll-btn-right" type="button" aria-label="向右滚动命名片段" title="向右滚动" :disabled="!canScrollSegmentsRight" @click="scrollSegments('right')">
                        <span class="segment-scroll-btn-divider" aria-hidden="true"></span>
                        <span class="segment-scroll-btn-chevron" aria-hidden="true">&gt;</span>
                      </button>
                    </div>
                    <div class="formula-action-stack">
                      <button class="btn-primary formula-apply-btn" id="pendingApplyBtn" type="button" :disabled="isBusy || !workspaceStore.checkedPendingItems.length" @click="workspaceStore.applySelectedPending()">
                        应用
                      </button>
                      <span class="formula-arrow" aria-hidden="true">➞</span>
                    </div>
                    <div class="summary-live-preview-panel">
                      <div class="summary-live-preview">
                        <template v-for="part in workspaceStore.previewNameParts" :key="part.key">
                          <span v-if="part.type === 'separator'" class="nf-sep">{{ part.value }}</span>
                          <span v-else :class="part.type === 'category' ? 'nf-l1' : `nf-${part.type}`">{{ part.value }}</span>
                        </template>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
        <div
          class="laser-progress-bar"
          :class="{ busy: isBusy, exporting: workspaceStore.isExporting, importing: workspaceStore.isImporting }"
          id="summaryConsoleProgress"
          :style="{ width: `${summaryProgressPercent}%` }"
        ></div>
      </div>
      <div class="workspace-bottom">
      <div class="col col-left">
        <div
          class="pool-body pending-dropzone"
          :class="{ 'is-drag-active': pendingDropActive }"
          @dragenter="handlePendingDragEnter"
          @dragover="handlePendingDragOver"
          @dragleave="handlePendingDragLeave"
          @drop="handlePendingDrop"
        >
          <div class="pool-table-head pending-grid">
            <div>
              <button
                class="pool-head-toggle"
                :class="{ on: pendingToggleAllState.on, partial: pendingToggleAllState.partial }"
                id="pendingToggleAll"
                type="button"
                title="全选待处理"
                aria-label="全选待处理"
                @click="workspaceStore.toggleAllInStage('pending')"
              ></button>
            </div>
            <div class="th-title th-title-with-centered-action">
              <span class="th-title-text">
                文件
                <span id="pendingPoolMeta" class="th-meta">
                  {{
                    workspaceStore.activeSummaryFilter
                      ? `(待处理 ${workspaceStore.summary.pending.length}，${workspaceStore.getSummaryFilterLabel(workspaceStore.activeSummaryFilter)})`
                      : `(待处理 ${workspaceStore.summary.pending.length}，选中 ${workspaceStore.summary.checkedPending.length})`
                  }}
                </span>
              </span>
              <span class="pool-head-actions">
                <button
                  class="pool-hdr-btn sm pool-hdr-btn-danger"
                  id="pendingClearBtn"
                  type="button"
                  :disabled="isBusy || !workspaceStore.pendingItems.length"
                  @click="workspaceStore.clearPendingItems()"
                >
                  清空
                </button>
              </span>
            </div>
            <div>格式</div>
            <div>分类</div>
            <div>状态</div>
            <div>试听</div>
          </div>
          <div class="pool-list" id="pendingList">
            <div v-if="!workspaceStore.pendingItems.length" class="pool-empty empty-state upload-empty-state">
              <div class="upload-empty-title">拖拽文件夹到这里</div>
              <div class="upload-empty-copy">支持直接拖拽项目文件夹到待处理区，也可以从导入面板选择文件夹。</div>
              <button class="btn-primary" type="button" @click="workspaceStore.openImportModal()">导入项目</button>
            </div>
            <template v-else-if="!workspaceStore.visiblePendingItems.length">
              <div class="empty-state">
                当前筛选“{{ workspaceStore.getSummaryFilterLabel(workspaceStore.activeSummaryFilter) }}”下没有待处理素材。
              </div>
            </template>
            <div
              v-for="item in workspaceStore.visiblePendingItems"
              :key="item.id"
              class="pool-row pending-grid"
              :class="{ checked: item.checkedPending, playing: workspaceStore.playingPendingId === item.id }"
              :style="workspaceStore.playingPendingId === item.id ? { '--play-progress': `${workspaceStore.playingProgress}%` } : undefined"
              @click="toggleStageSelectionWithStop('pending', item.id, $event)"
            >
              <div><span class="pool-checkbox" :class="{ on: item.checkedPending }"></span></div>
              <div class="pool-main">
                <div v-if="perItemDescriptionSegments.length" class="pending-desc-inline">
                  <template v-for="(segment, index) in perItemDescriptionSegments" :key="segment.id">
                    <label class="pending-desc-inline-field">
                      <span class="pending-desc-label">
                        {{ segment.title }}
                        <em v-if="isPrimaryDescriptionSegment(segment.id)" class="pending-desc-primary">主描述</em>
                      </span>
                      <input
                        class="pool-inline-input"
                        type="text"
                        :aria-label="segment.title"
                        :value="getPerItemDescriptionValue(item, segment)"
                        :disabled="isBusy"
                        @click.stop
                        @input="handlePendingDescriptionInput(item.id, segment.id, $event)"
                      >
                    </label>
                    <span
                      v-if="getPendingDescriptionSeparator(segment, index)"
                      class="pending-desc-separator"
                    >
                      {{ getPendingDescriptionSeparator(segment, index) }}
                    </span>
                  </template>
                </div>
                <div v-else class="pool-name" :title="item.desc">{{ item.desc || item.audioName }}</div>
                <div class="pool-sub" :title="item.sourceRelativePath || item.sourcePath || item.audioName">
                  {{ item.sourceRelativePath || item.sourcePath || item.audioName }}
                </div>
              </div>
              <div class="pool-format" :title="item.ext">{{ item.ext }}</div>
              <div class="pool-main">
                <div class="pool-preview" :title="item.l1 || '未分类'">{{ item.l1 || '未分类' }}</div>
              </div>
              <div class="pool-tags">
                <span class="pill" :class="getPillClass(getDisplayStatus('pending', item.id))">
                  {{ getStatusLabel(getDisplayStatus('pending', item.id)) }}
                </span>
              </div>
              <div>
                <button
                  class="pbtn"
                  :class="{ on: workspaceStore.playingPendingId === item.id }"
                  type="button"
                  :disabled="isBusy"
                  @click.stop="workspaceStore.togglePlay('pending', item.id)"
                >
                  {{ workspaceStore.playingPendingId === item.id ? '❚❚' : '▶' }}
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
      <div class="col col-right">
        <div class="pool-body">
          <div class="pool-table-head processed-grid">
            <div>
              <button
                class="pool-head-toggle"
                :class="{ on: processedToggleAllState.on, partial: processedToggleAllState.partial }"
                id="processedToggleAll"
                type="button"
                title="全选已处理"
                aria-label="全选已处理"
                :disabled="isBusy"
                @click="workspaceStore.toggleAllInStage('processed')"
              ></button>
            </div>
            <div class="th-title th-title-with-centered-action">
              <span class="th-title-text">
                结果预览
                <span id="processedPoolMeta" class="th-meta">
                  {{ `(已处理 ${workspaceStore.summary.processed.length}，冲突 ${processedConflictCount})` }}
                </span>
              </span>
              <span class="pool-head-actions">
                <button class="pool-hdr-btn sm" id="processedReturnBtn" type="button" :disabled="isBusy || !workspaceStore.checkedProcessedItems.length" @click="workspaceStore.returnSelectedProcessed()">退回</button>
              </span>
            </div>
            <div>格式</div>
            <div>状态</div>
            <div>试听</div>
          </div>
          <div class="pool-list" id="processedList">
            <div v-if="!workspaceStore.processedItems.length" class="empty-state">当前没有已处理素材，应用左侧所选项后会进入这里。</div>
            <div
              v-for="item in workspaceStore.visibleProcessedItems"
              :key="item.id"
              class="pool-row processed-grid"
              :class="{ checked: item.checkedProcessed, playing: workspaceStore.playingProcessedId === item.id }"
              :style="workspaceStore.playingProcessedId === item.id ? { '--play-progress': `${workspaceStore.playingProgress}%` } : undefined"
              @click="toggleStageSelectionWithStop('processed', item.id, $event)"
            >
              <div><span class="pool-checkbox" :class="{ on: item.checkedProcessed }"></span></div>
              <div class="pool-main">
                <div class="processed-name-composer" :title="item.processedName || item.targetFileName">
                  <template v-for="part in item.processedParts" :key="part.key">
                    <span v-if="part.type === 'separator'" class="processed-separator">{{ part.value }}</span>
                    <input
                      v-else-if="part.editable"
                      class="pool-inline-input processed-desc-input"
                      type="text"
                      :aria-label="`编辑${part.label}`"
                      :value="part.editValue ?? item.desc"
                      :disabled="isBusy"
                      @click.stop
                      @input="handleProcessedDescriptionInput(item.id, part.segmentId || '', $event)"
                    >
                    <span v-else class="processed-token" :class="`processed-token-${part.type}`">
                      {{ part.value }}
                    </span>
                  </template>
                </div>
              </div>
              <div class="pool-format" :title="item.ext">{{ item.ext }}</div>
              <div class="pool-tags">
                <span class="pill" :class="getPillClass(getDisplayStatus('processed', item.id))">
                  {{ getStatusLabel(getDisplayStatus('processed', item.id)) }}
                </span>
              </div>
              <div>
                <button
                  class="pbtn"
                  :class="{ on: workspaceStore.playingProcessedId === item.id }"
                  type="button"
                  :disabled="isBusy"
                  @click.stop="workspaceStore.togglePlay('processed', item.id)"
                >
                  {{ workspaceStore.playingProcessedId === item.id ? '❚❚' : '▶' }}
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
      </div>
    </div>

    <Teleport to="body">
      <div v-if="activeSegmentId" class="segment-popover" :style="segmentPopoverStyle" :data-segment-id="activeSegmentId">
                  <div
                    v-for="(segment, index) in workspaceStore.segments"
                    :key="segment.id"
                    class="name-segment logic-unit"
                    v-show="activeSegmentId === segment.id"
                    :data-segment-id="segment.id"
                    :data-seg-type="segment.type"
                  >
                    <div class="seg-head">
                      <button class="seg-drag-handle" type="button" title="拖拽排序" aria-label="拖拽排序" draggable="true">⠿</button>
                      <div class="seg-head-main">
                        <div class="seg-title-row">
                          <span class="seg-type-tip">
                            <span class="seg-type-pill" :class="{ desc: segment.type === 'desc', num: segment.type === 'num', datetime: segment.type === 'datetime' }">
                            {{ getSegmentTypeLabel(segment.type) }}
                            </span>
                            <span class="info-tip-bubble">{{ getSegmentTypeTip(segment.type) }}</span>
                          </span>
                          <input
                            v-if="editingSegmentId === segment.id"
                            class="seg-title-edit"
                            :value="segment.title"
                            aria-label="编辑字段标题"
                            @blur="commitSegmentTitleEdit(segment.id, $event)"
                            @keydown.enter.prevent="commitSegmentTitleEdit(segment.id, $event)"
                            @keydown.esc.prevent="cancelSegmentTitleEdit()"
                          />
                          <div v-else class="seg-title" :title="segment.title" @dblclick="beginSegmentTitleEdit(segment.id)">{{ segment.title }}</div>
                          <span class="seg-title-edit-cue" aria-hidden="true">✎</span>
                        </div>
                      </div>
                      <div class="seg-head-actions">
                        <button class="seg-mini" type="button" title="删除" @click="workspaceStore.removeSegment(segment.id)">×</button>
                      </div>
                    </div>
                    <div class="seg-zones">
                      <div class="seg-zone rule-zone">
                        <div class="seg-grid single">
                          <div v-if="segment.type !== 'datetime'" class="seg-row">
                            <span class="seg-row-label">赋值模式</span>
                            <ThemedSelect
                              class="seg-builder-select"
                              :ariaLabel="`${segment.title}赋值模式`"
                              :model-value="segment.assignMode"
                              :options="segment.type === 'category' ? categoryAssignModeOptions : segment.type === 'desc' ? descAssignModeOptions : numAssignModeOptions"
                              @update:model-value="workspaceStore.updateSegmentField(segment.id, { assignMode: String($event) })"
                            />
                          </div>
                          <label v-if="segment.type === 'desc'" class="seg-primary-inline-toggle">
                            <input
                              type="checkbox"
                              :checked="isPrimaryDescriptionSegment(segment.id)"
                              @change="workspaceStore.setPrimaryDescriptionSegment(segment.id)"
                            >
                            <span>作为主要描述段</span>
                          </label>

                          <template v-if="segment.type === 'datetime'">
                            <div class="seg-grid">
                              <div class="seg-row">
                                <span class="seg-row-label">时间格式</span>
                                <ThemedSelect
                                  class="seg-builder-select"
                                  ariaLabel="时间戳格式"
                                  :model-value="segment.datetimeFormat"
                                  :options="datetimeFormatOptions"
                                  @update:model-value="workspaceStore.updateSegmentField(segment.id, { datetimeFormat: String($event) })"
                                />
                              </div>
                              <div class="seg-row">
                                <span class="seg-row-label">连接符</span>
                                <div class="seg-row-inline" :class="{ 'is-custom': segment.connector === '自定义' }">
                                  <ThemedSelect
                                    v-if="segment.connector !== '自定义'"
                                    class="seg-builder-select"
                                    ariaLabel="连接符"
                                    :disabled="isLastSegment(index)"
                                    :model-value="segment.connector"
                                    :options="standardConnectorOptions"
                                    @update:model-value="handleConnectorChange(segment.id, String($event))"
                                  />
                                  <input class="seg-builder-input mono" data-field="connector-custom" placeholder="请输入.." :hidden="segment.connector !== '自定义'" :disabled="segment.connector !== '自定义' || isLastSegment(index)" :value="segment.connectorCustom" @input="workspaceStore.updateSegmentCustomConnector(segment.id, ($event.target as HTMLInputElement).value)" @blur="handleCustomConnectorBlur(segment.id, ($event.target as HTMLInputElement).value)">
                                </div>
                              </div>
                            </div>
                          </template>

                          <template v-else-if="segment.type === 'desc'">
                            <div class="seg-grid">
                              <div class="seg-row">
                                <span class="seg-row-label">包裹符</span>
                                <div class="seg-row-inline" :class="{ 'is-custom': segment.wrap === '自定义' }">
                                  <ThemedSelect
                                    v-if="segment.wrap !== '自定义'"
                                    class="seg-builder-select"
                                    ariaLabel="包裹符"
                                    :model-value="segment.wrap"
                                    :options="wrapOptions"
                                    @update:model-value="handleWrapChange(segment.id, String($event))"
                                  />
                                  <input class="seg-builder-input mono" data-field="wrap-custom" placeholder="左包裹|右包裹" :hidden="segment.wrap !== '自定义'" :disabled="segment.wrap !== '自定义'" :value="segment.wrapCustom" @input="workspaceStore.updateSegmentCustomWrap(segment.id, ($event.target as HTMLInputElement).value)" @blur="handleCustomWrapBlur(segment.id, ($event.target as HTMLInputElement).value)">
                                </div>
                              </div>
                              <div class="seg-row">
                                <span class="seg-row-label">连接符</span>
                                <div class="seg-row-inline" :class="{ 'is-custom': segment.connector === '自定义' }">
                                  <ThemedSelect
                                    v-if="segment.connector !== '自定义'"
                                    class="seg-builder-select"
                                    ariaLabel="连接符"
                                    :disabled="isLastSegment(index)"
                                    :model-value="segment.connector"
                                    :options="descConnectorOptions"
                                    @update:model-value="handleConnectorChange(segment.id, String($event))"
                                  />
                                  <input class="seg-builder-input mono" data-field="connector-custom" placeholder="请输入.." :hidden="segment.connector !== '自定义'" :disabled="segment.connector !== '自定义' || isLastSegment(index)" :value="segment.connectorCustom" @input="workspaceStore.updateSegmentCustomConnector(segment.id, ($event.target as HTMLInputElement).value)" @blur="handleCustomConnectorBlur(segment.id, ($event.target as HTMLInputElement).value)">
                                </div>
                              </div>
                            </div>
                          </template>

                          <template v-else-if="segment.type === 'num'">
                            <div class="seg-grid">
                              <div class="seg-row">
                                <span class="seg-row-label">编号格式</span>
                                <ThemedSelect
                                  class="seg-builder-select"
                                  ariaLabel="编号格式"
                                  :model-value="segment.numberFormat"
                                  :options="numberFormatOptions"
                                  @update:model-value="workspaceStore.updateSegmentField(segment.id, { numberFormat: String($event) })"
                                />
                              </div>
                              <div class="seg-row">
                                <span class="seg-row-label">连接符</span>
                                <div class="seg-row-inline" :class="{ 'is-custom': segment.connector === '自定义' }">
                                  <ThemedSelect
                                    v-if="segment.connector !== '自定义'"
                                    class="seg-builder-select"
                                    ariaLabel="连接符"
                                    :disabled="isLastSegment(index)"
                                    :model-value="segment.connector"
                                    :options="standardConnectorOptions"
                                    @update:model-value="handleConnectorChange(segment.id, String($event))"
                                  />
                                  <input class="seg-builder-input mono" data-field="connector-custom" placeholder="请输入.." :hidden="segment.connector !== '自定义'" :disabled="segment.connector !== '自定义' || isLastSegment(index)" :value="segment.connectorCustom" @input="workspaceStore.updateSegmentCustomConnector(segment.id, ($event.target as HTMLInputElement).value)" @blur="handleCustomConnectorBlur(segment.id, ($event.target as HTMLInputElement).value)">
                                </div>
                              </div>
                            </div>
                          </template>

                          <template v-else>
                            <div class="seg-row">
                              <span class="seg-row-label">连接符</span>
                              <div class="seg-row-inline" :class="{ 'is-custom': segment.connector === '自定义' }">
                                <ThemedSelect
                                  v-if="segment.connector !== '自定义'"
                                  class="seg-builder-select"
                                  ariaLabel="连接符"
                                  :disabled="isLastSegment(index)"
                                  :model-value="segment.connector"
                                  :options="standardConnectorOptions"
                                  @update:model-value="handleConnectorChange(segment.id, String($event))"
                                />
                                <input class="seg-builder-input mono" data-field="connector-custom" placeholder="请输入.." :hidden="segment.connector !== '自定义'" :disabled="segment.connector !== '自定义' || isLastSegment(index)" :value="segment.connectorCustom" @input="workspaceStore.updateSegmentCustomConnector(segment.id, ($event.target as HTMLInputElement).value)" @blur="handleCustomConnectorBlur(segment.id, ($event.target as HTMLInputElement).value)">
                              </div>
                            </div>
                          </template>
                        </div>
                      </div>
                      <div class="seg-zone value-zone">
                        <div class="seg-grid single">
                          <template v-if="segment.type === 'datetime'">
                            <div v-if="segment.datetimeFormat === '自定义'" class="seg-row">
                              <span class="seg-row-label">自定义格式</span>
                              <input
                                class="seg-builder-input mono"
                                data-field="datetime-format-custom"
                                placeholder="YYMMDD"
                                :value="segment.datetimeFormatCustom"
                                @input="workspaceStore.updateSegmentField(segment.id, { datetimeFormatCustom: ($event.target as HTMLInputElement).value })"
                              >
                            </div>
                            <div v-else class="seg-row">
                              <span class="seg-row-label">时间来源</span>
                              <input class="seg-builder-input" value="导入时间" disabled>
                            </div>
                          </template>
                          <template v-else>
                            <div class="seg-row">
                              <span class="seg-row-label">
                                {{ segment.type === 'category' ? '分类值' : segment.type === 'desc' ? '补充描述' : '起始编号' }}
                              </span>
                              <input
                                class="seg-builder-input"
                                :class="{ mono: segment.type === 'num' }"
                                data-field="assign-value"
                                :value="segment.assignValue"
                                :disabled="segment.type === 'desc' && segment.assignMode === '各自描述'"
                                @input="workspaceStore.updateSegmentField(segment.id, { assignValue: ($event.target as HTMLInputElement).value })"
                              >
                            </div>
                          </template>
                        </div>
                      </div>
                    </div>
                  </div>

      </div>
    </Teleport>

    <Teleport to="body">
      <div
        v-if="workspaceStore.modalState.presetMenu"
        id="presetMenu"
        ref="presetMenuRef"
        class="preset-menu"
        :style="presetMenuStyle"
      >
        <button class="menu-item" id="overwritePresetAction" type="button" :disabled="!workspaceStore.activePresetDirty" @click="workspaceStore.saveActivePreset()">覆盖当前预设</button>
        <button class="menu-item" type="button" @click="workspaceStore.createNewRulePreset()">新增规则</button>
        <button class="menu-item" type="button" @click="workspaceStore.openSavePresetAsModal()">另存为新预设</button>
        <button class="menu-item" type="button" :disabled="!workspaceStore.segments.length" @click="workspaceStore.exportActiveRulePreset()">导出规则</button>
        <div class="menu-sep" aria-hidden="true"></div>
        <button class="menu-item" id="resetPresetAction" type="button" :disabled="!workspaceStore.canResetActivePreset" @click="workspaceStore.resetActivePreset()">重置规则</button>
        <button class="menu-item danger" id="deletePresetAction" type="button" :disabled="!canDeletePreset" @click="workspaceStore.deleteActivePreset()">删除预设</button>
      </div>
    </Teleport>

    <Teleport to="body">
      <div
        v-if="floatingTip"
        ref="floatingTipRef"
        class="floating-tip"
        :style="floatingTipStyle"
      >
        {{ floatingTip }}
      </div>
    </Teleport>

    <section
      class="console-drawer"
      :class="{ open: consoleDrawerOpen, resizing: isResizingConsoleDrawer }"
      :style="consoleDrawerStyle"
      :aria-hidden="consoleDrawerOpen ? 'false' : 'true'"
      aria-label="BATCH LOG STREAM"
    >
      <button
        class="console-drawer-resize-handle"
        type="button"
        aria-label="调整日志区域高度"
        data-tip="拖动调整日志高度"
        @pointerdown.prevent="beginConsoleDrawerResize($event)"
      ></button>
      <div class="console-drawer-inner">
        <div class="console-log-stream">
          <div class="console-log-head">
            <div class="console-log-head-left">
              <div class="console-log-title">BATCH LOG STREAM</div>
              <div class="console-log-meta" id="consoleLogMeta">{{ workspaceStore.consoleLogs.length }} 条记录</div>
            </div>
            <div class="console-status-stats" aria-label="全局统计">
              <button class="sb-card stat-item btn-pend" type="button" data-summary-filter="pending" :disabled="isBusy" :aria-pressed="workspaceStore.activeSummaryFilter === 'pending'" :class="{ active: workspaceStore.activeSummaryFilter === 'pending' }" @click="workspaceStore.toggleSummaryFilter('pending')"><span class="sb-k">待处理</span><span class="sb-v" id="wbPendingCount">{{ workspaceStore.summary.pending.length }} 条</span></button>
              <span class="stat-sep" aria-hidden="true">|</span>
              <button class="sb-card stat-item" type="button" data-summary-filter="processed" :disabled="isBusy" :aria-pressed="workspaceStore.activeSummaryFilter === 'processed'" :class="{ active: workspaceStore.activeSummaryFilter === 'processed' }" @click="workspaceStore.toggleSummaryFilter('processed')"><span class="sb-k">已处理</span><span class="sb-v" id="wbProcessedCount">{{ workspaceStore.summary.processed.length }} 条</span></button>
              <span class="stat-sep" aria-hidden="true">|</span>
              <button class="sb-card stat-item" type="button" data-summary-filter="selected" :disabled="isBusy" :aria-pressed="workspaceStore.activeSummaryFilter === 'selected'" :class="{ active: workspaceStore.activeSummaryFilter === 'selected' }" @click="workspaceStore.toggleSummaryFilter('selected')"><span class="sb-k">选中</span><span class="sb-v" id="wbCheckedPendingCount">{{ workspaceStore.summary.checkedPending.length }} 条</span></button>
              <span class="stat-sep" aria-hidden="true">|</span>
              <button class="sb-card stat-item status-danger" type="button" data-summary-filter="cf" :disabled="isBusy" :aria-pressed="workspaceStore.activeSummaryFilter === 'cf'" :class="{ active: workspaceStore.activeSummaryFilter === 'cf' }" @click="workspaceStore.toggleSummaryFilter('cf')"><span class="sb-k">冲突</span><span class="sb-v" id="wbConflictCount">{{ processedConflictCount }} 条</span></button>
              <span class="stat-sep" aria-hidden="true">|</span>
              <button class="sb-card stat-item status-warn" type="button" data-summary-filter="wn" :disabled="isBusy" :aria-pressed="workspaceStore.activeSummaryFilter === 'wn'" :class="{ active: workspaceStore.activeSummaryFilter === 'wn' }" @click="workspaceStore.toggleSummaryFilter('wn')"><span class="sb-k">未分类</span><span class="sb-v" id="wbUnclassifiedCount">{{ processedWarningCount }} 条</span></button>
              <span class="stat-sep" aria-hidden="true">|</span>
              <button class="sb-card stat-item status-ok" type="button" data-summary-filter="ok" :disabled="isBusy" :aria-pressed="workspaceStore.activeSummaryFilter === 'ok'" :class="{ active: workspaceStore.activeSummaryFilter === 'ok' }" @click="workspaceStore.toggleSummaryFilter('ok')"><span class="sb-k">正常</span><span class="sb-v" id="wbOkCount">{{ processedOkCount }} 条</span></button>
            </div>
            <div class="console-icon-actions" aria-label="日志工具">
              <button class="console-icon-btn" id="bootCheckBtn" type="button" aria-label="自检" data-tip="自检" :disabled="isBusy" @click="workspaceStore.runStartupChecks()">
                <span class="console-action-glyph is-boot" aria-hidden="true"></span>
              </button>
              <button class="console-icon-btn" type="button" aria-label="错误代码表" data-tip="错误代码表" :disabled="isBusy" @click="workspaceStore.openErrorCodesModal()">
                <span class="console-action-glyph is-codes" aria-hidden="true"></span>
              </button>
              <button class="console-icon-btn" id="exportLogsBtn" type="button" aria-label="导出日志" data-tip="导出日志" :disabled="isBusy || !canExportLogs" @click="workspaceStore.exportLogs('manual')">
                <span class="console-action-glyph is-export" aria-hidden="true"></span>
              </button>
              <button class="console-icon-btn danger" id="clearLogsBtn" type="button" aria-label="清空日志" data-tip="清空日志" :disabled="isBusy" @click="workspaceStore.clearLogs()">
                <span class="console-action-glyph is-clear" aria-hidden="true"></span>
              </button>
              <button class="console-icon-btn" type="button" aria-label="关闭日志区域" data-tip="关闭日志区域" @click="closeConsoleDrawer()">
                <span class="console-action-glyph is-close" aria-hidden="true"></span>
              </button>
            </div>
          </div>
          <div class="console-log-list" id="consoleLogList">
            <div v-if="!workspaceStore.consoleLogs.length" class="console-log-empty">当前批次还没有控制台记录。</div>
            <div
              v-for="log in workspaceStore.consoleLogs"
              :key="log.id"
              class="console-log-entry"
              :class="log.level"
            >
              <span class="ts">[{{ workspaceStore.formatDateTime(log.timestamp).split(' ')[1] || '--:--:--' }}]</span>
              <span class="tag">{{ log.action }}</span>
              <button v-if="log.code" class="code-chip" type="button" @click="workspaceStore.openErrorCodesModal()">{{ log.code }}</button>
              <span class="sep">&gt;</span>
              <span class="msg">{{ log.message }}</span>
            </div>
          </div>
        </div>
      </div>
    </section>

    <button
      v-if="!consoleDrawerOpen"
      class="console-drawer-restore"
      type="button"
      aria-label="打开日志区域"
      data-tip="点击或向上拖动打开日志"
      @click="handleConsoleDrawerHandleClick()"
      @pointerdown="beginConsoleDrawerRestoreDrag($event)"
    >
      <span class="console-restore-title">BATCH LOG STREAM</span>
      <span aria-hidden="true"></span>
      <span class="console-restore-meta">{{ workspaceStore.consoleLogs.length }} 条记录</span>
    </button>

    <div v-if="isBusy" class="export-interaction-lock" aria-hidden="true">
      <div class="export-lock-pill">
        <span>{{ summaryProgressPercent }}%</span>
        <strong>{{ summaryProgressLabel }}</strong>
      </div>
    </div>

    <div class="modal-mask" id="addSegmentModal" :hidden="!workspaceStore.modalState.addSegment">
      <div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="addSegmentTitle">
        <div class="modal-hdr">
          <div>
            <div class="modal-title" id="addSegmentTitle">新增命名单元</div>
            <div class="modal-desc">选择要插入的命名单元类型。新增后会生成一张同时包含规则与赋值的完整卡片。</div>
          </div>
          <button class="modal-close" type="button" aria-label="关闭" @click="workspaceStore.closeAddSegmentModal()">×</button>
        </div>
        <div class="modal-body">
          <div class="modal-grid">
            <button class="segment-option" type="button" @click="workspaceStore.addSegment('category')">
              <div class="segment-option-top">
                <span class="segment-option-badge">分类</span>
                <span class="segment-option-title">分类片段</span>
              </div>
              <div class="segment-option-desc">新增一个可统一填写或按原始文件名判断的分类段。</div>
            </button>
            <button class="segment-option" type="button" @click="workspaceStore.addSegment('desc')">
              <div class="segment-option-top">
                <span class="segment-option-badge desc">描述</span>
                <span class="segment-option-title">描述片段</span>
              </div>
              <div class="segment-option-desc">新增一个支持包裹符和描述来源切换的描述段。</div>
            </button>
            <button class="segment-option" type="button" @click="workspaceStore.addSegment('num')">
              <div class="segment-option-top">
                <span class="segment-option-badge num">编号</span>
                <span class="segment-option-title">编号片段</span>
              </div>
              <div class="segment-option-desc">新增一个带起始编号和位数格式的编号段。</div>
            </button>
            <button class="segment-option" type="button" @click="workspaceStore.addSegment('datetime')">
              <div class="segment-option-top">
                <span class="segment-option-badge datetime">时间戳</span>
                <span class="segment-option-title">时间戳片段</span>
              </div>
              <div class="segment-option-desc">新增一个基于导入时间生成日期、时间或自定义格式的时间戳段。</div>
            </button>
          </div>
          <div class="modal-footnote">当前原型支持新增 `分类 / 描述 / 编号 / 时间戳` 四类命名单元；每张卡片都包含头部、规则区、赋值区与底部标签。</div>
        </div>
      </div>
    </div>

    <div class="modal-mask" id="importModal" :hidden="!workspaceStore.modalState.import">
      <div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="importModalTitle">
        <div class="modal-hdr">
          <div>
            <div class="modal-title" id="importModalTitle">导入项目文件夹</div>
            <div class="modal-desc">在页面内选择项目文件夹或直接拖拽到左侧待处理区，不再依赖系统目录管理器。</div>
          </div>
          <button class="modal-close" type="button" aria-label="关闭导入弹窗" @click="workspaceStore.closeImportModal()">×</button>
        </div>
        <div class="modal-body">
          <input
            ref="filePickerRef"
            style="display:none"
            type="file"
            webkitdirectory
            multiple
            @change="handleFolderSelection"
          >
          <div class="import-scope-grid">
            <label class="import-scope-option">
              <input v-model="importScope" type="radio" name="importScope" value="flat">
              <div><strong>仅当前层</strong><span>只导入项目根目录第一层文件，适合扁平素材包。</span></div>
            </label>
            <label class="import-scope-option">
              <input v-model="importScope" type="radio" name="importScope" value="recursive">
              <div><strong>包含子文件夹</strong><span>递归导入项目目录，保留相对路径，适合完整项目批次。</span></div>
            </label>
          </div>
          <label class="confirm-option import-backup-option">
            <input
              type="checkbox"
              :checked="workspaceStore.modalState.moveOriginalsToBackup"
              @change="workspaceStore.setMoveOriginalsToBackup(($event.target as HTMLInputElement).checked)"
            >
            <span>导入成功后，将原片段移动到当前文件夹内的“原文件夹名_backup”</span>
          </label>
          <div class="modal-footnote">初始化自检会直接写入控制台日志。拖拽文件夹时会先确认读取范围。</div>
          <div class="modal-actions">
            <button class="btn-ghost" type="button" @click="workspaceStore.closeImportModal()">取消</button>
            <button class="btn-primary" type="button" @click="openFolderPicker()">选择项目文件夹</button>
          </div>
        </div>
      </div>
    </div>

    <div class="modal-mask" id="dropImportModeModal" :hidden="!dropImportModalOpen">
      <div class="modal-card compact" role="dialog" aria-modal="true" aria-labelledby="dropImportModeTitle">
        <div class="modal-hdr">
          <div>
            <div class="modal-title" id="dropImportModeTitle">拖拽导入文件夹</div>
            <div class="modal-desc">检测到 {{ droppedDirectoryCount }} 个文件夹，按和导入面板一致的规则确认本次导入。</div>
          </div>
          <button class="modal-close" type="button" aria-label="关闭拖拽导入弹窗" @click="cancelDroppedFolderImport()">×</button>
        </div>
        <div class="modal-body">
          <div class="import-scope-grid">
            <label class="import-scope-option">
              <input v-model="importScope" type="radio" name="dropImportScope" value="flat">
              <div><strong>仅当前层</strong><span>只读取拖入文件夹第一层文件。</span></div>
            </label>
            <label class="import-scope-option">
              <input v-model="importScope" type="radio" name="dropImportScope" value="recursive">
              <div><strong>包含子文件夹</strong><span>递归读取子目录文件，并保留相对路径。</span></div>
            </label>
          </div>
          <label class="confirm-option import-backup-option">
            <input
              type="checkbox"
              :checked="workspaceStore.modalState.moveOriginalsToBackup"
              @change="workspaceStore.setMoveOriginalsToBackup(($event.target as HTMLInputElement).checked)"
            >
            <span>导入成功后，将原片段移动到当前文件夹内的“原文件夹名_backup”</span>
          </label>
          <div class="modal-footnote">
            {{ workspaceStore.modalState.moveOriginalsToBackup ? '开启 backup 后会重新请求目录写入权限，因此会再次弹出目录选择。' : '关闭 backup 时会直接读取当前拖入的文件夹内容。' }}
          </div>
          <div class="modal-actions">
            <button class="btn-ghost" type="button" @click="cancelDroppedFolderImport()">取消</button>
            <button class="btn-primary" type="button" @click="confirmDroppedFolderImport()">开始导入</button>
          </div>
        </div>
      </div>
    </div>

    <div class="modal-mask" id="savePresetAsModal" :hidden="!workspaceStore.modalState.savePresetAs">
      <div class="modal-card compact" role="dialog" aria-modal="true" aria-labelledby="savePresetAsTitle">
        <div class="modal-hdr">
          <div>
            <div class="modal-title" id="savePresetAsTitle">另存为新预设</div>
            <div class="modal-desc">给当前规则配置命名，确认后会创建并切换到新的预设。</div>
          </div>
          <button class="modal-close" type="button" aria-label="关闭另存为预设弹窗" @click="workspaceStore.closeSavePresetAsModal()">×</button>
        </div>
        <div class="modal-body">
          <label class="modal-field">
            <span>预设名</span>
            <input
              class="modal-input"
              type="text"
              :value="workspaceStore.presetNameDraft"
              maxlength="32"
              autofocus
              @input="workspaceStore.setPresetNameDraft(($event.target as HTMLInputElement).value)"
              @keydown.enter.prevent="workspaceStore.saveAsNewPreset()"
            >
          </label>
          <div class="modal-actions">
            <button class="btn-ghost" type="button" @click="workspaceStore.closeSavePresetAsModal()">取消</button>
            <button class="btn-primary" type="button" :disabled="!workspaceStore.presetNameDraft.trim()" @click="workspaceStore.saveAsNewPreset()">保存新预设</button>
          </div>
        </div>
      </div>
    </div>

    <div class="modal-mask" id="calibrationModal" :hidden="!workspaceStore.modalState.calibration">
      <div class="modal-card calibration-modal-card" role="dialog" aria-modal="true" aria-labelledby="calibrationTitle">
        <div class="modal-hdr">
          <div>
            <div class="modal-title" id="calibrationTitle">词条校准</div>
            <div class="modal-desc">把原始文件名中的固定词条或数字占位绑定到当前规则模块，已绑定词条不会再进入描述段。</div>
          </div>
          <button class="modal-close" type="button" aria-label="关闭词条校准弹窗" @click="workspaceStore.closeCalibrationModal()">×</button>
        </div>
        <div class="modal-body">
          <div class="calibration-toolbar">
            <span>当前预设内生效</span>
            <button class="btn-outline sm" type="button" :disabled="isBusy" @click="workspaceStore.addCalibrationDraft()">添加词条</button>
          </div>
          <div class="calibration-list">
            <div v-if="!workspaceStore.calibrationDrafts.length" class="calibration-empty">暂无校准词条。</div>
            <div
              v-for="entry in workspaceStore.calibrationDrafts"
              :key="getCalibrationDraftKey(entry)"
              class="calibration-row"
            >
              <label class="calibration-field">
                <span>词条</span>
                <input
                  class="modal-input calibration-term-input"
                  type="text"
                  placeholder="例如：设计 / xx"
                  :value="entry.term"
                  :disabled="isBusy"
                  @input="workspaceStore.updateCalibrationDraft(entry.id, { term: ($event.target as HTMLInputElement).value })"
                >
              </label>
              <label class="calibration-field">
                <span>模块</span>
                <ThemedSelect
                  class="calibration-segment-select"
                  menu-class="calibration-select-menu"
                  ariaLabel="选择校准模块"
                  placeholder="选择模块"
                  :disabled="isBusy || !calibrationSegmentOptions.length"
                  :model-value="entry.segmentId"
                  :options="calibrationSegmentOptions"
                  @update:model-value="workspaceStore.updateCalibrationDraft(entry.id, { segmentId: String($event) })"
                />
              </label>
              <button
                class="calibration-remove-btn"
                type="button"
                title="删除词条"
                aria-label="删除校准词条"
                :disabled="isBusy"
                @click="workspaceStore.removeCalibrationDraft(entry.id)"
              >
                ×
              </button>
            </div>
          </div>
          <div v-if="workspaceStore.calibrationValidationMessage" class="calibration-error">{{ workspaceStore.calibrationValidationMessage }}</div>
          <div class="modal-footnote">普通词条采用精确匹配；数字占位中 x 代表 1 位数字，例如 xx 匹配 01，xxx 匹配 001。重复词条或重复数字占位不会保存。示例：将“设计”绑定到“大类”，将“xx”绑定到“编号”。</div>
          <div class="modal-actions">
            <button class="btn-ghost" type="button" :disabled="isBusy" @click="workspaceStore.closeCalibrationModal()">取消</button>
            <button class="btn-primary" type="button" :disabled="isBusy" @click="workspaceStore.saveCalibrationDrafts()">保存校准</button>
          </div>
        </div>
      </div>
    </div>

    <div class="modal-mask" id="duplicateImportModal" :hidden="!workspaceStore.modalState.duplicateImport">
      <div class="modal-card duplicate-modal-card" role="dialog" aria-modal="true" aria-labelledby="duplicateImportTitle">
        <div class="modal-hdr">
          <div>
            <div class="modal-title" id="duplicateImportTitle">重复素材校验</div>
            <div class="modal-desc">检测到内容指纹相同但路径不同的素材，确认后再加入待处理池。</div>
          </div>
          <button class="modal-close" type="button" aria-label="关闭重复素材校验弹窗" @click="workspaceStore.closeDuplicateImportModal()">×</button>
        </div>
        <div class="modal-body">
          <div class="duplicate-toolbar">
            <span>待确认 {{ workspaceStore.duplicateImportCandidates.length }} 条</span>
            <div class="duplicate-toolbar-actions">
              <button class="btn-ghost sm" type="button" @click="workspaceStore.setAllDuplicateImportActions('skip')">全部跳过</button>
              <button class="btn-outline sm" type="button" @click="workspaceStore.setAllDuplicateImportActions('keep')">全部保留</button>
            </div>
          </div>
          <div class="duplicate-list">
            <div
              v-for="candidate in workspaceStore.duplicateImportCandidates"
              :key="candidate.id"
              class="duplicate-item"
            >
              <div class="duplicate-item-head">
                <div>
                  <div class="duplicate-name">{{ candidate.item.audioName }}{{ candidate.item.ext ? `.${candidate.item.ext}` : '' }}</div>
                  <div class="duplicate-meta">HASH {{ shortHash(candidate.item.sourceHash) }} · {{ workspaceStore.formatBytes(candidate.item.sizeBytes) }}</div>
                </div>
                <div class="duplicate-actions">
                  <button
                    class="duplicate-action-btn"
                    :class="{ active: candidate.action === 'skip' }"
                    type="button"
                    @click="workspaceStore.setDuplicateImportAction(candidate.id, 'skip')"
                  >
                    跳过
                  </button>
                  <button
                    class="duplicate-action-btn keep"
                    :class="{ active: candidate.action === 'keep' }"
                    type="button"
                    @click="workspaceStore.setDuplicateImportAction(candidate.id, 'keep')"
                  >
                    保留
                  </button>
                </div>
              </div>
              <div class="duplicate-path-grid">
                <div>
                  <span>新导入</span>
                  <strong :title="candidate.item.sourceRelativePath">{{ candidate.item.sourceRelativePath }}</strong>
                </div>
                <div>
                  <span>已存在</span>
                  <strong :title="candidate.existingItems.map((item) => item.sourceRelativePath).join(' / ')">
                    {{ candidate.existingItems.map((item) => item.sourceRelativePath).join(' / ') }}
                  </strong>
                </div>
              </div>
            </div>
          </div>
          <div class="confirm-note">选择“保留”会让相同内容在不同位置共存；选择“跳过”不会改变当前工作台列表。</div>
          <div class="modal-actions">
            <button class="btn-ghost" type="button" @click="workspaceStore.closeDuplicateImportModal()">取消</button>
            <button class="btn-primary" type="button" @click="workspaceStore.confirmDuplicateImports()">确认处理</button>
          </div>
        </div>
      </div>
    </div>

    <div class="modal-mask" id="executeModal" :hidden="!workspaceStore.modalState.execute">
      <div class="modal-card" :class="{ 'is-busy': workspaceStore.isExporting }" role="dialog" aria-modal="true" aria-labelledby="executeModalTitle">
        <div class="modal-hdr">
          <div>
            <div class="modal-title" id="executeModalTitle">{{ workspaceStore.isExporting ? '正在导出' : '确认导出' }}</div>
            <div class="modal-desc">优先通过本地服务选择输出文件夹并写入文件；浏览器导入批次会回退到页面内目录写入。</div>
          </div>
          <button class="modal-close" type="button" aria-label="关闭执行弹窗" :disabled="isBusy" @click="workspaceStore.closeExecuteModal()">×</button>
        </div>
        <div class="modal-body">
          <div v-if="workspaceStore.isExporting" class="export-progress-panel" aria-live="polite">
            <div class="export-progress-top">
              <span>{{ summaryProgressLabel }}</span>
              <strong>{{ workspaceStore.exportProgressPercent }}%</strong>
            </div>
            <div class="export-progress-track">
              <div class="export-progress-fill" :style="{ width: `${workspaceStore.exportProgressPercent}%` }"></div>
            </div>
            <div class="export-progress-path">
              {{ workspaceStore.exportOutputPath || '等待选择输出目录' }}
            </div>
          </div>
          <div class="confirm-grid">
            <div class="confirm-stat"><span class="k">待执行条数</span><span class="v" id="confirmPendingCount">{{ workspaceStore.processedItems.filter((item: WorkbenchItem) => item.executionStatus !== 'succeeded').length }}</span></div>
            <div class="confirm-stat"><span class="k">冲突条数</span><span class="v" id="confirmConflictCount">{{ processedConflictCount }}</span></div>
            <div class="confirm-stat"><span class="k">未分类条数</span><span class="v" id="confirmWarningCount">{{ processedWarningCount }}</span></div>
            <div class="confirm-stat"><span class="k">导出方式</span><span class="v">{{ workspaceStore.modalState.preserveStructure ? '保留目录结构' : '平铺到根目录' }}</span></div>
          </div>
          <label class="confirm-option">
            <input
              type="checkbox"
              :checked="workspaceStore.modalState.preserveStructure"
              :disabled="isBusy"
              @change="workspaceStore.setPreserveStructure(($event.target as HTMLInputElement).checked)"
            >
            <span>保留原目录结构</span>
          </label>
          <div class="confirm-note">勾选后会按原相对路径导出到目标文件夹；取消勾选后会将文件统一导出到目标文件夹根目录。</div>
          <div class="modal-actions">
            <button class="btn-ghost" type="button" :disabled="isBusy" @click="workspaceStore.closeExecuteModal()">取消</button>
            <button class="btn-primary" type="button" :disabled="isBusy || processedConflictCount > 0 || !workspaceStore.processedItems.filter((item: WorkbenchItem) => item.executionStatus !== 'succeeded').length" @click="workspaceStore.executeRename()">
              {{ workspaceStore.isExporting ? '导出中...' : '确认导出' }}
            </button>
          </div>
        </div>
      </div>
    </div>

    <div class="modal-mask" id="errorCodesModal" :hidden="!workspaceStore.modalState.errorCodes">
      <div class="modal-card error-code-modal-card" role="dialog" aria-modal="true" aria-labelledby="errorCodesTitle">
        <div class="modal-hdr">
          <div>
            <div class="modal-title" id="errorCodesTitle">错误代码表</div>
            <div class="modal-desc">控制台日志中的代码用于定位问题类型和下一步处理方式。</div>
          </div>
          <button class="modal-close" type="button" aria-label="关闭错误代码表" @click="workspaceStore.closeErrorCodesModal()">×</button>
        </div>
        <div class="modal-body">
          <div class="error-code-groups">
            <section v-for="group in errorCodeGroups" :key="group.module" class="error-code-group">
              <div class="error-code-group-title">{{ group.module }}</div>
              <div class="error-code-list">
                <div v-for="entry in group.entries" :key="entry.code" class="error-code-row">
                  <div class="error-code-row-head">
                    <span class="error-code-token">{{ entry.code }}</span>
                    <span class="error-code-title">{{ entry.title }}</span>
                  </div>
                  <div class="error-code-detail">{{ entry.detail }}</div>
                  <div class="error-code-action">{{ entry.action }}</div>
                </div>
              </div>
            </section>
          </div>
        </div>
      </div>
    </div>
  </main>
</template>

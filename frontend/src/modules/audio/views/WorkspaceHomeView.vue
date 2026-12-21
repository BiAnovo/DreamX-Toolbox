<script setup lang="ts">
import {
  ArrowLeft,
  ArrowRight,
  AudioLines,
  Check,
  ChevronDown,
  ChevronUp,
  MoreHorizontal,
  Pause,
  Play,
  Plus,
  Search,
  Upload,
  X,
} from '@lucide/vue'
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import ThemedSelect from '../components/ThemedSelect.vue'
import { errorCodeCatalog, errorCodeModules } from '../services/errorCodes'
import { resolveOriginalNameField, sanitizeConnectorInput } from '../services/workspacePrototype'
import { useWorkspaceStore } from '../stores/workspace'
import type {
  ImportMode,
  RuleCalibrationEntry,
  SegmentConfig,
  SegmentType,
  SelectOption,
  WorkbenchItem,
} from '../types/workspace'

const props = withDefaults(defineProps<{
  engineOnline?: boolean
}>(), {
  engineOnline: true,
})

const workspaceStore = useWorkspaceStore()

/* --------------------------------------------------------------------------
   Derived State
   -------------------------------------------------------------------------- */
const processedConflictCount = computed(() => workspaceStore.summary.processedConflict)
const processedWarningCount = computed(() => workspaceStore.summary.processedUnclassified)
const isBusy = computed(() => workspaceStore.isBusy)
const canDeletePreset = computed(() => workspaceStore.presets.length > 1)
const canExportLogs = computed(() =>
  Boolean(workspaceStore.summary.processed.length || workspaceStore.consoleLogs.length || workspaceStore.lastExportBundle),
)

const pendingExportCount = computed(() =>
  workspaceStore.processedItems.filter((item: WorkbenchItem) => item.executionStatus !== 'succeeded').length,
)

const summaryProgressPercent = computed(() => {
  if (workspaceStore.isImporting) return workspaceStore.importProgressPercent
  if (workspaceStore.isExporting) return workspaceStore.exportProgressPercent
  return 100
})

const summaryProgressLabel = computed(() => {
  if (workspaceStore.isImporting) return workspaceStore.importProgressLabel || '正在导入音频素材...'
  if (workspaceStore.isExporting) return workspaceStore.exportProgressLabel || '正在批量导出音频...'
  return '本批次导出已完成'
})

const exportCompletedBanner = ref(false)
const showProgressStrip = computed(() =>
  workspaceStore.isImporting || workspaceStore.isExporting || exportCompletedBanner.value,
)

watch(
  () => workspaceStore.isExporting,
  (nowExporting, wasExporting) => {
    if (nowExporting) {
      exportCompletedBanner.value = false
    } else if (wasExporting && workspaceStore.lastOutputPath) {
      exportCompletedBanner.value = true
    }
  },
)

function dismissCompletedBanner() {
  exportCompletedBanner.value = false
}

const headerStatusText = computed(() => {
  const total = workspaceStore.items.length
  if (!total) return '等待导入素材'
  if (processedConflictCount.value > 0) {
    return `${total} 个素材 · ${processedConflictCount.value} 条重名冲突`
  }
  return `${total} 个素材 · ${workspaceStore.summary.pending.length} 待处理 · ${workspaceStore.summary.processed.length} 已就绪`
})

const errorCodeGroups = computed(() =>
  errorCodeModules
    .map((module) => ({
      module,
      entries: errorCodeCatalog.filter((entry) => entry.module === module),
    }))
    .filter((group) => group.entries.length),
)

/* Search filter inside Pending Pool */
const pendingSearchQuery = ref('')

const filteredPendingItems = computed(() => {
  const q = pendingSearchQuery.value.trim().toLowerCase()
  const base = workspaceStore.visiblePendingItems
  if (!q) return base
  return base.filter((item: WorkbenchItem) => {
    const desc = (item.desc || '').toLowerCase()
    const raw = (item.audioName || '').toLowerCase()
    const rel = (item.sourceRelativePath || '').toLowerCase()
    const cat = (item.l1 || '').toLowerCase()
    const ext = (item.ext || '').toLowerCase()
    return desc.includes(q) || raw.includes(q) || rel.includes(q) || cat.includes(q) || ext.includes(q)
  })
})

const pendingToggleAllState = computed(() => {
  const total = filteredPendingItems.value.length
  const checked = filteredPendingItems.value.filter((item: WorkbenchItem) => item.checkedPending).length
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

/* --------------------------------------------------------------------------
   Local UI State & Refs
   -------------------------------------------------------------------------- */
const importScope = ref<ImportMode>('flat')
const filePickerRef = ref<HTMLInputElement | null>(null)
const pendingDropActive = ref(false)
const consoleDrawerOpen = ref(false)
const draggedSegmentIndex = ref<number | null>(null)
const dragOverSegmentIndex = ref<number | null>(null)
const activeSegmentId = ref<string | null>(null)
const segmentPopoverStyle = ref<Record<string, string>>({})
const presetMenuButtonRef = ref<HTMLButtonElement | null>(null)
const presetMenuRef = ref<HTMLElement | null>(null)
const presetMenuStyle = ref<Record<string, string>>({})
const addSegMenuOpen = ref(false)
const addSegButtonRef = ref<HTMLButtonElement | null>(null)
const addSegMenuRef = ref<HTMLElement | null>(null)
const addSegMenuStyle = ref<Record<string, string>>({})
const editingPresetName = ref(false)
const presetRenameDraft = ref('')
const presetRenameInputRef = ref<HTMLInputElement | null>(null)
const droppedEntries = ref<DroppedFileSystemEntry[]>([])
const dropImportModalOpen = ref(false)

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

const droppedDirectoryCount = computed(() => droppedEntries.value.filter((entry) => entry.isDirectory).length)

const activeSegment = computed(() =>
  workspaceStore.segments.find((s: SegmentConfig) => s.id === activeSegmentId.value) ?? null,
)
const activeSegmentIndex = computed(() =>
  workspaceStore.segments.findIndex((s: SegmentConfig) => s.id === activeSegmentId.value),
)

/* --------------------------------------------------------------------------
   Segment Helpers
   -------------------------------------------------------------------------- */
function getSegmentTypeLabel(type: SegmentType) {
  if (type === 'category') return '分类'
  if (type === 'desc') return '描述'
  if (type === 'num') return '编号'
  return '时间戳'
}

function getSegmentChipMeta(segment: SegmentConfig) {
  if (segment.type === 'category') {
    return segment.assignMode === '统一填写' ? (segment.assignValue || '未填') : '映射原名'
  }
  if (segment.type === 'desc') {
    if (segment.assignMode === '各自描述') return '逐条编辑'
    if (segment.assignMode === '映射原始文件名') return '映射原名'
    return segment.assignValue || '统一'
  }
  if (segment.type === 'num') {
    return `#${segment.assignValue || '01'}`
  }
  return segment.datetimeFormat === '自定义'
    ? (segment.datetimeFormatCustom || '自定义')
    : (segment.datetimeFormat || 'YYMMDD')
}

function getConnectorGlyph(segment: SegmentConfig) {
  if (!segment.connector || segment.connector === '无') return '·'
  if (segment.connector === ' ') return '␣'
  if (segment.connector === '自定义') return sanitizeConnectorInput(segment.connectorCustom) || '·'
  return segment.connector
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

function isLastSegment(index: number) {
  return index === workspaceStore.segments.length - 1
}

function clampNumber(value: number, min: number, max: number) {
  return Math.min(max, Math.max(min, value))
}

/* --------------------------------------------------------------------------
   Segment Drag Reorder
   -------------------------------------------------------------------------- */
function handleSegmentDragStart(index: number, event: DragEvent) {
  draggedSegmentIndex.value = index
  if (event.dataTransfer) {
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', String(index))
  }
}

function handleSegmentDragOver(index: number, event: DragEvent) {
  if (draggedSegmentIndex.value === null) return
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
  dragOverSegmentIndex.value = index
}

function handleSegmentDrop(targetIndex: number, event: DragEvent) {
  event.preventDefault()
  const fromIndex = draggedSegmentIndex.value
  if (fromIndex !== null && fromIndex !== targetIndex) {
    workspaceStore.reorderSegments(fromIndex, targetIndex)
  }
  draggedSegmentIndex.value = null
  dragOverSegmentIndex.value = null
}

function handleSegmentDragEnd() {
  draggedSegmentIndex.value = null
  dragOverSegmentIndex.value = null
}

/* --------------------------------------------------------------------------
   Floating Menus & Segment Inspector Popover
   -------------------------------------------------------------------------- */
function openSegmentPopover(segmentId: string, event: Event) {
  event.stopPropagation()
  addSegMenuOpen.value = false
  workspaceStore.closePresetMenu()

  if (activeSegmentId.value === segmentId) {
    closeSegmentPopover()
    return
  }

  const target = (event.currentTarget as HTMLElement | null)
  const rect = target?.getBoundingClientRect()
  activeSegmentId.value = segmentId

  if (rect) {
    const popWidth = 286
    const estHeight = 310
    const left = clampNumber(rect.left, 12, window.innerWidth - popWidth - 12)
    const spaceBelow = window.innerHeight - rect.bottom - 12
    const top = spaceBelow >= estHeight || spaceBelow > rect.top
      ? Math.min(window.innerHeight - estHeight - 12, rect.bottom + 8)
      : Math.max(12, rect.top - estHeight - 8)
    segmentPopoverStyle.value = {
      left: `${Math.round(left)}px`,
      top: `${Math.round(top)}px`,
    }
  }
}

function closeSegmentPopover() {
  activeSegmentId.value = null
}

function removeSegmentFromInspector(segmentId: string) {
  closeSegmentPopover()
  workspaceStore.removeSegment(segmentId)
}

function updatePresetMenuPosition() {
  if (!workspaceStore.modalState.presetMenu) return
  const button = presetMenuButtonRef.value
  if (!button) return
  const rect = button.getBoundingClientRect()
  const menuWidth = 152
  const left = clampNumber(rect.left, 12, window.innerWidth - menuWidth - 12)
  presetMenuStyle.value = {
    left: `${Math.round(left)}px`,
    top: `${Math.round(rect.bottom + 6)}px`,
    minWidth: `${menuWidth}px`,
  }
}

function togglePresetMenuFromButton(event: Event) {
  event.stopPropagation()
  addSegMenuOpen.value = false
  closeSegmentPopover()
  workspaceStore.togglePresetMenu()
  if (workspaceStore.modalState.presetMenu) void nextTick(updatePresetMenuPosition)
}

function toggleAddSegMenu(event: Event) {
  event.stopPropagation()
  workspaceStore.closePresetMenu()
  closeSegmentPopover()
  addSegMenuOpen.value = !addSegMenuOpen.value
  if (addSegMenuOpen.value) {
    const btn = addSegButtonRef.value
    if (btn) {
      const rect = btn.getBoundingClientRect()
      const menuWidth = 172
      const left = clampNumber(rect.left, 12, window.innerWidth - menuWidth - 12)
      addSegMenuStyle.value = {
        left: `${Math.round(left)}px`,
        top: `${Math.round(rect.bottom + 6)}px`,
        minWidth: `${menuWidth}px`,
      }
    }
  }
}

function handleQuickAddSegment(type: SegmentType) {
  addSegMenuOpen.value = false
  workspaceStore.addSegment(type)
}

function handleDocumentPointerDown(event: PointerEvent) {
  const target = event.target as HTMLElement | null
  if (!target) return

  if (activeSegmentId.value) {
    if (!target.closest('.audio-seg-popover') && !target.closest('.seg-chip') && !target.closest('.themed-select-menu')) {
      closeSegmentPopover()
    }
  }
  if (workspaceStore.modalState.presetMenu) {
    if (!presetMenuButtonRef.value?.contains(target) && !presetMenuRef.value?.contains(target)) {
      workspaceStore.closePresetMenu()
    }
  }
  if (addSegMenuOpen.value) {
    if (!addSegButtonRef.value?.contains(target) && !addSegMenuRef.value?.contains(target)) {
      addSegMenuOpen.value = false
    }
  }
}

function handleKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    if (activeSegmentId.value) closeSegmentPopover()
    if (addSegMenuOpen.value) addSegMenuOpen.value = false
    if (workspaceStore.modalState.presetMenu) workspaceStore.closePresetMenu()
  }
}

/* --------------------------------------------------------------------------
   Preset Inline Rename & Segment Field Handlers
   -------------------------------------------------------------------------- */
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

function handleConnectorChoice(segmentId: string, nextValue: string) {
  workspaceStore.setSegmentConnector(segmentId, nextValue)
  if (nextValue === '自定义') {
    void nextTick(() => {
      document.querySelector<HTMLInputElement>('.audio-seg-popover [data-field="connector-custom"]')?.focus()
    })
  }
}

function handleCustomConnectorBlur(segmentId: string, value: string) {
  if (!value.trim()) workspaceStore.setSegmentConnector(segmentId, '无')
}

function handleWrapChoice(segmentId: string, nextValue: string) {
  workspaceStore.updateSegmentField(segmentId, { wrap: nextValue })
  if (nextValue === '自定义') {
    void nextTick(() => {
      document.querySelector<HTMLInputElement>('.audio-seg-popover [data-field="wrap-custom"]')?.focus()
    })
  }
}

function handleCustomWrapBlur(segmentId: string, value: string) {
  if (!value.trim()) workspaceStore.updateSegmentField(segmentId, { wrap: '无', wrapCustom: '' })
}

/* --------------------------------------------------------------------------
   Pool & Status Helpers
   -------------------------------------------------------------------------- */
function getDisplayStatus(stage: 'pending' | 'processed', itemId: number) {
  const item = workspaceStore.items.find((entry: WorkbenchItem) => entry.id === itemId)
  if (!item) return 'wn'
  return stage === 'processed' ? item.processedStatus : item.status
}

function getStatusLabel(stage: 'pending' | 'processed', status: string) {
  if (status === 'cf') return '冲突'
  if (status === 'wn') return '未分类'
  return stage === 'processed' ? '就绪' : '正常'
}

function toggleStageSelectionWithStop(stage: 'pending' | 'processed', itemId: number, event: Event) {
  const target = event.target as HTMLElement
  if (target.closest('.play-btn') || target.closest('input')) return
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

function getCalibrationDraftKey(entry: RuleCalibrationEntry) {
  return entry.id
}

function getInputWidthCh(text: string) {
  return `${Math.max(6, Math.min(20, Math.round((text?.length || 4) * 1.65) + 2))}ch`
}

/* --------------------------------------------------------------------------
   Import & Drag-and-Drop Handlers (100% Preserved)
   -------------------------------------------------------------------------- */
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
    Object.defineProperty(nextFile, 'webkitRelativePath', { value: relativePath, configurable: true })
  } catch {
    return file
  }
  return nextFile
}

function readDroppedFile(entry: DroppedFileEntry, relativePath: string) {
  return new Promise<File>((resolve, reject) => {
    entry.file((file) => resolve(attachRelativePath(file, relativePath)), reject)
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
  if (entry.isFile) return [await readDroppedFile(entry as DroppedFileEntry, relativePath)]
  if (!entry.isDirectory) return []
  const children = await readDroppedDirectoryEntries(entry as DroppedDirectoryEntry)
  const files: File[] = []
  for (const child of children) {
    if (child.isFile) {
      files.push(...await collectFilesFromDroppedEntry(child, mode, relativePath))
    } else if (mode === 'recursive' && child.isDirectory) {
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
  if (dataTransfer.files?.length) {
    await workspaceStore.importFromFileList(dataTransfer.files, 'flat')
  }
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

onMounted(() => {
  document.addEventListener('pointerdown', handleDocumentPointerDown)
  document.addEventListener('keydown', handleKeydown)
  workspaceStore.initializeWorkspace()
  void workspaceStore.runStartupChecks()
})

onUnmounted(() => {
  document.removeEventListener('pointerdown', handleDocumentPointerDown)
  document.removeEventListener('keydown', handleKeydown)
})
</script>

<template>
  <main class="audio-viewport" :class="{ 'is-busy': isBusy }">
    <!-- 1. Clean 48px Module Header Bar (Aligned with Deliver StatusHeader) -->
    <header class="module-bar">
      <div class="module-bar-left">
        <span class="module-title">音频批量命名</span>
        <span
          class="status-pill"
          :class="{ 'is-danger': processedConflictCount > 0 }"
        >
          <span class="status-dot-sm" />
          <span>{{ headerStatusText }}</span>
        </span>
      </div>

      <div class="module-bar-right">
        <button
          id="pendingImportBtn"
          type="button"
          class="btn btn-subtle"
          :disabled="isBusy"
          @click="workspaceStore.openImportModal()"
        >
          <Upload :size="14" aria-hidden="true" />
          导入素材
        </button>
        <button
          id="executeBtn"
          type="button"
          class="btn btn-cta"
          :disabled="isBusy || !workspaceStore.summary.processed.length"
          @click="workspaceStore.openExecuteModal()"
        >
          导出 ({{ workspaceStore.summary.processed.length }})
        </button>
      </div>
    </header>

    <!-- On-Demand Progress Strip (Hidden When Idle!) -->
    <section
      v-if="showProgressStrip"
      class="progress-strip"
      :class="{ 'is-done': !isBusy && exportCompletedBanner }"
    >
      <div class="progress-strip-info">
        <div class="progress-strip-title">{{ summaryProgressLabel }}</div>
        <div class="progress-strip-sub mono">
          {{ workspaceStore.exportOutputPath || workspaceStore.lastOutputPath || '处理当前批次...' }}
        </div>
      </div>
      <div class="progress-track-wrap">
        <div class="progress-track">
          <div class="progress-fill" :style="{ width: `${summaryProgressPercent}%` }" />
        </div>
        <span class="progress-pct mono">{{ summaryProgressPercent }}%</span>
      </div>
      <button
        v-if="!isBusy && exportCompletedBanner"
        type="button"
        class="btn btn-subtle btn-sm"
        @click="dismissCompletedBanner()"
      >
        收起进度
      </button>
    </section>

    <!-- 2. Naming Rule Studio: Quiet Utility Line + Single Hero Formula Stage -->
    <section class="rule-ribbon" id="ruleSection">
      <div class="ribbon-row">
        <div class="ribbon-group">
          <span class="ribbon-label">预设</span>

          <input
            v-if="editingPresetName"
            ref="presetRenameInputRef"
            class="studio-input preset-rename-input"
            type="text"
            aria-label="编辑预设名称"
            :value="presetRenameDraft"
            @input="presetRenameDraft = ($event.target as HTMLInputElement).value"
            @blur="commitPresetRename()"
            @keydown.enter.prevent="commitPresetRename()"
            @keydown.esc.prevent="cancelPresetRename()"
          >
          <ThemedSelect
            v-else
            trigger-id="presetSelect"
            class="preset-select"
            menu-class="preset-select-menu"
            ariaLabel="命名预设列表"
            :model-value="workspaceStore.activePresetId ?? null"
            :options="presetOptions"
            @dblclick.stop="beginPresetRename()"
            @update:model-value="workspaceStore.handlePresetSelectionChange(Number($event))"
          />

          <button
            id="savePresetBtn"
            type="button"
            class="btn btn-subtle btn-sm"
            :disabled="!workspaceStore.activePresetDirty"
            @click="workspaceStore.saveActivePreset()"
          >
            保存<span v-if="workspaceStore.activePresetDirty" class="dirty-dot" />
          </button>

          <button
            ref="presetMenuButtonRef"
            id="presetMenuBtn"
            type="button"
            class="btn btn-ghost btn-sm btn-icon"
            title="更多预设操作"
            aria-label="更多预设操作"
            @click="togglePresetMenuFromButton($event)"
          >
            <MoreHorizontal :size="14" />
          </button>

          <span class="ribbon-sep" aria-hidden="true" />

          <button
            id="calibrationBtn"
            type="button"
            class="btn btn-ghost btn-sm"
            :disabled="isBusy"
            @click="workspaceStore.openCalibrationModal()"
          >
            词条校准
            <span v-if="workspaceStore.ruleCalibrations.length" class="mono muted-count">
              ({{ workspaceStore.ruleCalibrations.length }})
            </span>
          </button>
        </div>

        <div class="ribbon-telemetry mono">
          <span class="telemetry-item">
            时长 <strong id="summaryTotalDuration">{{ workspaceStore.formatDuration(workspaceStore.summary.totalDuration) }}</strong>
          </span>
          <span class="telemetry-item">
            体积 <strong id="summaryTotalSize">{{ workspaceStore.formatBytes(workspaceStore.summary.totalSize) }}</strong>
          </span>
          <span
            class="telemetry-item"
            :class="processedConflictCount > 0 ? 'is-warn' : 'is-good'"
          >
            合规 <strong id="summaryComplianceRate">{{ workspaceStore.complianceRate }}</strong>
          </span>
        </div>
      </div>

      <!-- Single Hero Formula Stage: Focal Preview on Top + Full-Width Segment Strip Below -->
      <div class="formula-stage">
        <div class="formula-hero-bar">
          <div class="formula-hero-preview" title="按当前命名公式实时生成的输出示例">
            <span class="live-preview-tag">输出预览</span>
            <span class="live-preview-tokens">
              <template v-for="part in workspaceStore.previewNameParts" :key="part.key">
                <span v-if="part.type === 'separator'" class="tok-sep">{{ part.value }}</span>
                <span v-else :class="`tok-${part.type}`">{{ part.value }}</span>
              </template>
              <span v-if="!workspaceStore.previewNameParts.length" class="tok-sep">请添加命名片段</span>
            </span>
          </div>

          <button
            id="pendingApplyBtn"
            type="button"
            class="btn btn-accent-soft"
            :disabled="isBusy || !workspaceStore.checkedPendingItems.length"
            @click="workspaceStore.applySelectedPending()"
          >
            应用到结果 ({{ workspaceStore.checkedPendingItems.length }})
            <ArrowRight :size="13" aria-hidden="true" />
          </button>
        </div>

        <div class="segments-strip" id="segmentFlow" title="点击片段编辑属性，拖动可调整顺序">
          <template v-for="(segment, index) in workspaceStore.segments" :key="segment.id">
            <div
              class="seg-chip"
              :class="{
                'is-active': activeSegmentId === segment.id,
                'is-dragging': draggedSegmentIndex === index,
                'is-drop-target': dragOverSegmentIndex === index && draggedSegmentIndex !== index,
              }"
              :data-segment-id="segment.id"
              :data-type="segment.type"
              draggable="true"
              role="button"
              tabindex="0"
              @click="openSegmentPopover(segment.id, $event)"
              @keydown.enter.prevent="openSegmentPopover(segment.id, $event)"
              @dragstart="handleSegmentDragStart(index, $event)"
              @dragover="handleSegmentDragOver(index, $event)"
              @drop="handleSegmentDrop(index, $event)"
              @dragend="handleSegmentDragEnd()"
            >
              <span class="seg-dot" />
              <span class="seg-chip-title">{{ segment.title }}</span>
              <span v-if="isPrimaryDescriptionCapsule(segment)" class="seg-primary-star">主</span>
              <span class="seg-chip-meta mono">{{ getSegmentChipMeta(segment) }}</span>
            </div>

            <span
              v-if="index < workspaceStore.segments.length - 1"
              class="seg-connector"
              title="连接符"
            >
              {{ getConnectorGlyph(segment) }}
            </span>
          </template>

          <button
            ref="addSegButtonRef"
            id="addSegmentBtn"
            type="button"
            class="seg-add-btn"
            :disabled="isBusy"
            @click="toggleAddSegMenu($event)"
          >
            <Plus :size="12" aria-hidden="true" />
            添加片段
          </button>
        </div>
      </div>
    </section>

    <!-- 3. Gridless Dual-Pool Split Workspace -->
    <section class="dual-pool-workspace">
      <!-- LEFT POOL: 待处理素材 -->
      <div
        class="pool-pane"
        :class="{ 'is-drag-active': pendingDropActive }"
        @dragenter="handlePendingDragEnter"
        @dragover="handlePendingDragOver"
        @dragleave="handlePendingDragLeave"
        @drop="handlePendingDrop"
      >
        <div class="pool-toolbar">
          <div class="pool-toolbar-left">
            <button
              id="pendingToggleAll"
              type="button"
              class="studio-check"
              :class="{ 'is-checked': pendingToggleAllState.on, 'is-partial': pendingToggleAllState.partial }"
              title="全选待处理"
              aria-label="全选待处理"
              @click="workspaceStore.toggleAllInStage('pending')"
            >
              <Check v-if="pendingToggleAllState.on" :size="11" :stroke-width="2.8" />
              <span v-else-if="pendingToggleAllState.partial" class="check-dash" />
            </button>
            <span class="pool-title">待处理素材</span>
            <span class="pool-count">{{ workspaceStore.summary.pending.length }}</span>
          </div>

          <div class="pool-toolbar-right">
            <div class="smart-search">
              <Search :size="12" class="search-icon" aria-hidden="true" />
              <input
                v-model="pendingSearchQuery"
                type="text"
                placeholder="筛选文件名 / 分类..."
                aria-label="筛选待处理素材"
              >
            </div>
            <button
              id="pendingClearBtn"
              type="button"
              class="btn btn-ghost btn-sm"
              :disabled="isBusy || !workspaceStore.pendingItems.length"
              @click="workspaceStore.clearPendingItems()"
            >
              清空
            </button>
          </div>
        </div>

        <div class="pool-list" id="pendingList">
          <div
            v-if="!workspaceStore.pendingItems.length"
            class="empty-canvas"
          >
            <div class="empty-canvas-icon">
              <Upload :size="18" :stroke-width="1.75" />
            </div>
            <div class="empty-canvas-title">拖拽音频文件夹到这里</div>
            <div class="empty-canvas-desc">支持 WAV / FLAC / MP3 / AIFF / M4A，自动保留相对路径</div>
            <div class="empty-canvas-action">
              <button
                type="button"
                class="btn btn-subtle btn-sm"
                @click="workspaceStore.openImportModal()"
              >
                选择文件夹
              </button>
            </div>
          </div>

          <div v-else-if="!filteredPendingItems.length" class="empty-canvas">
            <div class="empty-canvas-title">没有匹配的待处理素材</div>
            <div class="empty-canvas-desc">尝试调整筛选关键词或清除底部状态过滤</div>
          </div>

          <div
            v-for="item in filteredPendingItems"
            :key="item.id"
            class="audio-row"
            :class="{
              'is-selected': item.checkedPending,
              'is-playing': workspaceStore.playingPendingId === item.id,
            }"
            @click="toggleStageSelectionWithStop('pending', item.id, $event)"
          >
            <button
              type="button"
              class="studio-check"
              :class="{ 'is-checked': item.checkedPending }"
              aria-label="选择素材"
              @click.stop="workspaceStore.toggleStageSelection('pending', item.id)"
            >
              <Check v-if="item.checkedPending" :size="11" :stroke-width="2.8" />
            </button>

            <button
              type="button"
              class="play-btn"
              title="试听音频"
              aria-label="试听音频"
              :disabled="isBusy"
              @click.stop="workspaceStore.togglePlay('pending', item.id)"
            >
              <Pause v-if="workspaceStore.playingPendingId === item.id" :size="11" fill="currentColor" />
              <Play v-else :size="11" fill="currentColor" />
            </button>

            <div class="row-main">
              <div v-if="perItemDescriptionSegments.length" class="inline-edit-wrap">
                <template v-for="(segment, sIdx) in perItemDescriptionSegments" :key="segment.id">
                  <input
                    class="inline-input"
                    type="text"
                    :aria-label="segment.title"
                    :placeholder="segment.title"
                    :value="getPerItemDescriptionValue(item, segment)"
                    :disabled="isBusy"
                    @click.stop
                    @input="handlePendingDescriptionInput(item.id, segment.id, $event)"
                  >
                  <span
                    v-if="getPendingDescriptionSeparator(segment, sIdx)"
                    class="inline-edit-sep mono"
                  >
                    {{ getPendingDescriptionSeparator(segment, sIdx) }}
                  </span>
                </template>
              </div>
              <div v-else class="row-title-static" :title="item.desc || item.audioName">
                {{ item.desc || item.audioName }}
              </div>

              <div class="row-sub mono">
                <span class="row-sub-path" :title="item.sourceRelativePath || item.sourcePath || item.audioName">
                  {{ item.sourceRelativePath || item.sourcePath || item.audioName }}
                </span>
                <span v-if="item.durationSec">· {{ workspaceStore.formatDuration(item.durationSec) }}</span>
                <span v-if="item.sizeBytes">· {{ workspaceStore.formatBytes(item.sizeBytes) }}</span>
              </div>
            </div>

            <div class="row-meta">
              <span v-if="item.l1" class="cat-tag" :title="item.l1">{{ item.l1 }}</span>
              <span class="fmt-tag">{{ (item.ext || 'AUD').toUpperCase() }}</span>
              <span class="state-pill" :class="getDisplayStatus('pending', item.id)">
                {{ getStatusLabel('pending', getDisplayStatus('pending', item.id)) }}
              </span>
            </div>

            <div
              v-if="workspaceStore.playingPendingId === item.id"
              class="row-play-progress"
              :style="{ width: `${workspaceStore.playingProgress}%` }"
            />
          </div>
        </div>
      </div>

      <!-- RIGHT POOL: 命名结果预览 -->
      <div class="pool-pane">
        <div class="pool-toolbar">
          <div class="pool-toolbar-left">
            <button
              id="processedToggleAll"
              type="button"
              class="studio-check"
              :class="{ 'is-checked': processedToggleAllState.on, 'is-partial': processedToggleAllState.partial }"
              title="全选结果"
              aria-label="全选结果"
              :disabled="isBusy"
              @click="workspaceStore.toggleAllInStage('processed')"
            >
              <Check v-if="processedToggleAllState.on" :size="11" :stroke-width="2.8" />
              <span v-else-if="processedToggleAllState.partial" class="check-dash" />
            </button>
            <span class="pool-title">命名结果预览</span>
            <span class="pool-count">{{ workspaceStore.summary.processed.length }}</span>

            <button
              type="button"
              class="filter-chip"
              :class="{ 'is-active': !workspaceStore.activeSummaryFilter }"
              @click="workspaceStore.activeSummaryFilter && workspaceStore.toggleSummaryFilter(workspaceStore.activeSummaryFilter)"
            >
              全部
            </button>
            <button
              v-if="processedConflictCount > 0 || workspaceStore.activeSummaryFilter === 'cf'"
              type="button"
              class="filter-chip is-danger"
              :class="{ 'is-active': workspaceStore.activeSummaryFilter === 'cf' }"
              @click="workspaceStore.toggleSummaryFilter('cf')"
            >
              冲突 ({{ processedConflictCount }})
            </button>
          </div>

          <div class="pool-toolbar-right">
            <button
              id="processedReturnBtn"
              type="button"
              class="btn btn-ghost btn-sm"
              :disabled="isBusy || !workspaceStore.checkedProcessedItems.length"
              @click="workspaceStore.returnSelectedProcessed()"
            >
              <ArrowLeft :size="13" aria-hidden="true" />
              退回待处理
            </button>
          </div>
        </div>

        <div class="pool-list" id="processedList">
          <div v-if="!workspaceStore.processedItems.length" class="empty-canvas">
            <div class="empty-canvas-icon">
              <AudioLines :size="18" :stroke-width="1.75" />
            </div>
            <div class="empty-canvas-title">暂无命名结果</div>
            <div class="empty-canvas-desc">勾选左侧待处理素材后，点击上方「应用到结果」生成预览</div>
            <div class="empty-canvas-action" aria-hidden="true" />
          </div>

          <div v-else-if="!workspaceStore.visibleProcessedItems.length" class="empty-canvas">
            <div class="empty-canvas-title">当前筛选下没有结果</div>
            <div class="empty-canvas-desc">点击上方「全部」查看全部已处理素材</div>
          </div>

          <div
            v-for="item in workspaceStore.visibleProcessedItems"
            :key="item.id"
            class="audio-row"
            :class="{
              'is-selected': item.checkedProcessed,
              'is-conflict': getDisplayStatus('processed', item.id) === 'cf',
              'is-playing': workspaceStore.playingProcessedId === item.id,
            }"
            @click="toggleStageSelectionWithStop('processed', item.id, $event)"
          >
            <button
              type="button"
              class="studio-check"
              :class="{ 'is-checked': item.checkedProcessed }"
              aria-label="选择结果"
              @click.stop="workspaceStore.toggleStageSelection('processed', item.id)"
            >
              <Check v-if="item.checkedProcessed" :size="11" :stroke-width="2.8" />
            </button>

            <button
              type="button"
              class="play-btn"
              title="试听音频"
              aria-label="试听音频"
              :disabled="isBusy"
              @click.stop="workspaceStore.togglePlay('processed', item.id)"
            >
              <Pause v-if="workspaceStore.playingProcessedId === item.id" :size="11" fill="currentColor" />
              <Play v-else :size="11" fill="currentColor" />
            </button>

            <div class="row-main">
              <div class="composed-line" :title="item.processedName || item.targetFileName">
                <template v-for="part in item.processedParts" :key="part.key">
                  <span v-if="part.type === 'separator'" class="tok-sep">{{ part.value }}</span>
                  <input
                    v-else-if="part.editable"
                    class="composed-token-input"
                    type="text"
                    :style="{ width: getInputWidthCh(part.editValue ?? item.desc) }"
                    :aria-label="`编辑${part.label}`"
                    :value="part.editValue ?? item.desc"
                    :disabled="isBusy"
                    @click.stop
                    @input="handleProcessedDescriptionInput(item.id, part.segmentId || '', $event)"
                  >
                  <span v-else :class="`tok-${part.type}`">{{ part.value }}</span>
                </template>
              </div>
              <div class="row-sub mono">
                <span class="row-sub-path">原: {{ item.audioName }}{{ item.ext ? `.${item.ext}` : '' }}</span>
                <span v-if="item.durationSec">· {{ workspaceStore.formatDuration(item.durationSec) }}</span>
                <span v-if="item.sizeBytes">· {{ workspaceStore.formatBytes(item.sizeBytes) }}</span>
              </div>
            </div>

            <div class="row-meta">
              <span class="fmt-tag">{{ (item.ext || 'AUD').toUpperCase() }}</span>
              <span class="state-pill" :class="getDisplayStatus('processed', item.id)">
                {{ getStatusLabel('processed', getDisplayStatus('processed', item.id)) }}
              </span>
            </div>

            <div
              v-if="workspaceStore.playingProcessedId === item.id"
              class="row-play-progress"
              :style="{ width: `${workspaceStore.playingProgress}%` }"
            />
          </div>
        </div>
      </div>
    </section>

    <!-- Scoped Collapsible Log Drawer (Confined Inside Audio Viewport) -->
    <section
      class="log-drawer"
      :class="{ 'is-open': consoleDrawerOpen }"
      :aria-hidden="!consoleDrawerOpen"
    >
      <div class="log-drawer-head">
        <div class="log-drawer-title">
          <span>运行日志</span>
          <span class="pool-count">{{ workspaceStore.consoleLogs.length }}</span>
        </div>
        <div class="log-drawer-actions">
          <button type="button" class="btn btn-ghost btn-sm" :disabled="isBusy" @click="workspaceStore.runStartupChecks()">自检</button>
          <button type="button" class="btn btn-ghost btn-sm" :disabled="isBusy" @click="workspaceStore.openErrorCodesModal()">错误码</button>
          <button type="button" class="btn btn-ghost btn-sm" :disabled="isBusy || !canExportLogs" @click="workspaceStore.exportLogs('manual')">导出日志</button>
          <button type="button" class="btn btn-ghost btn-sm" :disabled="isBusy" @click="workspaceStore.clearLogs()">清空</button>
          <button type="button" class="btn btn-ghost btn-sm btn-icon" title="收起日志" @click="consoleDrawerOpen = false">
            <ChevronDown :size="14" />
          </button>
        </div>
      </div>
      <div class="log-list" id="consoleLogList">
        <div v-if="!workspaceStore.consoleLogs.length" class="log-empty">当前批次暂无控制台记录。</div>
        <div
          v-for="log in workspaceStore.consoleLogs"
          :key="log.id"
          class="log-entry"
          :class="log.level"
        >
          <span class="log-ts">[{{ workspaceStore.formatDateTime(log.timestamp).split(' ')[1] || '--:--:--' }}]</span>
          <span class="log-tag">{{ log.action }}</span>
          <button v-if="log.code" type="button" class="log-code-chip" @click="workspaceStore.openErrorCodesModal()">{{ log.code }}</button>
          <span class="log-msg">{{ log.message }}</span>
        </div>
      </div>
    </section>

    <!-- 4. Minimal 32px Bottom Status Bar (Aligned with Deliver BatchPanel) -->
    <footer class="bottom-bar">
      <div class="bottom-bar-left">
        <span class="runtime-status">
          <span class="status-dot-sm" :class="{ 'is-offline': !props.engineOnline }" />
          <span>{{ props.engineOnline ? '音频运行时就绪' : '音频运行时未连接' }}</span>
          <span class="mono runtime-addr">127.0.0.1:4317</span>
        </span>
        <span class="bar-sep" aria-hidden="true">|</span>
        <button
          type="button"
          class="bottom-stat-btn"
          :class="{ 'is-active': workspaceStore.activeSummaryFilter === 'pending' }"
          @click="workspaceStore.toggleSummaryFilter('pending')"
        >
          待处理 <strong>{{ workspaceStore.summary.pending.length }}</strong>
        </button>
        <button
          type="button"
          class="bottom-stat-btn"
          :class="{ 'is-active': workspaceStore.activeSummaryFilter === 'processed' }"
          @click="workspaceStore.toggleSummaryFilter('processed')"
        >
          已处理 <strong>{{ workspaceStore.summary.processed.length }}</strong>
        </button>
        <button
          type="button"
          class="bottom-stat-btn"
          :class="{ 'is-danger': processedConflictCount > 0, 'is-active': workspaceStore.activeSummaryFilter === 'cf' }"
          @click="workspaceStore.toggleSummaryFilter('cf')"
        >
          冲突 <strong>{{ processedConflictCount }}</strong>
        </button>
      </div>

      <div class="bottom-bar-right">
        <button type="button" class="bottom-stat-btn" @click="consoleDrawerOpen = !consoleDrawerOpen">
          运行日志 ({{ workspaceStore.consoleLogs.length }})
          <ChevronUp :size="12" class="log-chevron" :class="{ 'is-rotated': consoleDrawerOpen }" />
        </button>
      </div>
    </footer>

    <!-- ====================================================================
         Teleported Lightweight Popovers & Menus
         ==================================================================== -->
    <!-- Floating Segment Inspector (286px, Recessed Segmented Controls) -->
    <Teleport to="body">
      <div
        v-if="activeSegment"
        class="audio-seg-popover"
        :style="segmentPopoverStyle"
        :data-segment-id="activeSegment.id"
      >
        <div class="seg-popover-head">
          <div class="seg-popover-head-left">
            <span class="seg-dot" :data-type="activeSegment.type" />
            <input
              class="seg-popover-title-input"
              type="text"
              aria-label="片段名称"
              :value="activeSegment.title"
              @input="workspaceStore.commitSegmentTitleEdit(activeSegment.id, ($event.target as HTMLInputElement).value)"
            >
          </div>
          <button type="button" class="btn btn-ghost btn-sm btn-icon" aria-label="关闭" @click="closeSegmentPopover()">
            <X :size="13" />
          </button>
        </div>

        <div class="seg-popover-body">
          <!-- Mode / Format Segmented Control -->
          <div v-if="activeSegment.type === 'category'" class="insp-field">
            <span class="insp-label">内容来源</span>
            <div class="seg-control">
              <button
                type="button"
                class="seg-control-btn"
                :class="{ 'is-active': activeSegment.assignMode === '统一填写' }"
                @click="workspaceStore.updateSegmentField(activeSegment.id, { assignMode: '统一填写' })"
              >
                统一填写
              </button>
              <button
                type="button"
                class="seg-control-btn"
                :class="{ 'is-active': activeSegment.assignMode === '映射原始文件名' }"
                @click="workspaceStore.updateSegmentField(activeSegment.id, { assignMode: '映射原始文件名' })"
              >
                映射原名
              </button>
            </div>
          </div>

          <div v-else-if="activeSegment.type === 'desc'" class="insp-field">
            <span class="insp-label">内容来源</span>
            <div class="seg-control">
              <button
                type="button"
                class="seg-control-btn"
                :class="{ 'is-active': activeSegment.assignMode === '各自描述' }"
                @click="workspaceStore.updateSegmentField(activeSegment.id, { assignMode: '各自描述' })"
              >
                逐条编辑
              </button>
              <button
                type="button"
                class="seg-control-btn"
                :class="{ 'is-active': activeSegment.assignMode === '映射原始文件名' }"
                @click="workspaceStore.updateSegmentField(activeSegment.id, { assignMode: '映射原始文件名' })"
              >
                映射原名
              </button>
              <button
                type="button"
                class="seg-control-btn"
                :class="{ 'is-active': activeSegment.assignMode === '统一填写' }"
                @click="workspaceStore.updateSegmentField(activeSegment.id, { assignMode: '统一填写' })"
              >
                统一填写
              </button>
            </div>
          </div>

          <div v-else-if="activeSegment.type === 'num'" class="insp-field">
            <span class="insp-label">编号位数</span>
            <div class="seg-control">
              <button
                v-for="fmt in ['两位 01', '三位 001', '四位 0001']"
                :key="fmt"
                type="button"
                class="seg-control-btn mono"
                :class="{ 'is-active': activeSegment.numberFormat === fmt }"
                @click="workspaceStore.updateSegmentField(activeSegment.id, { numberFormat: fmt })"
              >
                {{ fmt.split(' ')[1] }}
              </button>
            </div>
          </div>

          <div v-else-if="activeSegment.type === 'datetime'" class="insp-field">
            <span class="insp-label">日期格式</span>
            <div class="seg-control">
              <button
                v-for="fmt in ['YYMMDD', 'YYYY-MM-DD', '自定义']"
                :key="fmt"
                type="button"
                class="seg-control-btn"
                :class="{ 'is-active': activeSegment.datetimeFormat === fmt }"
                @click="workspaceStore.updateSegmentField(activeSegment.id, { datetimeFormat: fmt })"
              >
                {{ fmt === 'YYYY-MM-DD' ? 'YYYY-MM' : fmt }}
              </button>
            </div>
          </div>

          <!-- Conditional Value Input (Only Shown When Actually Editable!) -->
          <div
            v-if="(activeSegment.type === 'category' && activeSegment.assignMode === '统一填写') || (activeSegment.type === 'desc' && activeSegment.assignMode === '统一填写') || activeSegment.type === 'num'"
            class="insp-field"
          >
            <span class="insp-label">
              {{ activeSegment.type === 'category' ? '分类文本' : activeSegment.type === 'desc' ? '统一描述' : '起始编号' }}
            </span>
            <input
              class="studio-input"
              :class="{ mono: activeSegment.type === 'num' }"
              :value="activeSegment.assignValue"
              @input="workspaceStore.updateSegmentField(activeSegment.id, { assignValue: ($event.target as HTMLInputElement).value })"
            >
          </div>

          <div v-if="activeSegment.type === 'datetime' && activeSegment.datetimeFormat === '自定义'" class="insp-field">
            <span class="insp-label">自定义时间格式</span>
            <input
              class="studio-input mono"
              placeholder="YYMMDD_HHmmss"
              :value="activeSegment.datetimeFormatCustom"
              @input="workspaceStore.updateSegmentField(activeSegment.id, { datetimeFormatCustom: ($event.target as HTMLInputElement).value })"
            >
          </div>

          <!-- Wrap & Connector Side-by-Side -->
          <div class="insp-split" :class="{ 'is-single': activeSegment.type !== 'desc' }">
            <div v-if="activeSegment.type === 'desc'" class="insp-field">
              <span class="insp-label">包裹符</span>
              <div class="seg-control">
                <button
                  v-for="w in ['无', '[]', '()', '自定义']"
                  :key="w"
                  type="button"
                  class="seg-control-btn"
                  :class="{ 'is-active': activeSegment.wrap === w }"
                  @click="handleWrapChoice(activeSegment.id, w)"
                >
                  {{ w === '自定义' ? '…' : w }}
                </button>
              </div>
              <input
                v-if="activeSegment.wrap === '自定义'"
                class="studio-input mono"
                data-field="wrap-custom"
                placeholder="左|右"
                :value="activeSegment.wrapCustom"
                @input="workspaceStore.updateSegmentCustomWrap(activeSegment.id, ($event.target as HTMLInputElement).value)"
                @blur="handleCustomWrapBlur(activeSegment.id, ($event.target as HTMLInputElement).value)"
              >
            </div>

            <div class="insp-field">
              <span class="insp-label">后置连接</span>
              <div class="seg-control">
                <button
                  v-for="c in ['_', '-', '无', '自定义']"
                  :key="c"
                  type="button"
                  class="seg-control-btn"
                  :disabled="isLastSegment(activeSegmentIndex)"
                  :class="{ 'is-active': activeSegment.connector === c }"
                  @click="handleConnectorChoice(activeSegment.id, c)"
                >
                  {{ c === '自定义' ? '…' : c }}
                </button>
              </div>
              <input
                v-if="activeSegment.connector === '自定义'"
                class="studio-input mono"
                data-field="connector-custom"
                placeholder="输入连接符"
                :disabled="isLastSegment(activeSegmentIndex)"
                :value="activeSegment.connectorCustom"
                @input="workspaceStore.updateSegmentCustomConnector(activeSegment.id, ($event.target as HTMLInputElement).value)"
                @blur="handleCustomConnectorBlur(activeSegment.id, ($event.target as HTMLInputElement).value)"
              >
            </div>
          </div>
        </div>

        <div class="seg-popover-foot">
          <div
            v-if="activeSegment.type === 'desc'"
            class="switch-row"
            @click="workspaceStore.setPrimaryDescriptionSegment(activeSegment.id)"
          >
            <span class="studio-switch" :class="{ 'is-on': isPrimaryDescriptionSegment(activeSegment.id) }" />
            <span class="switch-label-sm">主描述</span>
          </div>
          <span v-else class="foot-hint">拖动胶囊调整顺序</span>

          <button
            type="button"
            class="btn btn-ghost btn-sm danger-text"
            @click="removeSegmentFromInspector(activeSegment.id)"
          >
            删除
          </button>
        </div>
      </div>
    </Teleport>

    <!-- Inline Add Segment Dropdown Menu (Zero Full-Screen Modal!) -->
    <Teleport to="body">
      <div
        v-if="addSegMenuOpen"
        ref="addSegMenuRef"
        class="audio-float-menu"
        :style="addSegMenuStyle"
      >
        <button type="button" class="float-menu-opt" @click="handleQuickAddSegment('category')">
          <span class="opt-left"><span class="seg-dot" data-type="category" />分类</span>
          <span class="opt-hint">大类 / 风格</span>
        </button>
        <button type="button" class="float-menu-opt" @click="handleQuickAddSegment('desc')">
          <span class="opt-left"><span class="seg-dot" data-type="desc" />描述</span>
          <span class="opt-hint">逐条编辑</span>
        </button>
        <button type="button" class="float-menu-opt" @click="handleQuickAddSegment('num')">
          <span class="opt-left"><span class="seg-dot" data-type="num" />编号</span>
          <span class="opt-hint">001 递增</span>
        </button>
        <button type="button" class="float-menu-opt" @click="handleQuickAddSegment('datetime')">
          <span class="opt-left"><span class="seg-dot" data-type="datetime" />时间戳</span>
          <span class="opt-hint">YYMMDD</span>
        </button>
      </div>
    </Teleport>

    <!-- Preset More Actions Menu -->
    <Teleport to="body">
      <div
        v-if="workspaceStore.modalState.presetMenu"
        id="presetMenu"
        ref="presetMenuRef"
        class="audio-float-menu"
        :style="presetMenuStyle"
      >
        <button
          id="overwritePresetAction"
          type="button"
          class="float-menu-opt"
          :disabled="!workspaceStore.activePresetDirty"
          @click="workspaceStore.saveActivePreset()"
        >
          覆盖当前预设
        </button>
        <button type="button" class="float-menu-opt" @click="workspaceStore.createNewRulePreset()">新增规则</button>
        <button type="button" class="float-menu-opt" @click="workspaceStore.openSavePresetAsModal()">另存为新预设</button>
        <button
          type="button"
          class="float-menu-opt"
          :disabled="!workspaceStore.segments.length"
          @click="workspaceStore.exportActiveRulePreset()"
        >
          导出规则
        </button>
        <div class="float-menu-sep" />
        <button
          id="resetPresetAction"
          type="button"
          class="float-menu-opt"
          :disabled="!workspaceStore.canResetActivePreset"
          @click="workspaceStore.resetActivePreset()"
        >
          重置规则
        </button>
        <button
          id="deletePresetAction"
          type="button"
          class="float-menu-opt is-danger"
          :disabled="!canDeletePreset"
          @click="workspaceStore.deleteActivePreset()"
        >
          删除预设
        </button>
      </div>
    </Teleport>

    <!-- ====================================================================
         Right Slide-Over Drawer: 词条校准 (Aligned with Deliver Spec Drawer)
         ==================================================================== -->
    <Teleport to="body">
      <div
        v-if="workspaceStore.modalState.calibration"
        id="calibrationModal"
        class="audio-drawer-backdrop"
        @click.self="workspaceStore.closeCalibrationModal()"
      >
        <aside class="audio-slide-drawer" role="dialog" aria-modal="true" aria-label="词条校准">
          <div class="drawer-head">
            <h3>词条校准</h3>
            <button type="button" class="btn btn-ghost btn-sm btn-icon" @click="workspaceStore.closeCalibrationModal()">
              <X :size="14" />
            </button>
          </div>

          <div class="drawer-body">
            <div class="drawer-hint">
              将原文件名中的固定词条或数字占位（如 <span class="mono">xx</span> 匹配 01）绑定到指定片段，匹配后不再进入描述段。
            </div>
            <div class="calib-head-row">
              <span>匹配词条 / 占位</span>
              <span>绑定片段</span>
              <span />
            </div>

            <div v-if="!workspaceStore.calibrationDrafts.length" class="calib-empty">暂无校准词条</div>
            <div
              v-for="entry in workspaceStore.calibrationDrafts"
              :key="getCalibrationDraftKey(entry)"
              class="calib-row"
            >
              <input
                class="calib-bare-input mono"
                type="text"
                placeholder="如：Foley / xx"
                :value="entry.term"
                :disabled="isBusy"
                @input="workspaceStore.updateCalibrationDraft(entry.id, { term: ($event.target as HTMLInputElement).value })"
              >
              <ThemedSelect
                class="calib-select"
                menu-class="calibration-select-menu"
                ariaLabel="选择校准片段"
                placeholder="选择片段"
                :disabled="isBusy || !calibrationSegmentOptions.length"
                :model-value="entry.segmentId"
                :options="calibrationSegmentOptions"
                @update:model-value="workspaceStore.updateCalibrationDraft(entry.id, { segmentId: String($event) })"
              />
              <button
                type="button"
                class="btn btn-ghost btn-sm btn-icon"
                aria-label="删除词条"
                :disabled="isBusy"
                @click="workspaceStore.removeCalibrationDraft(entry.id)"
              >
                <X :size="12" />
              </button>
            </div>

            <button
              type="button"
              class="btn btn-ghost btn-sm"
              style="align-self: flex-start; margin-top: 4px"
              :disabled="isBusy"
              @click="workspaceStore.addCalibrationDraft()"
            >
              <Plus :size="12" />
              添加词条
            </button>

            <div v-if="workspaceStore.calibrationValidationMessage" class="inline-alert">
              {{ workspaceStore.calibrationValidationMessage }}
            </div>
          </div>

          <div class="drawer-foot">
            <button type="button" class="btn btn-ghost" :disabled="isBusy" @click="workspaceStore.closeCalibrationModal()">取消</button>
            <button type="button" class="btn btn-cta" :disabled="isBusy" @click="workspaceStore.saveCalibrationDrafts()">保存校准</button>
          </div>
        </aside>
      </div>
    </Teleport>

    <!-- ====================================================================
         Compact Minimal Modals (Zero Cluttered Cards / Stat Boxes)
         ==================================================================== -->
    <!-- Import Modal -->
    <Teleport to="body">
      <div
        v-if="workspaceStore.modalState.import"
        id="importModal"
        class="audio-modal-backdrop"
        @click.self="workspaceStore.closeImportModal()"
      >
        <div class="audio-modal-dialog" role="dialog" aria-modal="true" aria-label="导入音频文件夹">
          <div class="modal-head">
            <h3>导入音频文件夹</h3>
            <button type="button" class="btn btn-ghost btn-sm btn-icon" @click="workspaceStore.closeImportModal()">
              <X :size="14" />
            </button>
          </div>
          <div class="modal-body">
            <input
              ref="filePickerRef"
              style="display: none"
              type="file"
              webkitdirectory
              multiple
              @change="handleFolderSelection"
            >
            <div class="insp-field">
              <span class="insp-label">目录扫描范围</span>
              <div class="seg-control">
                <button
                  type="button"
                  class="seg-control-btn"
                  :class="{ 'is-active': importScope === 'flat' }"
                  @click="importScope = 'flat'"
                >
                  仅当前层
                </button>
                <button
                  type="button"
                  class="seg-control-btn"
                  :class="{ 'is-active': importScope === 'recursive' }"
                  @click="importScope = 'recursive'"
                >
                  包含子文件夹
                </button>
              </div>
            </div>

            <div
              class="switch-row"
              @click="workspaceStore.setMoveOriginalsToBackup(!workspaceStore.modalState.moveOriginalsToBackup)"
            >
              <span class="switch-label">
                导入后移动原文件至 <span class="mono muted-inline">_backup</span>
              </span>
              <span class="studio-switch" :class="{ 'is-on': workspaceStore.modalState.moveOriginalsToBackup }" />
            </div>
          </div>
          <div class="modal-foot">
            <button type="button" class="btn btn-ghost" @click="workspaceStore.closeImportModal()">取消</button>
            <button type="button" class="btn btn-cta" @click="openFolderPicker()">选择文件夹</button>
          </div>
        </div>
      </div>
    </Teleport>

    <!-- Drop Import Confirm Modal -->
    <Teleport to="body">
      <div
        v-if="dropImportModalOpen"
        id="dropImportModeModal"
        class="audio-modal-backdrop"
        @click.self="cancelDroppedFolderImport()"
      >
        <div class="audio-modal-dialog" role="dialog" aria-modal="true" aria-label="拖拽导入文件夹">
          <div class="modal-head">
            <h3>拖拽导入 ({{ droppedDirectoryCount }} 个目录)</h3>
            <button type="button" class="btn btn-ghost btn-sm btn-icon" @click="cancelDroppedFolderImport()">
              <X :size="14" />
            </button>
          </div>
          <div class="modal-body">
            <div class="insp-field">
              <span class="insp-label">目录扫描范围</span>
              <div class="seg-control">
                <button
                  type="button"
                  class="seg-control-btn"
                  :class="{ 'is-active': importScope === 'flat' }"
                  @click="importScope = 'flat'"
                >
                  仅当前层
                </button>
                <button
                  type="button"
                  class="seg-control-btn"
                  :class="{ 'is-active': importScope === 'recursive' }"
                  @click="importScope = 'recursive'"
                >
                  包含子文件夹
                </button>
              </div>
            </div>
            <div
              class="switch-row"
              @click="workspaceStore.setMoveOriginalsToBackup(!workspaceStore.modalState.moveOriginalsToBackup)"
            >
              <span class="switch-label">
                导入后移动原文件至 <span class="mono muted-inline">_backup</span>
              </span>
              <span class="studio-switch" :class="{ 'is-on': workspaceStore.modalState.moveOriginalsToBackup }" />
            </div>
          </div>
          <div class="modal-foot">
            <button type="button" class="btn btn-ghost" @click="cancelDroppedFolderImport()">取消</button>
            <button type="button" class="btn btn-cta" @click="confirmDroppedFolderImport()">开始导入</button>
          </div>
        </div>
      </div>
    </Teleport>

    <!-- Save Preset As Modal -->
    <Teleport to="body">
      <div
        v-if="workspaceStore.modalState.savePresetAs"
        id="savePresetAsModal"
        class="audio-modal-backdrop"
        @click.self="workspaceStore.closeSavePresetAsModal()"
      >
        <div class="audio-modal-dialog" role="dialog" aria-modal="true" aria-label="另存为新预设">
          <div class="modal-head">
            <h3>另存为新预设</h3>
            <button type="button" class="btn btn-ghost btn-sm btn-icon" @click="workspaceStore.closeSavePresetAsModal()">
              <X :size="14" />
            </button>
          </div>
          <div class="modal-body">
            <div class="insp-field">
              <span class="insp-label">预设名称</span>
              <input
                class="studio-input"
                type="text"
                maxlength="32"
                placeholder="输入新预设名称"
                :value="workspaceStore.presetNameDraft"
                @input="workspaceStore.setPresetNameDraft(($event.target as HTMLInputElement).value)"
                @keydown.enter.prevent="workspaceStore.saveAsNewPreset()"
              >
            </div>
          </div>
          <div class="modal-foot">
            <button type="button" class="btn btn-ghost" @click="workspaceStore.closeSavePresetAsModal()">取消</button>
            <button
              type="button"
              class="btn btn-cta"
              :disabled="!workspaceStore.presetNameDraft.trim()"
              @click="workspaceStore.saveAsNewPreset()"
            >
              保存预设
            </button>
          </div>
        </div>
      </div>
    </Teleport>

    <!-- Execute Export Modal (Clean Key-Value Rows, Zero Boxed Stat Grids) -->
    <Teleport to="body">
      <div
        v-if="workspaceStore.modalState.execute"
        id="executeModal"
        class="audio-modal-backdrop"
        @click.self="!isBusy && workspaceStore.closeExecuteModal()"
      >
        <div class="audio-modal-dialog" role="dialog" aria-modal="true" aria-label="确认导出">
          <div class="modal-head">
            <h3>{{ workspaceStore.isExporting ? '正在导出...' : '确认导出' }}</h3>
            <button type="button" class="btn btn-ghost btn-sm btn-icon" :disabled="isBusy" @click="workspaceStore.closeExecuteModal()">
              <X :size="14" />
            </button>
          </div>
          <div class="modal-body">
            <div class="kv-list">
              <div class="kv-row">
                <span class="kv-key">导出规模</span>
                <span class="kv-val mono">
                  {{ pendingExportCount }} 个文件
                  <span v-if="processedConflictCount > 0" class="state-pill cf">含 {{ processedConflictCount }} 条冲突</span>
                  <span v-else-if="processedWarningCount > 0" class="state-pill wn">{{ processedWarningCount }} 未分类</span>
                  <span v-else class="state-pill ok">无冲突</span>
                </span>
              </div>
              <div class="kv-row">
                <span class="kv-key">输出目录</span>
                <span class="kv-val muted-inline">点击确认后由系统目录选择</span>
              </div>
              <div class="kv-row">
                <span class="kv-key">保留原相对子目录</span>
                <span
                  class="studio-switch"
                  :class="{ 'is-on': workspaceStore.modalState.preserveStructure }"
                  @click="!isBusy && workspaceStore.setPreserveStructure(!workspaceStore.modalState.preserveStructure)"
                />
              </div>
            </div>

            <div v-if="processedConflictCount > 0" class="inline-alert">
              存在重名冲突，请先在右侧结果预览中行内修改冲突条目后再导出。
            </div>
          </div>
          <div class="modal-foot">
            <button type="button" class="btn btn-ghost" :disabled="isBusy" @click="workspaceStore.closeExecuteModal()">取消</button>
            <button
              type="button"
              class="btn btn-cta"
              :disabled="isBusy || processedConflictCount > 0 || !pendingExportCount"
              @click="workspaceStore.executeRename()"
            >
              {{ workspaceStore.isExporting ? '导出中...' : '选择目录并导出' }}
            </button>
          </div>
        </div>
      </div>
    </Teleport>

    <!-- Duplicate Import Verification Modal -->
    <Teleport to="body">
      <div
        v-if="workspaceStore.modalState.duplicateImport"
        id="duplicateImportModal"
        class="audio-modal-backdrop"
        @click.self="workspaceStore.closeDuplicateImportModal()"
      >
        <div class="audio-modal-dialog is-wide" role="dialog" aria-modal="true" aria-label="重复素材校验">
          <div class="modal-head">
            <h3>重复素材校验 ({{ workspaceStore.duplicateImportCandidates.length }})</h3>
            <button type="button" class="btn btn-ghost btn-sm btn-icon" @click="workspaceStore.closeDuplicateImportModal()">
              <X :size="14" />
            </button>
          </div>
          <div class="modal-body">
            <div class="dup-toolbar">
              <span class="muted-inline">检测到内容指纹相同的素材</span>
              <div style="display: flex; gap: 6px">
                <button type="button" class="btn btn-ghost btn-sm" @click="workspaceStore.setAllDuplicateImportActions('skip')">全部跳过</button>
                <button type="button" class="btn btn-subtle btn-sm" @click="workspaceStore.setAllDuplicateImportActions('keep')">全部保留</button>
              </div>
            </div>
            <div class="dup-list">
              <div v-for="candidate in workspaceStore.duplicateImportCandidates" :key="candidate.id" class="dup-row">
                <div class="dup-info">
                  <div class="dup-name">{{ candidate.item.audioName }}{{ candidate.item.ext ? `.${candidate.item.ext}` : '' }}</div>
                  <div class="dup-meta mono">
                    {{ candidate.item.sourceRelativePath }} · HASH {{ shortHash(candidate.item.sourceHash) }}
                  </div>
                </div>
                <div class="seg-control" style="width: 112px; flex-shrink: 0">
                  <button
                    type="button"
                    class="seg-control-btn"
                    :class="{ 'is-active': candidate.action === 'skip' }"
                    @click="workspaceStore.setDuplicateImportAction(candidate.id, 'skip')"
                  >
                    跳过
                  </button>
                  <button
                    type="button"
                    class="seg-control-btn"
                    :class="{ 'is-active': candidate.action === 'keep' }"
                    @click="workspaceStore.setDuplicateImportAction(candidate.id, 'keep')"
                  >
                    保留
                  </button>
                </div>
              </div>
            </div>
          </div>
          <div class="modal-foot">
            <button type="button" class="btn btn-ghost" @click="workspaceStore.closeDuplicateImportModal()">取消</button>
            <button type="button" class="btn btn-cta" @click="workspaceStore.confirmDuplicateImports()">确认处理</button>
          </div>
        </div>
      </div>
    </Teleport>

    <!-- Error Codes Reference Drawer -->
    <Teleport to="body">
      <div
        v-if="workspaceStore.modalState.errorCodes"
        id="errorCodesModal"
        class="audio-drawer-backdrop"
        @click.self="workspaceStore.closeErrorCodesModal()"
      >
        <aside class="audio-slide-drawer" role="dialog" aria-modal="true" aria-label="错误代码表">
          <div class="drawer-head">
            <h3>错误代码参考</h3>
            <button type="button" class="btn btn-ghost btn-sm btn-icon" @click="workspaceStore.closeErrorCodesModal()">
              <X :size="14" />
            </button>
          </div>
          <div class="drawer-body">
            <section v-for="group in errorCodeGroups" :key="group.module" class="err-group">
              <div class="err-group-title">{{ group.module }}</div>
              <div v-for="entry in group.entries" :key="entry.code" class="err-row">
                <div class="err-row-top">
                  <span class="err-code mono">{{ entry.code }}</span>
                  <span class="err-title">{{ entry.title }}</span>
                </div>
                <div class="err-detail">{{ entry.detail }}</div>
                <div class="err-action">{{ entry.action }}</div>
              </div>
            </section>
          </div>
        </aside>
      </div>
    </Teleport>
  </main>
</template>

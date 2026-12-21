<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

import type { SelectOption } from '../types/workspace'

const props = withDefaults(defineProps<{
  modelValue: string | number | null | undefined
  options: SelectOption[]
  ariaLabel: string
  placeholder?: string
  disabled?: boolean
  triggerId?: string
  menuClass?: string
}>(), {
  placeholder: '',
  disabled: false,
  triggerId: undefined,
  menuClass: '',
})

const emit = defineEmits<{
  'update:modelValue': [value: string | number]
  change: [value: string | number]
}>()

const rootRef = ref<HTMLElement | null>(null)
const triggerRef = ref<HTMLButtonElement | null>(null)
const menuRef = ref<HTMLElement | null>(null)
const open = ref(false)
const activeIndex = ref(-1)
const menuStyle = ref<Record<string, string>>({})

const enabledOptions = computed(() => props.options.filter((option) => !option.disabled))
const selectedIndex = computed(() =>
  props.options.findIndex((option) => option.value === props.modelValue),
)
const selectedOption = computed(() =>
  selectedIndex.value >= 0 ? props.options[selectedIndex.value] : null,
)
const listboxId = computed(() =>
  props.triggerId ? `${props.triggerId}-listbox` : `themed-select-${Math.random().toString(36).slice(2)}-listbox`,
)

function syncActiveIndex() {
  if (!props.options.length) {
    activeIndex.value = -1
    return
  }

  const selected = selectedIndex.value
  if (selected >= 0 && !props.options[selected]?.disabled) {
    activeIndex.value = selected
    return
  }

  activeIndex.value = props.options.findIndex((option) => !option.disabled)
}

function openMenu() {
  if (props.disabled || !props.options.length) return
  open.value = true
  activeIndex.value = -1
}

function closeMenu() {
  open.value = false
}

function toggleMenu() {
  if (open.value) {
    closeMenu()
    return
  }

  openMenu()
}

function selectOption(option: SelectOption) {
  if (option.disabled) return
  emit('update:modelValue', option.value)
  emit('change', option.value)
  closeMenu()
}

function focusTrigger() {
  triggerRef.value?.focus()
}

function moveActive(step: 1 | -1) {
  if (!enabledOptions.value.length) return
  if (!open.value) openMenu()
  const currentEnabledIndex = enabledOptions.value.findIndex(
    (option) => option.value === props.options[activeIndex.value]?.value,
  )
  const nextEnabledIndex =
    currentEnabledIndex === -1
      ? 0
      : (currentEnabledIndex + step + enabledOptions.value.length) % enabledOptions.value.length
  const nextOption = enabledOptions.value[nextEnabledIndex]
  activeIndex.value = props.options.findIndex((option) => option.value === nextOption.value)
}

function handleTriggerKeydown(event: KeyboardEvent) {
  if (props.disabled) return

  if (event.key === 'ArrowDown') {
    event.preventDefault()
    moveActive(1)
    return
  }

  if (event.key === 'ArrowUp') {
    event.preventDefault()
    moveActive(-1)
    return
  }

  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault()
    toggleMenu()
    return
  }

  if (event.key === 'Escape' && open.value) {
    event.preventDefault()
    closeMenu()
  }
}

function handleListKeydown(event: KeyboardEvent) {
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    moveActive(1)
    return
  }

  if (event.key === 'ArrowUp') {
    event.preventDefault()
    moveActive(-1)
    return
  }

  if (event.key === 'Enter') {
    event.preventDefault()
    const option = props.options[activeIndex.value]
    if (option) selectOption(option)
    return
  }

  if (event.key === 'Escape') {
    event.preventDefault()
    closeMenu()
    focusTrigger()
  }
}

function handleDocumentPointerDown(event: PointerEvent) {
  const target = event.target as Node | null
  if (target && rootRef.value?.contains(target)) return
  if (target && menuRef.value?.contains(target)) return
  closeMenu()
}

function updateMenuPosition() {
  const trigger = triggerRef.value
  if (!trigger) return
  const rect = trigger.getBoundingClientRect()
  const viewportPadding = 12
  const availableBelow = window.innerHeight - rect.bottom - viewportPadding
  const availableAbove = rect.top - viewportPadding
  const preferAbove = availableBelow < 140 && availableAbove > availableBelow
  const maxHeight = Math.max(96, Math.floor((preferAbove ? availableAbove : availableBelow) - 4))

  menuStyle.value = {
    left: `${Math.max(viewportPadding, Math.min(rect.left, window.innerWidth - viewportPadding - rect.width))}px`,
    top: preferAbove ? 'auto' : `${rect.bottom + 4}px`,
    bottom: preferAbove ? `${window.innerHeight - rect.top + 4}px` : 'auto',
    minWidth: `${rect.width}px`,
    maxHeight: `${maxHeight}px`,
    zIndex: '1000',
  }
}

watch(() => props.modelValue, syncActiveIndex, { immediate: true })
watch(open, (isOpen) => {
  if (!isOpen) {
    menuStyle.value = {}
    return
  }
  void nextTick(() => {
    updateMenuPosition()
    const activeOptionEl = rootRef.value?.querySelector<HTMLElement>('.themed-select-option.active')
      ?? menuRef.value?.querySelector<HTMLElement>('.themed-select-option.active')
    activeOptionEl?.scrollIntoView({ block: 'nearest' })
  })
})

onMounted(() => {
  document.addEventListener('pointerdown', handleDocumentPointerDown)
  window.addEventListener('resize', updateMenuPosition)
  window.addEventListener('scroll', updateMenuPosition, true)
})

onBeforeUnmount(() => {
  document.removeEventListener('pointerdown', handleDocumentPointerDown)
  window.removeEventListener('resize', updateMenuPosition)
  window.removeEventListener('scroll', updateMenuPosition, true)
})
</script>

<template>
  <div
    ref="rootRef"
    class="themed-select"
    :class="{ 'is-open': open, 'is-disabled': disabled }"
  >
    <button
      :id="triggerId"
      ref="triggerRef"
      class="themed-select-trigger"
      type="button"
      :disabled="disabled"
      :aria-label="ariaLabel"
      :aria-expanded="open ? 'true' : 'false'"
      aria-haspopup="listbox"
      :aria-controls="listboxId"
      @click.stop="toggleMenu()"
      @keydown="handleTriggerKeydown"
    >
      <span class="themed-select-value" :class="{ placeholder: !selectedOption }">
        {{ selectedOption?.label ?? placeholder }}
      </span>
      <span class="themed-select-caret" aria-hidden="true"></span>
    </button>

    <Teleport to="body">
      <transition name="themed-select-pop">
        <div
          v-if="open"
          :id="listboxId"
          ref="menuRef"
          class="themed-select-menu"
          :class="menuClass"
          :style="menuStyle"
          role="listbox"
          tabindex="-1"
          :aria-label="ariaLabel"
          @keydown="handleListKeydown"
        >
          <button
            v-for="(option, index) in options"
            :key="`${option.value}`"
            class="themed-select-option"
            :class="{
              active: index === activeIndex,
              selected: option.value === modelValue,
              disabled: option.disabled,
            }"
            type="button"
            role="option"
            :aria-selected="option.value === modelValue ? 'true' : 'false'"
            :disabled="option.disabled"
            @mouseenter="!option.disabled && (activeIndex = index)"
            @click.stop="selectOption(option)"
          >
            <span class="themed-select-option-label">{{ option.label }}</span>
            <span v-if="option.value === modelValue" class="themed-select-option-check" aria-hidden="true">●</span>
          </button>
        </div>
      </transition>
    </Teleport>
  </div>
</template>

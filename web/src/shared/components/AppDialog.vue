<script setup lang="ts">
import { onBeforeUnmount, useTemplateRef, watch } from 'vue'
import { lockDialogScroll, unlockDialogScroll } from '../composables/dialogStack'

const props = withDefaults(
  defineProps<{
    open: boolean
    /** While locked, Escape and backdrop clicks are ignored (e.g. a save is running). */
    locked?: boolean
    dismissOnBackdrop?: boolean
  }>(),
  { locked: false, dismissOnBackdrop: true },
)
const emit = defineEmits<{ close: [] }>()
const dialog = useTemplateRef<HTMLDialogElement>('dialog')
let lockedScroll = false
let closingProgrammatically = false

function releaseScroll() {
  if (!lockedScroll) return
  lockedScroll = false
  unlockDialogScroll()
}

function sync(open: boolean) {
  const element = dialog.value
  if (!element) return
  if (open) {
    if (!element.open) {
      element.showModal()
      if (!lockedScroll) {
        lockedScroll = true
        lockDialogScroll()
      }
    }
  } else if (element.open) {
    closingProgrammatically = true
    element.close()
  }
}

watch(() => props.open, sync, { immediate: true, flush: 'post' })

function onCancel(event: Event) {
  // Closing is owned by the parent so unsaved-change confirmation can veto it.
  event.preventDefault()
  if (!props.locked) emit('close')
}

function onClose() {
  releaseScroll()
  if (closingProgrammatically) {
    closingProgrammatically = false
    return
  }
  if (props.open) emit('close')
}

function onClick(event: MouseEvent) {
  if (!props.dismissOnBackdrop || props.locked) return
  if (event.target === dialog.value) emit('close')
}

onBeforeUnmount(() => {
  const element = dialog.value
  if (element?.open) element.close()
  releaseScroll()
})
</script>

<template>
  <dialog
    ref="dialog"
    class="app-dialog"
    @cancel="onCancel"
    @close="onClose"
    @click="onClick"
  >
    <slot v-if="open" />
  </dialog>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, watch } from 'vue'
import { motion, useAnimationControls, useReducedMotion } from 'motion-v'

const props = defineProps<{ view: string }>()
const controls = useAnimationControls()
const reduced = useReducedMotion()

function enter() {
  controls.stop()
  if (reduced.value) {
    controls.set({ opacity: 1, y: 0 })
    return
  }
  controls.set({ opacity: 0, y: 5 })
  void controls.start({
    opacity: 1,
    y: 0,
    transition: { duration: 0.18, ease: [0.22, 1, 0.36, 1] },
  })
}

onMounted(enter)
watch(
  () => props.view,
  async () => {
    // Do not key/remount the workspace: KeepAlive selection and search survive navigation.
    const fromNavigation = document.activeElement?.closest('.nav, .bottom-nav, .back')
    await nextTick()
    enter()
    if (fromNavigation) {
      const heading = document.querySelector<HTMLElement>('[data-screen] h1')
      heading?.setAttribute('tabindex', '-1')
      heading?.focus({ preventScroll: true })
    }
  },
  { flush: 'post' },
)
watch(reduced, (value) => {
  if (value) {
    controls.stop()
    controls.set({ opacity: 1, y: 0 })
  }
})
onBeforeUnmount(() => controls.stop())
</script>

<template>
  <motion.div
    class="motion-view"
    :initial="false"
    :animate="controls"
    :data-motion-view="view"
  >
    <slot />
  </motion.div>
</template>

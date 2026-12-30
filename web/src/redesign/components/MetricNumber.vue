<script setup lang="ts">
import { computed } from 'vue'
import NumberFlow from '@number-flow/vue'
import { useReducedMotion } from 'motion-v'

const props = defineProps<{ value: number | null | undefined }>()
const reduced = useReducedMotion()
const number = computed(() =>
  typeof props.value === 'number' && Number.isFinite(props.value) ? props.value : null,
)
const timing = { duration: 320, easing: 'cubic-bezier(0.22, 1, 0.36, 1)' }
</script>

<template>
  <NumberFlow
    v-if="number !== null"
    class="metric-number"
    :value="number"
    role="img"
    :aria-label="String(number)"
    locales="zh-CN"
    :format="{ useGrouping: false, maximumFractionDigits: 0 }"
    :animated="!reduced"
    :respect-motion-preference="true"
    :transform-timing="timing"
    :spin-timing="timing"
    :opacity-timing="{ duration: 160, easing: 'ease-out' }"
  />
  <span
    v-else
    class="metric-number"
    aria-label="暂无数据"
    >—</span
  >
</template>

<style scoped>
.metric-number {
  display: inline-block;
  font: inherit;
  font-variant-numeric: tabular-nums;
  --number-flow-mask-height: 0.12em;
}
</style>

<script setup lang="ts">
import { computed } from 'vue'
import { Minus, Plus } from '@lucide/vue'
import { t } from '../../i18n/index'

const props = defineProps<{ id: string; label: string; min: number; max: number }>()
const value = defineModel<number>({ required: true })
const atMin = computed(() => Number.isFinite(value.value) && value.value <= props.min)
const atMax = computed(() => Number.isFinite(value.value) && value.value >= props.max)
function step(direction: number) {
  const current = Number.isFinite(value.value) ? Math.round(value.value) : props.min
  value.value = Math.min(props.max, Math.max(props.min, current + direction))
}
</script>

<template>
  <div class="number-stepper">
    <label :for="id">{{ label }}</label>
    <div class="number-stepper-controls">
      <button
        type="button"
        :aria-label="t('减少{p0}', { p0: label })"
        :disabled="atMin"
        @click="step(-1)"
        ><Minus
          :size="16"
          aria-hidden="true"
      /></button>
      <input
        :id="id"
        v-model.number="value"
        type="number"
        inputmode="numeric"
        :min="min"
        :max="max"
        step="1"
      />
      <button
        type="button"
        :aria-label="t('增加{p0}', { p0: label })"
        :disabled="atMax"
        @click="step(1)"
        ><Plus
          :size="16"
          aria-hidden="true"
      /></button>
    </div>
  </div>
</template>

<style scoped>
.number-stepper {
  display: grid;
  gap: 8px;
  min-width: 0;
}
.number-stepper > label {
  color: var(--text);
  font-size: 13px;
  font-weight: 600;
}
.number-stepper-controls {
  display: grid;
  grid-template-columns: 46px minmax(0, 1fr) 46px;
  gap: 4px;
}
.number-stepper-controls button {
  width: 46px;
  min-width: 46px;
  min-height: 46px;
  padding: 0;
}
.number-stepper-controls input {
  width: 100%;
  min-width: 0;
  min-height: 46px;
  padding: 0 4px;
  text-align: center;
  font-size: 16px;
  font-variant-numeric: tabular-nums;
}
</style>

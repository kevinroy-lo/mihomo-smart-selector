<script setup lang="ts">
import { computed } from 'vue'
import { Icon, STATE_LABEL, BIZ_ORDER, BIZ_LABEL, splitName, ago, pct } from '../shared'
import type { SubscriptionRow } from '../api'

const props = defineProps<{
  sub: SubscriptionRow
  now: number
  compact?: boolean
  selected?: boolean
}>()
const emit = defineEmits<{
  open: [id: string]
  act: [action: string, id: string]
  select: [id: string]
}>()

const last7 = computed(() => {
  const days = props.sub.history.slice(-7)
  const max = Math.max(1, ...days.map((d) => d.healthy))
  return days.map((d) => ({
    d: d.d,
    h: Math.max(2, Math.round((d.healthy / max) * 22)),
    raw: d.healthy,
  }))
})
const refreshAt = computed(() => props.sub.refresh?.at || 0)
</script>

<template>
  <div
    class="mcard"
    @click="emit('open', sub.id)"
  >
    <div class="mc-top"
      ><label
        class="pick"
        @click.stop
        ><input
          type="checkbox"
          :checked="selected"
          :disabled="sub.kind !== 'openbox'"
          :aria-label="'选择刷新 ' + sub.name"
          @click.stop
          @change="emit('select', sub.id)"
      /></label>
      <b>{{ sub.name }}</b>
      <span
        class="st"
        :class="sub.state"
        ><i></i>{{ STATE_LABEL[sub.state] || sub.state }}</span
      >
    </div>
    <div class="mc-host"
      >{{ sub.host }} · {{ sub.kind === 'public' ? 'Steward 源' : 'Open-Box' }}</div
    >
    <div class="mc-row">
      <span class="mc-k">可用率</span>
      <span class="ratio">
        <span class="bar"
          ><i :style="{ width: pct(sub.healthy, Math.max(1, sub.tested)) + '%' }"></i
        ></span>
        <span class="val">{{ sub.healthy }}/{{ sub.tested }}</span>
      </span>
      <span
        class="mc-k"
        style="margin-left: auto"
        >7 日</span
      >
      <span class="spark">
        <i
          v-for="(x, i) in last7"
          :key="i"
          :class="{ on: x.raw > 0 }"
          :style="{ height: x.h + 'px' }"
        ></i>
      </span>
    </div>
    <div class="mc-biz">
      <span class="biz">
        <span
          v-for="k in BIZ_ORDER"
          :key="k"
          :class="(sub.business?.[k] || 0) > 0 ? 'hot' : 'zero'"
        >
          {{ BIZ_LABEL[k] }}{{ (sub.business?.[k] || 0) > 0 ? ' ' + sub.business[k] : '' }}
        </span>
      </span>
    </div>
    <div class="mc-foot">
      <span class="mc-meta"
        >{{ sub.candidates }} 节点 ·
        {{
          sub.expire_at
            ? Math.max(0, Math.round((sub.expire_at - now) / 86400)) + ' 天到期'
            : '无到期信息'
        }}
        · {{ ago(refreshAt, now) }}刷新</span
      >
      <span class="mc-acts">
        <button
          class="icon-btn"
          :aria-label="'刷新 ' + sub.name"
          :disabled="sub.kind !== 'openbox'"
          @click.stop="emit('act', 'refresh', sub.id)"
          ><Icon name="refresh"
        /></button>
        <button
          class="icon-btn"
          :aria-label="'详情 ' + sub.name"
          @click.stop="emit('open', sub.id)"
          ><Icon name="arrow"
        /></button>
      </span>
    </div>
  </div>
</template>

<style scoped>
.pick {
  display: grid;
  place-items: center;
  min-width: 44px;
  height: 44px;
}
.mc-top input[type='checkbox'] {
  width: 18px;
  height: 18px;
  margin-right: 8px;
  accent-color: var(--accent);
}
</style>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Rss, Search, ArrowUpRight, ChevronLeft, ChevronRight } from '@lucide/vue'
import { count, formatTime, pageSlice, relativeTime, timestamp } from './presentation'
import type { GovernanceSubscription } from './types'

const props = defineProps<{
  subscriptions: GovernanceSubscription[]
  now: number
}>()
const emit = defineEmits<{ candidates: [id: string] }>()
const search = ref('')
const attentionOnly = ref(false)
const page = ref(1)
function needsAttention(source: GovernanceSubscription) {
  if (source.auto_disabled || source.enabled === false || source.last_error) return true
  return source.node_count > 0 && healthRatio(source) < 35
}
const attentionCount = computed(() => props.subscriptions.filter(needsAttention).length)
function setAttentionFilter(value: boolean) {
  attentionOnly.value = value
  page.value = 1
}
const filtered = computed(() =>
  props.subscriptions.filter(
    (source) =>
      source.name.toLocaleLowerCase().includes(search.value.trim().toLocaleLowerCase()) &&
      (!attentionOnly.value || needsAttention(source)),
  ),
)
const result = computed(() => pageSlice(filtered.value, page.value, 24))
function lifecycle(source: GovernanceSubscription) {
  if (source.auto_disabled) return { label: '已自动停用', status: 'cooling' }
  if (source.enabled === false) return { label: '来源关闭', status: 'removed' }
  if (source.last_error) return { label: '发现异常', status: 'suspect' }
  if (source.enabled === null) return { label: '启用状态未上报', status: 'unknown' }
  const at = timestamp(source.last_seen)
  if (at === null) return { label: '等待发现', status: 'unknown' }

  return { label: '已发现', status: 'neutral' }
}
function healthRatio(source: GovernanceSubscription) {
  if (!source.node_count) return 0
  return Math.max(0, Math.min(100, Math.round((source.healthy / source.node_count) * 100)))
}
function healthTone(source: GovernanceSubscription) {
  if (!source.node_count) return 'none'
  const ratio = healthRatio(source)
  return ratio >= 70 ? 'good' : ratio >= 35 ? 'warning' : 'bad'
}
</script>

<template>
  <section aria-labelledby="sources-title">
    <div class="gov-section-heading gov-section-outside"
      ><div
        ><h2 id="sources-title">{{ subscriptions.length }} 个来源</h2
        ><p>健康、待验证与冷却状态实时汇总；已停用来源保留记录。</p></div
      ><div
        class="gov-source-filters"
        role="group"
        aria-label="来源筛选"
      >
        <button
          type="button"
          class="gov-filter"
          :class="{ active: !attentionOnly }"
          @click="setAttentionFilter(false)"
        >
          全部 {{ subscriptions.length }}
        </button>
        <button
          type="button"
          class="gov-filter"
          :class="{ active: attentionOnly }"
          @click="setAttentionFilter(true)"
        >
          需关注 {{ attentionCount }}
        </button> </div
      ><label class="gov-source-search"
        ><span class="sr-only">搜索订阅来源</span
        ><Search
          :size="17"
          aria-hidden="true" /><input
          v-model="search"
          name="source-search"
          type="search"
          placeholder="搜索来源"
          @input="page = 1" /></label
    ></div>
    <div
      v-if="!result.total"
      class="gov-panel gov-empty"
      ><Rss
        :size="28"
        aria-hidden="true"
      /><h3>{{ subscriptions.length ? '没有匹配的订阅' : '尚未发现订阅来源' }}</h3
      ><p>{{
        subscriptions.length
          ? '尝试其他来源名称。'
          : '连接 Controller 并执行重新发现后，此处将显示实际来源。'
      }}</p></div
    >
    <div
      v-else
      class="gov-source-grid"
    >
      <article
        v-for="source in result.items"
        :key="source.id"
        class="gov-panel gov-source-card"
      >
        <div class="gov-source-title"
          ><Rss
            :size="19"
            aria-hidden="true"
          /><h3>{{ source.name }}</h3
          ><span :class="['gov-badge', lifecycle(source).status]">{{
            lifecycle(source).label
          }}</span></div
        >
        <div class="gov-source-metrics"
          ><b>{{ count(source.node_count) }}</b
          ><span>个来源节点</span
          ><span
            class="gov-health-ratio"
            :class="healthTone(source)"
            >健康率 <b>{{ healthRatio(source) }}%</b></span
          ></div
        >
        <div
          class="gov-health-bar"
          :class="healthTone(source)"
          aria-hidden="true"
        >
          <span :style="{ width: `${healthRatio(source)}%` }"></span>
        </div>
        <dl class="gov-source-stats"
          ><div
            ><dt>健康</dt><dd>{{ count(source.healthy) }}</dd></div
          ><div
            ><dt>待验证</dt><dd>{{ count(source.unknown) }}</dd></div
          ><div
            ><dt>冷却</dt><dd>{{ count(source.cooling) }}</dd></div
          ></dl
        >
        <p
          v-if="source.auto_disabled && source.auto_reason"
          class="gov-inline-error"
          >{{ source.auto_reason }}</p
        >
        <p
          v-if="source.last_error"
          class="gov-inline-error"
          >{{ source.last_error }}</p
        >
        <div class="gov-source-footer"
          ><span
            ><small>来源最近更新</small
            ><time
              :datetime="source.last_seen || undefined"
              :title="formatTime(source.last_seen)"
              >{{ relativeTime(source.last_seen, now) }}</time
            ></span
          ><button
            class="gov-button"
            @click="emit('candidates', source.id)"
            >查看候选<ArrowUpRight
              :size="15"
              aria-hidden="true" /></button
        ></div>
      </article>
    </div>
    <div
      v-if="result.pages > 1"
      class="gov-pagination"
      ><span>共 {{ count(result.total) }} 个来源</span
      ><div class="gov-pagination-buttons"
        ><button
          class="gov-button"
          :disabled="result.page <= 1"
          aria-label="上一页来源"
          @click="page = result.page - 1"
          ><ChevronLeft
            :size="18"
            aria-hidden="true" /></button
        ><span>{{ result.page }} / {{ result.pages }}</span
        ><button
          class="gov-button"
          :disabled="result.page >= result.pages"
          aria-label="下一页来源"
          @click="page = result.page + 1"
          ><ChevronRight
            :size="18"
            aria-hidden="true" /></button></div
    ></div>
  </section>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { Search, ChevronLeft, ChevronRight, Activity } from '@lucide/vue'
import {
  count,
  filterNodes,
  formatTime,
  nodeStates,
  pageSlice,
  relativeTime,
  statusLabel,
  timestamp,
} from './presentation'
import type { GovernanceNode, GovernanceSubscription } from './types'

const props = defineProps<{
  nodes: GovernanceNode[]
  subscriptions: GovernanceSubscription[]
  now: number
  busy: string
  canProbe: boolean
  initialSource?: string
}>()
const emit = defineEmits<{ probe: [id: string] }>()
const filters = reactive({
  search: '',
  subscription: props.initialSource || '',
  region: '',
  status: '',
})
const page = ref(1)
const size = ref(25)
const sort = ref('status')
const regions = computed(() =>
  [...new Set(props.nodes.map((node) => node.region).filter(Boolean))].sort(),
)
const sources = computed(() => {
  const values = new Map(props.subscriptions.map((source) => [source.id, source.name]))
  for (const node of props.nodes)
    if (!values.has(node.subscription_id))
      values.set(node.subscription_id, node.subscription || '未命名来源')
  return [...values].map(([id, name]) => ({ id, name }))
})
const filtered = computed(() => {
  const result = filterNodes(props.nodes, filters)
  const order = { healthy: 0, unknown: 1, suspect: 2, cooling: 3, removed: 4 }
  return result.sort((a, b) => {
    if (sort.value === 'name') return a.name.localeCompare(b.name, 'zh-CN')
    if (sort.value === 'recent')
      return (timestamp(b.last_success) ?? 0) - (timestamp(a.last_success) ?? 0)
    return (order[a.status] ?? 5) - (order[b.status] ?? 5) || a.name.localeCompare(b.name, 'zh-CN')
  })
})
const result = computed(() => pageSlice(filtered.value, page.value, size.value))
watch([filters, sort, size], () => {
  page.value = 1
})
watch(
  () => result.value.page,
  (value) => {
    page.value = value
  },
)
const activeFilters = computed(() => Object.values(filters).some(Boolean))
function reset() {
  Object.assign(filters, { search: '', subscription: '', region: '', status: '' })
}
</script>

<template>
  <section
    class="gov-panel"
    aria-labelledby="candidates-title"
  >
    <div class="gov-section-heading">
      <div
        ><h2 id="candidates-title">候选节点</h2
        ><p>健康状态来自后端有效期内的验证；移除节点保留历史记录。</p></div
      >
      <span class="gov-muted">筛选后 {{ count(filtered.length) }} / {{ count(nodes.length) }}</span>
    </div>
    <div class="gov-filter-grid">
      <label class="gov-search-label"
        ><span>搜索节点 / 来源</span
        ><span class="gov-search"
          ><Search
            :size="17"
            aria-hidden="true" /><input
            v-model="filters.search"
            name="candidate-search"
            type="search"
            placeholder="节点、来源、地区或协议"
            autocomplete="off" /></span
      ></label>
      <label
        >订阅来源<select
          v-model="filters.subscription"
          name="candidate-source"
          ><option value="">全部来源</option
          ><option
            v-for="source in sources"
            :key="source.id"
            :value="source.id"
            >{{ source.name }}</option
          ></select
        ></label
      >
      <label
        >地区<select
          v-model="filters.region"
          name="candidate-region"
          ><option value="">全部地区</option
          ><option
            v-for="region in regions"
            :key="region"
            :value="region"
            >{{ region }}</option
          ></select
        ></label
      >
      <label
        >健康状态<select
          v-model="filters.status"
          name="candidate-status"
          ><option value="">全部状态</option
          ><option
            v-for="status in nodeStates"
            :key="status.value"
            :value="status.value"
            >{{ status.label }}</option
          ></select
        ></label
      >
    </div>
    <div class="gov-list-toolbar">
      <div class="gov-state-legend"
        ><span
          v-for="status in nodeStates"
          :key="status.value"
          :title="status.description"
          ><i
            :class="['gov-status-dot', status.value]"
            aria-hidden="true"
          ></i
          >{{ status.label }}</span
        ></div
      >
      <label class="gov-inline-label"
        >排序<select
          v-model="sort"
          name="candidate-sort"
          ><option value="status">健康状态</option
          ><option value="recent">最近成功</option
          ><option value="name">节点名称</option></select
        ></label
      >
      <button
        v-if="activeFilters"
        class="gov-button"
        @click="reset"
        >清除筛选</button
      >
    </div>
    <div
      v-if="result.total"
      class="gov-table-scroll"
      role="region"
      aria-label="候选节点列表，可横向滚动"
      tabindex="0"
    >
      <table class="gov-table gov-candidate-table">
        <thead
          ><tr
            ><th scope="col">节点 / 来源</th><th scope="col">地区 / 协议</th
            ><th scope="col">健康状态</th><th scope="col">最近成功 / 验证</th
            ><th scope="col">下次验证</th><th scope="col">操作</th></tr
          ></thead
        >
        <tbody>
          <tr
            v-for="node in result.items"
            :key="node.id"
          >
            <td data-label="节点 / 来源"
              ><strong class="gov-node-name">{{ node.name }}</strong
              ><div class="gov-node-sub"
                ><span class="gov-cell-secondary">{{ node.subscription || '来源未标注' }}</span
                ><details class="gov-node-details"
                  ><summary>生命周期</summary
                  ><dl
                    ><div
                      ><dt>首次发现</dt><dd>{{ formatTime(node.first_seen) }}</dd></div
                    ><div
                      ><dt>成功 / 失败</dt
                      ><dd>{{ count(node.successes) }} / {{ count(node.failures) }}</dd></div
                    ><div
                      ><dt>连续失败</dt><dd>{{ count(node.consecutive_failures) }}</dd></div
                    ></dl
                  ></details
                ></div
              ></td
            >
            <td data-label="地区 / 协议"
              ><span>{{ node.region || '未识别地区' }}</span
              ><span class="gov-cell-secondary">{{ node.protocol || '未上报协议' }}</span></td
            >
            <td data-label="健康状态"
              ><span :class="['gov-badge', node.status]"
                ><i
                  class="gov-status-dot"
                  aria-hidden="true"
                ></i
                >{{ statusLabel(node.status) }}</span
              ><span class="gov-cell-secondary">{{
                timestamp(node.last_success) !== null && node.delay_ms != null && node.delay_ms >= 0
                  ? `${count(node.delay_ms)} ms`
                  : '暂无延迟'
              }}</span></td
            >
            <td data-label="最近成功 / 验证"
              ><time
                :datetime="node.last_success || undefined"
                :title="formatTime(node.last_success)"
                >{{ relativeTime(node.last_success, now, '尚无成功记录') }}</time
              ><span class="gov-cell-secondary"
                >验证 {{ formatTime(node.last_probe, '尚未验证') }}</span
              ></td
            >
            <td data-label="下次验证"
              ><time
                :datetime="node.next_probe || undefined"
                :title="formatTime(node.next_probe)"
                >{{
                  node.status === 'removed'
                    ? '已停止验证'
                    : relativeTime(node.next_probe, now, '等待调度')
                }}</time
              ></td
            >
            <td data-label="操作"
              ><button
                class="gov-button gov-probe"
                :disabled="!canProbe || node.status === 'removed'"
                :aria-label="`验证节点 ${node.name}`"
                :title="
                  node.status === 'removed'
                    ? '已移除节点不再验证'
                    : '加入共享预算队列；不会切换当前节点'
                "
                @click="emit('probe', node.id)"
                ><Activity
                  :size="15"
                  aria-hidden="true"
                />{{ busy === `probe:${node.id}` ? '提交中…' : '验证' }}</button
              ></td
            >
          </tr>
        </tbody>
      </table>
    </div>
    <div
      v-else
      class="gov-empty"
      ><Activity
        :size="28"
        aria-hidden="true"
      /><h3>{{ nodes.length ? '没有匹配的候选节点' : '尚未发现候选节点' }}</h3
      ><p>{{
        nodes.length
          ? '调整搜索条件或清除筛选后查看。'
          : '确认 Controller 连接和订阅来源，然后执行重新发现。'
      }}</p
      ><button
        v-if="activeFilters"
        class="gov-button"
        @click="reset"
        >清除筛选</button
      ></div
    >
    <div
      class="gov-pagination"
      aria-label="候选分页"
    >
      <span aria-live="polite"
        >第 {{ count(result.start) }}–{{ count(result.end) }} 条，共
        {{ count(result.total) }} 条</span
      >
      <label class="gov-inline-label"
        >每页<select
          v-model.number="size"
          name="candidate-page-size"
          ><option :value="25">25 条</option
          ><option :value="50">50 条</option></select
        ></label
      >
      <div class="gov-pagination-buttons"
        ><button
          class="gov-button"
          aria-label="上一页候选"
          :disabled="result.page <= 1"
          @click="page = result.page - 1"
          ><ChevronLeft
            :size="18"
            aria-hidden="true" /></button
        ><span>{{ result.page }} / {{ result.pages }}</span
        ><button
          class="gov-button"
          aria-label="下一页候选"
          :disabled="result.page >= result.pages"
          @click="page = result.page + 1"
          ><ChevronRight
            :size="18"
            aria-hidden="true" /></button
      ></div>
    </div>
    <p class="gov-table-footnote"
      >手动验证仅加入候选验证队列，与自动验证共用滚动预算和并发限制。{{
        !canProbe ? '当前暂停、离线、读取失败或正在提交，验证暂不可用。' : ''
      }}</p
    >
  </section>
</template>

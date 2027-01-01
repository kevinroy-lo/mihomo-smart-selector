<script setup lang="ts">
import { computed, ref, watch, onBeforeUnmount } from 'vue'
import { AnimatePresence, motion, useReducedMotion } from 'motion-v'
import { APIError } from '../../shared/api/api'
import { refreshOpenBoxSubscription } from '../api'
import { Icon, STATE_LABEL, BIZ_ORDER, BIZ_LABEL, ago, pct } from '../shared'
import SubCard from '../components/SubCard.vue'
import type { SubscriptionsOverview } from '../api'

const props = defineProps<{
  overview: SubscriptionsOverview | null
  now: number
  loading: boolean
  attention: boolean
}>()
const emit = defineEmits<{
  open: [id: string]
  change: []
  removed: [id: string, notice: string]
}>()

type ReceiptStatus = 'waiting' | 'requesting' | 'accepted' | 'failed' | 'gone'
type Receipt = { id: string; name: string; status: ReceiptStatus; error?: string }

type Tab = 'all' | 'ok' | 'degraded' | 'untested' | 'bad'

const reduced = useReducedMotion()
const tab = ref<Tab>('all')
const query = ref('')
const selected = ref<string[]>([])
const goneIds = ref(new Set<string>())
const receipts = ref<Receipt[]>([])
const confirming = ref(false)
const attentionOnly = computed(() => props.attention)
const receiptDialog = ref<HTMLDialogElement | null>(null)
const dialogTrigger = ref<HTMLElement | null>(null)
let previousOverflow: string | null = null
let disposed = false

const selectionBarInitial = computed(() => (reduced.value ? { opacity: 1 } : { opacity: 0, y: 8 }))
const selectionBarAnimate = computed(() => ({ opacity: 1, ...(reduced.value ? {} : { y: 0 }) }))
const selectionBarExit = computed(() => (reduced.value ? { opacity: 0 } : { opacity: 0, y: 8 }))
const selectionBarTransition = computed(() =>
  reduced.value ? { duration: 0 } : { duration: 0.18, ease: 'easeOut' },
)

const sourceRows = computed(() => props.overview?.subscriptions || [])
const all = computed(() => sourceRows.value.filter((s) => !goneIds.value.has(s.id)))
watch(all, (rows) => {
  const ids = new Set(rows.map((s) => s.id))
  selected.value = selected.value.filter((id) => ids.has(id))
})
const selectedRows = computed(() =>
  all.value.filter((s) => selected.value.includes(s.id) && s.kind === 'openbox'),
)
const scopedRows = computed(() => {
  let rows = all.value.slice()
  if (attentionOnly.value)
    rows = rows.filter(
      (s) =>
        s.state !== 'paused' &&
        (s.tested === 0 ||
          (s.tested > 0 && !s.healthy) ||
          (s.expire_at > 0 && s.expire_at <= props.now) ||
          s.state === 'dead' ||
          s.state === 'expired' ||
          s.state === 'degraded' ||
          s.refresh?.ok === false),
    )
  const q = query.value.trim().toLowerCase()
  return q ? rows.filter((s) => (s.name + ' ' + s.host).toLowerCase().includes(q)) : rows
})
const counts = computed(() => ({
  all: scopedRows.value.length,
  ok: scopedRows.value.filter((s) => s.state === 'ok').length,
  degraded: scopedRows.value.filter((s) => s.state === 'degraded').length,
  untested: scopedRows.value.filter((s) => s.state === 'untested').length,
  bad: scopedRows.value.filter((s) => s.state === 'dead' || s.state === 'expired').length,
}))
const list = computed(() => {
  let rows = scopedRows.value
  if (tab.value === 'ok') rows = rows.filter((s) => s.state === 'ok')
  if (tab.value === 'degraded') rows = rows.filter((s) => s.state === 'degraded')
  if (tab.value === 'untested') rows = rows.filter((s) => s.state === 'untested')
  if (tab.value === 'bad') rows = rows.filter((s) => s.state === 'dead' || s.state === 'expired')
  return rows
})
const selectedOutsideFilter = computed(() => {
  const visible = new Set(list.value.map((s) => s.id))
  return selectedRows.value.filter((s) => !visible.has(s.id)).length
})
const isSettled = (status: ReceiptStatus) => status === 'accepted' || status === 'gone'
const isTerminal = (status: ReceiptStatus) => isSettled(status) || status === 'failed'
const completedReceipts = computed(() => receipts.value.filter((r) => isTerminal(r.status)).length)
const hasFailedReceipts = computed(() => receipts.value.some((r) => r.status === 'failed'))
const allReceiptsTerminal = computed(
  () => receipts.value.length > 0 && receipts.value.every((r) => isTerminal(r.status)),
)

watch(attentionOnly, () => {
  tab.value = 'all'
  query.value = ''
})

function markGone(id: string) {
  if (!goneIds.value.has(id)) goneIds.value = new Set(goneIds.value).add(id)
  selected.value = selected.value.filter((x) => x !== id)
}
function toggle(id: string) {
  const row = all.value.find((s) => s.id === id)
  if (!row || row.kind !== 'openbox') return
  selected.value = selected.value.includes(id)
    ? selected.value.filter((x) => x !== id)
    : [...selected.value, id]
}
function lockScroll() {
  if (previousOverflow !== null) return
  previousOverflow = document.documentElement.style.overflow
  document.documentElement.style.overflow = 'hidden'
}
function unlockScroll() {
  if (previousOverflow === null) return
  document.documentElement.style.overflow = previousOverflow
  previousOverflow = null
}
function openReceiptDialog(event?: Event) {
  const dialog = receiptDialog.value
  if (!dialog) return
  const current = event?.currentTarget
  dialogTrigger.value =
    current instanceof HTMLElement
      ? current
      : document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null
  if (!dialog.open) {
    dialog.showModal()
    lockScroll()
  }
}
function single(id: string, event?: Event) {
  const row = all.value.find((s) => s.id === id && s.kind === 'openbox')
  if (!row || confirming.value) return
  receipts.value = [{ id: row.id, name: row.name, status: 'waiting' }]
  openReceiptDialog(event)
}
function startBatch(event?: Event) {
  if (!selectedRows.value.length || confirming.value) return
  receipts.value = selectedRows.value.map((s) => ({ id: s.id, name: s.name, status: 'waiting' }))
  openReceiptDialog(event)
}
async function runBatch(onlyFailed = false) {
  if (confirming.value) return
  if (!receipts.value.some((r) => (onlyFailed ? r.status === 'failed' : !isTerminal(r.status))))
    return
  confirming.value = true
  try {
    for (const row of receipts.value) {
      if (disposed) return
      if (isSettled(row.status)) continue
      if (onlyFailed && row.status !== 'failed') continue
      if (!all.value.some((s) => s.id === row.id)) {
        row.status = 'gone'
        row.error = undefined
        markGone(row.id)
        emit('removed', row.id, `「${row.name}」在 Open-Box 中已不存在，已移出列表。`)
        continue
      }
      row.status = 'requesting'
      row.error = undefined
      try {
        const result = await refreshOpenBoxSubscription(row.id)
        if (!result.refreshed) throw new Error('上游未确认刷新请求')
        row.status = 'accepted'
      } catch (e) {
        if (
          e instanceof APIError &&
          (e.status === 404 || e.status === 410) &&
          /订阅|subscription/i.test(e.message)
        ) {
          row.status = 'gone'
          markGone(row.id)
          emit('removed', row.id, `「${row.name}」在 Open-Box 中已不存在，已移出列表。`)
          continue
        }
        row.status = 'failed'
        row.error = e instanceof Error ? e.message : '刷新失败'
      }
    }
  } finally {
    confirming.value = false
    if (!disposed) emit('change')
  }
}
function retryBatch() {
  void runBatch(true)
}
function receiptLabel(row: Receipt) {
  if (row.status === 'gone') return '已不存在，已从列表移除'
  if (row.status === 'accepted') return '已受理（等待后续处理）'
  if (row.status === 'requesting') return '正在请求'
  if (row.status === 'failed') return '失败：' + row.error
  return '等待中'
}
function resetFilters() {
  tab.value = 'all'
  query.value = ''
}
function onReceiptCancel(event: Event) {
  if (confirming.value) event.preventDefault()
}
function onReceiptClose() {
  unlockScroll()
  const trigger = dialogTrigger.value
  dialogTrigger.value = null
  if (trigger?.isConnected) trigger.focus({ preventScroll: true })
}

onBeforeUnmount(() => {
  disposed = true
  if (receiptDialog.value?.open) receiptDialog.value.close()
  unlockScroll()
})

const TABS: [Tab, string][] = [
  ['all', '全部'],
  ['ok', '可用'],
  ['degraded', '低可用'],
  ['untested', '未测'],
  ['bad', '无可用节点'],
]
</script>

<template>
  <header class="head">
    <div>
      <p class="eyebrow">Subscriptions</p>
      <h1>订阅</h1>
      <p class="sub">上游订阅的健康、长期稳定性与业务覆盖 · Open-Box 原始订阅与 Steward 来源</p>
    </div>
    <div class="head-actions">
      <button
        class="btn"
        :disabled="loading"
        @click="emit('change')"
        ><Icon name="refresh" />刷新</button
      >
    </div>
  </header>

  <div
    v-if="attentionOnly"
    class="notice"
    >异常订阅视图 · {{ list.length }} 条 <a href="#/subscriptions">查看全部</a></div
  >
  <div class="panel">
    <div class="toolbar">
      <div class="left">
        <div
          class="tabs"
          role="group"
          aria-label="筛选订阅状态"
        >
          <button
            type="button"
            v-for="[k, label] in TABS"
            :key="k"
            :class="{ active: tab === k }"
            :aria-pressed="tab === k"
            @click="tab = k"
          >
            {{ label }}<b>{{ counts[k] }}</b>
          </button>
        </div>
      </div>
      <div
        class="search"
        role="search"
      >
        <Icon
          name="search"
          :size="14"
        />
        <input
          v-model="query"
          type="search"
          placeholder="搜索名称或域名"
          aria-label="搜索订阅"
          @keydown.esc="query = ''"
        />
        <button
          v-if="query"
          class="search-clear"
          type="button"
          aria-label="清空搜索"
          @click="query = ''"
        >
          清空
        </button>
      </div>
    </div>

    <div class="desk-only tbl-wrap">
      <table class="tbl">
        <thead>
          <tr
            ><th>选择</th><th>订阅</th><th>节点</th><th>可用率</th><th>7 日稳定</th
            ><th>业务高可用</th><th>到期 / 流量</th><th>状态</th><th></th
          ></tr>
        </thead>
        <tbody>
          <tr
            v-for="s in list"
            :key="s.id"
            class="click"
            tabindex="0"
            :aria-label="'打开订阅 ' + s.name"
            @click="emit('open', s.id)"
            @keydown.enter.self="emit('open', s.id)"
            @keydown.space.self.prevent="emit('open', s.id)"
          >
            <td>
              <label
                class="pick"
                @click.stop
              >
                <input
                  type="checkbox"
                  :checked="selected.includes(s.id) && s.kind === 'openbox'"
                  :disabled="s.kind !== 'openbox'"
                  :aria-label="'选择刷新 ' + s.name"
                  @click.stop
                  @change="toggle(s.id)"
                />
              </label>
            </td>
            <td>
              <div class="sub-name">
                <a
                  class="sub-link"
                  :href="'#/subscriptions/' + s.id"
                  @click.stop.prevent="emit('open', s.id)"
                  >{{ s.name }}</a
                >
                <span>{{ s.host }} · {{ s.kind === 'public' ? 'Steward 源' : 'Open-Box' }}</span>
              </div>
            </td>
            <td class="num">{{ s.candidates }}</td>
            <td>
              <span class="ratio">
                <span class="bar"
                  ><i :style="{ width: pct(s.healthy, Math.max(1, s.tested)) + '%' }"></i
                ></span>
                <span class="val">{{ s.healthy }}/{{ s.tested }}</span>
              </span>
            </td>
            <td>
              <span class="spark">
                <i
                  v-for="(h, i) in s.history.slice(-7)"
                  :key="i"
                  :class="{ on: h.healthy > 0 }"
                  :style="{ height: Math.max(2, Math.min(22, h.tier2 * 4)) + 'px' }"
                ></i>
              </span>
              <span
                class="num"
                style="margin-left: 6px"
                >{{ Math.round((s.ratios?.stable || 0) * 100) }}%</span
              >
            </td>
            <td>
              <span class="biz">
                <span
                  v-for="k in BIZ_ORDER"
                  :key="k"
                  :class="(s.business?.[k] || 0) > 0 ? 'hot' : 'zero'"
                >
                  {{ BIZ_LABEL[k] }}{{ (s.business?.[k] || 0) > 0 ? ' ' + s.business[k] : '' }}
                </span>
              </span>
            </td>
            <td class="num">
              <template v-if="s.expire_at && s.expire_at > now"
                >{{ Math.round((s.expire_at - now) / 86400) }} 天</template
              >
              <template v-else-if="s.expire_at">已过期</template>
              <template v-else>—</template>
            </td>
            <td
              ><span
                class="st"
                :class="s.state"
                ><i></i>{{ STATE_LABEL[s.state] || s.state }}</span
              ></td
            >
            <td class="nowrap">
              <button
                class="icon-btn"
                type="button"
                :aria-label="'刷新 ' + s.name"
                :disabled="s.kind !== 'openbox'"
                @click.stop="single(s.id, $event)"
              >
                <Icon name="refresh" />
              </button>
            </td>
          </tr>
          <tr v-if="!list.length">
            <td colspan="9">
              <div class="empty">
                没有符合条件的订阅
                <button
                  v-if="tab !== 'all' || query"
                  class="link"
                  type="button"
                  @click="resetFilters"
                  >清除筛选</button
                >
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="mob-only">
      <template v-if="list.length">
        <SubCard
          v-for="s in list"
          :key="s.id"
          :sub="s"
          :now="now"
          :selected="selected.includes(s.id)"
          @select="toggle"
          @act="(_, id) => single(id)"
          @open="(id) => emit('open', id)"
        />
      </template>
      <div
        v-else
        class="empty"
      >
        没有符合条件的订阅
        <button
          v-if="tab !== 'all' || query"
          class="link"
          type="button"
          @click="resetFilters"
          >清除筛选</button
        >
      </div>
    </div>
  </div>
  <AnimatePresence>
    <motion.div
      v-if="selectedRows.length"
      key="selection-bar"
      class="selection-bar"
      :initial="selectionBarInitial"
      :animate="selectionBarAnimate"
      :exit="selectionBarExit"
      :transition="selectionBarTransition"
      aria-label="已选订阅操作"
    >
      <span>
        已选 {{ selectedRows.length }} 条 Open-Box 订阅<small v-if="selectedOutsideFilter">
          · 另有 {{ selectedOutsideFilter }} 条在当前筛选外</small
        >
      </span>
      <button
        class="btn"
        type="button"
        :disabled="confirming"
        @click="selected = []"
        >清空</button
      >
      <button
        class="btn primary"
        type="button"
        :disabled="confirming"
        @click="startBatch($event)"
        >确认串行刷新</button
      >
    </motion.div>
  </AnimatePresence>
  <dialog
    ref="receiptDialog"
    :aria-busy="confirming"
    aria-labelledby="receipt-title"
    @cancel="onReceiptCancel"
    @close="onReceiptClose"
    class="confirm"
  >
    <div class="d-head">
      <h3 id="receipt-title">确认刷新 {{ receipts.length }} 条订阅？</h3>
      <p>将请求 Open-Box 刷新并提交 Feed 重读请求；不代表探测或发布已经完成。</p>
    </div>
    <div class="d-body">
      <div
        class="receipt-progress"
        role="status"
        aria-live="polite"
        aria-atomic="true"
      >
        <b v-if="confirming">处理中 {{ completedReceipts }}/{{ receipts.length }}</b>
        <b v-else-if="allReceiptsTerminal"
          >处理完成 {{ completedReceipts }}/{{ receipts.length }}</b
        >
        <b v-else>确认后将按顺序执行</b>
        <span v-if="hasFailedReceipts">，可单独重试失败项</span>
      </div>
      <div
        v-for="r in receipts"
        :key="r.id"
        class="receipt-row"
        :class="'receipt-' + r.status"
        >{{ r.name }} ·
        {{ receiptLabel(r) }}
      </div>
    </div>
    <div class="d-foot">
      <button
        class="btn"
        type="button"
        :disabled="confirming"
        @click="receiptDialog?.close()"
        >关闭</button
      >
      <button
        class="btn primary"
        type="button"
        :disabled="confirming || (allReceiptsTerminal && !hasFailedReceipts)"
        @click="hasFailedReceipts ? retryBatch() : runBatch()"
        >{{ confirming ? '处理中…' : hasFailedReceipts ? '重试失败项' : '确认执行' }}</button
      >
    </div>
  </dialog>

  <div
    class="footnote"
    style="padding: 14px 0 0; margin: 0; max-width: none"
  >
    「7 日稳定」= 近 7 天稳定档节点占比的平均值 · 「业务高可用」= 本轮通过 AI / YouTube / Spotify /
    X 验证的节点数 · 删除会同时从 Open-Box 移除该订阅。
  </div>
</template>

<style scoped>
.selection-bar,
.notice {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 12px 14px;
  margin-top: 12px;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--surface);
  color: var(--ink);
}
.selection-bar {
  position: sticky;
  bottom: calc(82px + env(safe-area-inset-bottom));
  z-index: 12;
  box-shadow: var(--shadow);
  border-color: var(--accent);
}
.d-body {
  overflow-wrap: anywhere;
  max-height: 52vh;
  overflow: auto;
}
.selection-bar > span {
  margin-right: auto;
}
.selection-bar small {
  color: var(--muted);
  font-size: 11.5px;
}
.receipt-progress {
  display: flex;
  align-items: baseline;
  gap: 4px;
  padding-bottom: 10px;
  margin-bottom: 8px;
  border-bottom: 1px solid var(--line);
  color: var(--muted);
  font-size: 12.5px;
}
.receipt-progress b {
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}
.receipt-row {
  display: flex;
  align-items: baseline;
  gap: 4px;
  padding: 7px 0;
  border-bottom: 1px solid var(--line);
  overflow-wrap: anywhere;
}
.receipt-row:last-child {
  border-bottom: 0;
}
.receipt-accepted,
.receipt-gone {
  color: var(--ok);
}
.receipt-failed {
  color: var(--bad);
}
.receipt-requesting {
  color: var(--accent);
}
.notice a {
  color: var(--accent);
}
input[type='checkbox'] {
  width: 18px;
  height: 18px;
  accent-color: var(--accent);
  cursor: pointer;
}
</style>

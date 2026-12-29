<script setup lang="ts">
import { computed, ref, watch, onBeforeUnmount } from 'vue'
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

const tab = ref<'all' | 'ok' | 'degraded' | 'bad'>('all')
const query = ref('')
const selected = ref<string[]>([])
const receipts = ref<
  { id: string; name: string; status: 'ok' | 'failed' | 'pending' | 'gone'; error?: string }[]
>([])
const confirming = ref(false)
const attentionOnly = computed(() => props.attention)
watch(attentionOnly, () => {
  tab.value = 'all'
  query.value = ''
})
let disposed = false
onBeforeUnmount(() => {
  disposed = true
})
const selectedRows = computed(() =>
  all.value.filter((s) => selected.value.includes(s.id) && s.kind === 'openbox'),
)
const receiptDialog = ref<HTMLDialogElement | null>(null)

const all = computed(() => props.overview?.subscriptions || [])
watch(all, (rows) => {
  const ids = new Set(rows.map((s) => s.id))
  selected.value = selected.value.filter((id) => ids.has(id))
})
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
  bad: scopedRows.value.filter((s) => s.state === 'dead' || s.state === 'expired').length,
}))
const list = computed(() => {
  let rows = scopedRows.value
  if (tab.value === 'ok') rows = rows.filter((s) => s.state === 'ok')
  if (tab.value === 'degraded') rows = rows.filter((s) => s.state === 'degraded')
  if (tab.value === 'bad') rows = rows.filter((s) => s.state === 'dead' || s.state === 'expired')
  return rows
})

function toggle(id: string) {
  selected.value = selected.value.includes(id)
    ? selected.value.filter((x) => x !== id)
    : [...selected.value, id]
}
function single(id: string) {
  const row = all.value.find((s) => s.id === id && s.kind === 'openbox')
  if (!row || confirming.value) return
  receipts.value = [{ id, name: row.name, status: 'pending' }]
  receiptDialog.value?.showModal()
}
function startBatch() {
  if (!selectedRows.value.length || confirming.value) return
  receipts.value = selectedRows.value.map((s) => ({ id: s.id, name: s.name, status: 'pending' }))
  receiptDialog.value?.showModal()
}
async function runBatch() {
  if (confirming.value) return
  confirming.value = true
  try {
    for (const row of receipts.value) {
      if (disposed) return
      if (row.status === 'ok' || row.status === 'gone') continue
      if (!all.value.some((s) => s.id === row.id)) {
        row.status = 'gone'
        continue
      }
      row.status = 'pending'
      row.error = undefined
      try {
        const result = await refreshOpenBoxSubscription(row.id)
        if (!result.refreshed) throw new Error('上游未确认刷新')
        row.status = 'ok'
      } catch (e) {
        if (
          e instanceof APIError &&
          (e.status === 404 || e.status === 410) &&
          /订阅|subscription/i.test(e.message)
        ) {
          row.status = 'gone'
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
  void runBatch()
}

const TABS: [string, string][] = [
  ['all', '全部'],
  ['ok', '可用'],
  ['degraded', '低可用'],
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
        <div class="tabs">
          <button
            v-for="[k, label] in TABS"
            :key="k"
            :class="{ active: tab === k }"
            @click="tab = k as never"
          >
            {{ label }}<b>{{ counts[k as keyof typeof counts] }}</b>
          </button>
        </div>
      </div>
      <label class="search">
        <Icon
          name="search"
          :size="14"
        />
        <input
          v-model="query"
          placeholder="搜索名称或域名"
          aria-label="搜索订阅"
        />
      </label>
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
            @click="emit('open', s.id)"
          >
            <td
              ><input
                type="checkbox"
                :checked="selected.includes(s.id) && s.kind === 'openbox'"
                :disabled="s.kind !== 'openbox'"
                :aria-label="'选择刷新 ' + s.name"
                @click.stop
                @change="toggle(s.id)"
            /></td>
            <td>
              <div class="sub-name">
                <b>{{ s.name }}</b>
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
                :aria-label="'刷新 ' + s.name"
                :disabled="s.kind !== 'openbox'"
                @click.stop="single(s.id)"
                ><Icon name="refresh"
              /></button>
            </td>
          </tr>
          <tr v-if="!list.length">
            <td colspan="9"><div class="empty">没有符合条件的订阅</div></td>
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
        >没有符合条件的订阅</div
      >
    </div>
  </div>
  <div
    v-if="selectedRows.length"
    class="selection-bar"
    ><span>已选 {{ selectedRows.length }} 条 Open-Box 订阅</span
    ><button
      class="btn"
      @click="selected = []"
      >清空</button
    ><button
      class="btn primary"
      :disabled="confirming"
      @click="startBatch"
      >确认串行刷新</button
    ></div
  >
  <dialog
    ref="receiptDialog"
    @cancel="confirming && $event.preventDefault()"
    class="confirm"
    ><div class="d-head"
      ><h3>确认刷新 {{ receipts.length }} 条订阅？</h3
      ><p>仅向 Open-Box 请求刷新；不代表 Feed 已重新读取。</p></div
    ><div class="d-body"
      ><div
        v-for="r in receipts"
        :key="r.id"
        >{{ r.name }} ·
        {{
          r.status === 'gone'
            ? '已不存在，已移出列表'
            : r.status === 'ok'
              ? '已受理'
              : r.status === 'failed'
                ? '失败：' + r.error
                : '等待中'
        }}</div
      ></div
    ><div class="d-foot"
      ><button
        class="btn"
        :disabled="confirming"
        @click="receiptDialog?.close()"
        >关闭</button
      ><button
        class="btn primary"
        :disabled="confirming || receipts.every((r) => r.status === 'ok' || r.status === 'gone')"
        @click="receipts.some((r) => r.status === 'failed') ? retryBatch() : runBatch()"
        >{{
          confirming
            ? '处理中…'
            : receipts.some((r) => r.status === 'failed')
              ? '重试失败项'
              : '确认执行'
        }}</button
      ></div
    ></dialog
  >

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
@media (prefers-reduced-motion: no-preference) {
  .selection-bar {
    animation: signal-enter 0.18s ease-out;
  }
  .d-foot button:disabled.primary {
    transition: opacity 0.18s;
  }
}
.selection-bar > span {
  margin-right: auto;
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

<script setup lang="ts">
import { computed } from 'vue'
import { Icon, STATE_LABEL, BIZ_ORDER, BIZ_LABEL, ago, clock, pct } from '../shared'
import SubCard from '../components/SubCard.vue'
import type { SubscriptionsOverview, Publication, Pool } from '../api'

const props = defineProps<{
  overview: SubscriptionsOverview | null
  publication: Publication | null
  pool: Pool | null
  now: number
  loading: boolean
}>()
const emit = defineEmits<{ refresh: []; open: [id: string] }>()

const subs = computed(() => props.overview?.subscriptions || [])
const sorted = computed(() =>
  subs.value
    .slice()
    .sort((a, b) => {
      const rank: Record<string, number> = { ok: 0, degraded: 1, expired: 2, dead: 3, paused: 4 }
      return (rank[a.state] ?? 9) - (rank[b.state] ?? 9) || b.healthy - a.healthy
    })
    .slice(0, 6),
)
const healthySubs = computed(() => subs.value.filter((s) => s.state === 'ok' || s.state === 'degraded').length)
const deadSubs = computed(() => subs.value.filter((s) => s.state === 'dead' || s.state === 'expired').length)
const counts = computed(() => props.publication?.counts || {})
const bizKinds = computed(() => BIZ_ORDER.filter((k) => (counts.value[k] || 0) > 0).length)
const totalCandidates = computed(() => subs.value.reduce((a, s) => a + (s.candidates || 0), 0))
const stableCount = computed(() => subs.value.reduce((a, s) => a + (s.tier2 || 0), 0))
const stablePct = computed(() => (totalCandidates.value ? Math.round((stableCount.value / totalCandidates.value) * 100) : 0))
const stableDays = computed(() => Math.max(0, ...subs.value.map((s) => s.ratios?.days || 0)))

function stateOf(s: { state: string }) {
  return STATE_LABEL[s.state] || s.state
}
function minutesLeft(ts: number) {
  const left = ts - props.now
  if (left <= 0) return '已过期'
  const m = Math.round(left / 60)
  return m >= 60 ? Math.floor(m / 60) + ' 小时 ' + (m % 60) + ' 分' : m + ' 分钟'
}
const todos = computed(() => {
  const list: { icon: string; title: string; sub: string; href: string; action: string }[] = []
  if (deadSubs.value > 0)
    list.push({ icon: 'alert', title: deadSubs.value + ' 条订阅没有可用节点', sub: '拉取失败或全部探测失败', href: '#/subscriptions', action: '查看订阅' })
  if ((counts.value.TW || 0) === 0)
    list.push({ icon: 'alert', title: '台湾-自动 0 个节点', sub: '该策略组为空，回退到 所有-自动', href: '#/publish', action: '查看发布' })
  list.push({ icon: 'bolt', title: '待命节点 ' + (props.pool?.standby_total ?? 0) + ' 个', sub: '来自 ' + (subs.value.filter((s) => s.healthy > 0).length) + ' 条有可用节点的订阅', href: '#/nodes', action: '查看节点' })
  return list
})
</script>

<template>
  <header class="head">
    <div>
      <p class="eyebrow">Overview</p>
      <h1>今天的节点池</h1>
      <p class="sub" v-if="publication">
        发布有效至 {{ clock(publication.expires) }}（剩余 {{ minutesLeft(publication.expires) }}）· 最近更新 {{ ago(publication.at, now) }} · revision {{ publication.revision.slice(0, 12) }}
      </p>
    </div>
    <div class="head-actions">
      <button class="btn" :disabled="loading" @click="emit('refresh')"><Icon name="refresh" />刷新状态</button>
      <a class="btn primary" href="#/subscriptions">查看订阅 <Icon name="arrow" /></a>
    </div>
  </header>

  <div class="band">
    <div class="cell">
      <div class="k">发布节点</div>
      <div class="v">{{ publication?.total ?? '—' }}<small>个</small></div>
      <div class="c">ALL 达标 {{ counts.ALL || 0 }} · 待命 {{ pool?.standby_total ?? 0 }}</div>
    </div>
    <div class="cell">
      <div class="k">业务覆盖</div>
      <div class="v">{{ bizKinds }}<small>/ 4</small></div>
      <div class="c">AI {{ counts.AI || 0 }} · YouTube {{ counts.YOUTUBE || 0 }} · Spotify {{ counts.SPOTIFY || 0 }} · X {{ counts.X || 0 }}</div>
    </div>
    <div class="cell">
      <div class="k">订阅健康</div>
      <div class="v">{{ healthySubs }}<small>/ {{ subs.length }}</small></div>
      <div class="c">{{ deadSubs }} 条没有可用节点</div>
    </div>
    <div class="cell">
      <div class="k">稳定档占比</div>
      <div class="v">{{ stablePct }}<small>%</small></div>
      <div class="c">{{ stableDays }} 天样本 · 稳定档 {{ stableCount }} / {{ totalCandidates }}</div>
    </div>
  </div>

  <div class="grid-2">
    <div class="panel">
      <div class="panel-head"><h2>订阅健康</h2><span class="hint">按状态与可用节点排序 · 共 {{ subs.length }} 条</span></div>
      <div class="desk-only tbl-wrap">
        <table class="tbl">
          <thead>
            <tr><th>订阅</th><th>可用率</th><th>7 日</th><th>业务</th><th>状态</th></tr>
          </thead>
          <tbody>
            <tr v-for="s in sorted" :key="s.id" class="click" @click="emit('open', s.id)">
              <td><div class="sub-name"><b>{{ s.name }}</b><span>{{ s.host }}</span></div></td>
              <td>
                <span class="ratio">
                  <span class="bar"><i :style="{ width: pct(s.healthy, Math.max(1, s.tested)) + '%' }"></i></span>
                  <span class="val">{{ s.healthy }}/{{ s.tested }}</span>
                </span>
              </td>
              <td>
                <span class="spark">
                  <i v-for="(h, i) in s.history.slice(-7)" :key="i" :class="{ on: h.healthy > 0 }" :style="{ height: Math.max(2, Math.min(22, h.tier2 * 4)) + 'px' }"></i>
                </span>
              </td>
              <td>
                <span class="biz">
                  <span v-for="k in BIZ_ORDER" :key="k" :class="(s.business?.[k] || 0) > 0 ? 'hot' : 'zero'">{{ BIZ_LABEL[k] }}</span>
                </span>
              </td>
              <td><span class="st" :class="s.state"><i></i>{{ stateOf(s) }}</span></td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="mob-only">
        <SubCard v-for="s in sorted" :key="s.id" :sub="s" :now="now" @open="(id) => emit('open', id)" />
      </div>
      <div class="panel-head" style="border-top: 1px solid var(--line); border-bottom: 0">
        <a class="link" href="#/subscriptions">查看全部 {{ subs.length }} 条订阅 <Icon name="arrow" :size="12" /></a>
      </div>
    </div>

    <div class="stack">
      <div class="panel">
        <div class="panel-head"><h2>待处理</h2><span class="hint">{{ todos.length }} 项</span></div>
        <div class="list">
          <div v-for="(t, i) in todos" :key="i" class="todo">
            <span class="ic"><Icon :name="t.icon" /></span>
            <div class="t"><b>{{ t.title }}</b><span>{{ t.sub }}</span></div>
            <a class="link" :href="t.href">{{ t.action }}<Icon name="arrow" :size="12" /></a>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

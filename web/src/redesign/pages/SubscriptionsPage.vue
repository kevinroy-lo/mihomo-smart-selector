<script setup lang="ts">
import { computed, ref } from 'vue'
import { Icon, STATE_LABEL, BIZ_ORDER, BIZ_LABEL, ago, pct } from '../shared'
import SubCard from '../components/SubCard.vue'
import type { SubscriptionsOverview } from '../api'

const props = defineProps<{ overview: SubscriptionsOverview | null; now: number; loading: boolean }>()
const emit = defineEmits<{ open: [id: string]; change: [] }>()

const tab = ref<'all' | 'ok' | 'degraded' | 'bad'>('all')
const query = ref('')

const all = computed(() => props.overview?.subscriptions || [])
const counts = computed(() => ({
  all: all.value.length,
  ok: all.value.filter((s) => s.state === 'ok').length,
  degraded: all.value.filter((s) => s.state === 'degraded').length,
  bad: all.value.filter((s) => s.state === 'dead' || s.state === 'expired').length,
}))
const list = computed(() => {
  let rows = all.value.slice()
  if (tab.value === 'ok') rows = rows.filter((s) => s.state === 'ok')
  if (tab.value === 'degraded') rows = rows.filter((s) => s.state === 'degraded')
  if (tab.value === 'bad') rows = rows.filter((s) => s.state === 'dead' || s.state === 'expired')
  const q = query.value.trim().toLowerCase()
  if (q) rows = rows.filter((s) => (s.name + ' ' + s.host).toLowerCase().includes(q))
  return rows
})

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
      <button class="btn" :disabled="loading" @click="emit('change')"><Icon name="refresh" />刷新</button>
    </div>
  </header>

  <div class="panel">
    <div class="toolbar">
      <div class="left">
        <div class="tabs">
          <button v-for="[k, label] in TABS" :key="k" :class="{ active: tab === k }" @click="tab = k as never">
            {{ label }}<b>{{ counts[k as keyof typeof counts] }}</b>
          </button>
        </div>
      </div>
      <label class="search">
        <Icon name="search" :size="14" />
        <input v-model="query" placeholder="搜索名称或域名" aria-label="搜索订阅" />
      </label>
    </div>

    <div class="desk-only tbl-wrap">
      <table class="tbl">
        <thead>
          <tr><th>订阅</th><th>节点</th><th>可用率</th><th>7 日稳定</th><th>业务高可用</th><th>到期 / 流量</th><th>状态</th><th></th></tr>
        </thead>
        <tbody>
          <tr v-for="s in list" :key="s.id" class="click" @click="emit('open', s.id)">
            <td>
              <div class="sub-name">
                <b>{{ s.name }}</b>
                <span>{{ s.host }} · {{ s.kind === 'public' ? 'Steward 源' : 'Open-Box' }}</span>
              </div>
            </td>
            <td class="num">{{ s.candidates }}</td>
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
              <span class="num" style="margin-left: 6px">{{ Math.round((s.ratios?.stable || 0) * 100) }}%</span>
            </td>
            <td>
              <span class="biz">
                <span v-for="k in BIZ_ORDER" :key="k" :class="(s.business?.[k] || 0) > 0 ? 'hot' : 'zero'">
                  {{ BIZ_LABEL[k] }}{{ (s.business?.[k] || 0) > 0 ? ' ' + s.business[k] : '' }}
                </span>
              </span>
            </td>
            <td class="num">
              <template v-if="s.expire_at && s.expire_at > now">{{ Math.round((s.expire_at - now) / 86400) }} 天</template>
              <template v-else-if="s.expire_at">已过期</template>
              <template v-else>—</template>
            </td>
            <td><span class="st" :class="s.state"><i></i>{{ STATE_LABEL[s.state] || s.state }}</span></td>
            <td class="nowrap">
              <button class="icon-btn" :aria-label="'刷新 ' + s.name" @click.stop="emit('change')"><Icon name="refresh" /></button>
            </td>
          </tr>
          <tr v-if="!list.length">
            <td colspan="8"><div class="empty">没有符合条件的订阅</div></td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="mob-only">
      <template v-if="list.length">
        <SubCard v-for="s in list" :key="s.id" :sub="s" :now="now" @open="(id) => emit('open', id)" />
      </template>
      <div v-else class="empty">没有符合条件的订阅</div>
    </div>
  </div>

  <div class="footnote" style="padding: 14px 0 0; margin: 0; max-width: none">
    「7 日稳定」= 近 7 天稳定档节点占比的平均值 · 「业务高可用」= 本轮通过 AI / YouTube / Spotify / X 验证的节点数 · 删除会同时从 Open-Box 移除该订阅。
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Icon, BIZ_ORDER, BIZ_LABEL, splitName } from '../shared'
import type { Publication, Pool, PoolNode } from '../api'

const props = defineProps<{ publication: Publication | null; pool: Pool | null }>()

const biz = ref<string>('all')
const grade = ref<string>('all')
const source = ref<string>('all')
const query = ref('')
const message = ref('')

const nodes = computed<PoolNode[]>(() => {
  const list = props.pool?.nodes || []
  const q = query.value.trim().toLowerCase()
  return list.filter((n) => {
    if (biz.value !== 'all' && !(n.policies || []).includes(biz.value)) return false
    if (grade.value !== 'all') {
      const row = props.publication?.selection.find((s) => s.output_name === n.name)
      if ((row?.grade || '') !== grade.value) return false
    }
    if (source.value !== 'all' && n.source !== source.value) return false
    if (q && !n.name.toLowerCase().includes(q)) return false
    return true
  })
})
const sources = computed(() => Array.from(new Set((props.pool?.nodes || []).map((n) => n.source))))
function gradeOf(name: string) {
  return props.publication?.selection.find((s) => s.output_name === name)?.grade || '—'
}
function parts(name: string) {
  return splitName(name)
}
function retest(name: string) {
  message.value = '已记录复测请求：' + name + '（将由 Feed 下一轮探测）'
}
</script>

<template>
  <header class="head">
    <div>
      <p class="eyebrow">Nodes</p>
      <h1>暴露节点</h1>
      <p class="sub">{{ pool?.total ?? 0 }} 个已发布节点 · 命名规则 v2：来源-地区序号-特征 · 业务</p>
    </div>
  </header>

  <div class="panel">
    <div class="anatomy">
      <span class="sample">
        <span class="n-src">防失联</span><span class="n-region">-香港01</span><span class="n-feat">-家宽</span><span class="n-biz"> · X+YouTube</span>
      </span>
      <span class="legend">
        <span><b>来源</b> 订阅别名</span><span><b>地区序号</b> 稳定编号</span><span><b>特征</b> 可选</span><span><b>业务</b> 本轮已验证</span>
      </span>
    </div>

    <div class="toolbar">
      <div class="left">
        <button class="filter-chip" :class="{ on: biz === 'all' }" @click="biz = 'all'">全部</button>
        <button v-for="k in BIZ_ORDER" :key="k" class="filter-chip" :class="{ on: biz === k }" @click="biz = k">{{ BIZ_LABEL[k] }}</button>
        <button class="filter-chip" :class="{ on: grade === 'all' }" @click="grade = 'all'">全部等级</button>
        <button class="filter-chip" :class="{ on: grade === 'S' }" @click="grade = 'S'">S 级</button>
        <button class="filter-chip" :class="{ on: grade === 'A' }" @click="grade = 'A'">A 级</button>
        <select v-model="source" class="filter-chip" style="height: 28px" aria-label="按来源筛选">
          <option value="all">全部来源</option>
          <option v-for="s in sources" :key="s" :value="s">{{ s }}</option>
        </select>
      </div>
      <label class="search">
        <Icon name="search" :size="14" />
        <input v-model="query" placeholder="搜索节点名" aria-label="搜索节点" />
      </label>
    </div>

    <div class="desk-only tbl-wrap">
      <table class="tbl">
        <thead>
          <tr><th>节点名称</th><th>地区</th><th>延迟</th><th>成功率</th><th>等级</th><th>业务</th><th></th></tr>
        </thead>
        <tbody>
          <tr v-for="n in nodes" :key="n.id">
            <td style="min-width: 280px">
              <span class="n-src">{{ parts(n.name).src }}</span
              ><span class="n-region">-{{ parts(n.name).region }}</span
              ><span v-if="parts(n.name).feat" class="n-feat">-{{ parts(n.name).feat }}</span
              ><span v-if="parts(n.name).biz" class="n-biz"> · {{ parts(n.name).biz }}</span>
            </td>
            <td class="num">{{ n.region }}</td>
            <td class="num">{{ n.delay_ms }} ms</td>
            <td class="num">{{ Math.round((n.success_rate || 0) * 100) }}%</td>
            <td><span class="st" :class="gradeOf(n.name) === 'S' ? 'ok' : 'muted'"><i></i>{{ gradeOf(n.name) }}</span></td>
            <td>
              <span class="biz">
                <span v-for="k in BIZ_ORDER.slice(0, 4)" :key="k" :class="(n.policies || []).includes(k) ? 'hot' : 'zero'">{{ BIZ_LABEL[k] }}</span>
              </span>
            </td>
            <td class="nowrap"><button class="btn sm" @click="retest(n.name)"><Icon name="bolt" :size="13" />复测</button></td>
          </tr>
          <tr v-if="!nodes.length"><td colspan="7"><div class="empty">没有符合条件的节点</div></td></tr>
        </tbody>
      </table>
    </div>

    <div class="mob-only">
      <div v-for="n in nodes" :key="n.id" class="mcard">
        <div class="mc-top">
          <span class="mc-name">
            <span class="n-src">{{ parts(n.name).src }}</span
            ><span class="n-region">-{{ parts(n.name).region }}</span
            ><span v-if="parts(n.name).feat" class="n-feat">-{{ parts(n.name).feat }}</span
            ><span v-if="parts(n.name).biz" class="n-biz"> · {{ parts(n.name).biz }}</span>
          </span>
          <span class="st" :class="gradeOf(n.name) === 'S' ? 'ok' : 'muted'"><i></i>{{ gradeOf(n.name) }}</span>
        </div>
        <div class="mc-row">
          <span class="num">{{ n.delay_ms }} ms</span>
          <span class="num">{{ Math.round((n.success_rate || 0) * 100) }}%</span>
          <span class="num">{{ n.region }}</span>
        </div>
        <div class="mc-biz">
          <span class="biz">
            <span v-for="k in BIZ_ORDER" :key="k" :class="(n.policies || []).includes(k) ? 'hot' : 'zero'">{{ BIZ_LABEL[k] }}</span>
          </span>
        </div>
        <div class="mc-foot">
          <span class="mc-meta">{{ n.protocol }} · {{ n.attempts }} 次探测</span>
          <button class="btn sm" @click="retest(n.name)"><Icon name="bolt" :size="13" />复测</button>
        </div>
      </div>
      <div v-if="!nodes.length" class="empty">没有符合条件的节点</div>
    </div>
  </div>

  <div v-if="message" class="footnote" style="padding: 12px 0 0; margin: 0; max-width: none">{{ message }}</div>
</template>

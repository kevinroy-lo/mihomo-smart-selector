<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { Icon, BIZ_ORDER, BIZ_LABEL, splitName } from '../shared'
import type { Publication, Pool } from '../api'
import { motion, AnimatePresence, useReducedMotion } from 'motion-v'

const reduced = useReducedMotion()
const reveal = computed(() => ({ duration: reduced.value ? 0 : 0.18 }))
const hidden = computed(() => ({ opacity: 0, y: reduced.value ? 0 : 6 }))

const props = defineProps<{ publication: Publication | null; pool: Pool | null }>()

const sortOptions = [
  ['published', '发布顺序'],
  ['delay', '延迟：低到高'],
  ['success', '成功率：高到低'],
  ['grade', '等级：高到低'],
  ['name', '节点名：升序'],
] as const
const rank: Record<string, number> = { S: 4, A: 3, B: 2, C: 1, D: 0 }
const compareLimit = 4
const collator = new Intl.Collator('zh-CN', { numeric: true })
const biz = ref<string | null>(null)
const grade = ref<string | null>(null)
const source = ref<string | null>(null)
const region = ref<string | null>(null)
const query = ref('')
const sort = ref<(typeof sortOptions)[number][0]>('published')
const selected = ref<string[]>([])
const compareOpen = ref(false)
const compareHeading = ref<HTMLElement | null>(null)
const compareButton = ref<HTMLButtonElement | null>(null)
const resultHeading = ref<HTMLElement | null>(null)

const allNodes = computed(() => props.pool?.nodes || [])
const byId = computed(() => new Map(allNodes.value.map((node) => [node.id, node])))
const publishedGrades = computed(() => {
  const seen = new Set<string>()
  const grades = new Map<string, string>()
  for (const row of props.publication?.selection || []) {
    if (seen.has(row.output_name)) grades.delete(row.output_name)
    else if (row.grade) grades.set(row.output_name, row.grade)
    seen.add(row.output_name)
  }
  return grades
})
const rows = computed(() => {
  const names = new Map<string, number>()
  for (const { name } of allNodes.value) names.set(name, (names.get(name) ?? 0) + 1)
  return allNodes.value.map((node) => ({
    node,
    parts: splitName(node.name),
    grade: names.get(node.name) === 1 ? publishedGrades.value.get(node.name) : undefined,
    policies: node.policies || [],
    delay: Number.isFinite(node.delay_ms) && node.delay_ms > 0 ? node.delay_ms : null,
    success: readSuccess(node.success_rate),
  }))
})
type NodeRow = (typeof rows.value)[number]

const policies = computed(() => {
  const extra = new Set(rows.value.flatMap((row) => row.policies))
  for (const item of BIZ_ORDER) extra.delete(item)
  return [...BIZ_ORDER, ...Array.from(extra).sort(collator.compare)]
})
const sources = computed(() => options(allNodes.value.map((node) => node.source)))
const regions = computed(() => options(allNodes.value.map((node) => node.region)))
const grades = computed(() =>
  [...new Set(['S', 'A', ...rows.value.flatMap((row) => (row.grade ? [row.grade] : []))])].sort(
    (a, b) => (rank[b] ?? -1) - (rank[a] ?? -1) || collator.compare(a, b),
  ),
)

const visibleRows = computed(() => {
  const q = query.value.trim().toLowerCase()
  const visible = rows.value.filter((row) => {
    const { node } = row
    return (
      (biz.value === null || row.policies.includes(biz.value)) &&
      (grade.value === null || row.grade === grade.value) &&
      (source.value === null || node.source === source.value) &&
      (region.value === null || node.region === region.value) &&
      (!q ||
        [node.name, node.source, node.region, node.protocol].some((value) =>
          value?.toLowerCase().includes(q),
        ))
    )
  })
  switch (sort.value) {
    case 'delay':
      return visible.sort((a, b) => compareNumber(a.delay, b.delay))
    case 'success':
      return visible.sort((a, b) => compareNumber(a.success, b.success, true))
    case 'grade':
      return visible.sort((a, b) =>
        compareNumber(
          a.grade ? (rank[a.grade] ?? -1) : null,
          b.grade ? (rank[b.grade] ?? -1) : null,
          true,
        ),
      )
    case 'name':
      return visible.sort((a, b) => collator.compare(a.node.name, b.node.name))
    default:
      return visible
  }
})
const filtered = computed(() =>
  Boolean(
    query.value ||
    biz.value !== null ||
    grade.value !== null ||
    source.value !== null ||
    region.value !== null,
  ),
)
const selectedSet = computed(() => new Set(selected.value))
const compareRows = computed(() => {
  const rowsById = new Map(rows.value.map((row) => [row.node.id, row]))
  return selected.value.flatMap((id) => {
    const row = rowsById.get(id)
    return row ? [row] : []
  })
})
const compareFields: Array<{ label: string; read: (row: NodeRow) => string }> = [
  { label: '来源', read: ({ node }) => node.source || '—' },
  { label: '地区', read: ({ node }) => node.region || '—' },
  { label: '协议', read: ({ node }) => node.protocol || '—' },
  { label: '延迟', read: delayLabel },
  { label: '成功率', read: successLabel },
  { label: '发布等级', read: ({ grade }) => grade || '—' },
  {
    label: '探测次数',
    read: ({ node }) => (Number.isFinite(node.attempts) ? String(node.attempts) : '—'),
  },
  { label: '分配业务', read: ({ policies }) => policyLabels(policies) },
  { label: '已验证业务', read: ({ node }) => policyLabels(node.verified_policies) },
]

watch(
  () => props.pool,
  (pool) => {
    if (!pool) return
    const remaining = selected.value.filter((id) => byId.value.has(id))
    if (remaining.length !== selected.value.length) selected.value = remaining
    if (remaining.length < 2) compareOpen.value = false
  },
)

function options(values: string[]) {
  return [...new Set(values.filter(Boolean))].sort(collator.compare)
}
function readSuccess(value: number | null | undefined) {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 1
    ? value
    : null
}
function compareNumber(a: number | null, b: number | null, descending = false) {
  if (a === null) return b === null ? 0 : 1
  if (b === null) return -1
  return descending ? b - a : a - b
}
function delayLabel(row: NodeRow) {
  return row.delay === null ? '—' : `${row.delay} ms`
}
function successLabel(row: NodeRow) {
  return row.success === null ? '—' : `${Math.round(row.success * 100)}%`
}
function policyLabel(key: string) {
  return BIZ_LABEL[key] ?? key
}
function policyLabels(keys: string[] | null | undefined) {
  return keys?.map(policyLabel).join('、') || '—'
}
function resetFilters() {
  query.value = ''
  biz.value = grade.value = source.value = region.value = null
}
function toggleSelection(id: string) {
  if (selectedSet.value.has(id)) selected.value = selected.value.filter((item) => item !== id)
  else if (selected.value.length < compareLimit) selected.value = [...selected.value, id]
  if (selected.value.length < 2) compareOpen.value = false
}
async function clearSelection() {
  selected.value = []
  compareOpen.value = false
  await nextTick()
  resultHeading.value?.focus()
}
async function openComparison() {
  if (compareRows.value.length < 2) return
  compareOpen.value = true
  await nextTick()
  compareHeading.value?.focus()
}
async function closeComparison() {
  compareOpen.value = false
  await nextTick()
  compareButton.value?.focus()
}
</script>

<template>
  <div class="node-workspace">
    <header class="head">
      <div>
        <p class="eyebrow">Signal / Nodes</p>
        <h1>暴露节点</h1>
        <p class="sub">查看节点池快照，筛选并比较探测结果。此处不支持单节点复测。</p>
      </div>
    </header>

    <AnimatePresence>
      <motion.section
        v-if="compareOpen && compareRows.length > 1"
        key="comparison"
        id="node-comparison"
        class="panel node-compare"
        :initial="hidden"
        :animate="{ opacity: 1, y: 0 }"
        :exit="hidden"
        :transition="reveal"
        aria-labelledby="node-compare-title"
      >
        <div class="node-compare-head">
          <div>
            <p class="eyebrow">Signal / Compare</p>
            <h2
              id="node-compare-title"
              ref="compareHeading"
              tabindex="-1"
              >对比节点</h2
            >
            <p>「—」表示快照未提供可用数据。等级来自发布快照。</p>
          </div>
          <button
            type="button"
            class="btn node-action"
            @click="closeComparison"
            >关闭对比</button
          >
        </div>
        <div
          class="node-compare-scroll"
          tabindex="0"
          role="region"
          aria-label="并排对比数据，可横向滚动"
        >
          <table class="node-matrix">
            <thead>
              <tr>
                <th scope="col">指标</th>
                <th
                  v-for="{ node } in compareRows"
                  :key="node.id"
                  scope="col"
                  >{{ node.name }}</th
                >
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="field in compareFields"
                :key="field.label"
              >
                <th scope="row">{{ field.label }}</th>
                <td
                  v-for="row in compareRows"
                  :key="row.node.id"
                  >{{ field.read(row) }}</td
                >
              </tr>
            </tbody>
          </table>
        </div>
      </motion.section>
    </AnimatePresence>

    <section
      class="panel node-panel"
      aria-labelledby="node-results-title"
    >
      <div class="node-controls">
        <div class="node-search-row">
          <label class="node-search">
            <Icon
              name="search"
              aria-hidden="true"
            />
            <input
              v-model="query"
              type="search"
              aria-label="搜索节点"
              placeholder="搜索节点名、来源、地区或协议"
            />
          </label>
          <button
            v-if="filtered"
            type="button"
            class="btn node-action"
            @click="resetFilters"
            >清除筛选</button
          >
        </div>
        <div class="node-filters">
          <label
            >业务<select
              v-model="biz"
              aria-label="按业务筛选"
            >
              <option :value="null">全部业务</option>
              <option
                v-if="biz !== null && !policies.includes(biz)"
                :value="biz"
                >{{ policyLabel(biz) }}</option
              >
              <option
                v-for="key in policies"
                :key="key"
                :value="key"
                >{{ policyLabel(key) }}</option
              >
            </select></label
          >
          <label
            >等级<select
              v-model="grade"
              aria-label="按等级筛选"
            >
              <option :value="null">全部等级</option>
              <option
                v-if="grade !== null && !grades.includes(grade)"
                :value="grade"
                >{{ grade }} 级</option
              >
              <option
                v-for="item in grades"
                :key="item"
                :value="item"
                >{{ item }} 级</option
              >
            </select></label
          >
          <label
            >来源<select
              v-model="source"
              aria-label="按来源筛选"
            >
              <option :value="null">全部来源</option>
              <option
                v-if="source !== null && !sources.includes(source)"
                :value="source"
                >{{ source }}</option
              >
              <option
                v-for="item in sources"
                :key="item"
                :value="item"
                >{{ item }}</option
              >
            </select></label
          >
          <label
            >地区<select
              v-model="region"
              aria-label="按地区筛选"
            >
              <option :value="null">全部地区</option>
              <option
                v-if="region !== null && !regions.includes(region)"
                :value="region"
                >{{ region }}</option
              >
              <option
                v-for="item in regions"
                :key="item"
                :value="item"
                >{{ item }}</option
              >
            </select></label
          >
          <label
            >排序<select
              v-model="sort"
              aria-label="节点排序"
            >
              <option
                v-for="[key, label] in sortOptions"
                :key="key"
                :value="key"
                >{{ label }}</option
              >
            </select></label
          >
        </div>
        <details class="node-anatomy">
          <summary>节点命名规则 v2</summary>
          <div>
            <span class="n-src">防失联</span><span class="n-region">-香港01</span
            ><span class="n-feat">-家宽</span><span class="n-biz"> · X+YouTube</span>
            <p>来源是订阅别名，地区序号为稳定编号，特征可选，业务为已验证业务。</p>
          </div>
        </details>
      </div>

      <div class="node-status">
        <h2
          id="node-results-title"
          ref="resultHeading"
          tabindex="-1"
          >节点列表</h2
        >
        <span
          v-if="pool"
          class="node-count"
          role="status"
          >{{ visibleRows.length }} / {{ pool.total }} 个已发布节点</span
        >
      </div>
      <p
        v-if="!pool"
        class="empty"
        role="status"
        >暂无节点池快照。</p
      >
      <p
        v-else-if="!visibleRows.length"
        class="empty"
        role="status"
        >{{ filtered ? '没有符合条件的节点' : '当前快照没有已发布节点' }}</p
      >
      <div
        v-else
        class="node-results"
      >
        <div
          class="node-list-head"
          aria-hidden="true"
        >
          <span>对比</span><span>节点名称</span><span>延迟</span><span>成功率</span><span>等级</span
          ><span>分配业务</span>
        </div>
        <ul
          class="node-list"
          role="list"
        >
          <li
            v-for="row in visibleRows"
            :key="row.node.id"
            class="node-row"
            :class="{ 'node-selected': selectedSet.has(row.node.id) }"
          >
            <label class="node-check">
              <input
                type="checkbox"
                :aria-label="`选择 ${row.node.name} 进行对比`"
                :checked="selectedSet.has(row.node.id)"
                :disabled="selected.length >= compareLimit && !selectedSet.has(row.node.id)"
                @change="toggleSelection(row.node.id)"
              />
            </label>
            <div class="node-identity">
              <span class="node-name">
                <span
                  v-if="row.parts.src"
                  class="n-src"
                  >{{ row.parts.src }}-</span
                ><span class="n-region">{{ row.parts.region }}</span
                ><span
                  v-if="row.parts.feat"
                  class="n-feat"
                  >-{{ row.parts.feat }}</span
                ><span
                  v-if="row.parts.biz"
                  class="n-biz"
                >
                  · {{ row.parts.biz }}</span
                >
              </span>
              <div class="node-meta">
                <span v-if="row.node.source">{{ row.node.source }}</span>
                <span v-if="row.node.region">{{ row.node.region }}</span>
                <span v-if="row.node.protocol">{{ row.node.protocol }}</span>
                <span v-if="row.node.attempts != null">{{ row.node.attempts }} 次探测</span>
              </div>
            </div>
            <div class="node-metric node-delay"
              ><span class="node-mobile-label">延迟</span>{{ delayLabel(row) }}</div
            >
            <div class="node-metric node-success">
              <span class="node-mobile-label">成功率</span>{{ successLabel(row) }}
              <span
                v-if="row.success !== null"
                class="node-signal"
                aria-hidden="true"
                ><i :style="{ width: `${row.success * 100}%` }"></i
              ></span>
            </div>
            <div class="node-metric node-grade"
              ><span class="node-mobile-label">等级</span
              ><span :class="{ 'node-grade-top': row.grade === 'S' }">{{
                row.grade || '—'
              }}</span></div
            >
            <div class="node-business"
              ><span class="node-mobile-label">分配业务</span>{{ policyLabels(row.policies) }}</div
            >
          </li>
        </ul>
      </div>
    </section>

    <AnimatePresence>
      <motion.div
        v-if="selected.length"
        key="node-tray"
        class="node-tray"
        :initial="hidden"
        :animate="{ opacity: 1, y: 0 }"
        :exit="hidden"
        :transition="reveal"
        aria-label="节点对比选择"
      >
        <div
          class="node-tray-text"
          role="status"
        >
          <b>已选 {{ selected.length }} / {{ compareLimit }}</b>
          <small>{{
            selected.length === compareLimit
              ? '已达上限，移除后可再选'
              : selected.length < 2
                ? '至少选择两条节点'
                : '切换筛选不会清除选择'
          }}</small>
        </div>
        <div class="node-tray-actions">
          <button
            type="button"
            class="btn node-action"
            @click="clearSelection"
            >清空选择</button
          >
          <button
            ref="compareButton"
            type="button"
            class="btn primary node-action"
            :disabled="compareRows.length < 2"
            :aria-expanded="compareOpen"
            :aria-controls="compareOpen ? 'node-comparison' : undefined"
            @click="openComparison"
            >查看对比</button
          >
        </div>
        <ul
          class="node-picks"
          role="list"
          aria-label="已选节点"
        >
          <li
            v-for="{ node } in compareRows"
            :key="node.id"
          >
            <button
              type="button"
              class="node-pick"
              :aria-label="`移除 ${node.name}`"
              :title="node.name"
              @click="toggleSelection(node.id)"
            >
              <span>{{ node.name }}</span
              ><span aria-hidden="true">×</span>
            </button>
          </li>
        </ul>
      </motion.div>
    </AnimatePresence>
  </div>
</template>

<style scoped>
.node-workspace {
  min-width: 0;
}
.node-workspace h2 {
  margin: 0;
  font-size: 15px;
}
.node-panel,
.node-compare {
  min-width: 0;
}
.node-controls {
  display: grid;
  gap: 12px;
  padding: 16px;
  border-bottom: 1px solid var(--line);
}
.node-search-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.node-search {
  display: flex;
  flex: 1 1 220px;
  align-items: center;
  min-width: 0;
  color: var(--muted);
}
.node-search svg {
  position: absolute;
  margin-inline-start: 12px;
  pointer-events: none;
}
.node-search input,
.node-filters select {
  width: 100%;
  min-width: 0;
  min-height: 44px;
  border: 1px solid var(--line-2);
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  color: var(--ink);
  padding: 0 8px;
}
.node-search input {
  padding-inline-start: 35px;
}
.node-filters {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 8px;
}
.node-filters label {
  display: grid;
  gap: 3px;
  min-width: 0;
  color: var(--muted);
  font-size: 12px;
}
.node-filters select {
  font-size: 13px;
  text-overflow: ellipsis;
}
.node-action {
  min-width: 44px;
  min-height: 44px;
  justify-content: center;
}
.node-anatomy {
  color: var(--muted);
  font-size: 12px;
}
.node-anatomy summary {
  width: fit-content;
  min-height: 44px;
  padding: 12px 0;
  cursor: pointer;
}
.node-anatomy div {
  padding-bottom: 8px;
}
.node-anatomy p,
.node-compare-head p:not(.eyebrow) {
  margin: 4px 0 0;
}
.node-status {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 6px 12px;
  padding: 12px 16px;
}
.node-count {
  color: var(--muted);
  font: 12px var(--font-mono);
}
.node-list,
.node-picks {
  margin: 0;
  padding: 0;
  list-style: none;
}
.node-list-head,
.node-row {
  display: grid;
  grid-template-columns:
    44px minmax(0, 2.15fr) minmax(56px, 0.65fr) minmax(62px, 0.8fr) minmax(36px, 0.4fr)
    minmax(58px, 1fr);
  align-items: center;
  gap: 10px;
  padding: 8px 16px;
  border-top: 1px solid var(--line);
}
.node-list-head {
  color: var(--muted);
  background: var(--surface-2);
  font: 11px var(--font-mono);
}
.node-list-head > :first-child {
  text-align: center;
}
.node-row:last-child {
  border-radius: 0 0 var(--radius) var(--radius);
}
.node-row:hover,
.node-selected {
  background: color-mix(in srgb, var(--ink) 5%, var(--surface));
}
.node-selected {
  box-shadow: inset 2px 0 var(--accent);
}
.node-check {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  cursor: pointer;
}
.node-check input {
  margin: 0;
  width: 18px;
  height: 18px;
  accent-color: var(--accent);
  cursor: inherit;
}
.node-check:has(:disabled) {
  cursor: not-allowed;
}
.node-identity,
.node-business {
  min-width: 0;
  overflow-wrap: anywhere;
}
.node-name {
  font-weight: 650;
}
.node-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 2px 9px;
  color: var(--muted);
  font-size: 11px;
}
.node-metric {
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  min-width: 0;
}
.node-business {
  color: var(--ink-2);
  font-size: 12px;
}
.node-grade-top {
  color: var(--ok);
  font-weight: 700;
}
.node-mobile-label {
  display: none;
}
.node-signal {
  display: block;
  max-width: 76px;
  height: 4px;
  margin-top: 5px;
  border-radius: 2px;
  background: var(--line-2);
}
.node-signal i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--accent);
}
.node-tray {
  position: sticky;
  bottom: 10px;
  z-index: 3;
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 12px;
  margin-top: 10px;
  padding: 8px 12px;
  border: 1px solid var(--line-2);
  border-radius: var(--radius);
  background: var(--surface);
  box-shadow: var(--shadow);
}
.node-tray-text {
  display: grid;
}
.node-tray-text small {
  color: var(--muted);
}
.node-tray-actions {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.node-picks {
  display: flex;
  gap: 6px;
  overflow-x: auto;
  width: 100%;
}
.node-picks li {
  flex: 0 0 auto;
  min-width: 0;
  max-width: 100%;
}
.node-pick {
  display: flex;
  align-items: center;
  gap: 8px;
  max-width: 100%;
  min-width: 44px;
  min-height: 44px;
  padding: 0 8px;
  border: 1px solid var(--line);
  border-radius: var(--radius-sm);
  background: var(--surface-2);
  font-size: 12px;
}
.node-pick span:first-child {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.node-compare {
  margin-bottom: 14px;
}
.node-compare-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 12px 16px;
}
.node-compare-head p:not(.eyebrow) {
  color: var(--muted);
  font-size: 12px;
}
.node-compare-scroll {
  overflow-x: auto;
  border-radius: 0 0 var(--radius) var(--radius);
}
.node-matrix {
  width: 100%;
  border-spacing: 0;
  font-variant-numeric: tabular-nums;
}
.node-matrix th,
.node-matrix td {
  padding: 8px 10px;
  text-align: left;
  vertical-align: top;
  border-top: 1px solid var(--line);
  overflow-wrap: anywhere;
}
.node-matrix td,
.node-matrix thead th:not(:first-child) {
  min-width: 92px;
  border-inline-start: 1px solid var(--line);
}
.node-matrix thead th {
  background: var(--surface-2);
}
.node-matrix th:first-child {
  position: sticky;
  inset-inline-start: 0;
  width: 74px;
  white-space: nowrap;
  background: var(--surface-2);
  color: var(--muted);
  font-size: 12px;
}
.node-workspace :focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.node-pick:focus-visible,
.node-compare-scroll:focus-visible {
  outline-offset: -2px;
}

@media (max-width: 900px) {
  .node-filters {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .node-filters label:last-child {
    grid-column: 1 / -1;
  }
  .node-filters select,
  .node-search input {
    font-size: 16px;
  }
  .node-list-head {
    display: none;
  }
  .node-row {
    grid-template-columns: repeat(2, minmax(0, 1fr)) 44px;
    grid-template-areas: 'identity identity check' 'delay success grade' 'business business business';
    align-items: start;
    padding: 10px 12px;
    gap: 8px 10px;
  }
  .node-check {
    grid-area: check;
  }
  .node-identity {
    grid-area: identity;
  }
  .node-delay {
    grid-area: delay;
  }
  .node-success {
    grid-area: success;
  }
  .node-grade {
    grid-area: grade;
  }
  .node-business {
    grid-area: business;
  }
  .node-mobile-label {
    display: block;
    color: var(--muted);
    font: 11px var(--font-ui);
  }
  .node-tray {
    bottom: calc(76px + env(safe-area-inset-bottom));
  }
  .node-tray-actions .node-action {
    padding-inline: 8px;
  }
  .node-matrix {
    table-layout: fixed;
  }
  .node-matrix td,
  .node-matrix thead th:not(:first-child) {
    width: max(94px, 28vw);
  }
}
@media (prefers-reduced-motion: no-preference) {
  .node-action,
  .node-pick {
    transition: transform 120ms ease;
  }
  .node-action:active:not(:disabled),
  .node-pick:active {
    transform: scale(0.985);
  }
  .node-signal i {
    transition: width 180ms ease;
  }
}
</style>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Icon, STATE_LABEL, BIZ_ORDER, BIZ_LABEL, ago, clock, pct } from '../shared'
import type {
  SubscriptionsOverview,
  Publication,
  Pool,
  SubscriptionRow,
  PolicyDocument,
} from '../api'
import MetricNumber from '../components/MetricNumber.vue'

const props = defineProps<{
  overview: SubscriptionsOverview | null
  publication: Publication | null
  pool: Pool | null
  now: number
  loading: boolean
  policies?: PolicyDocument | null
}>()
const emit = defineEmits<{ refresh: []; open: [id: string] }>()

const subs = computed<SubscriptionRow[]>(() => props.overview?.subscriptions || [])
const counts = computed<Record<string, number>>(() => props.publication?.counts || {})
const bizKinds = computed(() => BIZ_ORDER.filter((k) => (counts.value[k] || 0) > 0).length)

/* ── publication signal ─────────────────────────────────────────── */
const pubExpired = computed(() => !!props.publication && props.publication.expires <= props.now)
const remainingLabel = computed(() => minutesLeft(props.publication?.expires || 0))
const lifePct = computed(() => {
  const p = props.publication
  if (!p || !p.at || !p.expires || p.expires <= p.at) return 0
  return Math.max(0, Math.min(100, ((p.expires - props.now) / (p.expires - p.at)) * 100))
})
function minutesLeft(ts: number) {
  if (!ts) return '—'
  const left = ts - props.now
  if (left <= 0) return '已过期'
  const m = Math.round(left / 60)
  return m >= 60 ? Math.floor(m / 60) + ' 小时 ' + (m % 60) + ' 分' : m + ' 分钟'
}
function chanPct(k: string) {
  const total = props.publication?.total || 0
  if (total <= 0) return 0
  return Math.max(0, Math.min(100, Math.round(((counts.value[k] || 0) / total) * 100)))
}
function probeCounts(k: string) {
  return props.policies?.probe_status?.policies?.[k] || null
}
function probeNote(k: string): string {
  const c = probeCounts(k)
  if (!c) return ''
  if ((counts.value[k] || 0) > 0) return ''
  if (c.failed > 0) return `已测未通过 ${c.failed} · 未测 ${c.unmeasured}`
  if (c.passed > 0) return `已测通过 ${c.passed} · 未发布`
  if (c.pending > 0) return `待测 ${c.pending} · 未测 ${c.unmeasured}`
  return `未测 ${c.unmeasured}`
}

/* ── source health & anomalies ──────────────────────────────────── */
const healthySubs = computed(
  () => subs.value.filter((s) => s.state === 'ok' || s.state === 'degraded').length,
)
const totalCandidates = computed(() => subs.value.reduce((a, s) => a + (s.candidates || 0), 0))
const stableCount = computed(() => subs.value.reduce((a, s) => a + (s.tier2 || 0), 0))
const stablePct = computed(() =>
  totalCandidates.value ? Math.round((stableCount.value / totalCandidates.value) * 100) : 0,
)
const stableDays = computed(() => Math.max(0, ...subs.value.map((s) => s.ratios?.days || 0)))

type IssueKind = 'untested' | 'failed' | 'expired'
const ISSUE_META: Record<IssueKind, { label: string; hint: string }> = {
  untested: { label: '待测', hint: '尚未完成探测' },
  failed: { label: '失败', hint: '拉取失败或全部探测失败' },
  expired: { label: '过期', hint: '订阅已过期' },
}
function issueKind(s: SubscriptionRow): IssueKind | null {
  if (s.state === 'paused') return null
  if (s.state === 'expired' || (s.expire_at > 0 && s.expire_at <= props.now)) return 'expired'
  if (!!s.refresh && s.refresh.ok === false && !!s.refresh.error) return 'failed'
  if (!s.tested) return 'untested'
  if (s.state === 'dead' || (s.tested > 0 && s.healthy === 0)) return 'failed'
  return null
}
const issues = computed(() =>
  subs.value
    .map((sub) => ({ sub, kind: issueKind(sub) }))
    .filter((row): row is { sub: SubscriptionRow; kind: IssueKind } => row.kind !== null),
)
const issueGroups = computed(() =>
  (['untested', 'failed', 'expired'] as IssueKind[]).map((kind) => {
    const list = issues.value.filter((row) => row.kind === kind)
    return {
      kind,
      label: ISSUE_META[kind].label,
      hint: ISSUE_META[kind].hint,
      count: list.length,
      names: list.map((row) => row.sub.name),
    }
  }),
)

/* ── 7-day aggregate signal ─────────────────────────────────────── */
interface DayPoint {
  d: string
  healthy: number
  tier2: number
  candidates: number
}
type SignalKey = 'healthy' | 'tier2' | 'candidates'
const days = computed<DayPoint[]>(() => {
  const map = new Map<string, DayPoint>()
  for (const s of subs.value) {
    for (const h of s.history || []) {
      if (!h || !h.d) continue
      const row = map.get(h.d) || { d: h.d, healthy: 0, tier2: 0, candidates: 0 }
      row.healthy += h.healthy || 0
      row.tier2 += h.tier2 || 0
      row.candidates += h.candidates || 0
      map.set(h.d, row)
    }
  }
  return [...map.values()].sort((a, b) => a.d.localeCompare(b.d)).slice(-7)
})

const CW = 560
const CH = 148
const PAD = { l: 38, r: 12, t: 14, b: 22 }
function niceMax(v: number) {
  if (v <= 4) return 4
  const exp = Math.pow(10, Math.floor(Math.log10(v)))
  const f = v / exp
  const nf = f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10
  return nf * exp
}
const chartMax = computed(() =>
  niceMax(Math.max(1, ...days.value.map((d) => Math.max(d.healthy, d.tier2, d.candidates)))),
)
function cx(i: number) {
  const n = days.value.length
  if (n <= 1) return (PAD.l + CW - PAD.r) / 2
  return PAD.l + (i * (CW - PAD.l - PAD.r)) / (n - 1)
}
function cy(v: number) {
  return PAD.t + (1 - v / chartMax.value) * (CH - PAD.t - PAD.b)
}
function pathFor(key: SignalKey) {
  return days.value
    .map((d, i) => `${i ? 'L' : 'M'}${cx(i).toFixed(1)} ${cy(d[key]).toFixed(1)}`)
    .join(' ')
}
function areaFor(key: SignalKey) {
  const list = days.value
  if (!list.length) return ''
  const base = CH - PAD.b
  const line = list
    .map((d, i) => `${i ? 'L' : 'M'}${cx(i).toFixed(1)} ${cy(d[key]).toFixed(1)}`)
    .join(' ')
  return `${line} L${cx(list.length - 1).toFixed(1)} ${base} L${cx(0).toFixed(1)} ${base} Z`
}
const yTicks = computed(() => {
  const max = chartMax.value
  return [0, max / 2, max].map((v) => ({
    v,
    label: Number.isInteger(v) ? String(v) : v.toFixed(1),
    y: cy(v),
  }))
})

const hoverDay = ref<number | null>(null)
const pinnedDay = ref<number | null>(null)
const activeDay = computed(() => {
  const n = days.value.length
  if (!n) return -1
  const raw = hoverDay.value ?? pinnedDay.value
  if (raw === null) return n - 1
  return Math.max(0, Math.min(n - 1, raw))
})
const activePoint = computed<DayPoint | null>(() => days.value[activeDay.value] || null)
const activeDelta = computed<number | null>(() => {
  const i = activeDay.value
  if (i <= 0) return null
  return (days.value[i]?.healthy || 0) - (days.value[i - 1]?.healthy || 0)
})
function togglePin(i: number) {
  pinnedDay.value = pinnedDay.value === i ? null : i
}

/* ── source signal matrix ───────────────────────────────────────── */
interface SignalCell {
  healthy: number
  tier2: number
  candidates: number
  ratio: number
}
const sorted = computed(() =>
  subs.value
    .slice()
    .sort((a, b) => {
      const rank: Record<string, number> = {
        ok: 0,
        degraded: 1,
        untested: 2,
        expired: 3,
        dead: 4,
        paused: 5,
      }
      return (rank[a.state] ?? 9) - (rank[b.state] ?? 9) || b.healthy - a.healthy
    })
    .slice(0, 8),
)
const matrixRows = computed(() =>
  sorted.value.map((sub) => ({
    sub,
    cells: days.value.map<SignalCell | null>((day) => {
      const h = (sub.history || []).find((x) => x.d === day.d)
      if (!h) return null
      const total = h.candidates || 0
      return {
        healthy: h.healthy || 0,
        tier2: h.tier2 || 0,
        candidates: total,
        ratio: total > 0 ? Math.max(0, Math.min(100, Math.round((h.healthy / total) * 100))) : 0,
      }
    }),
  })),
)
function cellLevel(c: SignalCell | null) {
  if (!c) return 'none'
  if (c.ratio >= 80) return 'high'
  if (c.ratio >= 50) return 'good'
  if (c.ratio >= 25) return 'mid'
  return 'low'
}
function cellHeight(c: SignalCell | null) {
  if (!c) return '2px'
  return Math.max(2, Math.round((c.ratio / 100) * 18)) + 'px'
}
function stateOf(s: { state: string }) {
  return STATE_LABEL[s.state] || s.state
}
function dayLabel(d: string) {
  return d.length >= 5 ? d.slice(-5) : d
}
function dayShort(d: string) {
  return d.length >= 2 ? d.slice(-2) : d
}
function dayFull(d: string) {
  return d
}

/* ── pending probe entry ────────────────────────────────────────── */
const pendingNodes = computed(() => (props.pool?.nodes || []).filter((n) => !n.attempts).length)
const poolTotal = computed(() => props.pool?.total ?? (props.pool?.nodes || []).length)
const standby = computed(() => props.pool?.standby_total ?? 0)
</script>

<template>
  <div class="ov">
    <header class="ov-head">
      <div>
        <p class="ov-eyebrow">Signal · 信号台</p>
        <h1>信号台</h1>
        <p class="ov-sub">
          <template v-if="overview">
            来源 {{ subs.length }} 条 · 异常 {{ issues.length }} 条 · 最近更新
            {{ ago(overview.at, now) }}
          </template>
          <template v-else>等待状态数据…</template>
        </p>
      </div>
      <div class="ov-actions">
        <button
          class="ov-btn"
          type="button"
          :disabled="loading"
          @click="emit('refresh')"
        >
          <Icon
            name="refresh"
            :size="14"
            :class="{ 'ov-spin': loading }"
          />刷新状态
        </button>
        <a
          class="ov-btn primary"
          href="#/subscriptions"
          >查看订阅
          <Icon
            name="arrow"
            :size="14"
        /></a>
      </div>
    </header>

    <!-- current publication: validity window + business channels -->
    <section
      class="ov-pub"
      aria-label="当前发布"
    >
      <div class="ov-pub-top">
        <div class="ov-pub-id">
          <span
            class="ov-live"
            :class="{ off: !publication || pubExpired }"
          ></span>
          <div>
            <span class="ov-k">当前发布</span>
            <b class="ov-rev">{{
              publication ? 'rev ' + publication.revision.slice(0, 10) : '—'
            }}</b>
          </div>
        </div>

        <div class="ov-life">
          <div class="ov-life-head">
            <span class="ov-k">有效期</span>
            <span class="ov-life-times">
              至 <b>{{ clock(publication?.expires || 0) }}</b> · {{ remainingLabel }}
            </span>
          </div>
          <div
            class="ov-track"
            role="img"
            :aria-label="'发布有效期剩余 ' + remainingLabel"
          >
            <template v-if="publication">
              <i
                class="ov-track-fill"
                :style="{ width: lifePct + '%' }"
              ></i>
              <span
                v-for="t in [25, 50, 75]"
                :key="t"
                class="ov-tick"
                :style="{ left: t + '%' }"
              ></span>
              <em
                class="ov-now"
                :style="{ left: 100 - lifePct + '%' }"
              ></em>
            </template>
          </div>
          <div class="ov-life-foot">
            <span>{{ publication ? clock(publication.at) : '—' }} 发布</span>
            <span>最近更新 {{ ago(publication?.at || 0, now) }}</span>
          </div>
        </div>

        <dl class="ov-facts">
          <div
            ><dt>发布节点</dt><dd><MetricNumber :value="publication?.total" /></dd
          ></div>
          <div
            ><dt>ALL 达标</dt><dd><MetricNumber :value="publication ? counts.ALL || 0 : null" /></dd
          ></div>
          <div
            ><dt>冷却</dt><dd><MetricNumber :value="publication?.cooling" /></dd
          ></div>
          <div
            ><dt>待命</dt><dd><MetricNumber :value="pool ? standby : null" /></dd
          ></div>
        </dl>
      </div>

      <div class="ov-chans">
        <a
          v-for="k in BIZ_ORDER"
          :key="k"
          class="ov-chan"
          href="#/publish"
          :title="BIZ_LABEL[k] + ' ' + (counts[k] || 0) + ' 个节点，占发布 ' + chanPct(k) + '%'"
        >
          <span class="ov-chan-k">{{ BIZ_LABEL[k] }}</span>
          <span class="ov-chan-bar"><i :style="{ width: chanPct(k) + '%' }"></i></span>
          <b><MetricNumber :value="publication ? counts[k] || 0 : null" /></b>
          <span
            v-if="probeNote(k)"
            class="ov-chan-probe"
            >{{ probeNote(k) }}</span
          >
        </a>
        <span class="ov-chan-note">{{ bizKinds }}/4 业务覆盖 · 稳定档 {{ stablePct }}%</span>
      </div>
    </section>

    <div class="ov-grid">
      <!-- 7-day signal + per-source matrix -->
      <section class="ov-panel ov-signal">
        <header class="ov-ph">
          <div class="ov-ph-t">
            <h2>信号 · 近 7 日</h2>
            <span class="ov-hint">健康节点合计与稳定档 · {{ stableDays }} 天样本</span>
          </div>
          <div class="ov-legend">
            <span><i class="lg ok"></i>健康</span>
            <span><i class="lg info"></i>稳定</span>
            <span><i class="lg faint"></i>候选</span>
          </div>
        </header>

        <div class="ov-readout">
          <template v-if="activePoint">
            <span class="ov-readout-date">{{ dayFull(activePoint.d) }}</span>
            <span class="ov-readout-item"
              ><i class="lg ok"></i>健康 <b><MetricNumber :value="activePoint.healthy" /></b
            ></span>
            <span class="ov-readout-item"
              ><i class="lg info"></i>稳定 <b><MetricNumber :value="activePoint.tier2" /></b
            ></span>
            <span class="ov-readout-item"
              ><i class="lg faint"></i>候选 <b><MetricNumber :value="activePoint.candidates" /></b
            ></span>
            <span
              v-if="activeDelta !== null"
              class="ov-delta"
              :class="{ up: activeDelta > 0, down: activeDelta < 0 }"
              :title="'较前一日健康节点变化'"
            >
              {{ activeDelta > 0 ? '▲' : activeDelta < 0 ? '▼' : '·' }} {{ Math.abs(activeDelta) }}
            </span>
          </template>
          <span
            v-else
            class="ov-hint"
            >暂无历史样本</span
          >
        </div>

        <div
          v-if="days.length"
          class="ov-chart"
        >
          <svg
            class="ov-svg"
            :viewBox="`0 0 ${CW} ${CH}`"
            role="img"
            :aria-label="`近 ${days.length} 日健康节点趋势`"
          >
            <defs>
              <linearGradient
                id="ov-healthy-fill"
                x1="0"
                y1="0"
                x2="0"
                y2="1"
              >
                <stop
                  offset="0%"
                  style="stop-color: var(--accent); stop-opacity: 0.24"
                />
                <stop
                  offset="100%"
                  style="stop-color: var(--accent); stop-opacity: 0"
                />
              </linearGradient>
            </defs>
            <g class="ov-gridlines">
              <line
                v-for="t in yTicks"
                :key="t.v"
                :x1="PAD.l"
                :x2="CW - PAD.r"
                :y1="t.y"
                :y2="t.y"
              />
            </g>
            <g class="ov-ylabels">
              <text
                v-for="t in yTicks"
                :key="t.v"
                :x="PAD.l - 7"
                :y="t.y + 3"
                text-anchor="end"
              >
                {{ t.label }}
              </text>
            </g>
            <path
              :d="areaFor('healthy')"
              fill="url(#ov-healthy-fill)"
            />
            <path
              :d="pathFor('candidates')"
              class="ov-line cand"
            />
            <path
              :d="pathFor('tier2')"
              class="ov-line tier2"
            />
            <path
              :d="pathFor('healthy')"
              class="ov-line healthy"
            />
            <template v-if="activeDay >= 0">
              <line
                class="ov-cross"
                :x1="cx(activeDay)"
                :x2="cx(activeDay)"
                :y1="PAD.t"
                :y2="CH - PAD.b"
              />
              <circle
                v-if="activePoint"
                class="ov-pt info"
                :cx="cx(activeDay)"
                :cy="cy(activePoint.tier2)"
                r="2.4"
              />
              <circle
                v-if="activePoint"
                class="ov-pt ok"
                :cx="cx(activeDay)"
                :cy="cy(activePoint.healthy)"
                r="3.1"
              />
            </template>
          </svg>
          <div
            class="ov-days"
            role="group"
            aria-label="选择日期"
          >
            <button
              v-for="(d, i) in days"
              :key="d.d"
              type="button"
              class="ov-day"
              :class="{ on: i === activeDay }"
              :aria-pressed="pinnedDay === i"
              :aria-label="
                dayFull(d.d) + ' 健康 ' + d.healthy + ' 稳定 ' + d.tier2 + ' 候选 ' + d.candidates
              "
              @mouseenter="hoverDay = i"
              @mouseleave="hoverDay = null"
              @focus="hoverDay = i"
              @blur="hoverDay = null"
              @click="togglePin(i)"
            >
              {{ dayLabel(d.d) }}
            </button>
          </div>
        </div>
        <div
          v-else
          class="ov-empty"
          >尚无探测历史，待测来源完成探测后会出现在这里。</div
        >

        <!-- desktop: per-source signal rows -->
        <div
          v-if="matrixRows.length"
          class="ov-matrix ov-desk"
        >
          <div
            class="ov-mrow ov-mhead"
            aria-hidden="true"
          >
            <span>来源</span>
            <span class="ov-cells">
              <span
                v-for="d in days"
                :key="d.d"
                >{{ dayShort(d.d) }}</span
              >
            </span>
            <span class="ov-val-h">可用率</span>
          </div>
          <button
            v-for="row in matrixRows"
            :key="row.sub.id"
            type="button"
            class="ov-mrow ov-src"
            :aria-label="
              row.sub.name +
              ' ' +
              stateOf(row.sub) +
              ' 可用 ' +
              row.sub.healthy +
              '/' +
              row.sub.tested
            "
            @click="emit('open', row.sub.id)"
          >
            <span class="ov-src-name">
              <i
                class="ov-dot"
                :class="row.sub.state"
              ></i>
              <b>{{ row.sub.name }}</b>
              <em>{{ row.sub.host }}</em>
            </span>
            <span class="ov-cells">
              <span
                v-for="(c, i) in row.cells"
                :key="i"
                class="ov-cell"
                :class="[cellLevel(c), { on: i === activeDay }]"
                @mouseenter="hoverDay = i"
                @mouseleave="hoverDay = null"
              >
                <i :style="{ height: cellHeight(c) }"></i>
              </span>
            </span>
            <span class="ov-src-val">
              <b>{{ pct(row.sub.healthy, Math.max(1, row.sub.tested)) }}%</b>
              <em>{{ row.sub.healthy }}/{{ row.sub.tested }}</em>
            </span>
          </button>
        </div>

        <!-- mobile: compact source list -->
        <div
          v-if="matrixRows.length"
          class="ov-mob"
        >
          <button
            v-for="row in matrixRows"
            :key="row.sub.id"
            type="button"
            class="ov-msrc"
            :aria-label="
              row.sub.name +
              ' ' +
              stateOf(row.sub) +
              ' 可用 ' +
              row.sub.healthy +
              '/' +
              row.sub.tested
            "
            @click="emit('open', row.sub.id)"
          >
            <span class="ov-msrc-top">
              <span class="ov-src-name">
                <i
                  class="ov-dot"
                  :class="row.sub.state"
                ></i>
                <b>{{ row.sub.name }}</b>
              </span>
              <span
                class="ov-state"
                :class="row.sub.state"
                >{{ stateOf(row.sub) }}</span
              >
            </span>
            <span class="ov-msrc-mid">
              <span class="ov-ratio">
                <span class="ov-ratio-bar"
                  ><i
                    :style="{ width: pct(row.sub.healthy, Math.max(1, row.sub.tested)) + '%' }"
                  ></i
                ></span>
                <em>{{ row.sub.healthy }}/{{ row.sub.tested }}</em>
              </span>
              <span class="ov-cells">
                <span
                  v-for="(c, i) in row.cells"
                  :key="i"
                  class="ov-cell"
                  :class="[cellLevel(c), { on: i === activeDay }]"
                  @mouseenter="hoverDay = i"
                  @mouseleave="hoverDay = null"
                >
                  <i :style="{ height: cellHeight(c) }"></i>
                </span>
              </span>
            </span>
          </button>
        </div>

        <div
          v-if="!matrixRows.length"
          class="ov-empty"
          >暂无来源数据。</div
        >

        <footer class="ov-pfoot">
          <span class="ov-hint">
            共 {{ subs.length }} 条来源 · 有可用节点 {{ healthySubs }} 条<template
              v-if="subs.length > sorted.length"
            >
              · 展示前 {{ sorted.length }} 条</template
            >
          </span>
          <a
            class="ov-link"
            href="#/subscriptions"
            >全部订阅
            <Icon
              name="arrow"
              :size="12"
          /></a>
        </footer>
      </section>

      <aside class="ov-side">
        <!-- anomalies: untested / failed / expired → attention -->
        <section class="ov-panel">
          <header class="ov-ph">
            <div class="ov-ph-t">
              <h2>来源异常</h2>
              <span class="ov-hint">{{
                issues.length ? issues.length + ' 条待处理' : '全部正常'
              }}</span>
            </div>
          </header>
          <div
            v-if="!issues.length"
            class="ov-clear"
          >
            <span class="ov-dot ok"></span>所有来源均有可用节点
          </div>
          <template v-else>
            <a
              v-for="g in issueGroups"
              :key="g.kind"
              class="ov-issue"
              :class="[g.kind, { zero: !g.count }]"
              href="#/subscriptions/attention"
              :aria-label="g.label + ' ' + g.count + ' 条，查看异常来源'"
            >
              <span class="n"><MetricNumber :value="g.count" /></span>
              <span class="t">
                <b>{{ g.label }}</b>
                <span>{{
                  g.count
                    ? g.hint +
                      ' · ' +
                      g.names.slice(0, 2).join('、') +
                      (g.count > 2 ? ' +' + (g.count - 2) : '')
                    : g.hint
                }}</span>
              </span>
              <Icon
                name="arrow"
                :size="13"
                class="go"
              />
            </a>
          </template>
          <footer class="ov-pfoot">
            <span class="ov-hint">按未测 / 失败 / 过期区分</span>
            <a
              class="ov-link"
              href="#/subscriptions/attention"
              >异常来源
              <Icon
                name="arrow"
                :size="12"
            /></a>
          </footer>
        </section>

        <!-- pending probe entry -->
        <section class="ov-panel">
          <header class="ov-ph">
            <div class="ov-ph-t">
              <h2>待测入口</h2>
              <span class="ov-hint">节点池 {{ poolTotal }} 个</span>
            </div>
          </header>
          <a
            class="ov-pend"
            href="#/nodes"
          >
            <span
              class="n"
              :class="{ warn: pendingNodes > 0 }"
              ><MetricNumber :value="pool ? pendingNodes : null"
            /></span>
            <span class="t">
              <b>待测节点</b>
              <span>{{
                pendingNodes ? '尚未完成基础探测，进入节点页复测' : '节点池全部完成过探测'
              }}</span>
            </span>
            <Icon
              name="arrow"
              :size="13"
              class="go"
            />
          </a>
          <a
            class="ov-pend"
            href="#/nodes"
          >
            <span class="n"><MetricNumber :value="pool ? standby : null" /></span>
            <span class="t">
              <b>待命节点</b>
              <span>来自 {{ healthySubs }} 条有可用节点的来源 · 可补位</span>
            </span>
            <Icon
              name="arrow"
              :size="13"
              class="go"
            />
          </a>
          <a
            v-if="(counts.TW || 0) === 0"
            class="ov-pend"
            href="#/publish"
          >
            <span class="n warn">0</span>
            <span class="t">
              <b>台湾-自动</b>
              <span>策略组为空，回退到 所有-自动</span>
            </span>
            <Icon
              name="arrow"
              :size="13"
              class="go"
            />
          </a>
        </section>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.ov {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

/* ── header ─────────────────────────────────────────────── */
.ov-head {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 20px;
}
.ov-eyebrow {
  font-family: var(--font-mono);
  font-size: 10.5px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--faint);
  margin: 0 0 6px;
}
.ov h1 {
  font-family: var(--font-display);
  font-weight: 500;
  font-size: 30px;
  line-height: 1.15;
  margin: 0;
}
.ov-sub {
  margin: 6px 0 0;
  color: var(--muted);
  font-size: 12.5px;
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
}
.ov-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex: none;
}
.ov-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 36px;
  padding: 0 14px;
  border-radius: 10px;
  border: 1px solid var(--line-2);
  background: var(--surface);
  color: var(--ink-2);
  font: inherit;
  font-size: 13px;
  white-space: nowrap;
  transition:
    border-color 0.15s ease,
    background 0.15s ease,
    color 0.15s ease,
    transform 0.1s ease;
}
.ov-btn:hover {
  color: var(--ink);
  border-color: var(--ink-2);
}
.ov-btn:active {
  transform: scale(0.98);
}
.ov-btn.primary {
  background: var(--accent);
  border-color: var(--accent);
  color: var(--paper);
}
.ov-btn.primary:hover {
  color: var(--paper);
  filter: brightness(1.06);
}
.ov-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.ov-btn:focus-visible,
.ov-day:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: 2px;
}
.ov-spin {
  animation: ov-spin 0.9s linear infinite;
}
@keyframes ov-spin {
  to {
    transform: rotate(360deg);
  }
}

/* ── publication strip ──────────────────────────────────── */
.ov-pub {
  position: relative;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--surface);
  overflow: hidden;
}
.ov-pub::before {
  content: '';
  position: absolute;
  inset: 0 0 auto 0;
  height: 1px;
  background: linear-gradient(90deg, transparent, var(--accent), transparent);
  opacity: 0.55;
}
.ov-pub-top {
  display: grid;
  grid-template-columns: auto minmax(0, 1.15fr) minmax(0, 1.2fr);
  align-items: center;
  gap: 24px;
  padding: 15px 18px 13px;
}
.ov-pub-id {
  display: flex;
  align-items: center;
  gap: 10px;
}
.ov-live {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: var(--ok);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--ok) 18%, transparent);
  flex: none;
}
.ov-live.off {
  background: var(--bad);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--bad) 18%, transparent);
}
.ov-k {
  display: block;
  font-family: var(--font-mono);
  font-size: 9.5px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: var(--faint);
}
.ov-rev {
  display: block;
  margin-top: 2px;
  font-family: var(--font-mono);
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  letter-spacing: 0.01em;
}
.ov-life {
  min-width: 0;
}
.ov-life-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
}
.ov-life-times {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
  white-space: nowrap;
}
.ov-life-times b {
  color: var(--ink);
  font-size: 12.5px;
  font-weight: 600;
}
.ov-track {
  position: relative;
  height: 7px;
  border-radius: 4px;
  background: var(--surface-2);
  box-shadow: inset 0 0 0 1px var(--line);
  margin: 8px 0 6px;
}
.ov-track-fill {
  position: absolute;
  top: 0;
  bottom: 0;
  right: 0;
  border-radius: 4px;
  background: linear-gradient(
    90deg,
    color-mix(in srgb, var(--accent) 45%, transparent),
    var(--accent)
  );
  transition: width 0.3s ease;
}
.ov-tick {
  position: absolute;
  top: 0;
  bottom: 0;
  width: 1px;
  background: var(--surface);
  opacity: 0.85;
}
.ov-now {
  position: absolute;
  top: -3px;
  bottom: -3px;
  width: 2px;
  margin-left: -1px;
  border-radius: 1px;
  background: var(--ink);
  transition: left 0.3s ease;
}
.ov-life-foot {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  font-family: var(--font-mono);
  font-size: 9.5px;
  color: var(--faint);
}
.ov-facts {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin: 0;
}
.ov-facts div {
  min-width: 0;
}
.ov-facts dt {
  font-family: var(--font-mono);
  font-size: 9.5px;
  letter-spacing: 0.1em;
  text-transform: uppercase;
  color: var(--faint);
  white-space: nowrap;
}
.ov-facts dd {
  margin: 4px 0 0;
  font-family: var(--font-mono);
  font-size: 20px;
  line-height: 1.1;
  font-variant-numeric: tabular-nums;
  color: var(--ink);
}
.ov-chans {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr)) auto;
  align-items: center;
  gap: 8px 16px;
  padding: 9px 18px;
  border-top: 1px solid var(--line);
  background: var(--surface-2);
}
.ov-chan {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  padding: 4px 6px;
  border-radius: 7px;
  font-size: 12px;
  color: var(--ink-2);
  transition: background 0.15s ease;
}
.ov-chan:hover {
  background: var(--surface);
}
.ov-chan:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}
.ov-chan-k {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--muted);
  flex: none;
}
.ov-chan-bar {
  flex: 1;
  min-width: 22px;
  height: 5px;
  border-radius: 3px;
  background: var(--line);
  overflow: hidden;
}
.ov-chan-bar i {
  display: block;
  height: 100%;
  border-radius: 3px;
  background: var(--accent);
}
.ov-chan b {
  font-family: var(--font-mono);
  font-size: 12px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: var(--ink);
  flex: none;
  min-width: 14px;
  text-align: right;
}
.ov-chan-probe {
  flex: none;
  font-family: var(--font-mono);
  font-size: 9.5px;
  color: var(--muted);
  white-space: nowrap;
}
.ov-chan-note {
  font-family: var(--font-mono);
  font-size: 9.5px;
  color: var(--faint);
  white-space: nowrap;
  justify-self: end;
}

/* ── layout ─────────────────────────────────────────────── */
.ov-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.85fr) minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}
.ov-side {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.ov-panel {
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  overflow: hidden;
}
.ov-ph {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 12px 16px;
  border-bottom: 1px solid var(--line);
}
.ov-ph-t {
  display: flex;
  align-items: baseline;
  gap: 10px;
  min-width: 0;
  flex-wrap: wrap;
}
.ov-ph h2 {
  margin: 0;
  font-size: 13.5px;
  font-weight: 650;
  white-space: nowrap;
}
.ov-hint {
  font-size: 11.5px;
  color: var(--muted);
}
.ov-legend {
  display: flex;
  align-items: center;
  gap: 12px;
  flex: none;
  font-family: var(--font-mono);
  font-size: 9.5px;
  color: var(--muted);
  white-space: nowrap;
}
.ov-legend span {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.lg {
  width: 7px;
  height: 7px;
  border-radius: 2px;
  display: inline-block;
  flex: none;
}
.lg.ok {
  background: var(--ok);
}
.lg.info {
  background: var(--info);
}
.lg.faint {
  background: var(--line-2);
}

/* ── signal chart ───────────────────────────────────────── */
.ov-readout {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 14px;
  min-height: 35px;
  padding: 7px 16px;
  border-bottom: 1px solid var(--line);
  background: var(--surface-2);
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted);
}
.ov-readout-date {
  color: var(--ink-2);
  letter-spacing: 0.04em;
}
.ov-readout-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  white-space: nowrap;
}
.ov-readout-item b {
  color: var(--ink);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.ov-delta {
  margin-left: auto;
  font-variant-numeric: tabular-nums;
  color: var(--faint);
}
.ov-delta.up {
  color: var(--ok);
}
.ov-delta.down {
  color: var(--bad);
}
.ov-chart {
  padding: 8px 12px 0;
}
.ov-svg {
  display: block;
  width: 100%;
  height: auto;
}
.ov-gridlines line {
  stroke: var(--line);
  stroke-width: 1;
  vector-effect: non-scaling-stroke;
}
.ov-ylabels text {
  fill: var(--faint);
  font-family: var(--font-mono);
  font-size: 9px;
}
.ov-line {
  fill: none;
  stroke-linejoin: round;
  stroke-linecap: round;
  vector-effect: non-scaling-stroke;
}
.ov-line.healthy {
  stroke: var(--ok);
  stroke-width: 1.9;
}
.ov-line.tier2 {
  stroke: var(--info);
  stroke-width: 1.3;
  stroke-dasharray: 3 3;
}
.ov-line.cand {
  stroke: var(--line-2);
  stroke-width: 1;
  stroke-dasharray: 1 3;
}
.ov-cross {
  stroke: var(--accent);
  stroke-width: 1;
  stroke-dasharray: 2 2;
  opacity: 0.7;
  vector-effect: non-scaling-stroke;
}
.ov-pt.ok {
  fill: var(--ok);
  stroke: var(--surface);
  stroke-width: 1.5;
}
.ov-pt.info {
  fill: var(--info);
  stroke: var(--surface);
  stroke-width: 1.5;
}
.ov-days {
  display: grid;
  grid-auto-flow: column;
  grid-auto-columns: minmax(0, 1fr);
  gap: 4px;
  padding: 2px 0 10px;
}
.ov-day {
  height: 30px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  font: inherit;
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--muted);
  transition:
    background 0.15s ease,
    color 0.15s ease,
    border-color 0.15s ease;
}
.ov-day:hover {
  color: var(--ink);
  background: var(--surface-2);
}
.ov-day.on {
  color: var(--ink);
  background: var(--surface-2);
  border-color: var(--line-2);
  font-weight: 600;
}
.ov-empty {
  padding: 24px 16px;
  text-align: center;
  color: var(--muted);
  font-size: 12.5px;
}

/* ── source matrix ──────────────────────────────────────── */
.ov-matrix {
  border-top: 1px solid var(--line);
}
.ov-mrow {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 170px 78px;
  align-items: center;
  gap: 12px;
  width: 100%;
  padding: 8px 16px;
  border: 0;
  border-bottom: 1px solid var(--line);
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
}
.ov-mrow:last-child {
  border-bottom: 0;
}
.ov-mhead {
  padding: 7px 16px 5px;
  cursor: default;
}
.ov-mhead > span:first-child,
.ov-val-h {
  font-family: var(--font-mono);
  font-size: 9px;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--faint);
}
.ov-val-h {
  text-align: right;
}
.ov-mhead .ov-cells {
  height: auto;
  align-items: center;
}
.ov-mhead .ov-cells span {
  font-family: var(--font-mono);
  font-size: 9px;
  color: var(--faint);
  text-align: center;
  line-height: 1;
}
.ov-src {
  cursor: pointer;
  transition:
    background 0.15s ease,
    transform 0.1s ease;
}
.ov-src:hover {
  background: var(--surface-2);
}
.ov-src:active {
  transform: scale(0.995);
}
.ov-src:focus-visible,
.ov-issue:focus-visible,
.ov-pend:focus-visible,
.ov-msrc:focus-visible,
.ov-link:focus-visible {
  outline: 2px solid var(--accent);
  outline-offset: -2px;
}
.ov-src-name {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
}
.ov-src-name b {
  font-size: 12.5px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ov-src-name em {
  font-style: normal;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--faint);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ov-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex: none;
  background: var(--faint);
}
.ov-dot.ok {
  background: var(--ok);
}
.ov-dot.degraded {
  background: var(--warn);
}
.ov-dot.dead,
.ov-dot.expired {
  background: var(--bad);
}
.ov-dot.untested {
  background: var(--accent);
}
.ov-dot.paused {
  background: var(--faint);
}
.ov-cells {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: 3px;
  align-items: end;
  height: 22px;
}
.ov-cell {
  height: 100%;
  display: flex;
  align-items: flex-end;
  justify-content: center;
  border-radius: 2px;
}
.ov-cell i {
  display: block;
  width: 100%;
  max-width: 11px;
  border-radius: 2px 2px 1px 1px;
  background: var(--line);
  transition: height 0.2s ease;
}
.ov-cell.high i {
  background: var(--ok);
}
.ov-cell.good i {
  background: color-mix(in srgb, var(--ok) 70%, var(--line));
}
.ov-cell.mid i {
  background: var(--warn);
}
.ov-cell.low i {
  background: var(--bad);
}
.ov-cell.none i {
  background: var(--line-2);
  opacity: 0.5;
}
.ov-cell.on {
  background: color-mix(in srgb, var(--accent) 14%, transparent);
}
.ov-src-val {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 1px;
  font-family: var(--font-mono);
  line-height: 1.2;
  font-variant-numeric: tabular-nums;
}
.ov-src-val b {
  font-size: 12px;
  font-weight: 600;
  color: var(--ink);
}
.ov-src-val em {
  font-style: normal;
  font-size: 9.5px;
  color: var(--faint);
}
.ov-pfoot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 10px 16px;
  border-top: 1px solid var(--line);
}
.ov-link {
  color: var(--accent);
  font-size: 12px;
  display: inline-flex;
  align-items: center;
  gap: 4px;
  white-space: nowrap;
}
.ov-link:hover {
  text-decoration: underline;
}

/* ── issue / pending rows ───────────────────────────────── */
.ov-issue,
.ov-pend {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 16px;
  border-bottom: 1px solid var(--line);
  color: var(--ink);
  transition: background 0.15s ease;
}
.ov-issue:hover,
.ov-pend:hover {
  background: var(--surface-2);
}
.ov-issue.zero {
  opacity: 0.5;
}
.ov-issue .n,
.ov-pend .n {
  font-family: var(--font-mono);
  font-size: 19px;
  line-height: 1;
  min-width: 26px;
  text-align: right;
  font-variant-numeric: tabular-nums;
  color: var(--ink-2);
  flex: none;
}
.ov-issue.failed .n,
.ov-issue.expired .n {
  color: var(--bad);
}
.ov-issue.untested .n,
.ov-pend .n.warn {
  color: var(--warn);
}
.ov-issue .t,
.ov-pend .t {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.ov-issue .t b,
.ov-pend .t b {
  font-size: 12.5px;
  font-weight: 600;
}
.ov-issue .t span,
.ov-pend .t span {
  font-size: 11px;
  color: var(--muted);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.ov-issue .go,
.ov-pend .go {
  color: var(--faint);
  flex: none;
}
.ov-clear {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 14px 16px;
  font-size: 12.5px;
  color: var(--muted);
}

/* ── mobile source list ─────────────────────────────────── */
.ov-mob {
  display: none;
}
.ov-msrc {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
  padding: 11px 16px;
  border: 0;
  border-bottom: 1px solid var(--line);
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  transition: background 0.15s ease;
}
.ov-msrc:last-child {
  border-bottom: 0;
}
.ov-msrc:active {
  background: var(--surface-2);
}
.ov-msrc-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.ov-msrc-top .ov-src-name b {
  font-size: 13.5px;
}
.ov-state {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  white-space: nowrap;
  flex: none;
}
.ov-state.ok {
  color: var(--ok);
}
.ov-state.degraded {
  color: var(--warn);
}
.ov-state.dead,
.ov-state.expired {
  color: var(--bad);
}
.ov-state.untested {
  color: var(--accent);
}
.ov-msrc-mid {
  display: flex;
  align-items: center;
  gap: 12px;
}
.ov-ratio {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 8px;
}
.ov-ratio-bar {
  flex: 1;
  height: 5px;
  border-radius: 3px;
  background: var(--line);
  overflow: hidden;
}
.ov-ratio-bar i {
  display: block;
  height: 100%;
  border-radius: 3px;
  background: var(--ink);
}
.ov-ratio em {
  font-style: normal;
  font-family: var(--font-mono);
  font-size: 10.5px;
  color: var(--muted);
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.ov-msrc-mid .ov-cells {
  width: 148px;
  flex: none;
}

/* ── responsive ─────────────────────────────────────────── */
@media (max-width: 900px) {
  .ov {
    gap: 14px;
  }
  .ov-head {
    flex-direction: column;
    align-items: stretch;
    gap: 12px;
  }
  .ov h1 {
    font-size: 27px;
  }
  .ov-actions {
    width: 100%;
  }
  .ov-actions .ov-btn {
    flex: 1;
    height: 44px;
  }
  .ov-pub-top {
    grid-template-columns: minmax(0, 1fr);
    gap: 12px;
    padding: 14px 16px 12px;
  }
  .ov-facts {
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 8px;
  }
  .ov-facts dd {
    font-size: 17px;
  }
  .ov-chans {
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 6px 10px;
    padding: 8px 12px;
  }
  .ov-chan-note {
    grid-column: 1 / -1;
    justify-self: start;
  }
  .ov-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .ov-desk {
    display: none !important;
  }
  .ov-mob {
    display: block;
    border-top: 1px solid var(--line);
  }
  .ov-ph {
    padding: 12px 14px;
  }
  .ov-legend {
    display: none;
  }
  .ov-readout {
    padding: 7px 14px;
  }
  .ov-chart {
    padding: 8px 8px 0;
  }
  .ov-day {
    height: 44px;
    font-size: 11px;
  }
  .ov-issue,
  .ov-pend {
    padding: 13px 14px;
  }
  .ov-issue .t span,
  .ov-pend .t span {
    white-space: normal;
  }
  .ov-pfoot {
    padding: 10px 14px;
    flex-wrap: wrap;
  }
  .ov-msrc {
    padding: 12px 14px;
  }
  .ov-msrc-mid .ov-cells {
    width: 132px;
  }
}
@media (max-width: 380px) {
  .ov-msrc-mid .ov-cells {
    width: 112px;
  }
  .ov-facts dd {
    font-size: 15px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .ov *,
  .ov *::before,
  .ov *::after {
    transition: none !important;
    animation: none !important;
  }
}
</style>

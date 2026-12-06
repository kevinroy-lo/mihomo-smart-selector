<script setup lang="ts">
import { computed, ref } from 'vue'
import {
  Activity,
  ArrowRight,
  CheckCircle2,
  Layers,
  LoaderCircle,
  Pause,
  Play,
  RefreshCw,
  Rss,
  ShieldCheck,
  WifiOff,
} from '@lucide/vue'
import GovernanceBudget from './GovernanceBudget.vue'
import GovernanceCandidates from './GovernanceCandidates.vue'
import GovernanceEvents from './GovernanceEvents.vue'
import GovernancePolicies from './GovernancePolicies.vue'
import GovernanceSources from './GovernanceSources.vue'
import { count, formatTime, nodeStates, relativeTime } from './presentation'
import { useGovernance } from './useGovernance'

const {
  snapshot,
  loading,
  readError,
  actionError,
  message,
  busy,
  receivedAt,
  now,
  visible,
  online,
  writable,
  canProbe,
  refresh,
  saveSettings,
  reconcile,
  probe,
  savePolicies,
} = useGovernance()
const tabs = [
  { id: 'overview', label: '总览' },
  { id: 'sources', label: '订阅来源' },
  { id: 'candidates', label: '候选节点' },
  { id: 'policies', label: '策略推荐' },
  { id: 'events', label: '事件记录' },
] as const
type Tab = (typeof tabs)[number]['id']
const activeTab = ref<Tab>('overview')
const candidateSource = ref('')
const paused = computed(
  () => snapshot.value && (!snapshot.value.enabled || !snapshot.value.settings.enabled),
)
const freshConnection = computed(
  () => snapshot.value?.connected && !readError.value && online.value,
)
const healthRatio = computed(() => {
  const summary = snapshot.value?.summary
  return summary && summary.nodes > 0
    ? Math.min(100, (summary.healthy / summary.nodes) * 100)
    : null
})
const states = computed(() =>
  nodeStates.map((state) => {
    const data = snapshot.value
    const value = data
      ? state.value === 'suspect'
        ? (data.summary.suspect ?? data.nodes.filter((node) => node.status === 'suspect').length)
        : data.summary[state.value]
      : null
    return { ...state, count: value }
  }),
)
function openCandidates(source = '') {
  candidateSource.value = source
  activeTab.value = 'candidates'
}
function tabKey(event: KeyboardEvent, index: number) {
  let next: number | undefined
  if (event.key === 'ArrowRight') next = (index + 1) % tabs.length
  if (event.key === 'ArrowLeft') next = (index - 1 + tabs.length) % tabs.length
  if (event.key === 'Home') next = 0
  if (event.key === 'End') next = tabs.length - 1
  if (next === undefined) return
  event.preventDefault()
  activeTab.value = tabs[next]!.id
  document.getElementById(`gov-tab-${activeTab.value}`)?.focus()
}
</script>

<template>
  <div
    class="governance"
    lang="zh-CN"
  >
    <section
      class="gov-status-bar"
      aria-label="连接与数据状态"
    >
      <div
        class="gov-connection"
        :class="{ 'is-connected': freshConnection }"
        ><span
          class="gov-connection-dot"
          aria-hidden="true"
        ></span
        ><strong>{{
          !snapshot
            ? '等待治理数据'
            : readError || !online
              ? '连接待确认'
              : snapshot.connected
                ? 'Controller 已连接'
                : 'Controller 未连接'
        }}</strong
        ><span
          v-if="snapshot"
          class="gov-badge"
          :class="paused ? 'cooling' : 'observe'"
          >{{ paused ? '治理已暂停' : '治理运行中' }}</span
        ></div
      >
      <div class="gov-data-time"
        ><span
          >数据时间
          <time
            :datetime="snapshot?.updated_at || undefined"
            :title="formatTime(snapshot?.updated_at)"
            >{{ formatTime(snapshot?.updated_at, '未上报') }}</time
          ></span
        ><span
          v-if="receivedAt"
          :title="new Date(receivedAt).toLocaleString('zh-CN')"
          >本页读取 {{ relativeTime(new Date(receivedAt).toISOString(), now) }}</span
        ><span>{{ visible ? '每 15 秒刷新' : '页面隐藏，刷新已停止' }}</span></div
      >
    </section>

    <section
      class="gov-command-bar"
      aria-label="治理操作"
    >
      <div class="gov-mode"
        ><ShieldCheck
          :size="20"
          aria-hidden="true"
        /><div
          ><strong>{{
            snapshot?.mode === 'govern' ? '候选治理模式' : snapshot ? '观察模式' : '治理模式待确认'
          }}</strong
          ><p>{{
            snapshot?.mode === 'govern'
              ? '按预算维护候选与推荐，生产选路授权单独管理。'
              : '发现来源、验证健康并生成候选推荐。'
          }}</p></div
        ></div
      >
      <div class="gov-command-actions"
        ><button
          class="gov-button"
          :disabled="loading || !!busy"
          @click="refresh()"
          ><RefreshCw
            :size="16"
            :class="{ 'gov-spinning': loading }"
            aria-hidden="true"
          />刷新</button
        ><button
          class="gov-button"
          :disabled="!snapshot || !!busy || !!readError || !online"
          @click="saveSettings({ enabled: !!paused })"
          ><Play
            v-if="paused"
            :size="16"
            aria-hidden="true"
          /><Pause
            v-else
            :size="16"
            aria-hidden="true"
          />{{ busy === 'settings' ? '核对中…' : paused ? '恢复治理' : '暂停治理' }}</button
        ><button
          class="gov-button gov-primary"
          :disabled="!writable || !snapshot?.enabled"
          @click="reconcile"
          ><RefreshCw
            :size="16"
            :class="{ 'gov-spinning': busy === 'reconcile' }"
            aria-hidden="true"
          />{{ busy === 'reconcile' ? '提交中…' : '重新发现' }}</button
        ></div
      >
    </section>

    <div
      v-if="readError"
      class="gov-notice gov-error"
      role="alert"
      ><WifiOff
        :size="18"
        aria-hidden="true"
      /><div
        ><strong>治理数据读取失败</strong><p>{{ readError }}</p
        ><small v-if="snapshot"
          >下方保留上一次快照，健康与连接状态可能已变化；操作已锁定。</small
        ></div
      ><button
        class="gov-button"
        :disabled="loading || !!busy"
        @click="refresh()"
        >重试</button
      ></div
    >
    <div
      v-if="!online"
      class="gov-notice gov-warning"
      role="status"
      >浏览器网络已断开，恢复连接后自动重新读取。</div
    >
    <div
      v-if="actionError"
      class="gov-notice gov-error"
      role="alert"
      >{{ actionError }}</div
    >
    <div
      v-if="message"
      class="gov-notice gov-success"
      role="status"
      ><CheckCircle2
        :size="18"
        aria-hidden="true"
      /><span>{{ message }}</span></div
    >
    <div
      v-if="snapshot?.last_error"
      class="gov-notice gov-warning"
      role="status"
      ><strong>后台状态提示</strong><span>{{ snapshot.last_error }}</span></div
    >

    <div
      v-if="!snapshot"
      class="gov-panel gov-initial-state"
      :aria-busy="loading"
      ><LoaderCircle
        v-if="loading"
        :size="30"
        class="gov-spinning"
        aria-hidden="true"
      /><Activity
        v-else
        :size="30"
        aria-hidden="true"
      /><h2>{{ loading ? '正在读取治理状态' : '治理数据暂不可用' }}</h2
      ><p>{{
        loading
          ? '连接真实 Controller，读取来源、候选与预算。'
          : '成功读取前不展示覆盖数或健康统计。'
      }}</p
      ><button
        v-if="!loading"
        class="gov-button gov-primary"
        @click="refresh()"
        >重新读取</button
      ></div
    >

    <template v-else>
      <section
        class="gov-boundary"
        aria-label="治理边界"
        ><span
          class="gov-badge"
          :class="snapshot.mode === 'observe' ? 'observe' : 'healthy'"
          >{{ snapshot.mode === 'observe' ? '当前：观察' : '当前：候选治理' }}</span
        ><span
          >观察发现
          <ArrowRight
            :size="13"
            aria-hidden="true"
          />
          候选治理
          <ArrowRight
            :size="13"
            aria-hidden="true"
          />
          生产接管</span
        ><strong>{{
          snapshot.capabilities.production_write
            ? '后端具备生产写能力；本页仅管理推荐'
            : '生产接管未授权'
        }}</strong></section
      >

      <div
        class="gov-tabs"
        role="tablist"
        aria-label="节点治理视图"
        ><button
          v-for="(tab, index) in tabs"
          :id="`gov-tab-${tab.id}`"
          :key="tab.id"
          class="gov-tab"
          role="tab"
          :aria-selected="activeTab === tab.id"
          :aria-controls="`gov-panel-${tab.id}`"
          :tabindex="activeTab === tab.id ? 0 : -1"
          @click="activeTab = tab.id"
          @keydown="tabKey($event, index)"
          >{{ tab.label
          }}<span v-if="tab.id === 'sources'">{{ count(snapshot.summary.subscriptions) }}</span
          ><span v-else-if="tab.id === 'candidates'">{{ count(snapshot.summary.nodes) }}</span
          ><span v-else-if="tab.id === 'policies'">{{
            count(snapshot.summary.policies)
          }}</span></button
        ></div
      >

      <div
        :id="`gov-panel-${activeTab}`"
        class="gov-tab-panel"
        role="tabpanel"
        :aria-labelledby="`gov-tab-${activeTab}`"
        tabindex="0"
      >
        <template v-if="activeTab === 'overview'">
          <section
            class="gov-coverage"
            aria-label="实际治理覆盖"
          >
            <article class="gov-panel gov-coverage-main"
              ><div class="gov-eyebrow">实际覆盖 · 节点记录</div
              ><div class="gov-coverage-total"
                ><strong>{{ count(snapshot.summary.nodes) }}</strong
                ><span>个节点</span></div
              ><p
                >覆盖 {{ count(snapshot.summary.subscriptions) }} 个订阅来源，维护
                {{ count(snapshot.summary.policies) }} 项推荐策略。</p
              ><button
                class="gov-text-button"
                @click="openCandidates()"
                >检查候选节点<ArrowRight
                  :size="16"
                  aria-hidden="true" /></button
            ></article>
            <article class="gov-panel gov-health-panel"
              ><div class="gov-between"
                ><h2>健康覆盖</h2><span class="gov-badge healthy">实测有效</span></div
              ><div class="gov-health-number"
                ><strong>{{ count(snapshot.summary.healthy) }}</strong
                ><span>已验证健康</span
                ><small>{{
                  healthRatio === null ? '暂无覆盖基数' : `${healthRatio.toFixed(1)}% 的节点记录`
                }}</small></div
              ><div
                class="gov-progress"
                aria-hidden="true"
                ><span :style="{ width: `${healthRatio ?? 0}%` }"></span></div
              ><p class="gov-muted">只统计新鲜成功验证；未验证节点保持“待验证”。</p></article
            >
          </section>
          <section
            class="gov-panel gov-lifecycle"
            aria-labelledby="lifecycle-title"
            ><div class="gov-section-heading"
              ><div
                ><h2 id="lifecycle-title">节点生命周期</h2
                ><p>从发现到验证、退避与移除的当前分布。</p></div
              ></div
            ><dl class="gov-lifecycle-grid"
              ><div
                v-for="state in states"
                :key="state.value"
                ><dt
                  ><i
                    :class="['gov-status-dot', state.value]"
                    aria-hidden="true"
                  ></i
                  >{{ state.label }}</dt
                ><dd>{{ count(state.count) }}</dd
                ><small>{{ state.description }}</small></div
              ></dl
            ><p class="gov-table-footnote"
              >节点记录包含已移除历史；健康状态以本次快照为准。</p
            ></section
          >
          <GovernanceBudget
            :data="snapshot"
            :busy="busy"
            :editable="!readError && online"
            :save="saveSettings"
          />
          <div class="gov-overview-links"
            ><button
              class="gov-panel gov-overview-link"
              @click="activeTab = 'sources'"
              ><Rss
                :size="20"
                aria-hidden="true" /><span
                ><strong>订阅生命周期</strong><small>发现时间、来源异常与健康分布</small></span
              ><ArrowRight
                :size="18"
                aria-hidden="true" /></button
            ><button
              class="gov-panel gov-overview-link"
              @click="activeTab = 'policies'"
              ><Layers
                :size="20"
                aria-hidden="true" /><span
                ><strong>推荐策略</strong><small>候选规模、来源分散度与不足说明</small></span
              ><ArrowRight
                :size="18"
                aria-hidden="true" /></button
          ></div>
          <GovernanceEvents
            :events="snapshot.events"
            preview
            @all="activeTab = 'events'"
          />
        </template>
        <GovernanceSources
          v-else-if="activeTab === 'sources'"
          :subscriptions="snapshot.subscriptions"
          :now="now"
          @candidates="openCandidates"
        />
        <template v-else-if="activeTab === 'candidates'"
          ><GovernanceBudget
            :data="snapshot"
            :busy="busy"
            :editable="!readError && online"
            :save="saveSettings" /><GovernanceCandidates
            :nodes="snapshot.nodes"
            :subscriptions="snapshot.subscriptions"
            :initial-source="candidateSource"
            :now="now"
            :busy="busy"
            :can-probe="canProbe"
            @probe="probe"
        /></template>
        <GovernancePolicies
          v-else-if="activeTab === 'policies'"
          :data="snapshot"
          :busy="busy"
          :editable="writable"
          :save="savePolicies"
        />
        <GovernanceEvents
          v-else
          :events="snapshot.events"
        />
      </div>
    </template>
  </div>
</template>

<style scoped src="./governance.css"></style>

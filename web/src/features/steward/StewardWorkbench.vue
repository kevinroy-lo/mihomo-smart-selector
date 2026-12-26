<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import {
  Check,
  CirclePause,
  CirclePlay,
  Clock3,
  Gauge,
  Layers3,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  Rss,
  Search,
  Send,
  Trash2,
  Wifi,
  X,
} from '@lucide/vue'
import { formatRegion, t, translateMessage } from '../../i18n/index'
import AppDialog from '../../shared/components/AppDialog.vue'
import NumberStepper from './NumberStepper.vue'
import { useStewardWorkbench } from './useStewardWorkbench'
import { regions, services, type PoolNode, type WorkbenchMode } from './types'
import './steward.css'

const props = defineProps<{ initialMode: WorkbenchMode }>()
const emit = defineEmits<{ navigate: [page: 'sources' | 'policies' | 'pool' | 'publish'] }>()
const state = useStewardWorkbench()
const pendingRetest = ref<{
  node: { id: string; name: string; policies: string[] }
  policy: string
}>()
const selectedNode = ref<PoolNode>()
const {
  mode,
  policyBoard,
  poolBoard,
  feed,
  publicationRevision,
  now,
  loading,
  loaded,
  saving,
  fault,
  notice,
  stale,
  search,
  sourceFilter,
  selectedPolicy,
  policyDrawer,
  sourceDrawer,
  closeSource,
  confirmation,
  settleConfirmation,
  sourceDraft,
  policyDraft,
  filteredSources,
  sources,
  enabledSources,
  issues,
  activeBatch,
  selectedPolicyName,
  publishFresh,
  refresh,
  resetSource,
  mutateSource,
  openPolicy,
  addPolicy,
  closePolicy,
  removePolicy,
  addCustomTarget,
  removeCustomTarget,
  savePolicyDraft,
  runPolicy,
  formatTime,
  status,
} = state
watch(
  () => props.initialMode,
  (value) => {
    mode.value = value
  },
  { immediate: true },
)
const remainingLabel = computed(() => {
  if (!feed.value?.expires) return t('暂无有效期')
  const seconds = Math.max(0, Math.floor(feed.value.expires - now.value / 1000))
  if (!seconds) return t('已过期')
  const minutes = Math.floor(seconds / 60)
  const hours = Math.floor(minutes / 60)
  return hours
    ? t('还剩 {p0} 小时 {p1} 分钟', { p0: hours, p1: minutes % 60 })
    : t('还剩 {p0} 分钟', { p0: minutes })
})
const unavailableLabel = computed(() => {
  if (stale.value) return t('不是最新数据 · 客户端可能仍用旧节点')
  if (!feed.value?.expires) return t('暂无有效发布 · 客户端可能仍用旧节点')
  const minutes = Math.max(0, Math.floor((now.value / 1000 - feed.value.expires) / 60))
  return t('已过期 {p0} 分钟 · 客户端可能仍用旧节点', { p0: minutes })
})
const expiryPercent = computed(() => {
  if (!feed.value?.at || !feed.value?.expires) return 0
  const total = Math.max(1, feed.value.expires - feed.value.at)
  const left = Math.max(0, feed.value.expires - now.value / 1000)
  return Math.min(100, Math.max(0, Math.round((left / total) * 100)))
})
const batchPercent = computed(() => {
  const batch = activeBatch.value
  if (!batch?.total) return 0
  return Math.round(((batch.completed || 0) / batch.total) * 100)
})
const selectedPool = computed(() => {
  const filter = selectedPolicy.value
  return (poolBoard.value?.nodes || []).filter((node) => !filter || node.policies.includes(filter))
})
function navigate(next: WorkbenchMode) {
  mode.value = next
  if (next !== 'home') emit('navigate', next)
  if (window.location.hash !== '#/' + next) window.location.hash = '#/' + next
}
function toggleService(service: string) {
  const index = policyDraft.services.indexOf(service)
  if (index >= 0) policyDraft.services.splice(index, 1)
  else policyDraft.services.push(service)
}
function submitSource() {
  if (!sourceDraft.name.trim() || (!state.editingSource.value && !sourceDraft.url.trim())) {
    fault.value = '请填写来源名称和 HTTPS 订阅地址。'
    return
  }
  void mutateSource(state.editingSource.value ? 'edit' : 'add')
}
function newPolicy() {
  policyDraft.id = ''
  policyDraft.name = ''
  policyDraft.region = ''
  policyDraft.services = []
  policyDraft.custom_targets = []
  policyDraft.keep = 6
  policyDraft.per_source = 6
  policyDraft.batch_size = 12
  policyDraft.enabled = true
  addPolicy()
}
function resetSourceFilters() {
  sourceFilter.value = 'all'
  search.value = ''
}
function runSelectedPolicy(id: string) {
  selectedPolicy.value = id
  void runPolicy(id)
}
function preferredPolicyForNode(node: { policies: string[] }) {
  const known = policyBoard.value?.policies || []
  return [selectedPolicy.value, ...node.policies, 'ALL'].find(
    (id) => id && known.some((policy) => policy.id === id && policy.enabled),
  )
}
function requestRetest(node: { id: string; name: string; policies: string[] }) {
  if (saving.value || activeBatch.value) return
  const policy = preferredPolicyForNode(node)
  if (!policy) {
    fault.value = '没有可用于复测的启用策略。'
    return
  }
  pendingRetest.value = { node, policy }
}
function confirmRetest() {
  if (saving.value || activeBatch.value) return
  const pending = pendingRetest.value
  pendingRetest.value = undefined
  if (pending) {
    selectedPolicy.value = pending.policy
    void runPolicy(pending.policy)
  }
}
function openNodeDetails(node: PoolNode) {
  selectedNode.value = node
}
function verifiedPolicies(node: PoolNode) {
  return node.verified_policies?.length ? node.verified_policies : node.policies
}
function serviceLabel(id: string) {
  return services.find(([key]) => key === id)?.[1] || id
}
function inspectSources() {
  sourceFilter.value = 'issues'
  search.value = ''
  navigate('sources')
}
</script>

<template>
  <section class="steward-workbench">
    <div class="steward-toolbar">
      <div class="steward-context">
        <span
          class="steward-context-dot"
          :class="{ offline: !feed || !publishFresh }"
        />
        <span>{{ t(publishFresh ? '发布正常' : '等待可用节点') }}</span>
        <small>{{ t('最近更新 {p0}', { p0: formatTime(feed?.at) }) }}</small>
      </div>
      <button
        class="steward-refresh"
        :disabled="loading"
        :title="t('刷新状态')"
        :aria-label="t('刷新状态')"
        @click="refresh"
      >
        <RefreshCw
          :size="16"
          :class="{ spinning: loading }"
        />
      </button>
    </div>

    <div
      v-if="stale"
      class="home-stale-notice"
      role="status"
    >
      <span>{{ t('以下不是最新数据') }}</span>
      <button
        class="text-action"
        :disabled="loading"
        @click="refresh"
        >{{ t('重试') }}</button
      >
    </div>

    <div
      v-if="fault && !sourceDrawer && !policyDrawer"
      class="steward-alert error"
      role="alert"
      >{{ translateMessage(fault) }}</div
    >
    <div
      v-if="notice"
      class="steward-alert success"
      role="status"
      ><Check :size="16" />{{ translateMessage(notice) }}</div
    >

    <Transition
      name="view"
      mode="out-in"
    >
      <div
        v-if="mode === 'home'"
        key="home"
        class="steward-view home-view"
      >
        <div
          v-if="!loaded"
          class="home-skeletons"
          :aria-label="t('正在加载')"
        >
          <article class="home-skeleton-card">
            <span class="skeleton skeleton-pill" /><span class="skeleton skeleton-number" /><span
              class="skeleton skeleton-line"
            /><span class="skeleton skeleton-bar" />
          </article>
          <article class="home-skeleton-card compact"
            ><span class="skeleton skeleton-line" /><span
              class="skeleton skeleton-line short" /><span class="skeleton skeleton-line"
          /></article>
        </div>
        <section
          v-else
          class="home-release-card"
          :class="{ expired: !publishFresh }"
        >
          <div class="home-release-top">
            <div>
              <span
                class="status-chip"
                :class="publishFresh ? 'good' : 'warning'"
                ><i />{{ t(publishFresh ? '发布有效' : '发布已过期') }}</span
              >
            </div>
            <button
              class="steward-refresh"
              :disabled="loading"
              :aria-label="t('刷新发布状态')"
              @click="refresh"
              ><RefreshCw
                :size="16"
                :class="{ spinning: loading }"
            /></button>
          </div>
          <strong class="home-node-count">{{
            t('{p0} 个节点可用', { p0: publishFresh ? (feed?.total ?? '—') : '—' })
          }}</strong>
          <p class="home-release-meta">{{
            publishFresh
              ? t('有效至 {p0} · {p1}', {
                  p0: formatTime(feed?.expires),
                  p1: remainingLabel,
                })
              : unavailableLabel
          }}</p>
          <ul
            v-if="!publishFresh && loaded"
            class="home-expired-reasons"
          >
            <li v-if="issues.length">{{ t('来源存在失败或没有通过节点') }}</li>
            <li v-if="!issues.length">{{ t('ALL 策略未通过，或新的发布尚未生成') }}</li>
          </ul>
          <div
            v-if="publishFresh"
            class="home-expiry-track"
          >
            <span :style="{ width: `${expiryPercent}%` }" />
          </div>
          <div
            v-else
            class="home-expired-actions"
          >
            <button
              class="steward-outline"
              @click="navigate('sources')"
              >{{ t('检查来源') }}</button
            ><button
              class="text-action"
              @click="refresh"
              >{{ t('刷新状态') }}</button
            ></div
          >
          <p
            v-if="publishFresh && !stale"
            class="home-subgate-note"
            ><span class="home-dot" />{{
              t('Steward 发布由 Subgate 读取；客户端订阅状态请在 Subgate 查看。')
            }}</p
          >
        </section>
        <section
          v-if="loaded"
          class="home-section"
        >
          <div class="home-section-heading">
            <h2>{{ t('需要处理') }}</h2>
            <button
              class="text-action"
              @click="navigate('sources')"
            >
              {{ t('查看来源') }} <span>→</span>
            </button>
          </div>
          <button
            v-if="issues.length"
            class="home-attention"
            @click="inspectSources"
            ><span class="attention-mark">!</span
            ><span
              ><strong>{{ issues[0].name }}</strong
              ><small>{{ t('需要检查来源状态') }}</small></span
            ><span class="home-chevron">›</span></button
          >
          <p
            v-else-if="!stale"
            class="home-clear"
            ><Check :size="16" /> {{ t('当前没有需要处理的来源') }}</p
          >
        </section>
        <section
          v-if="loaded"
          class="home-section"
        >
          <div class="home-section-heading"
            ><h2>{{ t('来源') }}</h2
            ><button
              class="text-action"
              @click="navigate('sources')"
              >{{ t('管理 {p0} 个', { p0: sources.length }) }} <span>→</span></button
            ></div
          >
          <div class="home-source-list">
            <button
              v-for="source in sources.slice(0, 3)"
              :key="source.id"
              class="home-source-row"
              @click="navigate('sources')"
              ><span
                class="home-source-dot"
                :class="{ warning: !publishFresh || status(source) !== '可用' }"
              /><span class="home-source-name"
                ><strong>{{ source.name }}</strong
                ><small>{{
                  source.readonly
                    ? t('Open-Box 只读来源')
                    : t('{p0} / {p1} 可用', {
                        p0: source.stats?.Healthy ?? 0,
                        p1: source.stats?.Candidates ?? 0,
                      })
                }}</small></span
              ><span
                class="status-chip"
                :class="status(source) === '可用' ? (publishFresh ? 'good' : 'neutral') : 'warning'"
                ><i />{{ t(status(source)) }}</span
              ></button
            >
            <p
              v-if="!sources.length && loaded"
              class="home-clear"
              >{{ t('还没有来源，先添加一个上游订阅。') }}</p
            >
          </div>
        </section>
        <section
          v-if="loaded"
          class="home-recent"
          ><span>{{ t('最近发布') }}</span
          ><strong>{{ formatTime(feed?.at) }}</strong
          ><small
            >{{ t('{p0} 个节点 · Open-Box 消费同一份输出', { p0: feed?.total ?? 0 })
            }}<span v-if="publicationRevision">
              · {{ t('修订版本') }} {{ publicationRevision.slice(0, 12) }}…</span
            ></small
          ></section
        >
      </div>

      <div
        v-else-if="mode === 'sources'"
        key="sources"
        class="steward-view"
      >
        <div class="steward-heading-row">
          <div
            ><h2>{{ t('来源') }}</h2
            ><p>{{ t('所有上游先进入 Steward，再由策略批次筛选出可发布节点。') }}</p></div
          >
          <button
            class="steward-primary"
            :disabled="loading"
            @click="resetSource()"
            ><Plus :size="16" />{{ t('添加来源') }}</button
          >
        </div>
        <div class="steward-metrics">
          <article
            ><span>{{ t('启用来源') }}</span
            ><strong>{{ enabledSources.length }}</strong
            ><small>{{ t('共 {p0} 个来源', { p0: state.sources.value.length }) }}</small></article
          >
          <article
            ><span>{{ t('需关注') }}</span
            ><strong :class="{ warning: issues.length }">{{ issues.length }}</strong
            ><small>{{ t('拉取失败或没有通过节点') }}</small></article
          >
          <article
            ><span>{{ t('已发布节点') }}</span
            ><strong>{{ feed?.total ?? '—' }}</strong
            ><small>{{ t(publishFresh ? '当前发布仍在有效期' : '等待新的发布') }}</small></article
          >
          <article
            ><span>{{ t('最近发布') }}</span
            ><strong class="metric-time">{{ formatTime(feed?.at) }}</strong
            ><small>{{ t('Open-Box 消费同一份输出') }}</small></article
          >
        </div>
        <section class="steward-panel source-panel">
          <div class="panel-header">
            <div
              class="segmented"
              role="group"
              :aria-label="t('订阅源筛选')"
            >
              <button
                :class="{ selected: sourceFilter === 'all' }"
                @click="sourceFilter = 'all'"
                >{{ t('全部') }} <b>{{ state.sources.value.length }}</b></button
              >
              <button
                :class="{ selected: sourceFilter === 'issues' }"
                @click="sourceFilter = 'issues'"
                >{{ t('需关注') }} <b>{{ issues.length }}</b></button
              >
              <button
                :class="{ selected: sourceFilter === 'off' }"
                @click="sourceFilter = 'off'"
                >{{ t('已停用') }}
                <b>{{ state.sources.value.length - enabledSources.length }}</b></button
              >
            </div>
            <label class="steward-search"
              ><Search :size="15" /><input
                v-model="search"
                type="search"
                :placeholder="t('搜索名称或域名')"
                :aria-label="t('搜索订阅源')"
            /></label>
          </div>
          <div
            v-if="!loaded"
            class="source-grid"
            aria-hidden="true"
          >
            <article
              v-for="index in 2"
              :key="index"
              class="source-card source-skeleton"
            >
              <span class="skeleton skeleton-title" />
              <span class="skeleton skeleton-line" />
              <span class="skeleton skeleton-bar" />
            </article>
          </div>
          <div
            v-else-if="!filteredSources.length"
            class="steward-empty"
            ><Rss :size="24" /><strong>{{
              t(state.sources.value.length ? '没有符合条件的来源' : '还没有添加订阅源')
            }}</strong
            ><button
              v-if="state.sources.value.length"
              @click="resetSourceFilters"
              >{{ t('查看全部') }}</button
            ><button
              v-else
              class="steward-primary"
              @click="resetSource()"
              >{{ t('添加第一个订阅') }}</button
            ></div
          >
          <div
            v-else
            class="source-grid"
          >
            <article
              v-for="source in filteredSources"
              :key="source.id"
              class="source-card"
              :class="{ readonly: source.readonly }"
            >
              <header
                ><span class="source-icon"><Rss :size="18" /></span
                ><div class="source-title"
                  ><strong>{{ source.name }}</strong
                  ><small v-if="source.readonly"
                    >{{ source.host }} · {{ t('Open-Box 停用（只读）') }}</small
                  ><small v-else>{{ source.host }}</small></div
                ><span
                  class="status-chip"
                  :class="
                    status(source) === '可用'
                      ? 'good'
                      : status(source) === '需关注' || status(source) === '更新失败'
                        ? 'warning'
                        : ''
                  "
                  ><i />{{ t(status(source)) }}</span
                >
                <div
                  v-if="!source.readonly"
                  class="source-actions"
                  role="group"
                  :aria-label="`${source.name} ${t('操作')}`"
                >
                  <button
                    :aria-label="t('编辑')"
                    :title="t('编辑')"
                    @click="resetSource(source)"
                  >
                    <Pencil :size="15" /><span class="action-label">{{ t('编辑') }}</span>
                  </button>
                  <button
                    v-if="source.enabled"
                    :disabled="saving"
                    :aria-label="t('刷新')"
                    :title="t('刷新')"
                    @click="mutateSource('refresh', source)"
                  >
                    <RefreshCw :size="15" /><span class="action-label">{{ t('刷新') }}</span>
                  </button>
                  <button
                    :disabled="saving"
                    :aria-label="t(source.enabled ? '停用' : '启用')"
                    :title="t(source.enabled ? '停用' : '启用')"
                    @click="mutateSource('edit', source, true)"
                  >
                    <component
                      :is="source.enabled ? CirclePause : CirclePlay"
                      :size="16"
                    /><span class="action-label">{{ t(source.enabled ? '停用' : '启用') }}</span>
                  </button>
                  <button
                    class="danger-action"
                    :disabled="saving"
                    :aria-label="t('删除')"
                    :title="t('删除')"
                    @click="mutateSource('remove', source)"
                  >
                    <Trash2 :size="15" /><span class="action-label">{{ t('删除') }}</span>
                  </button>
                </div>
                <div
                  v-else
                  class="source-actions readonly-actions"
                  role="group"
                  :aria-label="`${source.name} ${t('操作')}`"
                >
                  <button
                    :disabled="saving"
                    :aria-label="t('刷新只读来源')"
                    :title="t('刷新只读来源')"
                    @click="refresh"
                  >
                    <RefreshCw :size="15" /><span class="action-label">{{ t('刷新') }}</span>
                  </button>
                </div>
              </header>
              <template v-if="source.stats && (source.enabled || source.readonly)">
                <div class="source-reading"
                  ><span
                    >{{ t('基础检测') }} <b>{{ source.stats.Healthy }}</b> /
                    {{ source.stats.Candidates }}</span
                  ><small
                    >{{
                      source.stats.Candidates
                        ? Math.round((source.stats.Healthy / source.stats.Candidates) * 100)
                        : 0
                    }}%</small
                  ></div
                >
                <progress
                  :max="source.stats.Candidates || 1"
                  :value="source.stats.Healthy"
                  :aria-label="t('基础检测通过比例')"
                />
                <small
                  v-if="source.stats.Errors"
                  class="warning-text"
                  >{{ t('连续 {p0} 次更新失败', { p0: source.stats.Errors }) }}</small
                >
                <small
                  v-else
                  class="muted-text"
                  >{{ t('上次拉取 {p0}', { p0: formatTime(source.stats.At) }) }}</small
                >
                <small
                  v-if="source.readonly && source.stats.Healthy === 0"
                  class="warning-text"
                  >{{
                    source.stats.Candidates === 0
                      ? t('未解析到节点')
                      : source.stats.Tested === 0
                        ? t('等待分批测速')
                        : t('已测速 {p0} 个，全部失败', { p0: source.stats.Tested })
                  }}</small
                >
              </template>
              <p
                v-else
                class="source-note"
                >{{
                  source.readonly
                    ? t('由 Open-Box 管理，Steward 只读读取并参与测速')
                    : source.enabled
                      ? t('等待后台同步与分批测速')
                      : t('已保留地址暂不参与筛选')
                }}</p
              >
              >
            </article>
          </div>
        </section>
      </div>

      <div
        v-else-if="mode === 'policies'"
        key="policies"
        class="steward-view"
      >
        <div class="steward-heading-row"
          ><div
            ><h2>{{ t('策略测速') }}</h2
            ><p>{{ t('每次只执行一个小批次，共用后台测速预算，结果进入高可用节点池。') }}</p></div
          ><button
            class="steward-primary"
            :disabled="saving || !!activeBatch"
            @click="newPolicy()"
            ><Plus :size="16" />{{ t('新建策略') }}</button
          ></div
        >
        <section
          class="batch-strip"
          :class="{ running: activeBatch }"
          ><div class="batch-icon"><Gauge :size="20" /></div
          ><div class="batch-copy"
            ><strong>{{
              activeBatch
                ? t('正在测试「{p0}」', { p0: selectedPolicyName })
                : t('没有运行中的手动批次')
            }}</strong
            ><small>{{
              activeBatch
                ? t('已完成 {p0} / {p1} 项，后台仍会继续常规巡检。', {
                    p0: activeBatch.completed || 0,
                    p1: activeBatch.total || 0,
                  })
                : t('选择一条策略开始按批次复测，避免一次性打满节点和网络。')
            }}</small></div
          ><div
            v-if="activeBatch"
            class="batch-progress"
            ><b>{{ batchPercent }}%</b
            ><progress
              max="100"
              :value="batchPercent" /></div
          ><small
            v-if="activeBatch"
            class="batch-disabled-note"
            >{{ t('期间不能提交新批次') }}</small
          ><button
            v-if="!activeBatch"
            class="steward-outline"
            :disabled="!policyBoard?.policies.length || saving"
            @click="runPolicy()"
            ><Play :size="15" />{{ t('开始测速') }}</button
          ></section
        >
        <section class="policy-grid"
          ><article
            v-for="policy in policyBoard?.policies || []"
            :key="policy.id"
            class="policy-card"
            :class="{ disabled: !policy.enabled, selected: selectedPolicy === policy.id }"
            ><header
              ><div
                ><span class="policy-id">{{ policy.id }}</span
                ><strong>{{ policy.name }}</strong
                ><span
                  v-if="policy.id === 'ALL'"
                  class="policy-gate"
                  >{{ t('发布闸门') }}</span
                ></div
              ><span
                class="status-chip"
                :class="policy.enabled ? 'good' : ''"
                ><i />{{ t(policy.enabled ? '启用' : '停用') }}</span
              ></header
            ><div class="policy-tags"
              ><span v-if="policy.region">{{ formatRegion(policy.region) }}</span
              ><span
                v-for="service in policy.services"
                :key="service"
                >{{ serviceLabel(service) }}</span
              ><span
                v-for="target in policy.custom_targets || []"
                :key="`custom-${target.name}`"
                >{{ target.name || t('自定义目标') }}</span
              ><span
                v-if="
                  !policy.region && !policy.services.length && !(policy.custom_targets || []).length
                "
                >{{ t('全局候选') }}</span
              ></div
            ><dl
              ><div
                ><dt>{{ t('保留') }}</dt
                ><dd>{{ t('{p0} 个', { p0: policy.keep }) }}</dd></div
              ><div
                ><dt>{{ t('单源上限') }}</dt
                ><dd>{{ t('{p0} 个', { p0: policy.per_source }) }}</dd></div
              ><div
                ><dt>{{ t('每批') }}</dt
                ><dd>{{ t('{p0} 项', { p0: policy.batch_size }) }}</dd></div
              ></dl
            ><footer
              ><button
                :title="
                  activeBatch
                    ? t('已有批次正在执行，当前不能提交新批次')
                    : t('运行{p0}整批测速', { p0: policy.name })
                "
                @click="runSelectedPolicy(policy.id)"
                :disabled="saving || !!activeBatch || !policy.enabled"
                ><Play :size="14" />{{ t('测速') }}</button
              ><button @click="openPolicy(policy)"><Pencil :size="14" />{{ t('编辑') }}</button
              ><button
                v-if="policy.id !== 'ALL'"
                class="danger-action"
                @click="removePolicy(policy.id)"
                ><Trash2 :size="14" />{{ t('删除') }}</button
              ></footer
            ></article
          ></section
        >
      </div>

      <div
        v-else-if="mode === 'pool'"
        key="pool"
        class="steward-view"
      >
        <div class="steward-heading-row"
          ><div
            ><h2>{{ t('高可用节点') }}</h2
            ><p>{{
              t('这里只显示有新鲜基础成功证据的脱敏节点。原始地址、凭据和订阅密钥不会进入面板。')
            }}</p></div
          ><div class="heading-meta"
            ><Clock3 :size="15" />{{
              t('更新于 {p0} · {p1} 个活跃节点', {
                p0: formatTime(poolBoard?.at),
                p1: poolBoard?.total ?? 0,
              })
            }}</div
          ></div
        >
        <div class="pool-toolbar"
          ><div
            class="segmented"
            role="group"
            :aria-label="t('节点策略筛选')"
            ><button
              :class="{ selected: !selectedPolicy }"
              @click="selectedPolicy = ''"
              >{{ t('全部') }} <b>{{ poolBoard?.total || 0 }}</b></button
            ><button
              v-for="policy in policyBoard?.policies || []"
              :key="policy.id"
              :class="{ selected: selectedPolicy === policy.id }"
              @click="selectedPolicy = policy.id"
              >{{ policy.name }}</button
            ></div
          ><span class="muted-text"><Wifi :size="14" /> {{ t('只显示活跃节点') }}</span></div
        >
        <section class="steward-panel pool-panel"
          ><div
            v-if="!selectedPool.length"
            class="steward-empty"
            ><Layers3 :size="24" /><strong>{{ t('暂无符合策略的健康节点') }}</strong
            ><p>{{ t('先刷新来源或启动一轮策略测速。') }}</p></div
          ><div
            v-else
            class="pool-table-wrap"
            ><table class="pool-table"
              ><thead
                ><tr
                  ><th>{{ t('节点') }}</th
                  ><th>{{ t('来源') }}</th
                  ><th>{{ t('地区') }}</th
                  ><th>{{ t('协议') }}</th
                  ><th>{{ t('延迟') }}</th
                  ><th>{{ t('成功率') }}</th
                  ><th>{{ t('策略') }}</th
                  ><th>{{ t('复测') }}</th></tr
                ></thead
              ><tbody
                ><tr
                  v-for="node in selectedPool"
                  :key="node.id"
                  ><td
                    ><button
                      class="node-detail-trigger"
                      @click="openNodeDetails(node)"
                    >
                      <strong>{{ node.name }}</strong
                      ><small class="mono">{{ node.id }}</small>
                    </button></td
                  ><td>{{ node.source }}</td
                  ><td
                    ><span class="plain-chip">{{ node.region }}</span></td
                  ><td class="mono">{{ node.protocol }}</td
                  ><td class="mono">{{ node.delay_ms ? `${node.delay_ms} ms` : '—' }}</td
                  ><td class="mono">{{
                    node.success_rate == null ? '—' : `${Math.round(node.success_rate * 100)}%`
                  }}</td
                  ><td
                    ><span
                      v-for="policy in node.policies"
                      :key="policy"
                      class="plain-chip"
                      >{{ policy }}</span
                    ></td
                  ><td
                    ><button
                      class="icon-action"
                      :disabled="saving || !!activeBatch"
                      :title="
                        activeBatch
                          ? t('已有批次正在执行')
                          : t('提交复测批次（策略：{p0}）', { p0: selectedPolicy || 'ALL' })
                      "
                      :aria-label="t('复测 {p0}', { p0: node.name })"
                      @click="requestRetest(node)"
                      ><RefreshCw :size="15" /><span class="action-label">{{
                        t('复测')
                      }}</span></button
                    ></td
                  ></tr
                ></tbody
              ></table
            ></div
          ></section
        >
      </div>

      <div
        v-else
        key="publish"
        class="steward-view"
      >
        <div class="steward-heading-row"
          ><div
            ><h2>{{ t('发布到 Open-Box') }}</h2
            ><p>{{
              t('Open-Box 只拉取这条 Steward 输出，分流规则和运行时选路继续由 Open-Box 管理。')
            }}</p></div
          ><span
            class="status-chip"
            :class="publishFresh ? 'good' : 'warning'"
            ><i />{{ t(publishFresh ? '发布有效' : '等待发布') }}</span
          ></div
        >
        <section class="publish-hero steward-panel"
          ><div class="publish-hero-icon"><Send :size="22" /></div
          ><div
            ><strong>{{
              t('{p0} 个高可用节点', { p0: publishFresh ? (feed?.total ?? '—') : '—' })
            }}</strong
            ><p v-if="publishFresh"
              >{{
                t('ALL 高可用池 · {p0} 个节点通过发布闸门 · 有效至', {
                  p0: feed?.counts?.ALL ?? 0,
                })
              }}
              {{ formatTime(feed?.expires) }}</p
            ><p v-else>{{ unavailableLabel }}</p></div
          ><button
            class="steward-outline"
            :disabled="loading"
            @click="refresh"
            ><RefreshCw :size="15" />{{ t('刷新发布状态') }}</button
          ></section
        >
        <div class="publish-grid"
          ><article class="publish-card publish-openbox"
            ><header
              ><div class="device-icon"><Layers3 :size="20" /></div
              ><div
                ><strong>Open-Box</strong><small>{{ t('局域网 · Clash YAML') }}</small></div
              ></header
            ><p>{{
              t('Steward 只向 Open-Box 提供高可用输出，分流和运行时选路继续由 Open-Box 管理。')
            }}</p
            ><span
              class="publish-downstream"
              :class="{ waiting: !publishFresh }"
              ><i />{{
                t('下游状态：{p0}', { p0: t(publishFresh ? '已发布给 Open-Box' : '等待有效发布') })
              }}</span
            ></article
          ></div
        >
        <section class="steward-panel publish-details"
          ><div
            ><span>{{ t('最近生成') }}</span
            ><strong>{{ formatTime(feed?.at) }}</strong></div
          ><div
            ><span>{{ t('节点总数') }}</span
            ><strong>{{ feed?.total ?? '—' }}</strong></div
          ><div
            ><span>{{ t('冷却来源') }}</span
            ><strong>{{ feed?.cooling ?? '—' }}</strong></div
          ><div
            ><span>{{ t('业务视图') }}</span
            ><strong>{{
              t('{p0} 个', { p0: Object.keys(feed?.counts || {}).length })
            }}</strong></div
          ><div
            v-if="publicationRevision"
            class="publish-revision"
            ><span>{{ t('修订版本') }}</span
            ><strong class="mono">{{ publicationRevision.slice(0, 12) }}…</strong></div
          ><div class="publish-policy-counts"
            ><span>{{ t('各策略节点数') }}</span>
            <span
              v-for="(count, id) in feed?.counts || {}"
              :key="id"
              class="plain-chip"
              >{{ id }} · {{ count }}</span
            >
          </div></section
        >
      </div>
    </Transition>

    <AppDialog
      class="steward-drawer"
      :open="sourceDrawer"
      :locked="saving"
      aria-labelledby="source-drawer-title"
      @close="closeSource()"
      ><header class="drawer-header"
        ><div
          ><h2 id="source-drawer-title">{{
            t(state.editingSource.value ? '编辑订阅源' : '添加订阅源')
          }}</h2></div
        ><button
          class="icon-action"
          :aria-label="t('关闭')"
          @click="closeSource()"
          ><X :size="18" /></button></header
      ><div class="drawer-tabs"
        ><span class="active">{{ t('订阅') }}</span
        ><span>{{ t('策略范围') }}</span
        ><span>{{ t('高级') }}</span></div
      ><form
        id="steward-source-form"
        class="drawer-form"
        novalidate
        @submit.prevent="submitSource"
        ><p
          v-if="fault"
          class="steward-alert error drawer-alert"
          role="alert"
        >
          {{ translateMessage(fault) }}
        </p>
        <label
          >{{ t('订阅名称')
          }}<input
            v-model="sourceDraft.name"
            required
            maxlength="48"
            autofocus
            :placeholder="t('例如，家庭主订阅')" /></label
        ><label
          >{{ t('订阅链接')
          }}<input
            v-model="sourceDraft.url"
            :required="!state.editingSource.value"
            type="url"
            inputmode="url"
            autocomplete="off"
            spellcheck="false"
            maxlength="4096"
            :placeholder="state.editingSource.value ? t('留空保留原地址') : 'https://…'" /></label
        ><p class="drawer-help">{{
          t('仅支持公网 HTTPS Clash / Mihomo YAML 直链。Steward 会先解析，再按批次验证。')
        }}</p
        ><label class="switch-line"
          ><input
            v-model="sourceDraft.enabled"
            type="checkbox"
          /><span>{{ t('参与筛选和发布') }}</span></label
        ></form
      ><footer class="drawer-footer"
        ><button
          type="button"
          :disabled="saving"
          @click="closeSource()"
          >{{ t('取消') }}</button
        ><button
          type="submit"
          form="steward-source-form"
          class="steward-primary"
          :disabled="saving"
          >{{ t(saving ? '保存中…' : '保存订阅') }}</button
        ></footer
      ></AppDialog
    >

    <AppDialog
      class="steward-drawer"
      :open="policyDrawer"
      :locked="saving"
      aria-labelledby="policy-drawer-title"
      @close="closePolicy()"
      ><header class="drawer-header"
        ><div
          ><h2 id="policy-drawer-title">{{
            t(state.editingPolicyId.value ? '编辑测速策略' : '新建测速策略')
          }}</h2></div
        ><button
          class="icon-action"
          :aria-label="t('关闭')"
          @click="closePolicy()"
          ><X :size="18" /></button></header
      ><div class="drawer-tabs"
        ><span class="active">{{ t('策略') }}</span
        ><span>{{ t('测试目标') }}</span
        ><span>{{ t('高级') }}</span></div
      ><form
        id="steward-policy-form"
        class="drawer-form"
        novalidate
        @submit.prevent="savePolicyDraft"
        ><p
          v-if="fault"
          class="steward-alert error drawer-alert"
          role="alert"
        >
          {{ translateMessage(fault) }}
        </p>
        <div class="form-grid"
          ><label
            >{{ t('策略标识')
            }}<input
              v-model="policyDraft.id"
              :disabled="policyDraft.id === 'ALL'"
              required
              maxlength="16"
              :placeholder="t('例如 AI')" /></label
          ><label
            >{{ t('显示名称')
            }}<input
              v-model="policyDraft.name"
              required
              maxlength="32"
              :placeholder="t('例如 AI 通用')" /></label></div
        ><label
          >{{ t('地区范围')
          }}<select v-model="policyDraft.region"
            ><option
              v-for="region in regions"
              :key="region"
              :value="region"
              >{{ region ? formatRegion(region) : t('全部地区') }}</option
            ></select
          ></label
        ><fieldset
          ><legend>{{ t('服务测试目标') }}</legend
          ><div class="service-pills"
            ><button
              v-for="[id, label] in services"
              :key="id"
              type="button"
              :class="{ selected: policyDraft.services.includes(id) }"
              :aria-pressed="policyDraft.services.includes(id)"
              @click="toggleService(id)"
              ><Check
                v-if="policyDraft.services.includes(id)"
                :size="13"
              />{{ label }}</button
            ></div
          ></fieldset
        ><fieldset class="custom-target-fieldset"
          ><legend
            >{{ t('自定义 HTTPS 目标') }} <small>{{ t('（可选，最多 8 个）') }}</small
            ><button
              type="button"
              class="add-target-button"
              :disabled="(policyDraft.custom_targets || []).length >= 8"
              @click="addCustomTarget"
              ><Plus :size="13" />{{ t('添加目标') }}</button
            ></legend
          ><div
            v-if="policyDraft.custom_targets.length"
            class="custom-target-list"
            ><div
              v-for="(target, index) in policyDraft.custom_targets"
              :key="index"
              class="custom-target-row"
              ><div class="form-grid"
                ><label
                  >{{ t('目标名称')
                  }}<input
                    v-model="target.name"
                    maxlength="48"
                    :placeholder="t('例如，公司 API')" /></label
                ><label
                  >{{ t('HTTPS 地址')
                  }}<input
                    v-model="target.url"
                    type="url"
                    inputmode="url"
                    maxlength="2048"
                    placeholder="https://example.com/health" /></label></div
              ><div class="form-grid three"
                ><label
                  >{{ t('期望状态码')
                  }}<input
                    v-model.number="target.expected_status"
                    type="number"
                    min="100"
                    max="599" /></label
                ><label
                  >{{ t('超时（毫秒）')
                  }}<input
                    v-model.number="target.timeout_ms"
                    type="number"
                    min="500"
                    max="15000"
                    step="100" /></label
                ><button
                  type="button"
                  class="remove-target-button"
                  @click="removeCustomTarget(index)"
                  ><Trash2 :size="14" />{{ t('移除') }}</button
                ></div
              ></div
            ></div
          ><p
            v-else
            class="drawer-help custom-target-empty"
            >{{
              t('可填写你实际关心的公网 HTTPS 健康检查地址。保存后会和固定服务一起参与节点筛选。')
            }}</p
          ><p class="drawer-help">{{
            t(
              '只允许公网 HTTPS 地址；禁止内网地址、账号信息和非 443 端口。状态码默认 200，超时范围为 500–15000 毫秒。',
            )
          }}</p></fieldset
        ><div class="form-grid three">
          <NumberStepper
            id="policy-keep"
            v-model="policyDraft.keep"
            :label="t('保留节点')"
            :min="1"
            :max="128"
          />
          <NumberStepper
            id="policy-per-source"
            v-model="policyDraft.per_source"
            :label="t('单源上限')"
            :min="1"
            :max="32"
          />
          <NumberStepper
            id="policy-batch-size"
            v-model="policyDraft.batch_size"
            :label="t('每批测试')"
            :min="1"
            :max="100"
          /> </div
        ><label class="switch-line"
          ><input
            v-model="policyDraft.enabled"
            type="checkbox"
          /><span>{{ t('启用这条策略') }}</span></label
        ><p class="drawer-help">{{
          t(
            'ALL 必须保留，用于保护 Open-Box 输出。业务和地区策略只影响筛选与展示，不会把空策略发布出去。',
          )
        }}</p></form
      ><footer class="drawer-footer"
        ><button
          :disabled="saving"
          @click="closePolicy()"
          >{{ t('取消') }}</button
        ><button
          type="submit"
          form="steward-policy-form"
          class="steward-primary"
          :disabled="saving"
          >{{ t(saving ? '保存中…' : '保存策略') }}</button
        ></footer
      ></AppDialog
    >

    <AppDialog
      class="confirm-card"
      role="alertdialog"
      :open="!!confirmation"
      aria-labelledby="confirm-title"
      @close="settleConfirmation(false)"
    >
      <template v-if="confirmation">
        <span class="confirm-icon"
          ><Trash2
            :size="18"
            aria-hidden="true"
        /></span>
        <div class="confirm-copy">
          <h2 id="confirm-title">{{ t(confirmation.title) }}</h2>
          <p>{{ translateMessage(confirmation.message) }}</p>
        </div>
        <footer>
          <button
            type="button"
            @click="settleConfirmation(false)"
            >{{ t('取消') }}</button
          >
          <button
            type="button"
            class="danger-confirm"
            @click="settleConfirmation(true)"
            >{{ t('确认') }}</button
          >
        </footer>
      </template>
    </AppDialog>
    <AppDialog
      class="confirm-card retest-confirm-card"
      :open="!!pendingRetest"
      aria-labelledby="retest-title"
      @close="pendingRetest = undefined"
    >
      <span class="confirm-icon retest-icon"
        ><RefreshCw
          :size="18"
          aria-hidden="true"
      /></span>
      <div class="confirm-copy">
        <h2 id="retest-title">{{ t('确认复测') }}</h2>
        <p v-if="pendingRetest">{{
          t('复测「{p0}」会运行「{p1}」策略的整批测速（每批 {p2} 个候选），不只检测这一个节点。', {
            p0: pendingRetest.node.name,
            p1:
              policyBoard?.policies.find((item) => item.id === pendingRetest?.policy)?.name ||
              pendingRetest.policy,
            p2:
              policyBoard?.policies.find((item) => item.id === pendingRetest?.policy)?.batch_size ||
              '—',
          })
        }}</p>
      </div>
      <footer>
        <button
          type="button"
          @click="pendingRetest = undefined"
          >{{ t('取消') }}</button
        >
        <button
          type="button"
          class="steward-primary"
          :disabled="saving || !!activeBatch"
          :title="activeBatch ? t('期间不能提交新批次') : undefined"
          @click="confirmRetest"
          >{{ t('开始测速') }}</button
        >
      </footer>
    </AppDialog>
    <AppDialog
      class="node-detail-dialog"
      :open="!!selectedNode"
      aria-labelledby="node-detail-title"
      @close="selectedNode = undefined"
    >
      <header class="drawer-header"
        ><div
          ><h2 id="node-detail-title">{{ t('节点详情') }}</h2
          ><p v-if="selectedNode">{{ selectedNode.name }}</p></div
        ><button
          class="icon-action"
          :aria-label="t('关闭')"
          @click="selectedNode = undefined"
          ><X :size="18" /></button
      ></header>
      <dl
        v-if="selectedNode"
        class="node-detail-grid"
      >
        <div
          ><dt>{{ t('来源') }}</dt
          ><dd>{{ selectedNode.source }}</dd></div
        >
        <div
          ><dt>{{ t('地区') }}</dt
          ><dd>{{ formatRegion(selectedNode.region) }}</dd></div
        >
        <div
          ><dt>{{ t('协议') }}</dt
          ><dd>{{ selectedNode.protocol }}</dd></div
        >
        <div
          ><dt>{{ t('评分') }}</dt
          ><dd>{{ selectedNode.score ?? '—' }}</dd></div
        >
        <div
          ><dt>{{ t('延迟') }}</dt
          ><dd>{{ selectedNode.delay_ms ? `${selectedNode.delay_ms} ms` : '—' }}</dd></div
        >
        <div
          ><dt>{{ t('成功率') }}</dt
          ><dd>{{
            selectedNode.success_rate == null
              ? '—'
              : `${Math.round(selectedNode.success_rate * 100)}%`
          }}</dd></div
        >
        <div class="node-detail-wide"
          ><dt>{{ t('最近探测') }}</dt
          ><dd>{{ formatTime(selectedNode.last_probe) }}</dd></div
        >
        <div class="node-detail-wide"
          ><dt>{{ t('已验证策略') }}</dt
          ><dd
            ><span
              v-for="policy in verifiedPolicies(selectedNode)"
              :key="policy"
              class="plain-chip"
              >{{ policy }}</span
            ><span v-if="!verifiedPolicies(selectedNode).length">—</span></dd
          ></div
        >
        <div
          v-if="selectedNode.attempts != null"
          class="node-detail-wide"
          ><dt>{{ t('探测次数 / 成功次数') }}</dt
          ><dd>{{ selectedNode.attempts }} / {{ selectedNode.successes ?? '—' }}</dd></div
        >
        <div
          v-if="selectedNode.consecutive_failures"
          class="node-detail-wide"
          ><dt>{{ t('连续失败') }}</dt
          ><dd>{{ t('{p0} 次', { p0: selectedNode.consecutive_failures }) }}</dd></div
        >
      </dl>
    </AppDialog>
  </section>
</template>

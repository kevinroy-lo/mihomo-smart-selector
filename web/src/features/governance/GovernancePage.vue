<script setup lang="ts">
import { computed, ref } from 'vue'
import { CheckCircle2, Inbox, LoaderCircle, Pause, Play, RefreshCw, WifiOff } from '@lucide/vue'
import GovernanceBudget from './GovernanceBudget.vue'
import GovernanceCandidates from './GovernanceCandidates.vue'
import GovernanceEvents from './GovernanceEvents.vue'
import GovernancePolicies from './GovernancePolicies.vue'
import GovernanceSources from './GovernanceSources.vue'
import { count, formatTime, queueNotice } from './presentation'
import { useGovernance } from './useGovernance'

const {
  snapshot,
  loading,
  readError,
  actionError,
  message,
  busy,
  online,
  writable,
  canProbe,
  now,
  refresh,
  saveSettings,
  reconcile,
  probe,
  savePolicies,
} = useGovernance()
const tabs = [
  { id: 'sources', label: '订阅来源' },
  { id: 'events', label: '事件' },
  { id: 'diagnostics', label: '诊断' },
] as const
const activeTab = ref<(typeof tabs)[number]['id']>('sources')
const diagnosticsTabs = [
  { id: 'candidates', label: '候选明细' },
  { id: 'policies', label: '策略设置' },
  { id: 'budget', label: '验证预算' },
] as const
const diagnosticsTab = ref<(typeof diagnosticsTabs)[number]['id']>('candidates')
const candidateSource = ref('')
const paused = computed(
  () => snapshot.value && (!snapshot.value.enabled || !snapshot.value.settings.enabled),
)
const freshConnection = computed(
  () => snapshot.value?.connected && !readError.value && online.value,
)
const queueWarning = computed(() => (snapshot.value ? queueNotice(snapshot.value.queue) : ''))
const queueActive = computed(
  () => !!snapshot.value && snapshot.value.queue.pending + snapshot.value.queue.deferred > 0,
)
function openCandidates(source = '') {
  candidateSource.value = source
  activeTab.value = 'diagnostics'
  diagnosticsTab.value = 'candidates'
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
function diagnosticsKey(event: KeyboardEvent, index: number) {
  let next: number | undefined
  const total = diagnosticsTabs.length
  if (event.key === 'ArrowRight') next = (index + 1) % total
  if (event.key === 'ArrowLeft') next = (index - 1 + total) % total
  if (event.key === 'Home') next = 0
  if (event.key === 'End') next = total - 1
  if (next === undefined) return
  event.preventDefault()
  diagnosticsTab.value = diagnosticsTabs[next]!.id
  document.getElementById(`gov-diag-tab-${diagnosticsTab.value}`)?.focus()
}
</script>

<template>
  <div
    class="governance"
    lang="zh-CN"
  >
    <section
      class="gov-status-bar"
      aria-label="连接与治理状态"
    >
      <div class="gov-status-main">
        <div
          class="gov-connection"
          :class="{ 'is-connected': freshConnection }"
        >
          <span
            class="gov-connection-dot"
            aria-hidden="true"
          ></span>
          <strong>{{
            !snapshot
              ? '等待读取'
              : readError || !online
                ? '连接待确认'
                : snapshot.connected
                  ? 'Controller 已连接'
                  : 'Controller 未连接'
          }}</strong>
          <span
            v-if="snapshot"
            class="gov-badge"
            :class="paused ? 'cooling' : 'healthy'"
          >
            {{ readError || !online ? '治理状态待确认' : paused ? '治理已暂停' : '治理已启用' }}
          </span>
        </div>
        <div class="gov-data-time"
          >数据时间
          <time :datetime="snapshot?.updated_at || undefined">{{
            formatTime(snapshot?.updated_at, '未上报')
          }}</time></div
        >
      </div>
      <div
        class="gov-command-actions"
        aria-label="常用操作"
      >
        <button
          class="gov-button"
          :disabled="loading || !!busy"
          @click="refresh()"
        >
          <RefreshCw
            :size="16"
            :class="{ 'gov-spinning': loading }"
            aria-hidden="true"
          />刷新数据
        </button>
        <button
          class="gov-button"
          :disabled="!snapshot || !!busy || !!readError || !online"
          @click="saveSettings({ enabled: !!paused })"
        >
          <Play
            v-if="paused"
            :size="16"
            aria-hidden="true"
          /><Pause
            v-else
            :size="16"
            aria-hidden="true"
          />
          {{ busy === 'settings' ? '核对中…' : paused ? '恢复治理' : '暂停治理' }}
        </button>
      </div>
    </section>

    <div
      v-if="readError"
      class="gov-notice gov-error"
      role="alert"
    >
      <WifiOff
        :size="18"
        aria-hidden="true"
      />
      <div
        ><strong>读取失败</strong><p>{{ readError }}</p
        ><small v-if="snapshot">保留上次快照，状态可能已变化；操作已锁定。</small></div
      >
    </div>
    <div
      v-if="!online"
      class="gov-notice gov-warning"
      role="status"
      >网络已断开，恢复后重新读取。</div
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
      ><strong>后台提示</strong><span>{{ snapshot.last_error }}</span></div
    >

    <div
      v-if="!snapshot"
      class="gov-panel gov-initial-state"
      :aria-busy="loading"
    >
      <LoaderCircle
        v-if="loading"
        :size="22"
        class="gov-spinning"
        aria-hidden="true"
      />
      <Inbox
        v-else
        :size="22"
        aria-hidden="true"
      />
      <h2>{{ loading ? '正在读取' : '暂无治理数据' }}</h2>
      <p>{{ loading ? '正在向服务读取治理快照。' : '读取成功后显示来源、候选与验证预算。' }}</p>
      <button
        class="gov-button gov-primary"
        :disabled="loading"
        @click="refresh()"
      >
        重新读取
      </button>
    </div>
    <template v-else>
      <section
        class="gov-summary"
        aria-label="治理概况"
      >
        <article class="gov-panel"
          ><h2>健康节点</h2
          ><strong class="gov-summary-number good">{{ count(snapshot.summary.healthy) }}</strong
          ><p class="gov-muted">待验证 {{ count(snapshot.summary.unknown) }}</p></article
        >
        <article class="gov-panel"
          ><h2>订阅来源</h2
          ><strong class="gov-summary-number">{{ count(snapshot.summary.subscriptions) }}</strong
          ><p class="gov-muted">节点记录 {{ count(snapshot.summary.nodes) }}</p></article
        >
        <article class="gov-panel"
          ><h2>治理排队</h2
          ><strong
            class="gov-summary-number"
            :class="{ warning: queueActive }"
            >{{ count(snapshot.queue.pending) }}</strong
          ><p class="gov-muted"
            >验证中 {{ count(snapshot.queue.running) }} · 延后
            {{ count(snapshot.queue.deferred) }}</p
          ></article
        >
        <article class="gov-panel"
          ><h2>Open-Box 后台</h2
          ><strong
            class="gov-summary-number"
            :class="{ 'is-text': snapshot.queue.openbox_background == null }"
            >{{
              snapshot.queue.openbox_background == null
                ? '未上报'
                : count(snapshot.queue.openbox_background)
            }}</strong
          ><p class="gov-muted">独立任务，不受治理预算控制</p></article
        >
      </section>
      <div
        v-if="queueWarning"
        class="gov-notice gov-warning"
        role="status"
        >{{ queueWarning }}</div
      >
      <section class="gov-workbench">
          <div class="gov-between">
            <p class="gov-muted">仅管理候选与推荐，不代表生产选路已联动。</p>
            <button
              class="gov-button"
              :disabled="!writable || !snapshot.enabled"
              @click="reconcile"
              ><RefreshCw
                :size="16"
                :class="{ 'gov-spinning': busy === 'reconcile' }"
                aria-hidden="true"
              />{{ busy === 'reconcile' ? '提交中…' : '重新发现来源' }}</button
            >
          </div>
          <div
            class="gov-tabs"
            role="tablist"
            aria-label="高级管理视图"
          >
            <button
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
              >{{ tab.label }}</button
            >
          </div>
          <div
            :id="`gov-panel-${activeTab}`"
            class="gov-tab-panel"
            role="tabpanel"
            :aria-labelledby="`gov-tab-${activeTab}`"
            tabindex="0"
          >
            <GovernanceSources
              v-if="activeTab === 'sources'"
              :subscriptions="snapshot.subscriptions"
              :now="now"
              @candidates="openCandidates"
            />
            <GovernanceEvents
              v-else-if="activeTab === 'events'"
              :events="snapshot.events"
            />
            <div
              v-else
              class="gov-diagnostics"
            >
              <div
                class="gov-segments"
                role="tablist"
                aria-label="诊断视图"
              >
                <button
                  v-for="(view, index) in diagnosticsTabs"
                  :id="`gov-diag-tab-${view.id}`"
                  :key="view.id"
                  class="gov-segment"
                  role="tab"
                  :aria-selected="diagnosticsTab === view.id"
                  :aria-controls="`gov-diag-panel-${view.id}`"
                  :tabindex="diagnosticsTab === view.id ? 0 : -1"
                  @click="diagnosticsTab = view.id"
                  @keydown="diagnosticsKey($event, index)"
                  >{{ view.label }}</button
                >
              </div>
              <div
                :id="`gov-diag-panel-${diagnosticsTab}`"
                class="gov-diag-panel"
                role="tabpanel"
                :aria-labelledby="`gov-diag-tab-${diagnosticsTab}`"
                tabindex="0"
              >
                <GovernanceCandidates
                  v-if="diagnosticsTab === 'candidates'"
                  :nodes="snapshot.nodes"
                  :subscriptions="snapshot.subscriptions"
                  :initial-source="candidateSource"
                  :now="now"
                  :busy="busy"
                  :can-probe="canProbe"
                  @probe="probe"
                />
                <GovernancePolicies
                  v-else-if="diagnosticsTab === 'policies'"
                  :data="snapshot"
                  :busy="busy"
                  :editable="writable"
                  :save="savePolicies"
                />
                <GovernanceBudget
                  v-else
                  :data="snapshot"
                  :busy="busy"
                  :editable="!readError && online"
                  :save="saveSettings"
                />
              </div>
            </div>
          </div>
      </section>
    </template>
  </div>
</template>

<style scoped src="./governance.css"></style>
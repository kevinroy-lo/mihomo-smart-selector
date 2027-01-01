<script setup lang="ts">
import { computed, ref } from 'vue'
import type { PolicyDocument, ProbePolicy, SubscriptionsOverview } from '../api'
import { runPolicy } from '../api'
import { BIZ_LABEL, Icon, STATE_LABEL, pct } from '../shared'

const props = defineProps<{
  policies: PolicyDocument | null
  overview: SubscriptionsOverview | null
}>()

const emit = defineEmits<{ change: [] }>()
const requestedPolicy = ref('')
const requestNote = ref('')
const requestError = ref('')
async function probePolicy(p: ProbePolicy) {
  if (requestedPolicy.value) return
  requestedPolicy.value = p.id
  requestNote.value = ''
  requestError.value = ''
  try {
    await runPolicy(p.id)
    requestNote.value = `${p.name} 专项批次已排队；优先检测基础健康节点，结果由后续真实探测回填。`
    emit('change')
  } catch (e) {
    requestError.value = e instanceof Error ? e.message : '提交失败'
  } finally {
    requestedPolicy.value = ''
  }
}
const coverage = computed(() => props.policies?.probe_status)
const query = ref('')
const status = ref<'all' | 'enabled' | 'disabled'>('all')

const policyRows = computed(() => props.policies?.policies || [])
const businessPolicies = computed(() =>
  policyRows.value.filter(
    (p) => p.enabled && ((p.services || []).length || (p.custom_targets || []).length),
  ),
)
const subs = computed(() => props.overview?.subscriptions || [])

function scopeLabel(p: ProbePolicy): string {
  return (
    p.region ||
    (p.services?.length
      ? p.services.join(' / ')
      : p.custom_targets?.map((t) => t.name).join(' / ')) ||
    '全局'
  )
}

function policyFlags(p: ProbePolicy): string[] {
  const flags: string[] = []
  if (!p.enabled) flags.push('已停用')
  if (p.per_source > p.keep) flags.push('单源上限高于保留上限')
  return flags
}

const counts = computed(() => ({
  all: policyRows.value.length,
  enabled: policyRows.value.filter((p) => p.enabled).length,
  disabled: policyRows.value.filter((p) => !p.enabled).length,
}))

const filtered = computed(() => {
  const needle = query.value.trim().toLowerCase()
  return policyRows.value.filter((p) => {
    if (status.value === 'enabled' && !p.enabled) return false
    if (status.value === 'disabled' && p.enabled) return false
    if (!needle) return true
    const text = [
      p.id,
      p.name,
      p.region || '',
      ...(p.services || []),
      ...(p.custom_targets || []).map((t) => t.name),
    ].join(' ')
    return text.toLowerCase().includes(needle)
  })
})

type ConfigCheck = { key: string; level: 'warn' | 'info'; title: string; detail: string }

const checks = computed<ConfigCheck[]>(() => {
  const items: ConfigCheck[] = []
  const rows = policyRows.value
  for (const p of rows) {
    if (p.per_source > p.keep) {
      items.push({
        key: 'cap-' + p.id,
        level: 'warn',
        title: `${p.id} · ${p.name} 单源上限高于保留上限`,
        detail: `单源 ${p.per_source} / 保留 ${p.keep}，实际成员数会被保留上限截断`,
      })
    }
    if (!p.enabled) {
      items.push({
        key: 'off-' + p.id,
        level: 'info',
        title: `${p.id} · ${p.name} 已停用`,
        detail: '不参与下一轮测速与发布；已发布成员会在下次发布移除',
      })
    }
  }
  const scopes = new Map<string, string[]>()
  for (const p of rows) {
    const scope = scopeLabel(p)
    if (scope === '全局') continue
    scopes.set(scope, [...(scopes.get(scope) || []), p.id])
  }
  for (const [scope, ids] of scopes) {
    if (ids.length > 1) {
      items.push({
        key: 'dup-' + scope,
        level: 'info',
        title: `覆盖范围重复：${scope}`,
        detail: `${ids.join(' / ')} 使用相同范围，测速目标一致`,
      })
    }
  }
  return items
})

const batch = computed(() => props.policies?.batch || null)
const batchLabel = computed(() => {
  const value = batch.value?.status || ''
  if (value === 'running') return '运行中'
  if (value === 'completed') return '已完成'
  if (value === 'failed') return '失败'
  return value || '—'
})
const batchClass = computed(() => {
  const value = batch.value?.status
  if (value === 'running') return 'degraded'
  if (value === 'completed') return 'ok'
  if (value === 'failed') return 'expired'
  return 'muted'
})

const stateRows = computed(() => {
  const totals = new Map<string, number>()
  for (const s of subs.value) totals.set(s.state, (totals.get(s.state) || 0) + 1)
  return ['ok', 'degraded', 'untested', 'dead', 'expired', 'paused']
    .filter((key) => totals.get(key))
    .map((key) => ({ key, label: STATE_LABEL[key] || key, count: totals.get(key) || 0 }))
})
const attentionCount = computed(
  () =>
    subs.value.filter(
      (s) =>
        s.state === 'untested' ||
        s.state === 'dead' ||
        s.state === 'expired' ||
        s.state === 'degraded',
    ).length,
)
</script>

<template>
  <header class="head">
    <div>
      <p class="eyebrow">Settings</p>
      <h1>设置</h1>
      <p class="sub">策略配额、订阅状态与面板信息</p>
    </div>
  </header>

  <section
    class="panel business-probes"
    aria-labelledby="business-probes-title"
  >
    <div class="panel-head"
      ><h2 id="business-probes-title">业务探测证据</h2
      ><span class="hint">基础健康节点 · 非发布数量</span></div
    >
    <div class="panel-body">
      <p class="hint">未测不会算作失败。已测通过只表示目标可达，最终发布还受稳定性与配额约束。</p>
      <div
        v-for="p in businessPolicies"
        :key="p.id"
        class="probe-evidence-row"
        :data-policy="p.id"
      >
        <div class="probe-evidence-title"
          ><b>{{ p.name }}</b
          ><span class="hint">{{
            p.custom_targets
              .map((t) => `${t.url} · HTTP ${t.expected_status} · ${t.timeout_ms}ms`)
              .join(' / ') || scopeLabel(p)
          }}</span></div
        >
        <div
          v-if="coverage?.policies[p.id]"
          class="probe-evidence-counts"
          aria-live="polite"
        >
          <span class="st muted">未测 {{ coverage.policies[p.id].unmeasured }}</span>
          <span class="st ok">已测通过 {{ coverage.policies[p.id].passed }}</span>
          <span class="st dead">已测未通过 {{ coverage.policies[p.id].failed }}</span>
          <span class="hint"
            >过期 {{ coverage.policies[p.id].stale }} · 待完成
            {{ coverage.policies[p.id].pending }} · 基础健康
            {{ coverage.policies[p.id].base_healthy }}</span
          >
        </div>
        <span
          v-else
          class="hint"
          >探测证据暂缺，不能判定成功或失败</span
        >
        <button
          class="btn"
          :disabled="!!requestedPolicy || batch?.status === 'running'"
          :aria-busy="requestedPolicy === p.id"
          @click="probePolicy(p)"
          ><Icon
            name="refresh"
            :class="{ 'busy-icon': requestedPolicy === p.id }"
          />{{ requestedPolicy === p.id ? '提交中…' : `专项测速 ${p.name}` }}</button
        >
      </div>
      <p
        v-if="requestNote"
        role="status"
        >{{ requestNote }}</p
      >
      <p
        v-if="requestError"
        class="err-box"
        role="alert"
        >{{ requestError }}</p
      >
    </div>
  </section>

  <div class="panel">
    <div class="panel-head"
      ><h2>策略与配额</h2><span class="hint">{{ policyRows.length }} 条策略</span></div
    >
    <div class="toolbar">
      <div class="left">
        <div class="tabs">
          <button
            type="button"
            :class="{ active: status === 'all' }"
            @click="status = 'all'"
            >全部<b>{{ counts.all }}</b></button
          >
          <button
            type="button"
            :class="{ active: status === 'enabled' }"
            @click="status = 'enabled'"
            >启用<b>{{ counts.enabled }}</b></button
          >
          <button
            type="button"
            :class="{ active: status === 'disabled' }"
            @click="status = 'disabled'"
            >停用<b>{{ counts.disabled }}</b></button
          >
        </div>
      </div>
      <label class="search">
        <Icon
          name="search"
          :size="14"
        />
        <input
          v-model="query"
          placeholder="搜索策略、地区或服务"
          aria-label="搜索策略"
        />
      </label>
    </div>
    <div class="desk-only tbl-wrap">
      <table class="tbl">
        <thead
          ><tr
            ><th>策略</th><th>名称</th><th>覆盖</th><th>保留上限</th><th>单源上限</th><th>状态</th
            ><th>核对</th></tr
          ></thead
        >
        <tbody>
          <tr
            v-for="p in filtered"
            :key="p.id"
          >
            <td class="num">{{ p.id }}</td>
            <td>{{ p.name }}</td>
            <td class="num">{{ scopeLabel(p) }}</td>
            <td class="num">{{ p.keep }}</td>
            <td class="num">{{ p.per_source }}</td>
            <td
              ><span
                class="st"
                :class="p.enabled ? 'ok' : 'muted'"
                ><i></i>{{ p.enabled ? '启用' : '停用' }}</span
              ></td
            >
            <td>
              <span
                v-if="policyFlags(p).length"
                class="flag warn"
                >{{ policyFlags(p).join(' · ') }}</span
              >
              <span
                v-else
                class="flag"
                >正常</span
              >
            </td>
          </tr>
          <tr v-if="!filtered.length">
            <td colspan="7"><div class="empty">没有符合条件的策略</div></td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="mob-only">
      <template v-if="filtered.length">
        <div
          v-for="p in filtered"
          :key="p.id"
          class="mcard"
        >
          <div class="mc-top"
            ><b>{{ p.name }}</b
            ><span
              class="st"
              :class="p.enabled ? 'ok' : 'muted'"
              ><i></i>{{ p.enabled ? '启用' : '停用' }}</span
            ></div
          >
          <div class="mc-host">{{ p.id }} · {{ scopeLabel(p) }}</div>
          <div class="mc-row"
            ><span class="num">保留 {{ p.keep }}</span
            ><span class="num">单源 {{ p.per_source }}</span></div
          >
          <div
            v-if="policyFlags(p).length"
            class="mc-flags"
          >
            <span
              v-for="flag in policyFlags(p)"
              :key="flag"
              class="flag warn"
              >{{ flag }}</span
            >
          </div>
        </div>
      </template>
      <div
        v-else
        class="empty"
        >没有符合条件的策略</div
      >
    </div>
  </div>

  <div class="panel">
    <div class="panel-head">
      <h2>配置核对</h2>
      <span class="hint">{{
        !policies ? '等待数据' : checks.length ? checks.length + ' 项提示' : '未发现配额冲突'
      }}</span>
    </div>
    <div class="panel-body">
      <div
        v-if="!policies"
        class="empty"
        >策略数据尚未读取，暂时无法核对</div
      >
      <div
        v-else-if="!checks.length"
        class="check-ok"
      >
        <span class="st ok"><i></i>正常</span>
        <span>保留上限、单源上限与覆盖范围没有发现冲突</span>
      </div>
      <ul
        v-else
        class="check-list"
      >
        <li
          v-for="c in checks"
          :key="c.key"
          :class="c.level"
        >
          <span class="check-tag">{{ c.level === 'warn' ? '注意' : '提示' }}</span>
          <div class="check-txt">
            <b>{{ c.title }}</b>
            <span>{{ c.detail }}</span>
          </div>
        </li>
      </ul>
    </div>
  </div>

  <div class="panel">
    <div class="panel-head"
      ><h2>最近测速批次</h2><span class="hint">{{ batch ? batchLabel : '暂无批次记录' }}</span></div
    >
    <div class="panel-body">
      <template v-if="batch">
        <div class="batch-top">
          <span
            class="st"
            :class="batchClass"
            ><i></i>{{ batchLabel }}</span
          >
          <span class="batch-count">{{ batch.completed }} / {{ batch.total }}</span>
        </div>
        <div class="ratio batch-bar"
          ><span class="bar"
            ><i :style="{ width: pct(batch.completed, batch.total) + '%' }"></i></span
        ></div>
        <p
          v-if="batch.error"
          class="batch-error"
          role="alert"
          >{{ batch.error }}</p
        >
      </template>
      <div
        v-else
        class="empty"
        >尚无测速批次记录</div
      >
    </div>
  </div>

  <div class="panel">
    <div class="panel-head"
      ><h2>订阅概览</h2><span class="hint">{{ subs.length }} 条</span></div
    >
    <div class="panel-body">
      <div class="form-grid">
        <div class="field">
          <label>订阅数</label>
          <input
            :value="subs.length"
            readonly
          />
        </div>
        <div class="field">
          <label>有可用节点</label>
          <input
            :value="subs.filter((s) => s.state === 'ok' || s.state === 'degraded').length"
            readonly
          />
        </div>
        <div class="field">
          <label>业务策略</label>
          <input
            :value="Object.values(BIZ_LABEL).join(' · ')"
            readonly
          />
        </div>
        <div class="field">
          <label>命名规则</label>
          <input
            value="v2（来源-地区序号-特征 · 业务）"
            readonly
          />
        </div>
      </div>
      <div
        v-if="stateRows.length"
        class="sub-states"
      >
        <span
          v-for="row in stateRows"
          :key="row.key"
          class="st"
          :class="row.key"
          ><i></i>{{ row.label }} {{ row.count }}</span
        >
        <a
          v-if="attentionCount"
          class="link-btn"
          href="#/subscriptions/attention"
          >查看 {{ attentionCount }} 条需关注订阅</a
        >
      </div>
    </div>
  </div>

  <div class="panel">
    <div class="panel-head"><h2>关于</h2></div>
    <div
      class="panel-body"
      style="color: var(--muted); font-size: 13px"
    >
      Node Steward 面板 · 移动端优先界面 · 数据来自本机 Feed 快照，不含订阅凭据。
    </div>
  </div>
</template>

<style scoped>
.business-probes .panel-body {
  display: grid;
  gap: 10px;
}
.probe-evidence-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 14px;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: 10px;
}
.probe-evidence-title {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  flex: 1 1 220px;
}
.probe-evidence-counts {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 10px;
  font-family: var(--font-mono);
  font-size: 11px;
}
.probe-evidence-counts .st.ok {
  color: var(--ok);
}
.probe-evidence-counts .st.dead {
  color: var(--bad);
}
.probe-evidence-counts .st.muted {
  color: var(--muted);
}
.busy-icon {
  animation: probe-spin 0.9s linear infinite;
}
@keyframes probe-spin {
  to {
    transform: rotate(360deg);
  }
}
@media (prefers-reduced-motion: reduce) {
  .busy-icon {
    animation: none;
  }
}
.flag {
  font-size: 11px;
  color: var(--muted);
}
.flag.warn {
  color: var(--warn);
}
.mc-flags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 6px;
}
.mc-flags .flag.warn {
  padding: 1px 6px;
  border-radius: 4px;
  background: color-mix(in srgb, var(--warn) 12%, transparent);
}
.check-ok {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  color: var(--muted);
}
.check-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.check-list li {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: var(--radius-sm);
  background: var(--paper);
}
.check-list li.warn {
  border-left: 3px solid var(--warn);
}
.check-list li.info {
  border-left: 3px solid var(--info);
}
.check-tag {
  flex: none;
  margin-top: 1px;
  padding: 1px 6px;
  border-radius: 4px;
  font-size: 10.5px;
  font-family: var(--font-mono);
  background: var(--surface-2);
  color: var(--muted);
}
.check-list li.warn .check-tag {
  color: var(--warn);
}
.check-list li.info .check-tag {
  color: var(--info);
}
.check-txt {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.check-txt b {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--ink);
}
.check-txt span {
  font-size: 11.5px;
  color: var(--muted);
}
.batch-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}
.batch-count {
  font-family: var(--font-mono);
  font-size: 12.5px;
  font-variant-numeric: tabular-nums;
  color: var(--muted);
}
.batch-bar {
  max-width: 320px;
}
.batch-error {
  margin: 10px 0 0;
  font-size: 12px;
  color: var(--bad);
}
.sub-states {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 16px;
  margin-top: 14px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
}
.st.paused {
  color: var(--info);
}
.st.paused i {
  background: var(--info);
}
.link-btn {
  border: 0;
  background: none;
  padding: 0;
  color: var(--accent-ink);
  font-size: 12px;
  text-decoration: underline;
  text-underline-offset: 2px;
}
.link-btn:hover {
  color: var(--accent);
}
@media (max-width: 900px) {
  .policy-toolbar {
    padding: 10px 14px;
  }
  .link-btn {
    min-height: 44px;
    display: inline-flex;
    align-items: center;
  }
}
</style>

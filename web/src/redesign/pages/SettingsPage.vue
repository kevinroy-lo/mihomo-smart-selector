<script setup lang="ts">
import { computed } from 'vue'
import type { PolicyDocument, SubscriptionsOverview } from '../api'
import { BIZ_LABEL } from '../shared'

const props = defineProps<{ policies: PolicyDocument | null; overview: SubscriptionsOverview | null }>()

const policyRows = computed(() => props.policies?.policies || [])
const subs = computed(() => props.overview?.subscriptions || [])
</script>

<template>
  <header class="head">
    <div>
      <p class="eyebrow">Settings</p>
      <h1>设置</h1>
      <p class="sub">策略配额、订阅状态与面板信息</p>
    </div>
  </header>

  <div class="panel">
    <div class="panel-head"><h2>策略与配额</h2><span class="hint">{{ policyRows.length }} 条策略</span></div>
    <div class="desk-only tbl-wrap">
      <table class="tbl">
        <thead><tr><th>策略</th><th>名称</th><th>覆盖</th><th>保留上限</th><th>单源上限</th><th>状态</th></tr></thead>
        <tbody>
          <tr v-for="p in policyRows" :key="p.id">
            <td class="num">{{ p.id }}</td>
            <td>{{ p.name }}</td>
            <td class="num">{{ p.region || (p.services?.length ? p.services.join(' / ') : p.custom_targets?.map((t) => t.name).join(' / ')) || '全局' }}</td>
            <td class="num">{{ p.keep }}</td>
            <td class="num">{{ p.per_source }}</td>
            <td><span class="st" :class="p.enabled ? 'ok' : 'muted'"><i></i>{{ p.enabled ? '启用' : '停用' }}</span></td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="mob-only">
      <div v-for="p in policyRows" :key="p.id" class="mcard">
        <div class="mc-top"><b>{{ p.name }}</b><span class="st" :class="p.enabled ? 'ok' : 'muted'"><i></i>{{ p.enabled ? '启用' : '停用' }}</span></div>
        <div class="mc-host">{{ p.id }} · {{ p.region || (p.services?.length ? p.services.join(' / ') : p.custom_targets?.map((t) => t.name).join(' / ')) || '全局' }}</div>
        <div class="mc-row"><span class="num">保留 {{ p.keep }}</span><span class="num">单源 {{ p.per_source }}</span></div>
      </div>
    </div>
  </div>

  <div class="panel">
    <div class="panel-head"><h2>订阅概览</h2><span class="hint">{{ subs.length }} 条</span></div>
    <div class="panel-body">
      <div class="form-grid">
        <div class="field">
          <label>订阅数</label>
          <input :value="subs.length" readonly />
        </div>
        <div class="field">
          <label>有可用节点</label>
          <input :value="subs.filter((s) => s.state === 'ok' || s.state === 'degraded').length" readonly />
        </div>
        <div class="field">
          <label>业务策略</label>
          <input :value="Object.values(BIZ_LABEL).join(' · ')" readonly />
        </div>
        <div class="field">
          <label>命名规则</label>
          <input value="v2（来源-地区序号-特征 · 业务）" readonly />
        </div>
      </div>
    </div>
  </div>

  <div class="panel">
    <div class="panel-head"><h2>关于</h2></div>
    <div class="panel-body" style="color: var(--muted); font-size: 13px">
      Node Steward 面板 · 移动端优先界面 · 数据来自本机 Feed 快照，不含订阅凭据。
    </div>
  </div>
</template>

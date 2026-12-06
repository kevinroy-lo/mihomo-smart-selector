<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Layers, Settings2, ShieldCheck } from '@lucide/vue'
import { count, formatTime, statusLabel } from './presentation'
import type { GovernanceSnapshot, PolicyUpdate } from './types'

const props = defineProps<{
  data: GovernanceSnapshot
  busy: string
  editable: boolean
  save: (policies: PolicyUpdate[]) => Promise<boolean>
}>()
const editing = ref('')
const enabled = ref(true)
const lookup = computed(
  () =>
    new Map(
      props.data.nodes.flatMap(
        (node) =>
          [
            [node.id, node],
            [node.name, node],
          ] as const,
      ),
    ),
)
function start(id: string) {
  const policy = props.data.policies.find((item) => item.id === id)
  if (!policy) return
  editing.value = id
  enabled.value = policy.enabled
}
watch(
  () => props.data.mode,
  (value) => {
    if (value !== 'observe') editing.value = ''
  },
)
async function submit() {
  if (await props.save([{ id: editing.value, enabled: enabled.value }])) editing.value = ''
}
</script>

<template>
  <section aria-labelledby="policies-title">
    <div class="gov-section-heading gov-section-outside"
      ><div
        ><h2 id="policies-title">策略推荐</h2
        ><p>查看每个来源组的候选、来源分散度与健康证据。</p></div
      ><span class="gov-badge observe"
        ><ShieldCheck
          :size="14"
          aria-hidden="true"
        />
        推荐定义</span
      ></div
    >
    <p class="gov-explainer"
      >观察模式可启停推荐。来源组与地区随后台发现，候选规模在预算设置中调整；本页不提供生产选路写入入口。</p
    >
    <div
      v-if="!data.policies.length"
      class="gov-panel gov-empty"
      ><Layers
        :size="28"
        aria-hidden="true"
      /><h3>尚无推荐策略</h3><p>发现可用来源组后，后台会建立默认推荐策略。</p></div
    >
    <div
      v-else
      class="gov-policy-grid"
    >
      <article
        v-for="policy in data.policies"
        :key="policy.id"
        class="gov-panel gov-policy-card"
      >
        <div class="gov-section-heading"
          ><div
            ><h3>{{ policy.name }}</h3
            ><p>来源组 · {{ policy.source_group || '未指定' }}</p></div
          ><span :class="['gov-badge', policy.enabled ? 'observe' : 'removed']">{{
            policy.enabled ? '启用推荐' : '已停用'
          }}</span></div
        >
        <dl class="gov-policy-stats"
          ><div
            ><dt>推荐候选</dt
            ><dd
              >{{ count(policy.members.length) }}<small> / {{ count(policy.limit) }}</small></dd
            ></div
          ><div
            ><dt>实测健康</dt><dd>{{ count(policy.healthy_members) }}</dd></div
          ><div
            ><dt>订阅来源</dt><dd>{{ count(policy.provider_count) }}</dd></div
          ></dl
        >
        <p
          v-if="!policy.enabled"
          class="gov-muted gov-no-members"
          >推荐已停用，历史候选保留供核对。</p
        >
        <p
          v-else-if="policy.issue"
          class="gov-policy-issue"
          ><strong>候选不足或限制</strong><span>{{ policy.issue }}</span></p
        >
        <p
          v-else-if="policy.members.length < policy.limit"
          class="gov-policy-issue"
          ><strong>候选未满</strong
          ><span
            >当前 {{ count(policy.members.length) }} 个，目标
            {{ count(policy.limit) }} 个；等待更多符合条件的节点与新鲜验证。</span
          ></p
        >
        <p
          v-else
          class="gov-policy-ok"
          >当前推荐数量已满足配置上限。</p
        >
        <ul
          v-if="policy.members.length"
          class="gov-member-list"
          :aria-label="`${policy.name} 推荐候选`"
          ><li
            v-for="member in policy.members"
            :key="member"
            ><span>{{ lookup.get(member)?.name || member }}</span
            ><span :class="['gov-badge', lookup.get(member)?.status || 'unknown']">{{
              lookup.get(member) ? statusLabel(lookup.get(member)!.status) : '未匹配节点'
            }}</span></li
          ></ul
        >
        <p
          v-else
          class="gov-muted gov-no-members"
          >当前无推荐候选</p
        >
        <div class="gov-policy-footer"
          ><small
            >{{ policy.region ? `地区 ${policy.region} · ` : '全部地区 · ' }}更新
            {{ formatTime(policy.updated_at) }}</small
          ><button
            class="gov-button"
            :disabled="!editable || !!busy || data.mode !== 'observe'"
            :aria-label="`设置策略 ${policy.name}`"
            :title="data.mode !== 'observe' ? '仅观察模式可调整推荐策略' : '只修改推荐启用状态'"
            @click="start(policy.id)"
            ><Settings2
              :size="15"
              aria-hidden="true"
            />
            设置</button
          ></div
        >
        <form
          v-if="editing === policy.id"
          class="gov-policy-form"
          @submit.prevent="submit"
        >
          <fieldset :disabled="!editable || !!busy || data.mode !== 'observe'"
            ><legend>推荐设置 · {{ policy.name }}</legend
            ><p class="gov-explainer"
              >来源组 {{ policy.source_group }} · {{ policy.region || '全部地区' }} · 最多
              {{ count(policy.limit) }} 个候选</p
            ><label class="gov-checkbox"
              ><input
                v-model="enabled"
                name="policy-enabled"
                type="checkbox"
              />启用此推荐策略</label
            ><div class="gov-form-actions"
              ><button
                type="submit"
                class="gov-button gov-primary"
                >{{ busy === 'policies' ? '保存并核对中…' : '保存推荐' }}</button
              ><button
                type="button"
                class="gov-button"
                @click="editing = ''"
                >取消</button
              ></div
            ></fieldset
          >
        </form>
      </article>
    </div>
  </section>
</template>

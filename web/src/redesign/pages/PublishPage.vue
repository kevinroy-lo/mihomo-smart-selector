<script setup lang="ts">
import { computed, ref } from 'vue'
import { Icon, clock } from '../shared'
import { runPolicy } from '../api'
import type { Publication, PolicyDocument } from '../api'

const props = defineProps<{ publication: Publication | null; policies: PolicyDocument | null; now: number }>()
const emit = defineEmits<{ change: [] }>()

const message = ref('')
const busy = ref(false)

const groups = computed(() => {
  const policyGroups = props.publication?.policy_groups || {}
  const members = props.publication?.policy_members || {}
  const list = (props.policies?.policies || []).map((p) => ({
    id: p.id,
    name: p.name,
    keep: p.keep,
    services: p.services || [],
    members: members[p.id] ?? members[Object.keys(members).find((k) => k.toUpperCase() === p.id) || ''] ?? [],
  }))
  // Include groups present in the publication that are not in the policy list.
  for (const key of Object.keys(policyGroups)) {
    if (!list.some((g) => g.id.toUpperCase() === key.toUpperCase())) {
      list.push({ id: key, name: policyGroups[key], keep: 0, services: [], members: members[key] || [] })
    }
  }
  return list
})

async function run() {
  busy.value = true
  message.value = ''
  try {
    await runPolicy('ALL')
    message.value = '已提交一轮全局测速批次（ALL），结果将在下一轮发布中体现'
    emit('change')
  } catch (e) {
    message.value = e instanceof Error ? e.message : '提交失败'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <header class="head">
    <div>
      <p class="eyebrow">Publish</p>
      <h1>发布</h1>
      <p class="sub" v-if="publication">
        revision <span style="font-family: var(--font-mono)">{{ publication.revision.slice(0, 16) }}</span>
        · 更新 {{ clock(publication.at) }} · 有效至 {{ clock(publication.expires) }}
      </p>
    </div>
    <div class="head-actions">
      <button class="btn" :disabled="busy" @click="run"><Icon name="bolt" />{{ busy ? '提交中…' : '立即测速一轮' }}</button>
    </div>
  </header>

  <div v-if="message" class="footnote" style="padding: 0 0 12px; margin: 0; max-width: none">{{ message }}</div>

  <div class="band">
    <div class="cell"><div class="k">发布节点</div><div class="v">{{ publication?.total ?? '—' }}</div><div class="c">ALL {{ publication?.counts?.ALL || 0 }}</div></div>
    <div class="cell"><div class="k">策略组</div><div class="v">{{ groups.length }}</div><div class="c">消费组</div></div>
    <div class="cell"><div class="k">待命</div><div class="v">—</div><div class="c">节点页可查看</div></div>
    <div class="cell"><div class="k">冷却来源</div><div class="v">{{ publication?.cooling ?? 0 }}</div><div class="c">熔断器状态</div></div>
  </div>

  <div class="panel">
    <div class="panel-head"><h2>策略组与成员</h2><span class="hint">成员名按当前命名规则</span></div>
    <div class="panel-body">
      <div class="groups">
        <div v-for="g in groups" :key="g.id" class="gcard" :class="{ zero: !g.members.length }">
          <h3>{{ g.name }}<em>{{ g.members.length }}{{ g.keep ? ' / ' + g.keep : '' }}</em></h3>
          <div class="meta">{{ g.id }}<template v-if="g.services.length"> · {{ g.services.join(' / ') }}</template></div>
          <div class="members">
            <span v-for="m in g.members.slice(0, 3)" :key="m">{{ m }}</span>
            <span v-if="g.members.length > 3" class="more">+ {{ g.members.length - 3 }} 个</span>
            <span v-if="!g.members.length" class="more">空 · 回退到 所有-自动</span>
          </div>
        </div>
      </div>
    </div>
  </div>

  <div class="panel">
    <div class="panel-head"><h2>下游</h2><span class="hint">发布消费方</span></div>
    <div class="list">
      <div class="item"><span class="dot" style="background: var(--ok)"></span><div class="txt"><b>Open-Box 分组同步</b><span>按 publication 名单对账，每分钟 :20 运行</span></div></div>
      <div class="item"><span class="dot" style="background: var(--ok)"></span><div class="txt"><b>Subgate 订阅（手机）</b><span>读取同一份 publication</span></div></div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Icon, clock } from '../shared'
import { runPolicy } from '../api'
import type { Publication, PolicyDocument } from '../api'

const props = defineProps<{
  publication: Publication | null
  policies: PolicyDocument | null
  now: number
}>()
const emit = defineEmits<{ change: [] }>()

const message = ref('')
const busy = ref(false)
const confirmation = ref<HTMLDialogElement | null>(null)
const submitError = ref('')
function confirmRun() {
  if (busy.value) return
  submitError.value = ''
  confirmation.value?.showModal()
}
const query = ref('')
const expanded = ref<Set<string>>(new Set())

type GroupRow = {
  id: string
  name: string
  keep: number
  services: string[]
  members: string[]
  enabled: boolean | null
}
type VisibleGroup = GroupRow & { visible: string[]; hit: boolean }

const groups = computed<GroupRow[]>(() => {
  const policyGroups = props.publication?.policy_groups || {}
  const members = props.publication?.policy_members || {}
  const list: GroupRow[] = (props.policies?.policies || []).map((p) => ({
    id: p.id,
    name: p.name,
    keep: p.keep,
    services: p.services || [],
    members:
      members[p.id] ??
      members[Object.keys(members).find((k) => k.toUpperCase() === p.id) || ''] ??
      [],
    enabled: p.enabled,
  }))
  // Include groups present in the publication that are not in the policy list.
  for (const key of Object.keys(policyGroups)) {
    if (!list.some((g) => g.id.toUpperCase() === key.toUpperCase())) {
      list.push({
        id: key,
        name: policyGroups[key],
        keep: 0,
        services: [],
        members: members[key] || [],
        enabled: null,
      })
    }
  }
  return list
})

const visibleGroups = computed<VisibleGroup[]>(() => {
  const needle = query.value.trim().toLowerCase()
  if (!needle) return groups.value.map((g) => ({ ...g, visible: g.members, hit: true }))
  return groups.value
    .map((g) => {
      const groupHit = g.name.toLowerCase().includes(needle) || g.id.toLowerCase().includes(needle)
      const matched = groupHit
        ? g.members
        : g.members.filter((m) => m.toLowerCase().includes(needle))
      return { ...g, visible: matched, hit: groupHit || matched.length > 0 }
    })
    .filter((g) => g.hit)
})

const hitMembers = computed(() => {
  const names = new Set<string>()
  for (const g of visibleGroups.value) for (const m of g.visible) names.add(m)
  return names.size
})

function shownMembers(g: VisibleGroup): string[] {
  if (query.value.trim() || expanded.value.has(g.id)) return g.visible
  return g.visible.slice(0, 3)
}

function isOpen(id: string): boolean {
  return expanded.value.has(id)
}

function toggle(id: string) {
  const next = new Set(expanded.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  expanded.value = next
}

type DiffItem = { key: string; kind: 'add' | 'remove' | 'warn'; title: string; detail: string }

const diffs = computed<DiffItem[]>(() => {
  const pub = props.publication
  if (!pub || !props.policies) return []
  const current = props.policies.policies || []
  const currentById = new Map(current.map((p) => [p.id.toUpperCase(), p]))
  const members = pub.policy_members || {}
  const publishedKeys = Array.from(
    new Set([...Object.keys(pub.policy_groups || {}), ...Object.keys(members)]),
  )
  const publishedIds = new Set(publishedKeys.map((k) => k.toUpperCase()))
  const items: DiffItem[] = []
  for (const p of current) {
    if (!publishedIds.has(p.id.toUpperCase())) {
      items.push({
        key: 'add-' + p.id,
        kind: 'add',
        title: `新增策略 ${p.id} · ${p.name}`,
        detail: '当前策略配置中存在，但这次发布尚未包含该策略组',
      })
    }
    const list =
      members[p.id] ??
      members[Object.keys(members).find((k) => k.toUpperCase() === p.id) || ''] ??
      []
    if (!p.enabled) {
      if (list.length) {
        items.push({
          key: 'disabled-' + p.id,
          kind: 'warn',
          title: `已停用 ${p.id} · ${p.name}`,
          detail: `发布名单仍保留 ${list.length} 个成员，下次发布才会移除`,
        })
      }
    } else if (publishedIds.has(p.id.toUpperCase()) && p.keep > 0 && list.length > p.keep) {
      items.push({
        key: 'over-' + p.id,
        kind: 'warn',
        title: `${p.id} 成员超出保留上限`,
        detail: `发布中 ${list.length} 个成员，保留上限 ${p.keep}，下次发布会裁剪`,
      })
    }
  }
  for (const key of publishedKeys) {
    if (currentById.has(key.toUpperCase())) continue
    items.push({
      key: 'remove-' + key,
      kind: 'remove',
      title: `已移除策略 ${key} · ${pub.policy_groups?.[key] || key}`,
      detail: `当前策略配置已无此策略，发布中仍保留 ${(members[key] || []).length} 个成员`,
    })
  }
  return items
})

function duration(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds))
  if (s < 60) return `${s} 秒`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m} 分钟`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h} 小时 ${m % 60} 分`
  return `${Math.floor(h / 24)} 天 ${h % 24} 小时`
}

function stamp(ts: number): string {
  if (!ts) return '—'
  const d = new Date(ts * 1000)
  return `${d.getMonth() + 1}/${d.getDate()} ${clock(ts)}`
}

const expiry = computed(() => {
  const pub = props.publication
  if (!pub) return { state: 'none', cls: 'muted', label: '暂无发布', detail: '尚未读取到发布记录' }
  if (!pub.expires)
    return { state: 'none', cls: 'muted', label: '有效期未知', detail: '发布记录未提供有效期' }
  const left = pub.expires - props.now
  if (left <= 0)
    return {
      state: 'expired',
      cls: 'expired',
      label: '已过期',
      detail: `已过期 ${duration(-left)} · 仅可核对旧名单`,
    }
  if (left <= 1800)
    return { state: 'soon', cls: 'degraded', label: '即将过期', detail: `剩余 ${duration(left)}` }
  return { state: 'valid', cls: 'ok', label: '有效', detail: `剩余 ${duration(left)}` }
})

async function run() {
  if (busy.value) return
  busy.value = true
  message.value = ''
  submitError.value = ''
  try {
    await runPolicy('ALL')
    message.value = '已提交一轮全局测速批次（ALL），结果将在下一轮发布中体现'
    confirmation.value?.close()
    emit('change')
  } catch (e) {
    submitError.value = e instanceof Error ? e.message : '提交失败'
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
      <p
        class="sub"
        v-if="publication"
      >
        revision
        <span style="font-family: var(--font-mono)">{{ publication.revision.slice(0, 16) }}</span> ·
        更新 {{ clock(publication.at) }}
      </p>
      <p
        class="sub"
        v-else
        >尚未读取到发布记录</p
      >
    </div>
    <div class="head-actions">
      <button
        class="btn"
        :disabled="busy"
        aria-haspopup="dialog"
        @click="confirmRun"
        ><Icon name="bolt" />{{ busy ? '提交中…' : '立即测速一轮' }}</button
      >
    </div>
  </header>

  <div
    v-if="message"
    role="status"
    class="footnote"
    style="padding: 0 0 12px; margin: 0; max-width: none"
    >{{ message }}</div
  >

  <dialog
    ref="confirmation"
    class="confirm"
    aria-labelledby="probe-confirm-title"
    aria-describedby="probe-confirm-description"
    :aria-busy="busy"
    @cancel="busy && $event.preventDefault()"
  >
    <div class="d-head"><h3 id="probe-confirm-title">确认全局测速？</h3></div>
    <div class="d-body">
      <p id="probe-confirm-description"
        >将提交一轮 ALL 全局测速批次，不是单节点复测。任务由 Feed
        调度，提交成功不代表测速或发布完成。</p
      >
      <div
        v-if="submitError"
        role="alert"
        class="err-box"
        >{{ submitError }}</div
      >
    </div>
    <div class="d-foot">
      <button
        class="btn"
        :disabled="busy"
        @click="confirmation?.close()"
        >取消</button
      >
      <button
        class="btn primary"
        :disabled="busy"
        :aria-busy="busy"
        @click="run"
      >
        <Icon
          v-if="busy"
          name="refresh"
          class="busy-icon"
        />{{ busy ? '提交中…' : '确认提交全局测速' }}
      </button>
    </div>
  </dialog>

  <div
    v-if="publication"
    class="pub-validity"
    :class="expiry.state"
    role="status"
  >
    <span
      class="st"
      :class="expiry.cls"
      ><i></i>{{ expiry.label }}</span
    >
    <span class="pub-validity-detail">{{ expiry.detail }}</span>
    <span class="pub-validity-time">有效至 {{ stamp(publication.expires) }}</span>
  </div>

  <div class="band">
    <div class="cell"
      ><div class="k">发布节点</div><div class="v">{{ publication?.total ?? '—' }}</div
      ><div class="c">ALL {{ publication?.counts?.ALL || 0 }}</div></div
    >
    <div class="cell"
      ><div class="k">策略组</div><div class="v">{{ groups.length }}</div
      ><div class="c">当前策略 {{ policies?.policies?.length ?? '—' }} 条</div></div
    >
    <div class="cell"
      ><div class="k">有效期</div><div class="v pub-validity-value">{{ expiry.label }}</div
      ><div class="c">{{ expiry.detail }}</div></div
    >
    <div class="cell"
      ><div class="k">冷却来源</div><div class="v">{{ publication?.cooling ?? 0 }}</div
      ><div class="c">熔断器状态</div></div
    >
  </div>

  <div class="panel">
    <div class="panel-head">
      <h2>策略差异预览</h2>
      <span class="hint">{{
        !publication || !policies
          ? '等待数据'
          : diffs.length
            ? diffs.length + ' 项将在下次发布生效'
            : '与当前策略配置一致'
      }}</span>
    </div>
    <div class="panel-body">
      <div
        v-if="!publication || !policies"
        class="empty"
        >策略或发布数据尚未读取，暂时无法对比</div
      >
      <div
        v-else-if="!diffs.length"
        class="diff-ok"
      >
        <span class="st ok"><i></i>一致</span>
        <span>当前 {{ groups.length }} 个策略组与发布名单没有配置差异</span>
      </div>
      <ul
        v-else
        class="diff-list"
      >
        <li
          v-for="d in diffs"
          :key="d.key"
          :class="d.kind"
        >
          <span class="diff-tag">{{
            d.kind === 'add' ? '新增' : d.kind === 'remove' ? '移除' : '注意'
          }}</span>
          <div class="diff-txt">
            <b>{{ d.title }}</b>
            <span>{{ d.detail }}</span>
          </div>
        </li>
      </ul>
    </div>
  </div>

  <div class="panel">
    <div class="panel-head">
      <h2>策略组与成员</h2>
      <span class="hint">{{
        query.trim() ? `命中 ${hitMembers} 个成员` : `${groups.length} 个策略组`
      }}</span>
    </div>
    <div class="panel-body">
      <div class="member-tools">
        <label class="search">
          <Icon
            name="search"
            :size="14"
          />
          <input
            v-model="query"
            placeholder="搜索成员名、策略组或标识"
            aria-label="搜索发布成员"
          />
        </label>
        <button
          v-if="query"
          class="btn sm"
          type="button"
          @click="query = ''"
          >清空检索</button
        >
      </div>
      <div
        v-if="query.trim()"
        class="member-summary"
        role="status"
      >
        找到 {{ hitMembers }} 个成员，分布在 {{ visibleGroups.length }} 个策略组
        <button
          class="link-btn"
          type="button"
          @click="query = ''"
          >清除筛选</button
        >
      </div>
      <div
        v-if="!visibleGroups.length"
        class="empty"
        >没有匹配“{{ query.trim() }}”的成员或策略组</div
      >
      <div
        v-else
        class="groups"
      >
        <div
          v-for="g in visibleGroups"
          :key="g.id"
          class="gcard"
          :class="{
            zero: !g.members.length,
            over: g.keep > 0 && g.members.length > g.keep,
            off: g.enabled === false,
          }"
        >
          <h3>
            <span
              >{{ g.name
              }}<span
                v-if="g.enabled === false"
                class="mini-tag"
                >已停用</span
              ></span
            >
            <em
              >{{ g.visible.length }}{{ query.trim() ? ' / ' + g.members.length : ''
              }}{{ g.keep ? ' / ' + g.keep : '' }}</em
            >
          </h3>
          <div class="meta">
            {{ g.id }}<template v-if="g.services.length"> · {{ g.services.join(' / ') }}</template>
            <template v-if="g.keep > 0 && g.members.length > g.keep"> · 超出保留上限</template>
          </div>
          <div class="members">
            <span
              v-for="m in shownMembers(g)"
              :key="m"
              :title="m"
              >{{ m }}</span
            >
            <span
              v-if="!g.members.length"
              class="more"
              >空 · 回退到 所有-自动</span
            >
            <span
              v-else-if="!g.visible.length"
              class="more"
              >无匹配成员</span
            >
            <button
              v-if="!query.trim() && g.members.length > 3"
              class="link-btn"
              type="button"
              @click="toggle(g.id)"
            >
              {{ isOpen(g.id) ? '收起' : `展开其余 ${g.members.length - 3} 个` }}
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>

  <div class="panel">
    <div class="panel-head"
      ><h2>下游消费方</h2><span class="hint">仅列配置，不含同步回执</span></div
    >
    <div class="list">
      <div class="item"
        ><span
          class="dot"
          style="background: var(--muted)"
        ></span
        ><div class="txt"
          ><b>Open-Box 分组同步</b><span>按 publication 名单对账，每分钟 :20 运行</span></div
        ></div
      >
      <div class="item"
        ><span
          class="dot"
          style="background: var(--muted)"
        ></span
        ><div class="txt"><b>Subgate 订阅（手机）</b><span>读取同一份 publication</span></div></div
      >
    </div>
    <div class="downstream-note">此面板只展示发布名单，不接收下游拉取或同步结果。</div>
  </div>
</template>

<style scoped>
.pub-validity {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px 12px;
  padding: 10px 14px;
  margin-bottom: 16px;
  border: 1px solid var(--line);
  border-radius: var(--radius-sm);
  background: var(--surface);
  font-size: 12.5px;
  color: var(--muted);
}
.pub-validity.soon {
  border-color: color-mix(in srgb, var(--warn) 35%, var(--line));
}
.pub-validity.expired {
  border-color: color-mix(in srgb, var(--bad) 35%, var(--line));
}
.pub-validity-detail {
  color: var(--ink-2);
}
.pub-validity-time {
  margin-left: auto;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--faint);
  font-variant-numeric: tabular-nums;
}
.pub-validity-value {
  font-size: 26px;
}
.diff-ok {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
  color: var(--muted);
}
.diff-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.diff-list li {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: var(--radius-sm);
  background: var(--paper);
}
.diff-list li.add {
  border-left: 3px solid var(--info);
}
.diff-list li.remove {
  border-left: 3px solid var(--bad);
}
.diff-list li.warn {
  border-left: 3px solid var(--warn);
}
.diff-tag {
  flex: none;
  margin-top: 1px;
  padding: 1px 6px;
  border-radius: 4px;
  font-size: 10.5px;
  font-family: var(--font-mono);
  background: var(--surface-2);
  color: var(--muted);
}
.diff-list li.add .diff-tag {
  color: var(--info);
}
.diff-list li.remove .diff-tag {
  color: var(--bad);
}
.diff-list li.warn .diff-tag {
  color: var(--warn);
}
.diff-txt {
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.diff-txt b {
  font-size: 12.5px;
  font-weight: 600;
  color: var(--ink);
}
.diff-txt span {
  font-size: 11.5px;
  color: var(--muted);
}
.member-tools {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
}
.member-tools .search {
  flex: 1;
  min-width: 0;
  max-width: 420px;
}
.member-summary {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 10px;
  margin-bottom: 12px;
  font-size: 12px;
  color: var(--muted);
}
.link-btn {
  border: 0;
  background: none;
  padding: 0;
  color: var(--accent-ink);
  font-size: 11.5px;
  text-align: left;
  text-decoration: underline;
  text-underline-offset: 2px;
}
.link-btn:hover {
  color: var(--accent);
}
.gcard .members .link-btn {
  align-self: flex-start;
}
.gcard.over {
  border-color: color-mix(in srgb, var(--warn) 40%, var(--line));
}
.gcard.off {
  opacity: 0.78;
}
.mini-tag {
  margin-left: 6px;
  padding: 1px 5px;
  border-radius: 4px;
  font-size: 10px;
  font-weight: 500;
  color: var(--warn);
  background: color-mix(in srgb, var(--warn) 12%, transparent);
  vertical-align: middle;
}
.downstream-note {
  padding: 0 20px 14px;
  font-size: 11.5px;
  color: var(--faint);
}
@media (max-width: 900px) {
  .pub-validity {
    padding: 10px 12px;
  }
  .pub-validity-time {
    margin-left: 0;
  }
  .member-tools {
    flex-direction: column;
    align-items: stretch;
  }
  .member-tools .search {
    max-width: none;
    width: 100%;
    height: 44px;
  }
  .member-tools .search input {
    font-size: 16px;
  }
  .link-btn {
    min-height: 44px;
    display: inline-flex;
    align-items: center;
    font-size: 12.5px;
  }
  .downstream-note {
    padding: 0 16px 14px;
  }
}
</style>

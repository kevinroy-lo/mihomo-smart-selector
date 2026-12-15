<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref, reactive, nextTick } from 'vue'
import {
  Plus,
  RefreshCw,
  Router,
  Smartphone,
  Copy,
  Rss,
  Layers,
  Brain,
  Play,
  Music,
  Search,
  Pencil,
  Trash2,
  CirclePause,
  CirclePlay,
  Clock3,
} from '@lucide/vue'
import { fetchAPI } from '../../shared/api/api'
import { useUnsavedForm } from '../../app/unsavedChanges'
type Source = {
  id: string
  name: string
  enabled: boolean
  host: string
  stats?: {
    At: number
    Until: number
    Next: number
    Errors: number
    Healthy: number
    Candidates: number
  }
}
type Sources = { revision: string; pending: boolean; sources: Source[] }
type Feed = { at: number; expires: number; total: number; counts: Record<string, number> }
const board = ref<Sources>(),
  feed = ref<Feed>(),
  now = ref(Date.now()),
  busy = ref(false),
  saving = ref(false),
  fault = ref(''),
  note = ref(''),
  query = ref('')
const editor = ref<HTMLDialogElement>(),
  editing = ref<Source>(),
  form = reactive({ name: '', url: '', enabled: true }),
  show = ref(false),
  error = ref('')
const devices = [
  {
    kind: 'openbox',
    name: 'OpenBox',
    icon: Router,
    origin: 'http://192.168.1.100:8090',
    info: '局域网 · Clash YAML',
  },
  {
    kind: 'sr',
    name: '小火箭',
    icon: Smartphone,
    origin: 'http://100.92.203.119:8090',
    info: 'Tailscale · Base64',
  },
] as const
const groups = [
  ['ALL', '已发布', Layers],
  ['AI', 'AI 通用', Brain],
  ['YOUTUBE', 'YouTube', Play],
  ['SPOTIFY', 'Spotify', Music],
] as const
const rows = computed(() => board.value?.sources || [])
const active = computed(() => rows.value.filter((x) => x.enabled).length)
const scope = ref<'all' | 'issues' | 'off'>('all')
function state(x: Source) {
  if (!x.enabled) return '已停用'
  if (board.value?.pending) return '待同步'
  if (x.stats?.Errors) return '更新失败'
  if (!x.stats?.At) return '待检测'
  if (x.stats.Until * 1000 > now.value) return '冷却中'
  return x.stats.Healthy > 0 ? '有通过节点' : '无通过节点'
}
const issue = (x: Source) => ['更新失败', '冷却中', '无通过节点'].includes(state(x))
const filters = computed(
  () =>
    [
      { key: 'all', name: '全部', count: rows.value.length },
      { key: 'issues', name: '需关注', count: rows.value.filter(issue).length },
      { key: 'off', name: '已停用', count: rows.value.length - active.value },
    ] as const,
)
const filtered = computed(() =>
  rows.value.filter(
    (x) =>
      (scope.value === 'all' || (scope.value === 'issues' ? issue(x) : !x.enabled)) &&
      [x.name, x.host].some((y) => y.toLowerCase().includes(query.value.trim().toLowerCase())),
  ),
)
function resetFilter() {
  scope.value = 'all'
  query.value = ''
}
const published = computed(() =>
  feed.value && feed.value.expires * 1000 > now.value ? feed.value : undefined,
)
const time = (n: number) =>
  new Date(n * 1000).toLocaleString('zh-CN', {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  })
const manual = ref(''),
  message = ref(''),
  field = ref<HTMLInputElement>(),
  copying = ref(false)
let timer: number,
  hide: number,
  disposed = false
const cancel = useUnsavedForm(
  () =>
    show.value &&
    (!!form.url ||
      form.name !== (editing.value?.name || '') ||
      form.enabled !== (editing.value?.enabled ?? true)),
)
class Notice extends Error {}
async function request<T>(suffix: string, body?: object): Promise<T> {
  const r = await fetchAPI('/subscriptions' + suffix, {
    cache: 'no-store',
    redirect: 'error',
    signal: AbortSignal.timeout(10000),
    ...(body
      ? { method: 'POST', body: JSON.stringify({ ...body, revision: board.value?.revision }) }
      : {}),
  })
  if (r.status === 409) throw new Notice('订阅已在其他窗口修改，请取消编辑并刷新状态。')
  if (r.status === 422) throw new Notice((await r.json()).message)
  if (r.status === 401) throw new Notice('登录已失效，请刷新页面重新登录。')
  if (!r.ok) throw new Notice('订阅服务暂不可用，请刷新状态。')
  return r.json()
}
async function load(body?: object, auto = false) {
  if (busy.value || disposed) return
  busy.value = true
  saving.value = !!body
  fault.value = error.value = ''
  note.value = ''
  try {
    board.value = await request<Sources>('/sources', body)
    if (body) {
      editor.value?.close()
      note.value = '配置已保存。'
      resetFilter()
    }
  } catch (e) {
    const msg = e instanceof Notice ? e.message : '请求未确认，请刷新状态后核对。'
    if (show.value) error.value = msg
    else fault.value = msg
  } finally {
    saving.value = false
  }
  try {
    feed.value = await request<Feed>('')
  } catch {
    feed.value = undefined
  }
  now.value = Date.now()
  busy.value = false
}
function open(s?: Source) {
  editing.value = s
  form.name = s?.name || ''
  form.url = ''
  form.enabled = s?.enabled ?? true
  error.value = ''
  show.value = true
  editor.value?.showModal()
}
function closeEditor() {
  show.value = false
  form.url = ''
}
function save() {
  if (!form.name.trim()) {
    error.value = '请填写名称'
    return
  }
  if (
    editing.value?.enabled &&
    !form.enabled &&
    !confirm('停用后，下次发布会移除该源独有的节点。继续吗？')
  )
    return
  if (form.url.trim() || !editing.value) {
    try {
      const url = new URL(form.url.trim())
      if (url.protocol !== 'https:' || url.username || url.password || url.hash) throw Error()
    } catch {
      error.value = '请使用 HTTPS 订阅直链，去掉账号、密码和 # 片段。'
      return
    }
  }
  void load({
    action: editing.value ? 'edit' : 'add',
    id: editing.value?.id,
    name: form.name.trim(),
    url: form.url.trim(),
    enabled: form.enabled,
  })
}
function change(x: Source, action: 'refresh' | 'remove' | 'edit') {
  if (
    action === 'remove' &&
    !confirm(`删除「${x.name}」？下次发布会移除该源独有的节点，恢复需重新填写地址。`)
  )
    return
  if (
    action === 'edit' &&
    x.enabled &&
    !confirm(`停用「${x.name}」？下次发布会移除该源独有的节点。`)
  )
    return
  void load({ id: x.id, action, enabled: action === 'edit' ? !x.enabled : undefined })
}
function clear() {
  manual.value = message.value = ''
  clearTimeout(hide)
}
async function copy(device: (typeof devices)[number]) {
  if (copying.value) return
  clear()
  copying.value = true
  try {
    const path = (await request<Record<string, string>>('/links'))[device.kind]
    if (disposed) return
    if (!path?.startsWith('/sub/v1/' + device.kind + '/')) throw Error()
    const link = device.origin + path
    try {
      await navigator.clipboard.writeText(link)
      message.value = device.name + ' 订阅已复制，请勿外传。'
    } catch {
      manual.value = link
      message.value = '请长按复制，30 秒后自动隐藏。'
      await nextTick()
      field.value?.focus()
      field.value?.select()
    }
  } catch {
    message.value = '无法获取分发地址，请检查登录状态。'
  } finally {
    copying.value = false
    if (!disposed) hide = window.setTimeout(clear, 30000)
  }
}
onMounted(() => {
  void load()
  timer = window.setInterval(() => {
    now.value = Date.now()
    if (!document.hidden && !show.value) void load(undefined, true)
  }, 20000)
})
onBeforeUnmount(() => {
  disposed = true
  clearInterval(timer)
  clear()
})
</script>
<template>
  <section class="subs">
    <div class="toolbar">
      <div class="stamp"
        ><Clock3 :size="15" /><span>{{
          published ? '发布于 ' + time(published.at) : busy ? '读取发布状态…' : '暂无有效发布'
        }}</span></div
      >
      <button
        :disabled="busy"
        @click="load()"
        class="reload"
        title="刷新状态"
        aria-label="刷新状态"
        ><RefreshCw :size="16"
      /></button>
      <button
        class="primary"
        id="add"
        :disabled="!board || busy"
        @click="open()"
        ><Plus :size="17" />添加订阅</button
      >
    </div>
    <div class="dashboard">
      <section
        class="overview sheet"
        aria-label="已发布节点与业务组"
      >
        <div class="metrics"
          ><div
            v-for="[key, label, icon] in groups"
            :key="key"
            class="metric"
            :data-key="key"
            ><span
              ><component
                :is="icon"
                :size="17"
              />{{ label }}</span
            ><strong>{{
              published ? (key === 'ALL' ? published.total : (published.counts[key] ?? 0)) : '—'
            }}</strong></div
          ></div
        >
        <details
          ><summary>节点筛选与分组</summary
          ><p
            >所有启用的订阅共用一个节点池。Steward
            去重、测速并检测服务可用性，最终发布数以「已发布」为准，各组可共享节点。</p
          ><p
            >AI 通用需同时通过 ChatGPT、Gemini 和 Claude
            的网络检测。小火箭接收节点列表，策略组由客户端配置决定。</p
          ></details
        >
      </section>
      <section class="outputs sheet">
        <div class="section-head"
          ><h2>设备订阅</h2
          ><small>{{ published ? '每端 ' + published.total + ' 个节点' : '等待发布' }}</small></div
        >
        <div class="targets"
          ><button
            v-for="d in devices"
            :key="d.kind"
            :id="d.kind"
            :disabled="copying"
            @click="copy(d)"
            :aria-label="'复制' + d.name + '订阅'"
            :title="'复制' + d.name + '订阅'"
            ><component
              :is="d.icon"
              :size="20"
            /><span
              ><b>{{ d.name }}</b
              ><small>{{ d.info }}</small></span
            ><Copy :size="16" /><span class="copy-label">复制</span></button
          ></div
        >
        <p
          v-if="message"
          role="status"
          >{{ message }}</p
        ><input
          v-if="manual"
          readonly
          ref="field"
          :value="manual"
          aria-label="手动复制地址"
          @click="field?.select()"
        />
        <p
          v-if="!message"
          class="hint"
          >每端导入一次，之后刷新原订阅即可。</p
        >
      </section>
      <section class="inputs">
        <div class="section-head"
          ><h2>上游订阅</h2><small v-if="board">{{ active }} / {{ rows.length }} 已启用</small></div
        >
        <p
          v-if="fault"
          role="alert"
          class="problem"
          >{{ fault }}</p
        ><p
          v-else-if="board?.pending || note"
          role="status"
          >{{ board?.pending ? '已保存，等待后台同步。' : note }}</p
        >
        <div
          v-if="rows.length"
          class="tools"
          ><div
            class="filters"
            role="group"
            aria-label="筛选订阅"
            ><button
              v-for="f in filters"
              :key="f.key"
              :aria-pressed="scope === f.key"
              @click="scope = f.key"
              >{{ f.name }}
              <b :class="{ attention: f.key === 'issues' && f.count > 0 }">{{ f.count }}</b></button
            ></div
          >
          <label
            class="search"
            v-if="rows.length > 3 || query"
            ><Search :size="16" /><input
              type="search"
              v-model="query"
              placeholder="搜索名称或域名"
              aria-label="搜索订阅" /></label
        ></div>
        <div
          class="empty sheet"
          v-if="!filtered.length && board"
          ><Rss :size="24" /><p>{{
            rows.length ? '没有符合条件的订阅' : '添加订阅链接后，Steward 会自动检测节点。'
          }}</p
          ><button
            v-if="rows.length"
            @click="resetFilter"
            >查看全部</button
          ><button
            v-else
            :disabled="busy"
            @click="open()"
            >添加第一个订阅</button
          ></div
        >
        <div class="cards"
          ><article
            v-for="x in filtered"
            :key="x.id"
            class="source sheet"
            :data-state="state(x)"
          >
            <div class="line"
              ><i><Rss :size="18" /></i
              ><div class="identity"
                ><b>{{ x.name }}</b
                ><small>{{ x.host }}</small></div
              ><span class="badge">{{ state(x) }}</span></div
            >
            <template v-if="x.enabled && x.stats && !board?.pending">
              <div class="reading"
                ><span
                  >基础检测 <b>{{ x.stats.Healthy }}</b> / {{ x.stats.Candidates }} 通过</span
                ><small v-if="x.stats.Candidates"
                  >{{ Math.round((100 * x.stats.Healthy) / x.stats.Candidates) }}%</small
                ></div
              >
              <progress
                v-if="x.stats.Candidates"
                :max="x.stats.Candidates"
                :value="x.stats.Healthy"
                aria-label="基础检测通过占比"
              />
              <p
                v-if="x.stats.Errors"
                class="problem"
                >连续 {{ x.stats.Errors }} 次拉取或解析失败<span v-if="x.stats.Next"
                  >，{{ time(x.stats.Next) }} 重试</span
                ></p
              >
              <p
                v-if="x.stats.Until * 1000 > now"
                class="warn"
                >暂停测速至 {{ time(x.stats.Until) }}</p
              >
              <small v-else>{{
                x.stats.At ? '上次拉取 ' + time(x.stats.At) : '尚未成功拉取'
              }}</small> </template
            ><p v-else>{{ x.enabled ? '等待后台检测' : '已保留链接，暂不参与筛选。' }}</p>
            <div class="actions"
              ><button
                @click="open(x)"
                :disabled="busy"
                ><Pencil :size="14" />编辑</button
              ><button
                v-if="x.enabled"
                :disabled="busy || board?.pending"
                @click="change(x, 'refresh')"
                ><RefreshCw :size="14" />更新</button
              ><button
                :disabled="busy"
                @click="change(x, 'edit')"
                ><component
                  :is="x.enabled ? CirclePause : CirclePlay"
                  :size="15"
                />{{ x.enabled ? '停用' : '启用' }}</button
              ><button
                class="remove"
                :disabled="busy"
                @click="change(x, 'remove')"
                ><Trash2 :size="14" />删除</button
              ></div
            >
          </article></div
        ></section
      ></div
    >
    <dialog
      ref="editor"
      aria-labelledby="edit-title"
      @cancel.prevent="!saving && cancel() && editor?.close()"
      @close="closeEditor"
    >
      <form
        @submit.prevent="save"
        autocomplete="off"
        ><h2 id="edit-title">{{ editing ? '编辑订阅' : '添加订阅' }}</h2
        ><label
          >订阅名称<input
            v-model="form.name"
            required
            autofocus
            maxlength="48"
            placeholder="例如，家庭主订阅"
        /></label>
        <label
          >订阅链接<input
            v-model="form.url"
            type="url"
            inputmode="url"
            autocomplete="off"
            spellcheck="false"
            :required="!editing"
            maxlength="4096"
            :placeholder="editing ? '留空保留原地址' : 'https://…'" /></label
        ><small
          >仅支持含 proxies 的 HTTPS Clash / Mihomo YAML 直链。请勿使用跳转短链或 Base64
          链接。</small
        >
        <label class="check"
          ><input
            type="checkbox"
            v-model="form.enabled"
          />保存后启用，自动筛选节点</label
        >
        <p
          v-if="error"
          role="alert"
          class="problem"
          >{{ error }}</p
        ><div class="actions"
          ><button
            type="button"
            :disabled="saving"
            @click="cancel() && editor?.close()"
            >取消</button
          ><button
            class="primary"
            :disabled="busy"
            >{{ saving ? '保存中…' : '保存订阅' }}</button
          ></div
        ></form
      ></dialog
    >
  </section>
</template>
<style scoped src="./subscriptions.css"></style>

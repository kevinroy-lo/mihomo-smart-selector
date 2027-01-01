<script setup lang="ts">
import { computed, ref } from 'vue'
import { APIError } from '../../shared/api/api'
import { Icon, STATE_LABEL, BIZ_ORDER, BIZ_LABEL, ago, pct } from '../shared'
import type { SubscriptionsOverview, Publication, Pool, PoolNode } from '../api'
import { deleteOpenBoxSubscription, refreshOpenBoxSubscription } from '../api'
import MetricNumber from '../components/MetricNumber.vue'

const props = defineProps<{
  overview: SubscriptionsOverview | null
  publication: Publication | null
  pool: Pool | null
  subId: string
  now: number
}>()
const emit = defineEmits<{ change: []; back: []; removed: [id: string, notice: string] }>()

const sub = computed(() => props.overview?.subscriptions.find((s) => s.id === props.subId) || null)
const nodes = computed<PoolNode[]>(() => {
  if (!sub.value || !props.pool) return []
  return [...props.pool.nodes, ...(props.pool.standby || [])].filter((n) =>
    n.subscription_ids?.length
      ? n.subscription_ids.includes(props.subId)
      : sub.value?.kind === 'public' && n.source.includes('公益'),
  )
})
const busy = ref('')
const message = ref('')
const error = ref('')
const refreshAccepted = ref(false)

async function refresh() {
  if (!sub.value || busy.value || deleting.value) return
  const { id, name } = sub.value
  message.value = ''
  busy.value = 'refresh'
  error.value = ''
  refreshAccepted.value = false
  try {
    const result = await refreshOpenBoxSubscription(id)
    if (!result.refreshed) throw new Error('上游未确认刷新')
    message.value = 'Open-Box 已受理刷新请求，Feed 重读请求已提交；探测与发布将在后续更新中体现'
    refreshAccepted.value = true
    emit('change')
  } catch (e) {
    if (
      e instanceof APIError &&
      (e.status === 404 || e.status === 410) &&
      /订阅|subscription/i.test(e.message)
    ) {
      emit('removed', id, `「${name}」在 Open-Box 中已不存在，已移出列表。`)
      return
    }
    error.value = e instanceof Error ? e.message : '刷新失败'
  } finally {
    busy.value = ''
  }
}

const dialog = ref<HTMLDialogElement | null>(null)
const confirmName = ref('')
const deleting = ref(false)
const dialogOpen = ref(false)
function openDelete() {
  if (busy.value || deleting.value) return
  confirmName.value = ''
  error.value = ''
  dialogOpen.value = true
  dialog.value?.showModal()
}
async function confirmDelete() {
  if (!sub.value || confirmName.value.trim() !== sub.value.name) return
  if (deleting.value || busy.value) return
  const { id, name } = sub.value
  deleting.value = true
  error.value = ''
  try {
    const result = await deleteOpenBoxSubscription(id, name)
    if (result.id !== id || !result.deleted) throw new Error('删除结果未确认，请重新读取订阅列表')
    dialog.value?.close()
    emit('removed', id, `已删除「${name}」。节点和发布结果以 Feed 后续更新为准。`)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '删除失败'
  } finally {
    deleting.value = false
  }
}

function bizNames(n: PoolNode): string {
  const names = (n.verified_policies || [])
    .map((p) => p.toUpperCase())
    .filter((p) => BIZ_ORDER.indexOf(p) !== -1)
  return names.join(' / ') || '仅基础验证'
}

const trend = computed(() => {
  const history = sub.value?.history || []
  const max = Math.max(1, ...history.map((h) => h.healthy))
  return history.map((h) => ({ d: h.d, h: Math.max(2, Math.round((h.healthy / max) * 64)) }))
})
</script>

<template>
  <a
    class="back"
    href="#/subscriptions"
    @click.prevent="emit('back')"
    ><Icon
      name="back"
      :size="13"
    />订阅</a
  >

  <template v-if="sub">
    <header class="head">
      <div>
        <p class="eyebrow">{{ sub.kind === 'public' ? 'Steward 源' : 'Open-Box 订阅' }}</p>
        <h1>{{ sub.name }}</h1>
        <p class="sub">
          <span style="font-family: var(--font-mono); font-size: 12px">{{ sub.host }}</span>
          · 更新于 {{ ago(sub.refresh?.at || 0, now) }} ·
          <span
            class="st"
            :class="sub.state"
            ><i></i>{{ STATE_LABEL[sub.state] || sub.state }}</span
          >
        </p>
      </div>
      <div class="head-actions">
        <button
          class="btn"
          :disabled="busy === 'refresh' || sub.kind !== 'openbox'"
          :aria-busy="busy === 'refresh'"
          @click="refresh"
        >
          <Icon
            name="refresh"
            :class="{ 'busy-icon': busy === 'refresh' }"
          />{{ busy === 'refresh' ? '刷新中…' : '刷新' }}
        </button>
        <button
          class="btn danger"
          :disabled="sub.kind !== 'openbox' || !!busy || deleting"
          aria-haspopup="dialog"
          @click="openDelete"
          ><Icon name="trash" />删除</button
        >
      </div>
    </header>

    <div
      v-if="message"
      class="st ok"
      role="status"
      style="margin-bottom: 12px"
      ><i></i>{{ message }}</div
    >
    <div
      v-if="error && !dialogOpen"
      class="err-box"
      role="alert"
      >{{ error }}</div
    >

    <div class="panel">
      <div class="panel-body">
        <div class="kv">
          <div
            ><div class="k">节点数</div><div class="v"><MetricNumber :value="sub.candidates" /></div
          ></div>
          <div
            ><div class="k">已测</div><div class="v"><MetricNumber :value="sub.tested" /></div
          ></div>
          <div
            ><div class="k">基础可用</div
            ><div class="v"
              ><MetricNumber :value="sub.healthy" /><small>/ {{ sub.tested }}</small></div
            ></div
          >
          <div
            ><div class="k">业务可用</div
            ><div class="v"
              >{{ Object.values(sub.business || {}).filter((n) => n > 0).length
              }}<small>/ 4 类</small></div
            ></div
          >
        </div>
      </div>
    </div>

    <div
      class="grid-2"
      style="margin-top: 18px"
    >
      <div class="panel">
        <div class="panel-head"><h2>30 日稳定趋势</h2><span class="hint">每日可用节点数</span></div>
        <div class="panel-body">
          <div
            v-if="trend.length"
            class="spark"
            style="height: 64px; gap: 3px; align-items: flex-end"
          >
            <i
              v-for="(t, i) in trend"
              :key="i"
              :class="{ on: t.h > 2 }"
              style="width: 6px"
              :style="{ height: t.h + 'px' }"
            ></i>
          </div>
          <div
            v-else
            class="empty"
            >还没有历史数据（Feed 启用后每日记录）</div
          >
        </div>

        <div
          class="panel-head"
          style="border-top: 1px solid var(--line); border-bottom: 0"
        >
          <h2>业务高可用</h2><span class="hint">本轮通过验证的节点数</span>
        </div>
        <div
          class="panel-body"
          style="padding-top: 4px"
        >
          <div
            v-for="k in BIZ_ORDER"
            :key="k"
            style="
              display: flex;
              align-items: center;
              gap: 12px;
              padding: 8px 0;
              border-bottom: 1px solid var(--line);
            "
          >
            <span style="width: 64px; font-size: 12.5px">{{ BIZ_LABEL[k] }}</span>
            <span
              class="ratio"
              style="flex: 1"
            >
              <span class="bar accent"
                ><i
                  :style="{ width: pct(sub.business?.[k] || 0, Math.max(1, sub.healthy)) + '%' }"
                ></i
              ></span>
              <span class="val">{{ sub.business?.[k] || 0 }} 个节点</span>
            </span>
          </div>
        </div>
      </div>

      <div class="panel">
        <div class="panel-head"><h2>订阅信息</h2></div>
        <div
          class="panel-body"
          style="display: flex; flex-direction: column; gap: 10px"
        >
          <div>
            <div
              class="k"
              style="
                font-family: var(--font-mono);
                font-size: 10px;
                letter-spacing: 0.14em;
                text-transform: uppercase;
                color: var(--faint);
              "
              >到期</div
            >
            <div>{{
              sub.expire_at ? new Date(sub.expire_at * 1000).toLocaleDateString('zh-CN') : '未提供'
            }}</div>
          </div>
          <div>
            <div
              class="k"
              style="
                font-family: var(--font-mono);
                font-size: 10px;
                letter-spacing: 0.14em;
                text-transform: uppercase;
                color: var(--faint);
              "
              >流量</div
            >
            <div>{{
              sub.traffic?.total
                ? Math.round((sub.traffic.used / sub.traffic.total) * 100) + '% 已用'
                : '未提供'
            }}</div>
          </div>
          <div>
            <div
              class="k"
              style="
                font-family: var(--font-mono);
                font-size: 10px;
                letter-spacing: 0.14em;
                text-transform: uppercase;
                color: var(--faint);
              "
              >7 日稳定</div
            >
            <div
              >{{ Math.round((sub.ratios?.stable || 0) * 100) }}%（{{
                sub.ratios?.days || 0
              }}
              天样本）</div
            >
          </div>
          <div>
            <div
              class="k"
              style="
                font-family: var(--font-mono);
                font-size: 10px;
                letter-spacing: 0.14em;
                text-transform: uppercase;
                color: var(--faint);
              "
              >最近刷新</div
            >
            <div
              >{{ ago(sub.refresh?.at || 0, now)
              }}{{ sub.refresh?.ok === false ? ' · 失败' : '' }}</div
            >
          </div>
        </div>
      </div>
    </div>

    <div
      class="panel"
      style="margin-top: 18px"
    >
      <div class="panel-head"
        ><h2>已发布与备用节点</h2
        ><span class="hint">{{ nodes.length }} 个 · 按订阅 ID 关联</span></div
      >
      <div
        v-if="nodes.length"
        class="list"
      >
        <div
          v-for="n in nodes"
          :key="n.id"
          class="item"
        >
          <span class="dot"></span>
          <div class="txt">
            <b style="font-family: var(--font-mono); font-size: 12.5px">{{ n.name }}</b>
            <span
              >{{ n.role === 'standby' ? '备用 · ' : '已发布 · ' }}{{ n.delay_ms }} ms ·
              {{ Math.round((n.success_rate || 0) * 100) }}% · {{ bizNames(n) }}</span
            >
          </div>
        </div>
      </div>
      <div
        v-else
        class="empty"
        >这条订阅暂未入选发布或备用池。上方“基础可用”是探测结果，不等于通过稳定性、配额和业务发布筛选。</div
      >
    </div>

    <div
      v-if="sub.kind === 'openbox'"
      class="panel danger"
      style="margin-top: 18px"
    >
      <div class="panel-head"
        ><h2>危险操作</h2><span class="hint">直接影响 Open-Box 与已发布节点</span></div
      >
      <div class="danger-row">
        <div class="t">
          <b>删除这条订阅</b>
          <span
            >从 Open-Box 删除该订阅记录，Feed 重读后更新候选池；其他订阅也提供的节点可能保留。</span
          >
        </div>
        <button
          class="btn danger"
          :disabled="!!busy || deleting"
          aria-haspopup="dialog"
          @click="openDelete"
          ><Icon name="trash" />删除订阅</button
        >
      </div>
    </div>

    <dialog
      ref="dialog"
      aria-labelledby="delete-confirm-title"
      :aria-busy="deleting"
      @cancel="deleting && $event.preventDefault()"
      @close="dialogOpen = false"
      class="confirm"
    >
      <div class="d-head"
        ><p
          class="eyebrow"
          style="margin: 0 0 4px"
          >Danger · 删除订阅</p
        ><h3 id="delete-confirm-title">删除「{{ sub.name }}」？</h3></div
      >
      <div class="d-body">
        <div class="warn-box">
          将从 Open-Box 删除这条订阅记录（{{ sub.candidates }} 个节点），并停止 Steward
          对它的探测。已发布节点会在下一轮发布时移除，使用这些节点的策略组会重新选人。
        </div>
        <div class="field">
          <label for="confirmName">输入订阅名确认</label>
          <input
            id="confirmName"
            v-model="confirmName"
            :placeholder="sub.name"
            autocomplete="off"
          />
        </div>
        <div
          v-if="error"
          class="err-box"
          role="alert"
          style="margin-top: 10px"
          >{{ error }}</div
        >
      </div>
      <div class="d-foot">
        <button
          class="btn"
          :disabled="deleting"
          @click="dialog?.close()"
          >取消</button
        >
        <button
          class="btn danger"
          :disabled="deleting || confirmName.trim() !== sub.name"
          @click="confirmDelete"
        >
          {{ deleting ? '删除中…' : '删除订阅' }}
        </button>
      </div>
    </dialog>
  </template>

  <template v-else>
    <header class="head">
      <div><p class="eyebrow">Subscriptions</p><h1>订阅已移除或暂不可用</h1></div>
      <div class="head-actions"
        ><a
          class="btn"
          href="#/subscriptions"
          >返回订阅</a
        ></div
      >
    </header>
  </template>
</template>

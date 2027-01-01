<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { APIError } from '../shared/api/api'
import { Icon } from './shared'
import { useAccessSession } from '../app/useAccessSession'
import {
  getOverview,
  getPublication,
  getPool,
  getPolicies,
  type SubscriptionsOverview,
  type Publication,
  type Pool,
  type PolicyDocument,
} from './api'
import LoginPage from './pages/LoginPage.vue'
import OverviewPage from './pages/OverviewPage.vue'
import SubscriptionsPage from './pages/SubscriptionsPage.vue'
import SubscriptionDetailPage from './pages/SubscriptionDetailPage.vue'
import NodesPage from './pages/NodesPage.vue'
import PublishPage from './pages/PublishPage.vue'
import SettingsPage from './pages/SettingsPage.vue'
import MotionView from './components/MotionView.vue'
import { motion, useReducedMotion } from 'motion-v'

const reduced = useReducedMotion()

const { access, token, applyToken, signOut } = useAccessSession()

const theme = ref(localStorage.getItem('sd-theme') === 'light' ? 'light' : 'dark')
function toggleTheme() {
  theme.value = theme.value === 'dark' ? 'light' : 'dark'
  localStorage.setItem('sd-theme', theme.value)
  document.documentElement.setAttribute('data-theme', theme.value)
}
document.documentElement.setAttribute('data-theme', theme.value)

const hash = ref(location.hash.replace(/^#\/?/, ''))
window.addEventListener('hashchange', () => {
  hash.value = location.hash.replace(/^#\/?/, '')
})
function go(path: string) {
  location.hash = '#/' + path
}
const route = computed(() => {
  const [page, ...rest] = hash.value.split('/')
  return { page: page || 'overview', arg: rest.join('/') }
})

const NAVIDS = [
  { id: 'overview', label: '工作台', icon: 'overview' },
  { id: 'subscriptions', label: '订阅', icon: 'subscriptions' },
  { id: 'nodes', label: '节点', icon: 'nodes' },
  { id: 'publish', label: '发布', icon: 'publish' },
  { id: 'settings', label: '设置', icon: 'settings' },
]

const overview = ref<SubscriptionsOverview | null>(null)
// A confirmed deletion must not be undone by an older in-flight or cached Feed response.
const removedIds = new Set<string>()
const removalNotice = ref('')
function withoutRemoved(snapshot: SubscriptionsOverview) {
  return { ...snapshot, subscriptions: snapshot.subscriptions.filter((s) => !removedIds.has(s.id)) }
}
function removeRow(id: string, notice: string) {
  removedIds.add(id)
  if (overview.value) overview.value = withoutRemoved(overview.value)
  removalNotice.value = notice
  if (detail.value && route.value.arg === id) location.replace('#/subscriptions')
  void load(true)
}
const publication = ref<Publication | null>(null)
const pool = ref<Pool | null>(null)
const policies = ref<PolicyDocument | null>(null)
const loading = ref(false)
const failures = ref<string[]>([])
const checked = ref('')
const now = ref(Math.floor(Date.now() / 1000))
const auto = ref(localStorage.getItem('signal-auto') !== 'off')
watch(auto, (v) => localStorage.setItem('signal-auto', v ? 'on' : 'off'))
const detail = computed(
  () =>
    route.value.page === 'subscriptions' && !!route.value.arg && route.value.arg !== 'attention',
)
let epoch = 0,
  queued = false
async function load(afterWrite = false) {
  if (access.value) return
  if (loading.value) {
    queued ||= afterWrite
    return
  }
  const stamp = epoch
  loading.value = true
  async function update<T>(label: string, get: () => Promise<T>, target: { value: T | null }) {
    try {
      const result = await get()
      if (epoch !== stamp) return
      target.value = result
      failures.value = failures.value.filter((x) => x !== label)
    } catch (err) {
      if (epoch !== stamp) return
      if (err instanceof APIError && err.status === 401) {
        logout()
        authError.value = '登录已失效，请重新验证'
        return
      }
      if (!failures.value.includes(label)) failures.value.push(label)
    }
  }
  await Promise.all([
    update('订阅', getOverview, {
      set value(value: SubscriptionsOverview | null) {
        overview.value = value && withoutRemoved(value)
      },
    }),
    update('发布', getPublication, publication),
    update('节点池', getPool, pool),
    update('策略', getPolicies, policies),
  ])
  if (epoch !== stamp) return
  now.value = Math.floor(Date.now() / 1000)
  checked.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  loading.value = false
  if (queued) {
    queued = false
    void load()
  }
}
const authError = ref('')
function onToken(value: string) {
  token.value = value
  authError.value = ''
  applyToken()
}
function logout() {
  epoch++
  queued = false
  loading.value = false
  checked.value = ''
  failures.value = []
  removedIds.clear()
  removalNotice.value = ''
  signOut()
  overview.value = null
  publication.value = null
  pool.value = null
  policies.value = null
}

let timer: ReturnType<typeof setInterval> | undefined
onMounted(() => {
  if (!access.value) load()
  timer = setInterval(() => {
    now.value = Math.floor(Date.now() / 1000)
    if (auto.value && !access.value && document.visibilityState === 'visible') load()
  }, 60000)
})
onUnmounted(() => clearInterval(timer))
watch(
  () => route.value.page,
  () => window.scrollTo(0, 0),
)
watch(access, (v) => {
  if (!v) load()
})
</script>

<template>
  <template v-if="access"
    ><div
      v-if="authError"
      role="alert"
      class="err-box"
      >{{ authError }}</div
    ><LoginPage @token="onToken"
  /></template>
  <div
    v-else
    class="app"
  >
    <aside class="side">
      <a
        class="brand"
        href="#/"
      >
        <span class="brand-mark"
          ><Icon
            name="nodes"
            :size="16"
        /></span>
        <span class="brand-text"><b>Node Steward</b><span>SIGNAL / 01</span></span>
      </a>
      <nav
        class="nav"
        aria-label="主导航"
      >
        <div class="nav-label">工作空间</div>
        <a
          v-for="n in NAVIDS"
          :key="n.id"
          :href="'#/' + (n.id === 'overview' ? '' : n.id)"
          :class="{ active: route.page === n.id }"
          :aria-current="route.page === n.id ? 'page' : undefined"
        >
          <motion.span
            v-if="route.page === n.id"
            class="nav-indicator"
            aria-hidden="true"
            :layout-id="reduced ? undefined : 'desktop-navigation'"
            :transition="{
              type: 'spring',
              stiffness: 480,
              damping: 38,
              duration: reduced ? 0 : undefined,
            }"
          />
          <Icon :name="n.icon" /><span>{{ n.label }}</span>
        </a>
      </nav>
      <div class="side-foot">
        <div class="row">
          <button
            class="icon-btn"
            aria-label="切换深浅色"
            @click="toggleTheme"
          >
            <Icon :name="theme === 'dark' ? 'sun' : 'moon'" />
          </button>
          <button
            class="icon-btn"
            aria-label="退出登录"
            @click="logout"
            ><Icon name="logout"
          /></button>
        </div>
        <div class="meta">
          rev {{ publication?.revision?.slice(0, 8) || '—' }}
          <template v-if="overview"
            ><br />{{ new Date(overview.at * 1000).toLocaleString('zh-CN') }}</template
          >
        </div>
      </div>
    </aside>

    <main class="main">
      <div class="wrap">
        <header
          class="signal-status"
          :aria-busy="loading"
        >
          <span
            role="status"
            aria-live="polite"
            aria-atomic="true"
            :class="{ 'signal-warning': failures.length }"
            :key="checked"
            >{{
              loading
                ? '读取中'
                : failures.length
                  ? '数据不全'
                  : checked
                    ? '已读取 ' + checked
                    : '等待读取'
            }}</span
          >
          <button
            class="auto-mode"
            :aria-pressed="auto"
            @click="auto = !auto"
            title="自动刷新面板，不拉取订阅"
            >{{ auto ? '自动 60s' : '手动' }}</button
          >
          <button
            class="icon-btn signal-reload"
            aria-label="刷新面板数据"
            :disabled="loading"
            :aria-busy="loading"
            :title="loading ? '正在读取快照，不触发订阅刷新' : '仅刷新面板数据，不拉取订阅'"
            @click="load()"
            ><Icon name="refresh"
          /></button>
          <button
            class="icon-btn handheld"
            aria-label="切换深浅色"
            @click="toggleTheme"
            ><Icon :name="theme === 'dark' ? 'sun' : 'moon'"
          /></button>
          <button
            class="icon-btn handheld"
            aria-label="退出登录"
            @click="logout"
            ><Icon name="logout"
          /></button>
        </header>
        <div
          v-if="failures.length"
          class="err-box"
          role="alert"
          >{{ failures.join('、') }}读取失败，相关数据暂缺或为旧快照。<button
            class="link"
            :disabled="loading"
            @click="load()"
            >重试</button
          ></div
        >
        <div
          v-if="!checked && loading"
          class="signal-skeleton"
          aria-label="首次读取中"
        ></div>
        <MotionView
          v-else
          :view="route.page + (detail ? '/' + route.arg : '')"
          :data-screen="route.page"
        >
          <div
            v-if="removalNotice && route.page === 'subscriptions' && !detail"
            role="status"
            class="signal-status"
            ><span>{{ removalNotice }}</span
            ><button
              class="link"
              @click="removalNotice = ''"
              >知道了</button
            ></div
          >
          <template v-if="detail">
            <SubscriptionDetailPage
              :overview="overview"
              :publication="publication"
              :pool="pool"
              :key="route.arg"
              :sub-id="route.arg"
              @removed="removeRow"
              :now="now"
              @change="load(true)"
              @back="go('subscriptions')"
            />
          </template>
          <KeepAlive
            ><SubscriptionsPage
              v-if="!detail && route.page === 'subscriptions'"
              @removed="removeRow"
              :attention="route.arg === 'attention'"
              :overview="overview"
              :now="now"
              :loading="loading"
              @open="(id) => go('subscriptions/' + id)"
              @change="load(true)"
            />
          </KeepAlive>
          <NodesPage
            v-if="route.page === 'nodes'"
            :publication="publication"
            :pool="pool"
          />
          <PublishPage
            v-else-if="route.page === 'publish'"
            :publication="publication"
            :policies="policies"
            :now="now"
            @change="load(true)"
          />
          <SettingsPage
            v-else-if="route.page === 'settings'"
            :policies="policies"
            :overview="overview"
            @change="load(true)"
          />
          <OverviewPage
            v-else-if="route.page !== 'subscriptions'"
            :overview="overview"
            :publication="publication"
            :pool="pool"
            :policies="policies"
            :now="now"
            :loading="loading"
            @refresh="load()"
            @open="(id) => go('subscriptions/' + id)"
          />
        </MotionView>
      </div>
    </main>

    <nav
      class="bottom-nav"
      aria-label="移动主导航"
    >
      <a
        v-for="n in NAVIDS"
        :key="n.id"
        :href="'#/' + (n.id === 'overview' ? '' : n.id)"
        :class="{ active: route.page === n.id }"
        :aria-current="route.page === n.id ? 'page' : undefined"
      >
        <motion.span
          v-if="route.page === n.id"
          class="nav-indicator"
          aria-hidden="true"
          :layout-id="reduced ? undefined : 'mobile-navigation'"
          :transition="{
            type: 'spring',
            stiffness: 480,
            damping: 38,
            duration: reduced ? 0 : undefined,
          }"
        />
        <Icon
          :name="n.icon"
          :size="19"
        /><span>{{ n.label }}</span>
      </a>
    </nav>
  </div>
</template>

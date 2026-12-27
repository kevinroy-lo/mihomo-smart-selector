<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Icon } from './shared'
import { useAccessSession } from '../app/useAccessSession'
import {
  getOverview, getPublication, getPool, getPolicies,
  type SubscriptionsOverview, type Publication, type Pool, type PolicyDocument,
} from './api'
import LoginPage from './pages/LoginPage.vue'
import OverviewPage from './pages/OverviewPage.vue'
import SubscriptionsPage from './pages/SubscriptionsPage.vue'
import SubscriptionDetailPage from './pages/SubscriptionDetailPage.vue'
import NodesPage from './pages/NodesPage.vue'
import PublishPage from './pages/PublishPage.vue'
import SettingsPage from './pages/SettingsPage.vue'

const { access, token, applyToken, signOut } = useAccessSession()

const theme = ref(localStorage.getItem('sd-theme') === 'dark' ? 'dark' : 'light')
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
  { id: 'overview', label: '总览', icon: 'overview' },
  { id: 'subscriptions', label: '订阅', icon: 'subscriptions' },
  { id: 'nodes', label: '节点', icon: 'nodes' },
  { id: 'publish', label: '发布', icon: 'publish' },
  { id: 'settings', label: '设置', icon: 'settings' },
]

const overview = ref<SubscriptionsOverview | null>(null)
const publication = ref<Publication | null>(null)
const pool = ref<Pool | null>(null)
const policies = ref<PolicyDocument | null>(null)
const loading = ref(false)
const failure = ref('')
const now = ref(Math.floor(Date.now() / 1000))

async function load() {
  if (access.value) return
  loading.value = true
  failure.value = ''
  try {
    const [o, p, l, k] = await Promise.all([getOverview(), getPublication(), getPool(), getPolicies()])
    overview.value = o
    publication.value = p
    pool.value = l
    policies.value = k
    now.value = Math.floor(Date.now() / 1000)
  } catch (error) {
    failure.value = error instanceof Error ? error.message : '加载失败'
  } finally {
    loading.value = false
  }
}

function onToken(value: string) {
  token.value = value
  applyToken()
  load()
}
function logout() {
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
    if (!access.value && document.visibilityState === 'visible') load()
  }, 60000)
})
watch(access, (v) => {
  if (!v) load()
})
</script>

<template>
  <LoginPage v-if="access" @token="onToken" />
  <div v-else class="app">
    <aside class="side">
      <a class="brand" href="#/">
        <span class="brand-mark"><Icon name="nodes" :size="16" /></span>
        <span class="brand-text"><b>Node Steward</b><span>节点治理</span></span>
      </a>
      <nav class="nav">
        <div class="nav-label">Workspace</div>
        <a
          v-for="n in NAVIDS"
          :key="n.id"
          :href="'#/' + (n.id === 'overview' ? '' : n.id)"
          :class="{ active: route.page === n.id }"
        >
          <Icon :name="n.icon" /><span>{{ n.label }}</span>
        </a>
      </nav>
      <div class="side-foot">
        <div class="row">
          <button class="icon-btn" aria-label="切换深浅色" @click="toggleTheme">
            <Icon :name="theme === 'dark' ? 'sun' : 'moon'" />
          </button>
          <button class="icon-btn" aria-label="退出登录" @click="logout"><Icon name="logout" /></button>
        </div>
        <div class="meta">
          rev {{ publication?.revision?.slice(0, 8) || '—' }}
          <template v-if="overview"><br />{{ new Date(overview.at * 1000).toLocaleString('zh-CN') }}</template>
        </div>
      </div>
    </aside>

    <main class="main">
      <div class="wrap">
        <div v-if="failure" class="err-box" role="alert">
          {{ failure }} · <button class="link" @click="load()">重试</button>
        </div>
        <template v-if="route.page === 'subscriptions' && route.arg">
          <SubscriptionDetailPage
            :overview="overview"
            :publication="publication"
            :pool="pool"
            :sub-id="route.arg"
            :now="now"
            @change="load()"
            @back="go('subscriptions')"
          />
        </template>
        <SubscriptionsPage
          v-else-if="route.page === 'subscriptions'"
          :overview="overview"
          :now="now"
          :loading="loading"
          @open="(id) => go('subscriptions/' + id)"
          @change="load()"
        />
        <NodesPage v-else-if="route.page === 'nodes'" :publication="publication" :pool="pool" />
        <PublishPage v-else-if="route.page === 'publish'" :publication="publication" :policies="policies" :now="now" @change="load()" />
        <SettingsPage v-else-if="route.page === 'settings'" :policies="policies" :overview="overview" />
        <OverviewPage
          v-else
          :overview="overview"
          :publication="publication"
          :pool="pool"
          :now="now"
          :loading="loading"
          @refresh="load()"
          @open="(id) => go('subscriptions/' + id)"
        />
      </div>
      <div class="footnote" style="padding: 18px 36px 0">
        Node Steward · 数据来自本机 Feed 快照（{{ new Date(now * 1000).toLocaleTimeString('zh-CN') }} 更新）
      </div>
    </main>

    <nav class="bottom-nav">
      <a
        v-for="n in NAVIDS"
        :key="n.id"
        :href="'#/' + (n.id === 'overview' ? '' : n.id)"
        :class="{ active: route.page === n.id }"
      >
        <Icon :name="n.icon" :size="19" /><span>{{ n.label }}</span>
      </a>
    </nav>
  </div>
</template>

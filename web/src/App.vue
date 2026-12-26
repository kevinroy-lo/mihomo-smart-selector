<script setup lang="ts">
import { locale, t, translateMessage } from './i18n/index'
import { computed, ref, watch, useTemplateRef } from 'vue'
import {
  House,
  Network,
  ScanLine,
  List,
  History,
  Settings,
  Moon,
  Sun,
  Radio,
  ArrowRight,
  CodeXml,
  ExternalLink,
  Globe,
  ShieldCheck,
  Rss,
  SlidersHorizontal,
  Layers3,
  Send,
  MoreHorizontal,
  X,
} from '@lucide/vue'
import { useApplication } from './app/useApplication'
import ScanWorkbench from './features/scan/ScanWorkbench.vue'
import StewardWorkbench from './features/steward/StewardWorkbench.vue'
import type { WorkbenchMode } from './features/steward/types'
import LanguageSelect from './shared/components/LanguageSelect.vue'
import SettingsWorkspace from './features/settings/SettingsWorkspace.vue'
import { useAppearance } from './features/settings/useAppearance'
import AsyncPanel from './shared/components/AsyncPanel.vue'
import { provideUnsavedChanges } from './app/unsavedChanges'
import ProjectVersion from './shared/components/ProjectVersion.vue'
import AppDialog from './shared/components/AppDialog.vue'
const panels = {
  governance: () => import('./features/governance/GovernancePage.vue'),
  nodes: () => import('./features/node-catalog/NodeCatalog.vue'),
  history: () => import('./features/history/SwitchHistory.vue'),
  monitor: () => import('./features/monitor/MonitoringPage.vue'),
  connectivity: () => import('./features/connectivity/ConnectivityPage.vue'),
}
const {
  page,
  access,
  token,
  unlock,
  signOut,
  feedback,
  discovery,
  restoringForm,
  scanView,
  catalogView,
  historyView,
  navigation: actions,
} = useApplication(provideUnsavedChanges())
const { health, groups, services, load, authFailed } = discovery
const { notice, noticeWarning, failure } = feedback
const {
  pendingChoice,
  choiceDialog,
  switching,
  current,
  configLocked,
  confirmChoice,
  regionLabel,
  statusLabel,
  scan,
} = scanView
const { openMonitorScan } = actions
function navigateTo(id: string) {
  page.value = id as (typeof navigation)[number]['id']
  mobileAdvancedOpen.value = false
}
const { palette, mode: appearanceMode, theme, toggleTheme } = useAppearance()
const workspace = useTemplateRef<HTMLElement>('workspace')
const navigation = [
  {
    id: 'home',
    label: '首页',
    shortLabel: '首页',
    description: '发布状态与来源概览',
    icon: House,
  },
  {
    id: 'sources',
    label: '来源',
    shortLabel: '来源',
    description: '管理 Steward 上游来源，统一进入策略测速和高可用发布',
    icon: Rss,
  },
  {
    id: 'policies',
    label: '策略测速',
    shortLabel: '测速',
    description: '按业务或地区分批验证节点，控制保留数量和来源宽度',
    icon: SlidersHorizontal,
  },
  {
    id: 'pool',
    label: '高可用节点',
    shortLabel: '节点',
    description: '查看新鲜健康节点、延迟证据和所属策略',
    icon: Layers3,
  },
  {
    id: 'publish',
    label: '发布到 Open-Box',
    shortLabel: '发布',
    description: '只向 Open-Box 提供 Steward 高可用订阅',
    icon: Send,
  },
  {
    id: 'governance',
    label: '节点治理',
    shortLabel: '治理',
    description: '查看 Open-Box 节点目录治理、事件与预算',
    icon: ShieldCheck,
  },
  {
    id: 'scan',
    label: '扫描工作台',
    shortLabel: '扫描',
    description: '为所选服务找到更稳定的节点',
    icon: ScanLine,
  },
  {
    id: 'monitor',
    label: '持续监控',
    shortLabel: '监控',
    description: '查看持续采样、节点健康与故障记录',
    icon: Radio,
  },
  {
    id: 'connectivity',
    label: '连通性测试',
    shortLabel: '连通性',
    description: '查看当前网络访问常用服务的连通性与响应时间。',
    icon: Globe,
  },
  {
    id: 'nodes',
    label: '节点目录',
    shortLabel: '目录',
    description: '按地区、来源与协议查找节点',
    icon: List,
  },
  {
    id: 'history',
    label: '选择历史',
    shortLabel: '历史',
    description: '核对节点切换与 Controller 回读结果',
    icon: History,
  },
  {
    id: 'settings',
    label: '偏好设置',
    shortLabel: '设置',
    description: '管理服务配置、存储与界面偏好',
    icon: Settings,
  },
] as const
const primaryNav = navigation.slice(0, 5)
const advancedNav = navigation.slice(5)
function navigationLabel(item: { id: string; label: string }) {
  return item.id === 'sources' && locale.value === 'en' ? t('订阅来源') : t(item.label)
}
function shortNavigationLabel(item: { id: string; label: string; shortLabel: string }) {
  return item.id === 'sources' ? navigationLabel(item) : t(item.shortLabel)
}
watch(page, () => {
  window.scrollTo(0, 0)
  mobileAdvancedOpen.value = false
})
const mobileAdvancedOpen = ref(false)
const currentPage = computed(
  () => navigation.find((item) => item.id === page.value) || navigation[0],
)
const stewardMode = computed<WorkbenchMode | undefined>(() => {
  const id = page.value
  if (id === 'home' || id === 'sources' || id === 'policies' || id === 'pool' || id === 'publish')
    return id
  return undefined
})
</script>

<template>
  <main
    v-if="access"
    class="access"
  >
    <form @submit.prevent="unlock">
      <LanguageSelect />
      <Network
        class="mark"
        aria-hidden="true"
      /><h1>Node Steward</h1>
      <p>{{ t('订阅与节点管理') }}</p>

      <p>{{ t('令牌保存在当前浏览器，请在可信设备上登录。') }}</p>
      <p
        v-if="authFailed"
        class="access-error"
        role="alert"
      >
        {{ t('Token 无效或已变更，请重新输入。') }}
      </p>
      <label
        >{{ t('管理令牌')
        }}<input
          v-model="token"
          name="access-token"
          type="password"
          autocomplete="current-password"
          :spellcheck="false"
      /></label>
      <button
        class="access-submit"
        :disabled="!token.trim()"
      >
        {{ t('登录') }}
      </button>
    </form>
  </main>

  <div
    v-else
    class="shell"
  >
    <a
      class="skip-link"
      href="#workspace"
      @click.prevent="workspace?.focus()"
      >{{ t('跳至主内容') }}</a
    >
    <aside class="desktop-sidebar">
      <div
        class="brand console-brand"
        translate="no"
        ><Network
          :size="32"
          :stroke-width="1.6"
          aria-hidden="true"
        /><div
          >Node Steward <small>{{ t('节点与订阅管理') }}</small></div
        ></div
      >
      <nav :aria-label="t('主导航')"
        ><span class="section-label">{{ t('工作区') }}</span>
        <button
          v-for="item in primaryNav"
          :key="item.id"
          :class="{ active: page === item.id }"
          :aria-label="navigationLabel(item)"
          :aria-current="page === item.id ? 'page' : undefined"
          @click="navigateTo(item.id)"
          ><component
            :is="item.icon"
            aria-hidden="true"
          /><span class="nav-full">{{ navigationLabel(item) }}</span
          ><span class="nav-short">{{ shortNavigationLabel(item) }}</span></button
        >
        <details
          class="advanced-navigation"
          :open="advancedNav.some((item) => item.id === page)"
        >
          <summary
            ><span class="nav-full">{{ t('高级工具') }}</span
            ><span class="nav-short">{{ t('更多') }}</span></summary
          >
          <div class="advanced-navigation-items">
            <button
              v-for="item in advancedNav"
              :key="item.id"
              :class="{ active: page === item.id }"
              :aria-label="navigationLabel(item)"
              :aria-current="page === item.id ? 'page' : undefined"
              @click="navigateTo(item.id)"
              ><component
                :is="item.icon"
                aria-hidden="true"
              /><span class="nav-full">{{ navigationLabel(item) }}</span
              ><span class="nav-short">{{ shortNavigationLabel(item) }}</span></button
            >
            <button
              class="mobile-exit"
              type="button"
              @click="signOut"
              >{{ t('退出登录') }}</button
            >
          </div>
        </details>
      </nav>
      <footer class="sidebar-footer">
        <a
          class="project-link"
          href="https://github.com/Uddoo/mihomo-smart-selector"
          target="_blank"
          rel="noopener noreferrer"
          :aria-label="t('在新标签页打开 Mihomo Smart Selector 开源项目')"
        >
          <CodeXml
            :size="20"
            :stroke-width="1.6"
            aria-hidden="true"
          /><span class="project-link-label">GitHub {{ t('开源项目') }}</span
          ><ExternalLink
            :size="14"
            class="project-link-external"
            aria-hidden="true"
          />
        </a>
        <ProjectVersion class="sidebar-version" />
        <div
          class="sidebar-connection"
          :class="{ offline: !health?.mihomo_connected }"
          ><span class="connection-dot"></span
          ><span>{{
            health?.mihomo_connected ? t('Controller 已连接') : t('Controller 不可用')
          }}</span></div
        >
        <button
          class="sidebar-signout"
          type="button"
          @click="signOut"
        >
          {{ t('退出登录') }}
        </button>
      </footer>
    </aside>
    <div class="mobile-navigation">
      <nav
        class="mobile-navigation-capsule"
        :aria-label="t('主导航')"
      >
        <button
          v-for="item in primaryNav"
          :key="item.id"
          type="button"
          :class="{ active: page === item.id }"
          :aria-label="navigationLabel(item)"
          :aria-current="page === item.id ? 'page' : undefined"
          @click="navigateTo(item.id)"
        >
          <component
            :is="item.icon"
            :size="19"
            aria-hidden="true"
          />
          <span>{{ shortNavigationLabel(item) }}</span>
        </button>
      </nav>
      <AppDialog
        class="mobile-more-sheet"
        :open="mobileAdvancedOpen"
        aria-labelledby="mobile-more-title"
        @close="mobileAdvancedOpen = false"
      >
        <header class="mobile-more-header">
          <LanguageSelect class="sheet-language" />
          <h2 id="mobile-more-title">{{ t('更多工具') }}</h2>
          <button
            type="button"
            class="mobile-more-close"
            :aria-label="t('关闭面板')"
            @click="mobileAdvancedOpen = false"
          >
            <X
              :size="18"
              aria-hidden="true"
            />
          </button>
        </header>
        <div
          class="mobile-navigation-menu"
          role="menu"
          :aria-label="t('更多工具')"
        >
          <button
            v-for="item in advancedNav"
            :key="item.id"
            type="button"
            role="menuitem"
            :class="{ active: page === item.id }"
            @click="navigateTo(item.id)"
          >
            <component
              :is="item.icon"
              :size="18"
              aria-hidden="true"
            />
            <span>{{ navigationLabel(item) }}</span>
          </button>
          <button
            type="button"
            role="menuitem"
            class="mobile-signout"
            @click="signOut"
          >
            <X
              :size="18"
              aria-hidden="true"
            /><span>{{ t('退出登录') }}</span>
          </button>
        </div>
      </AppDialog>
    </div>

    <main
      id="workspace"
      ref="workspace"
      class="work"
      tabindex="-1"
    >
      <header>
        <div class="page-heading"
          ><span class="page-symbol"
            ><component
              :is="currentPage.icon"
              :size="22"
              aria-hidden="true" /></span
          ><div>
            <h1>{{
              page === 'home'
                ? 'Node Steward'
                : page === 'sources'
                  ? navigationLabel(currentPage)
                  : page === 'connectivity'
                    ? t('服务连通性测试')
                    : translateMessage(currentPage.label)
            }}</h1>
            <p class="page-description"
              >{{ translateMessage(currentPage.description)
              }}<span
                v-if="health?.mihomo_version === 'dev-mock'"
                class="fixture-label"
                >{{ t('示例数据') }}</span
              ></p
            >
          </div></div
        >
        <div class="header-actions"
          ><LanguageSelect class="desktop-language" /><button
            class="theme"
            :aria-label="theme === 'light' ? t('切换到深色主题') : t('切换到明亮主题')"
            @click="toggleTheme"
            ><Moon
              v-if="theme === 'light'"
              :size="17"
              aria-hidden="true"
            /><Sun
              v-else
              :size="17"
              aria-hidden="true"
            /><span>{{
              t('{p0}主题', { p0: theme === 'light' ? t('深色') : t('明亮') })
            }}</span></button
          ><button
            type="button"
            class="more-trigger"
            :aria-expanded="mobileAdvancedOpen"
            :aria-label="t('更多工具')"
            aria-haspopup="dialog"
            @click="mobileAdvancedOpen = true"
            ><MoreHorizontal
              :size="21"
              aria-hidden="true" /></button
        ></div>
      </header>

      <div
        v-if="failure"
        class="notice error"
        role="alert"
        >{{ translateMessage(failure) }}</div
      >
      <div
        v-if="notice"
        :class="['notice', { warning: noticeWarning }]"
        role="status"
        >{{ translateMessage(notice) }}</div
      >

      <StewardWorkbench
        v-if="stewardMode"
        :initial-mode="stewardMode"
        @navigate="navigateTo"
      />
      <AsyncPanel
        v-else-if="page === 'governance'"
        key="governance"
        :loader="panels.governance"
      />

      <ScanWorkbench
        v-else-if="page === 'scan'"
        :state="scanView"
      />

      <AsyncPanel
        v-else-if="page === 'nodes'"
        key="nodes"
        :loader="panels.nodes"
        :state="catalogView"
      />

      <AsyncPanel
        v-else-if="page === 'monitor'"
        key="monitor"
        :loader="panels.monitor"
        :groups="groups"
        :services="services"
        :scan-locked="configLocked || scanView.loading.value"
        @open-scan="openMonitorScan"
      />
      <AsyncPanel
        v-else-if="page === 'connectivity'"
        key="connectivity"
        :loader="panels.connectivity"
        :groups="groups"
        :services="services"
        :recent="scanView.recent.value"
        :ready="discovery.metadataValid.value && !!health?.mihomo_connected"
        :loading="discovery.loading.value"
        :read-at="discovery.discoveryUpdatedAt.value"
        :locked="configLocked || actions.openingServiceScan.value"
        :restoring-scan="restoringForm"
        @refresh="load"
        @candidates="actions.openServiceCandidates"
        @scan="actions.openServiceScan"
        @setup="page = 'scan'"
        @verify="actions.prepareServiceVerification"
      />
      <AsyncPanel
        v-else-if="page === 'history'"
        key="history"
        :loader="panels.history"
        :state="historyView"
      />

      <SettingsWorkspace
        v-else
        v-model:palette="palette"
        v-model:mode="appearanceMode"
        :theme="theme"
        :connected="!!health?.mihomo_connected"
        :locked="configLocked"
        :groups="groups"
        :profiles="services?.profiles || []"
        @refresh="load()"
      />
    </main>
    <dialog
      ref="choiceDialog"
      class="choice-dialog"
      aria-labelledby="choice-title"
      @cancel="switching ? $event.preventDefault() : (pendingChoice = null)"
      @close="pendingChoice = null"
    >
      <template v-if="pendingChoice"
        ><h2 id="choice-title">{{ t('确认切换节点') }}</h2
        ><p>{{ t('将 {p0} 的当前节点切换为：', { p0: scan?.request.target_group }) }}</p
        ><div class="switch-path"
          ><span>{{ current?.now || '—' }}</span
          ><ArrowRight :size="18" /><strong>{{ pendingChoice.name }}</strong></div
        ><p>{{
          t('性能评分 {p0} / 90 · {p1}', {
            p0: pendingChoice.score.toFixed(1),
            p1: regionLabel(pendingChoice.inferred_region),
          })
        }}</p
        ><p class="confirm-scope">{{
          t('严格验证：{p0} · 地区验证：{p1}', {
            p0: translateMessage(statusLabel(pendingChoice.strict_verification_status)),
            p1: translateMessage(statusLabel(pendingChoice.region_verification_status)),
          })
        }}</p
        ><div class="dialog-actions"
          ><button
            :disabled="switching"
            @click="pendingChoice = null"
            >{{ t('取消') }}</button
          ><button
            class="primary"
            :disabled="switching"
            @click="confirmChoice"
            >{{ switching ? t('正在切换') : t('确认切换') }}</button
          ></div
        ></template
      >
    </dialog>
  </div>
</template>

<style scoped>
.advanced-navigation {
  display: grid;
  gap: 2px;
  margin-top: 8px;
  width: 100%;
  min-width: 0;
}
.advanced-navigation > summary {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 32px;
  padding: 0 10px;
  border-radius: var(--radius-sm);
  color: var(--muted);
  font-size: 11px;
  font-weight: 500;
  letter-spacing: 0.04em;
  list-style: none;
  cursor: pointer;
  user-select: none;
  width: 100%;
  min-width: 0;
}
.advanced-navigation > summary::-webkit-details-marker {
  display: none;
}
.advanced-navigation > summary::after {
  content: '';
  width: 6px;
  height: 6px;
  margin-left: auto;
  border-right: 1.4px solid currentColor;
  border-bottom: 1.4px solid currentColor;
  transform: rotate(45deg) translateY(-2px);
  transition: transform 160ms;
}
.advanced-navigation[open] > summary::after {
  transform: rotate(225deg) translateY(-2px);
}
.advanced-navigation > summary:hover {
  color: var(--text);
  background: var(--surface-muted);
}
.advanced-navigation-items {
  display: grid;
  gap: 2px;
  width: 100%;
  min-width: 0;
}
.advanced-navigation-items button {
  min-height: 38px;
  width: 100%;
  min-width: 0;
}
@media (max-width: 760px) {
  .shell > aside > nav {
    grid-template-columns: repeat(4, minmax(0, 1fr)) minmax(48px, 0.84fr);
    align-items: start;
    gap: 4px;
  }
  .shell > aside > nav > button {
    min-height: 48px;
  }
  .advanced-navigation {
    margin-top: 0;
    grid-column: 1 / -1;
  }
  .advanced-navigation > summary {
    justify-content: center;
    gap: 6px;
    min-height: 48px;
    padding: 0;
    border: 1px solid var(--line);
    background: var(--surface);
    font-size: 12px;
    letter-spacing: 0;
  }
  .advanced-navigation > summary::after {
    margin-left: 0;
  }

  .advanced-navigation-items {
    grid-template-columns: repeat(5, minmax(0, 1fr));
    gap: 4px;
    padding-top: 4px;
  }
  .advanced-navigation-items button {
    min-height: 44px;
  }
}
</style>

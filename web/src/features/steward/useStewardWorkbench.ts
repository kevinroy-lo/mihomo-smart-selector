import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { intlLocale, t } from '../../i18n/index'
import { api, APIError } from '../../shared/api/api'
import {
  initialPolicy,
  type Batch,
  type FeedSummary,
  type Policy,
  type PolicyBoard,
  type PoolBoard,
  type Source,
  type SourceBoard,
} from './types'

export function useStewardWorkbench() {
  const mode = ref<'home' | 'sources' | 'subscriptions' | 'policies' | 'pool' | 'publish'>('home')
  const sourceBoard = ref<SourceBoard>()
  const policyBoard = ref<PolicyBoard>()
  const poolBoard = ref<PoolBoard>()
  const feed = ref<FeedSummary>()
  const publicationRevision = ref('')
  const now = ref(Date.now())
  const loading = ref(false)
  const loaded = ref(false)
  const saving = ref(false)
  const fault = ref('')
  const notice = ref('')
  const stale = ref(false)
  const search = ref('')
  const sourceFilter = ref<'all' | 'issues' | 'off'>('all')
  const selectedPolicy = ref('ALL')
  const policyDrawer = ref(false)
  const sourceDrawer = ref(false)
  const confirmation = ref<{
    title: string
    message: string
    resolve: (accepted: boolean) => void
  }>()
  const editingSource = ref<Source>()
  const editingPolicyId = ref('')
  const policyDraft = reactive(initialPolicy())
  const sourceDraft = reactive({ name: '', url: '', enabled: true })
  let timer: number | undefined
  let clockTimer: number | undefined
  let disposed = false

  const sources = computed(() => sourceBoard.value?.sources || [])
  const enabledSources = computed(() => sources.value.filter((source) => source.enabled))
  const issues = computed(() =>
    sources.value.filter((source) => {
      const stats = source.stats
      if (!stats) return false
      if (stats.Errors || stats.Candidates === 0) return true
      // For Open-Box rows, an untested catalog is waiting rather than failed.
      if (source.readonly && stats.Tested !== undefined) {
        return stats.Tested > 0 && stats.Healthy === 0
      }
      return stats.Candidates > 0 && stats.Healthy === 0
    }),
  )
  const filteredSources = computed(() =>
    sources.value.filter((source) => {
      const needle = search.value.trim().toLowerCase()
      const matchesFilter =
        sourceFilter.value === 'all' ||
        (sourceFilter.value === 'off' && !source.enabled) ||
        (sourceFilter.value === 'issues' && issues.value.includes(source))
      const matchesSearch =
        !needle || `${source.name} ${source.host}`.toLowerCase().includes(needle)
      return matchesFilter && matchesSearch
    }),
  )
  const activeBatch = computed<Batch | undefined>(() => {
    const batch = policyBoard.value?.batch || undefined
    return batch?.status === 'running' ? batch : undefined
  })
  const currentPolicy = computed(() =>
    policyBoard.value?.policies.find((item) => item.id === selectedPolicy.value),
  )
  const selectedPolicyName = computed(() => {
    const id = activeBatch.value?.policy_id || selectedPolicy.value
    return policyBoard.value?.policies.find((item) => item.id === id)?.name || id
  })
  const publishFresh = computed(
    () => !stale.value && !!feed.value && feed.value.expires * 1000 > now.value,
  )

  async function loadSources() {
    sourceBoard.value = await api<SourceBoard>('/subscriptions/sources', { timeoutMs: 10000 })
    feed.value = await api<FeedSummary>('/subscriptions', { timeoutMs: 10000 })
    try {
      const meta = await api<{ revision?: string }>('/publication', { timeoutMs: 10000 })
      publicationRevision.value = meta.revision || ''
    } catch {
      publicationRevision.value = ''
    }
  }
  async function loadPolicies() {
    policyBoard.value = await api<PolicyBoard>('/policies', { timeoutMs: 10000 })
    if (
      selectedPolicy.value &&
      !policyBoard.value.policies.some((item) => item.id === selectedPolicy.value)
    ) {
      selectedPolicy.value =
        policyBoard.value.policies.find((item) => item.enabled)?.id ||
        policyBoard.value.policies[0]?.id ||
        ''
    }
  }
  async function loadPool() {
    try {
      poolBoard.value = await api<PoolBoard>('/pool', { timeoutMs: 10000 })
    } catch (error) {
      // A fresh install has no pool.json until the first policy-aware feed tick.
      if (error instanceof APIError && error.status === 503 && !poolBoard.value) {
        poolBoard.value = { at: 0, total: 0, nodes: [] }
        return
      }
      throw error
    }
  }
  async function refresh() {
    if (loading.value || disposed) return
    loading.value = true
    fault.value = ''
    const previous = {
      sourceBoard: sourceBoard.value,
      policyBoard: policyBoard.value,
      poolBoard: poolBoard.value,
      feed: feed.value,
      publicationRevision: publicationRevision.value,
    }
    try {
      // Do not restore the snapshot until every in-flight read has settled.
      const results = await Promise.allSettled([loadSources(), loadPolicies(), loadPool()])
      const failed = results.find((result) => result.status === 'rejected')
      if (failed?.status === 'rejected') throw failed.reason
      now.value = Date.now()
      stale.value = false
    } catch (error) {
      sourceBoard.value = previous.sourceBoard
      policyBoard.value = previous.policyBoard
      poolBoard.value = previous.poolBoard
      feed.value = previous.feed
      publicationRevision.value = previous.publicationRevision
      stale.value = true
      fault.value =
        error instanceof APIError && error.status === 401
          ? '登录已失效，请重新登录。'
          : '读取 Steward 状态失败，请稍后重试。'
    } finally {
      loading.value = false
      loaded.value = true
    }
  }
  function resetSource(source?: Source) {
    fault.value = ''
    editingSource.value = source
    sourceDraft.name = source?.name || ''
    sourceDraft.url = ''
    sourceDraft.enabled = source?.enabled ?? true
    sourceDrawer.value = true
  }
  function sourceDraftDirty() {
    if (!sourceDrawer.value) return false
    if (!editingSource.value)
      return !!sourceDraft.name.trim() || !!sourceDraft.url.trim() || !sourceDraft.enabled
    return (
      sourceDraft.name.trim() !== editingSource.value.name ||
      sourceDraft.enabled !== editingSource.value.enabled ||
      !!sourceDraft.url.trim()
    )
  }
  async function closeSource(force = false) {
    if (
      !force &&
      sourceDraftDirty() &&
      !(await confirmAction('放弃订阅源修改', '当前修改尚未保存，确定关闭吗？'))
    )
      return
    sourceDrawer.value = false
    editingSource.value = undefined
    fault.value = ''
  }
  function confirmAction(title: string, message: string) {
    return new Promise<boolean>((resolve) => {
      confirmation.value = { title, message, resolve }
    })
  }
  function settleConfirmation(accepted: boolean) {
    const pending = confirmation.value
    confirmation.value = undefined
    pending?.resolve(accepted)
  }
  async function mutateSource(
    action: 'add' | 'edit' | 'remove' | 'refresh',
    source?: Source,
    toggle = false,
  ) {
    if (!sourceBoard.value || saving.value) return
    if (
      action === 'remove' &&
      !(await confirmAction(
        '删除订阅源',
        `确定删除「${source?.name}」？该操作会把来源和节点从 Steward 中移除。`,
      ))
    )
      return
    if (
      action === 'edit' &&
      toggle &&
      source?.enabled &&
      !(await confirmAction('停用订阅源', `停用「${source.name}」后，它将暂时不参与测速和发布。`))
    )
      return
    saving.value = true
    fault.value = ''
    try {
      const target = source || editingSource.value
      const body: Record<string, unknown> = {
        action,
        id: target?.id,
        revision: sourceBoard.value.revision,
      }
      if (action === 'add' || action === 'edit') {
        body.name = toggle ? target?.name : sourceDraft.name.trim() || target?.name
        body.url = toggle ? '' : sourceDraft.url.trim()
        body.enabled =
          action === 'edit' && target
            ? toggle
              ? !target.enabled
              : sourceDraft.enabled
            : sourceDraft.enabled
      }
      await api('/subscriptions/sources', {
        method: 'POST',
        body: JSON.stringify(body),
        timeoutMs: 15000,
      })
      sourceDrawer.value = false
      editingSource.value = undefined
      notice.value = action === 'refresh' ? '已提交来源刷新。' : '订阅源已保存。'
      await loadSources()
    } catch (error) {
      fault.value =
        error instanceof APIError && error.status === 401
          ? '登录已失效，请重新登录。'
          : error instanceof APIError && error.status === 409
            ? '订阅源已在其他窗口修改，请刷新后重试。'
            : error instanceof APIError
              ? error.message === 'Request failed'
                ? '保存订阅源失败，请检查名称和 HTTPS 地址。'
                : error.message
              : '保存订阅源失败，请检查名称和 HTTPS 地址。'
    } finally {
      saving.value = false
    }
  }
  function openPolicy(policy?: Policy) {
    const next = policy
      ? {
          ...policy,
          services: [...(policy.services || [])],
          custom_targets: [...(policy.custom_targets || [])].map((target) => ({ ...target })),
        }
      : initialPolicy()
    fault.value = ''
    Object.assign(policyDraft, next)
    editingPolicyId.value = policy?.id || ''
    policyDrawer.value = true
  }
  function addPolicy() {
    openPolicy()
  }
  function addCustomTarget() {
    if (policyDraft.custom_targets.length >= 8) {
      fault.value = '每条策略最多配置 8 个自定义测试目标。'
      return
    }
    policyDraft.custom_targets.push({
      name: '',
      url: '',
      expected_status: 200,
      timeout_ms: 3500,
    })
  }
  function removeCustomTarget(index: number) {
    policyDraft.custom_targets.splice(index, 1)
  }
  function policyDraftDirty() {
    if (!policyDrawer.value) return false
    if (!editingPolicyId.value) {
      return !!(
        policyDraft.id.trim() ||
        policyDraft.name.trim() ||
        policyDraft.region ||
        policyDraft.services.length ||
        policyDraft.custom_targets.length ||
        policyDraft.keep !== 6 ||
        policyDraft.per_source !== 6 ||
        policyDraft.batch_size !== 12 ||
        !policyDraft.enabled
      )
    }
    const original = policyBoard.value?.policies.find((item) => item.id === editingPolicyId.value)
    if (!original) return true
    return (
      policyDraft.id.trim().toUpperCase() !== original.id ||
      policyDraft.name.trim() !== original.name ||
      (policyDraft.region || '') !== (original.region || '') ||
      policyDraft.keep !== original.keep ||
      policyDraft.per_source !== original.per_source ||
      policyDraft.batch_size !== original.batch_size ||
      policyDraft.enabled !== original.enabled ||
      policyDraft.services.join('\0') !== original.services.join('\0') ||
      JSON.stringify(policyDraft.custom_targets) !== JSON.stringify(original.custom_targets || [])
    )
  }
  async function closePolicy(force = false) {
    if (
      !force &&
      policyDraftDirty() &&
      !(await confirmAction('放弃测速策略修改', '当前修改尚未保存，确定关闭吗？'))
    )
      return
    policyDrawer.value = false
    editingPolicyId.value = ''
    fault.value = ''
  }
  async function removePolicy(id: string) {
    if (!policyBoard.value || id === 'ALL') return
    if (!(await confirmAction('删除测速策略', '删除后，这条策略不再显示对应的筛选结果。'))) return
    const next = policyBoard.value.policies.filter((item) => item.id !== id)
    await savePolicies(next)
  }
  async function savePolicies(nextPolicies?: Policy[]) {
    if (!policyBoard.value || saving.value) return false
    const board = policyBoard.value
    const candidate = (nextPolicies || board.policies).map((item) => ({
      ...item,
      services: [...(item.services || [])],
      custom_targets: [...(item.custom_targets || [])].map((target) => ({ ...target })),
    }))
    saving.value = true
    fault.value = ''
    try {
      await api('/policies', {
        method: 'PUT',
        body: JSON.stringify({
          revision: board.revision,
          policies: candidate,
        }),
        timeoutMs: 15000,
      })
      notice.value = '测速策略已保存。'
      policyDrawer.value = false
      editingPolicyId.value = ''
      await loadPolicies()
      return true
    } catch (error) {
      fault.value =
        error instanceof APIError && error.status === 401
          ? '登录已失效，请重新登录。'
          : error instanceof APIError && error.status === 409
            ? '策略已在其他窗口修改，请刷新后重试。'
            : error instanceof APIError
              ? error.message === 'Request failed'
                ? '策略保存失败，请检查字段范围。'
                : error.message
              : '策略保存失败，请检查字段范围。'
      return false
    } finally {
      saving.value = false
    }
  }
  async function savePolicyDraft() {
    const item: Policy = {
      id: policyDraft.id.trim().toUpperCase(),
      name: policyDraft.name.trim(),
      region: policyDraft.region || '',
      services: [...policyDraft.services],
      custom_targets: policyDraft.custom_targets.map((target) => ({
        name: target.name.trim(),
        url: target.url.trim(),
        expected_status: Number(target.expected_status),
        timeout_ms: Number(target.timeout_ms),
      })),
      keep: Number(policyDraft.keep),
      per_source: Number(policyDraft.per_source),
      batch_size: Number(policyDraft.batch_size),
      enabled: policyDraft.enabled,
    }
    if (!policyBoard.value || !item.id || !item.name) {
      fault.value = '请填写策略标识和名称。'
      return
    }
    if (!/^[A-Z][A-Z0-9_-]{0,15}$/.test(item.id)) {
      fault.value = '策略标识需以字母开头，且只允许大写字母、数字、下划线和短横线。'
      return
    }
    if (
      !Number.isInteger(item.keep) ||
      item.keep < 1 ||
      item.keep > 128 ||
      !Number.isInteger(item.per_source) ||
      item.per_source < 1 ||
      item.per_source > 32 ||
      !Number.isInteger(item.batch_size) ||
      item.batch_size < 1 ||
      item.batch_size > 100
    ) {
      fault.value = '请填写有效的保留数、单源上限和每批测试数。'
      return
    }
    if (item.custom_targets.length > 8) {
      fault.value = '每条策略最多配置 8 个自定义测试目标。'
      return
    }
    const targetNames = new Set<string>()
    for (const target of item.custom_targets) {
      if (!target.name) {
        fault.value = '请填写自定义目标名称。'
        return
      }
      let parsed: URL
      try {
        parsed = new URL(target.url)
      } catch {
        fault.value = `自定义目标「${target.name}」的 URL 无效。`
        return
      }
      if (
        !target.name ||
        target.name.length > 48 ||
        /[\r\n\t]/.test(target.name) ||
        parsed.protocol !== 'https:' ||
        !!parsed.username ||
        !!parsed.hash ||
        (parsed.port !== '' && parsed.port !== '443') ||
        !parsed.hostname ||
        target.expected_status < 100 ||
        target.expected_status > 599 ||
        !Number.isInteger(target.expected_status) ||
        target.timeout_ms < 500 ||
        target.timeout_ms > 15000 ||
        !Number.isInteger(target.timeout_ms)
      ) {
        fault.value = `请检查自定义目标「${target.name}」：需要公网 HTTPS、有效状态码和 500–15000 毫秒超时。`
        return
      }
      const nameKey = target.name.toLocaleLowerCase()
      if (targetNames.has(nameKey)) {
        fault.value = '自定义测试目标名称不能重复。'
        return
      }
      targetNames.add(nameKey)
    }
    if (
      policyBoard.value.policies.some(
        (policy) => policy.id === item.id && policy.id !== editingPolicyId.value,
      )
    ) {
      fault.value = '策略标识已存在，请换一个。'
      return
    }
    const next = policyBoard.value.policies.map((policy) =>
      policy.id === editingPolicyId.value
        ? item
        : {
            ...policy,
            services: [...(policy.services || [])],
            custom_targets: [...(policy.custom_targets || [])].map((target) => ({ ...target })),
          },
    )
    if (!editingPolicyId.value) next.push(item)
    if (await savePolicies(next)) selectedPolicy.value = item.id
  }
  async function runPolicy(id = selectedPolicy.value) {
    if (!id || saving.value) return
    if (activeBatch.value) {
      fault.value = '已有批次正在执行。'
      return
    }
    saving.value = true
    fault.value = ''
    try {
      await api('/policies/run', {
        method: 'POST',
        body: JSON.stringify({ policy_id: id }),
        timeoutMs: 15000,
      })
      notice.value = `已提交「${policyBoard.value?.policies.find((item) => item.id === id)?.name || id}」测速批次。`
      await loadPolicies()
    } catch (error) {
      fault.value =
        error instanceof APIError && error.status === 401
          ? '登录已失效，请重新登录。'
          : error instanceof APIError && error.status === 409
            ? '已有批次正在执行。'
            : '测速批次提交失败。'
    } finally {
      saving.value = false
    }
  }
  function formatTime(value?: number) {
    if (!value) return t('暂无')
    return new Date(value * 1000).toLocaleString(intlLocale.value, {
      month: 'numeric',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    })
  }
  function status(source: Source) {
    if (source.readonly) {
      if (source.stats?.Errors) return '更新失败'
      if (!source.stats?.At) return '等待检测'
      if (source.stats.Candidates === 0) return '需关注'
      if (source.stats.Tested === 0) return '等待检测'
      return source.stats.Healthy > 0 ? '可用' : '需关注'
    }
    if (!source.enabled) return '已停用'
    if (source.stats?.Errors) return '更新失败'
    if (!source.stats?.At) return '等待检测'
    if (source.stats.Healthy > 0) return '可用'
    return '需关注'
  }

  onMounted(() => {
    clockTimer = window.setInterval(() => {
      now.value = Date.now()
    }, 1000)
    void refresh()
    timer = window.setInterval(() => {
      if (!document.hidden && !sourceDrawer.value && !policyDrawer.value) void refresh()
    }, 20000)
  })
  onBeforeUnmount(() => {
    disposed = true
    if (timer) window.clearInterval(timer)
    if (clockTimer) window.clearInterval(clockTimer)
  })
  watch(mode, () => {
    notice.value = ''
  })

  return {
    mode,
    sourceBoard,
    policyBoard,
    poolBoard,
    feed,
    publicationRevision,
    now,
    loading,
    loaded,
    saving,
    fault,
    notice,
    stale,
    search,
    sourceFilter,
    selectedPolicy,
    policyDrawer,
    sourceDrawer,
    confirmation,
    editingSource,
    editingPolicyId,
    sourceDraft,
    policyDraft,
    sources,
    enabledSources,
    issues,
    filteredSources,
    activeBatch,
    currentPolicy,
    selectedPolicyName,
    publishFresh,
    refresh,
    resetSource,
    closeSource,
    mutateSource,
    confirmAction,
    settleConfirmation,
    openPolicy,
    addPolicy,
    addCustomTarget,
    removeCustomTarget,
    closePolicy,
    removePolicy,
    savePolicyDraft,
    savePolicies,
    runPolicy,
    formatTime,
    status,
  }
}

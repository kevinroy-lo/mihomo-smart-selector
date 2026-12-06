import { computed, onMounted, onUnmounted, ref, shallowRef } from 'vue'
import { api, APIError } from '../../shared/api/api'
import { settingsError, validateSnapshot } from './presentation'
import type { GovernanceSnapshot, PolicyUpdate, SettingsPatch } from './types'

function errorMessage(error: unknown) {
  if (error instanceof APIError) {
    if (error.status === 401) return '访问授权已失效，请重新连接并输入访问 token'
    if (error.status === 404) return '治理 API 尚未启用，请检查 Open-Box 连接配置与服务版本'
    if (error.status === 429) return `请求预算或队列已满：${error.message}`
    return `${error.message}（HTTP ${error.status}）`
  }
  return error instanceof Error ? error.message : '请求失败，请检查网络后重试'
}

export function useGovernance() {
  const snapshot = shallowRef<GovernanceSnapshot | null>(null)
  const loading = ref(false)
  const readError = ref('')
  const actionError = ref('')
  const message = ref('')
  const busy = ref('')
  const receivedAt = ref<number | null>(null)
  const now = ref(Date.now())
  const visible = ref(!document.hidden)
  const online = ref(navigator.onLine)
  let disposed = false
  let readController: AbortController | undefined
  let writeController: AbortController | undefined
  let poll: ReturnType<typeof setTimeout> | undefined

  const writable = computed(
    () => !!snapshot.value?.connected && !readError.value && online.value && !busy.value,
  )
  const canProbe = computed(
    () =>
      writable.value &&
      !!snapshot.value?.enabled &&
      !!snapshot.value.settings.enabled &&
      !!snapshot.value.capabilities.candidate_probe,
  )

  function stopPolling() {
    clearTimeout(poll)
    poll = undefined
  }

  function schedule() {
    stopPolling()
    if (!disposed && !document.hidden && !busy.value) poll = setTimeout(() => void refresh(), 15000)
  }

  async function refresh(readback = false): Promise<boolean> {
    if (disposed || (!readback && (document.hidden || busy.value !== ''))) return false
    stopPolling()
    readController?.abort()
    const controller = new AbortController()
    readController = controller
    loading.value = true
    try {
      const next = validateSnapshot(
        await api<GovernanceSnapshot>('/governance', { signal: controller.signal }),
      )
      if (disposed || controller.signal.aborted) return false
      snapshot.value = next
      receivedAt.value = Date.now()
      now.value = receivedAt.value
      readError.value = ''
      return true
    } catch (error) {
      if (!disposed && !controller.signal.aborted) readError.value = errorMessage(error)
      return false
    } finally {
      if (!disposed && readController === controller) {
        readController = undefined
        loading.value = false
        now.value = Date.now()
        schedule()
      }
    }
  }

  async function mutate(
    key: string,
    path: string,
    method: 'POST' | 'PUT',
    body: unknown,
    success: string,
    verify?: (value: GovernanceSnapshot) => boolean,
  ): Promise<boolean> {
    if (busy.value || disposed) return false
    stopPolling()
    readController?.abort()
    const controller = new AbortController()
    writeController = controller
    busy.value = key
    actionError.value = ''
    message.value = ''
    try {
      const response = await api<{ accepted?: boolean }>(`/governance/${path}`, {
        method,
        body: JSON.stringify(body),
        signal: controller.signal,
      })
      if (disposed || controller.signal.aborted) return false
      if (method === 'POST' && response.accepted !== true)
        throw new Error('服务未确认任务受理，请刷新状态后再检查')
      const confirmed = await refresh(true)
      if (disposed) return false
      if (!confirmed || (verify && (!snapshot.value || !verify(snapshot.value)))) {
        actionError.value = '请求已发送，但最新状态尚未确认。请先刷新核对，避免重复提交。'
        return false
      }
      message.value = success
      return true
    } catch (error) {
      if (!disposed && !controller.signal.aborted) {
        actionError.value = errorMessage(error)
        // A timed-out write may have reached the server. Read; never replay it automatically.
        await refresh(true)
      }
      return false
    } finally {
      if (!disposed) {
        busy.value = ''
        writeController = undefined
        schedule()
      }
    }
  }

  function saveSettings(patch: SettingsPatch) {
    const invalid = settingsError(patch)
    if (invalid) {
      actionError.value = invalid
      return Promise.resolve(false)
    }
    if (!snapshot.value || readError.value || !online.value || busy.value)
      return Promise.resolve(false)
    return mutate(
      'settings',
      'settings',
      'PUT',
      patch,
      patch.enabled === false
        ? '已回读确认暂停；当前在途与排队状态见验证预算。'
        : patch.enabled === true
          ? '已回读确认恢复，后续验证继续遵守请求预算。'
          : '治理设置已保存并回读确认。',
      (value) =>
        Object.entries(patch).every(
          ([key, val]) => value.settings[key as keyof SettingsPatch] === val,
        ),
    )
  }

  function reconcile() {
    if (!writable.value || !snapshot.value?.enabled) return Promise.resolve(false)
    return mutate(
      'reconcile',
      'reconcile',
      'POST',
      {},
      '已受理重新发现；任务异步执行，来源与事件将在后续刷新中更新。',
    )
  }

  function probe(nodeID: string) {
    const node = snapshot.value?.nodes.find((item) => item.id === nodeID)
    if (!canProbe.value || !node || node.status === 'removed') return Promise.resolve(false)
    return mutate(
      `probe:${nodeID}`,
      'probe',
      'POST',
      { node_id: nodeID },
      `已受理「${node.name}」验证；与自动验证共享预算，最终结果以健康状态和事件为准。`,
    )
  }

  function savePolicies(policies: PolicyUpdate[]) {
    if (!writable.value || snapshot.value?.mode !== 'observe') return Promise.resolve(false)
    return mutate(
      'policies',
      'policies',
      'PUT',
      { policies },
      '推荐策略已保存并回读确认；候选重算异步完成。',
      (value) =>
        policies.every((policy) => {
          const actual = value.policies.find((item) => item.id === policy.id)
          return actual && actual.enabled === policy.enabled
        }),
    )
  }

  function visibilityChanged() {
    visible.value = !document.hidden
    stopPolling()
    if (document.hidden) readController?.abort()
    else if (!busy.value) void refresh()
  }

  function connectivityChanged() {
    online.value = navigator.onLine
    if (online.value && !document.hidden && !busy.value) void refresh()
  }

  onMounted(() => {
    document.addEventListener('visibilitychange', visibilityChanged)
    window.addEventListener('online', connectivityChanged)
    window.addEventListener('offline', connectivityChanged)
    if (!document.hidden) void refresh()
  })

  onUnmounted(() => {
    disposed = true
    stopPolling()
    readController?.abort()
    writeController?.abort()
    document.removeEventListener('visibilitychange', visibilityChanged)
    window.removeEventListener('online', connectivityChanged)
    window.removeEventListener('offline', connectivityChanged)
  })

  return {
    snapshot,
    loading,
    readError,
    actionError,
    message,
    busy,
    receivedAt,
    now,
    visible,
    online,
    writable,
    canProbe,
    refresh,
    saveSettings,
    reconcile,
    probe,
    savePolicies,
  }
}

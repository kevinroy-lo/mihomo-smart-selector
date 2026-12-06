import type {
  GovernanceNode,
  GovernanceSnapshot,
  NodeStatus,
  SettingsPatch,
  Timestamp,
} from './types'

export const nodeStates: { value: NodeStatus; label: string; description: string }[] = [
  { value: 'unknown', label: '待验证', description: '尚无新鲜的成功验证记录' },
  { value: 'healthy', label: '健康', description: '已通过近期验证' },
  { value: 'suspect', label: '可疑', description: '近期验证异常，等待复核' },
  { value: 'cooling', label: '冷却中', description: '连续失败，按退避计划重新验证' },
  { value: 'removed', label: '已移除', description: '已从来源消失，保留生命周期记录' },
]

export function statusLabel(status: string) {
  return nodeStates.find((item) => item.value === status)?.label ?? '未知状态'
}

const numbers = new Intl.NumberFormat('zh-CN')
const dates = new Intl.DateTimeFormat('zh-CN', {
  month: '2-digit',
  day: '2-digit',
  hour: '2-digit',
  minute: '2-digit',
  second: '2-digit',
  hour12: false,
})

// UI warning thresholds, not a claim that the backend queue is full.
export function queueNotice(queue: GovernanceSnapshot['queue']) {
  const notices: string[] = []
  if (queue.pending >= 100 || queue.deferred >= 100 || queue.oldest_seconds >= 300)
    notices.push('治理任务积压较多或等待较久，请在高级管理中检查预算与事件。')
  if (queue.openbox_background != null && queue.openbox_background >= 100)
    notices.push('Open-Box 后台任务较多，不受本页预算控制；暂停治理不代表这些任务会停止。')
  return notices.join(' ')
}

export function count(value: number | null | undefined) {
  return typeof value === 'number' && Number.isFinite(value) ? numbers.format(value) : '—'
}

export function timestamp(value: Timestamp): number | null {
  if (!value || value.startsWith('0001-')) return null
  const parsed = Date.parse(value)
  return Number.isFinite(parsed) ? parsed : null
}

export function formatTime(value: Timestamp, fallback = '暂无记录') {
  const parsed = timestamp(value)
  return parsed === null ? fallback : dates.format(parsed)
}

export function relativeTime(value: Timestamp, now = Date.now(), fallback = '暂无记录') {
  const parsed = timestamp(value)
  if (parsed === null) return fallback
  const seconds = Math.round((parsed - now) / 1000)
  const duration = Math.abs(seconds)
  if (duration < 5) return '刚刚'
  const unit = duration < 60 ? '秒' : duration < 3600 ? '分钟' : duration < 86400 ? '小时' : '天'
  const amount =
    duration < 60
      ? duration
      : duration < 3600
        ? Math.floor(duration / 60)
        : duration < 86400
          ? Math.floor(duration / 3600)
          : Math.floor(duration / 86400)
  return seconds > 0 ? `${amount} ${unit}后` : `${amount} ${unit}前`
}

export interface CandidateFilters {
  search: string
  subscription: string
  region: string
  status: string
}

export function filterNodes(nodes: GovernanceNode[], filters: CandidateFilters) {
  const query = filters.search.trim().toLocaleLowerCase()
  return nodes.filter(
    (node) =>
      (!filters.subscription || node.subscription_id === filters.subscription) &&
      (!filters.region || node.region === filters.region) &&
      (!filters.status || node.status === filters.status) &&
      (!query ||
        [node.name, node.subscription, node.region, node.protocol]
          .join(' ')
          .toLocaleLowerCase()
          .includes(query)),
  )
}

export function pageSlice<T>(items: T[], requested: number, size = 25) {
  const pages = Math.max(1, Math.ceil(items.length / size))
  const page = Math.min(Math.max(1, Math.floor(requested) || 1), pages)
  const start = (page - 1) * size
  return {
    page,
    pages,
    total: items.length,
    start: items.length ? start + 1 : 0,
    end: Math.min(start + size, items.length),
    items: items.slice(start, start + size),
  }
}

export function settingsError(patch: SettingsPatch) {
  const ranges = [
    ['discovery_seconds', '发现间隔', 30, 600],
    ['requests_per_minute', '每分钟请求预算', 2, 30],
    ['candidate_limit', '候选上限', 2, 12],
  ] as const
  for (const [key, label, min, max] of ranges) {
    const value = patch[key]
    if (value !== undefined && (!Number.isInteger(value) || value < min || value > max))
      return `${label}须为 ${min}–${max} 之间的整数`
  }
  return ''
}

// Never turn an absent or malformed response into apparently valid zero counts.
export function validateSnapshot(value: GovernanceSnapshot): GovernanceSnapshot {
  if (
    !value ||
    !['observe', 'govern'].includes(value.mode) ||
    typeof value.connected !== 'boolean' ||
    typeof value.enabled !== 'boolean' ||
    !value.settings ||
    !value.summary ||
    !value.queue ||
    !value.capabilities
  )
    throw new Error('治理响应不完整，请检查服务版本后重试')
  for (const number of [
    value.summary.subscriptions,
    value.summary.nodes,
    value.summary.healthy,
    value.summary.unknown,
    value.summary.cooling,
    value.summary.removed,
    value.summary.policies,
    value.queue.running,
    value.queue.pending,
    value.queue.used,
    value.queue.limit,
    value.queue.deferred,
    value.queue.oldest_seconds,
  ]) {
    if (typeof number !== 'number' || !Number.isFinite(number) || number < 0)
      throw new Error('治理计数缺失或无效，未展示未经确认的数据')
  }
  // Go nil slices are encoded as null; an empty collection is a valid observation.
  return {
    ...value,
    subscriptions: value.subscriptions ?? [],
    nodes: value.nodes ?? [],
    policies: (value.policies ?? []).map((policy) => ({
      ...policy,
      members: policy.members ?? [],
    })),
    groups: value.groups ?? [],
    events: value.events ?? [],
  }
}

export function eventLevel(level: string) {
  return (
    { info: '信息', debug: '调试', warn: '警告', warning: '警告', error: '错误', success: '成功' }[
      level.toLowerCase()
    ] ?? level
  )
}

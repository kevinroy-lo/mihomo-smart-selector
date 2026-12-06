import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  filterNodes,
  formatTime,
  pageSlice,
  queueNotice,
  relativeTime,
  settingsError,
  statusLabel,
  validateSnapshot,
} from './presentation.ts'

const node = (index, extra = {}) => ({
  id: `node-${index}`,
  name: `节点 ${index}`,
  subscription_id: index % 2 ? 'a' : 'b',
  subscription: index % 2 ? '来源甲' : '来源乙',
  region: index % 2 ? 'HK' : 'JP',
  protocol: 'vmess',
  status: 'unknown',
  successes: 0,
  failures: 0,
  consecutive_failures: 0,
  ...extra,
})
const snapshot = () => ({
  enabled: true,
  mode: 'observe',
  connected: true,
  settings: {
    enabled: true,
    discovery_seconds: 60,
    requests_per_minute: 12,
    max_inflight: 1,
    candidate_limit: 6,
    probe_timeout_ms: 5000,
  },
  summary: {
    subscriptions: 0,
    nodes: 0,
    healthy: 0,
    unknown: 0,
    cooling: 0,
    removed: 0,
    policies: 0,
  },
  queue: { running: 0, pending: 0, used: 0, limit: 12, deferred: 0, oldest_seconds: 0 },
  subscriptions: null,
  nodes: null,
  policies: null,
  groups: null,
  events: null,
  capabilities: { controller_read: true, candidate_probe: true, production_write: false },
})

test('600 observed candidates render as bounded pages without losing records', () => {
  const nodes = Array.from({ length: 600 }, (_, i) => node(i))
  const ids = []
  for (let page = 1; page <= 24; page++) {
    const current = pageSlice(nodes, page)
    assert.equal(current.items.length, 25)
    assert.equal(current.pages, 24)
    ids.push(...current.items.map((item) => item.id))
  }
  assert.equal(new Set(ids).size, 600)
  assert.equal(pageSlice(nodes.slice(0, 3), 24).page, 1)
  assert.deepEqual(pageSlice([], 7).items, [])
  assert.equal(pageSlice([], 7).start, 0)
})

test('candidate filters combine source, region, evidence status and case-insensitive search', () => {
  const nodes = [node(1, { status: 'healthy' }), node(2), node(3, { status: 'removed' })]
  assert.deepEqual(
    filterNodes(nodes, { search: 'VMESS', subscription: 'a', region: 'HK', status: 'healthy' }).map(
      (item) => item.id,
    ),
    ['node-1'],
  )
  assert.equal(
    filterNodes(nodes, { search: '不存在', subscription: '', region: '', status: '' }).length,
    0,
  )
  assert.equal(
    filterNodes(nodes, { search: '来源甲', subscription: '', region: '', status: '' }).length,
    2,
  )
})

test('missing and zero timestamps remain unknown and future probes are displayed as scheduled', () => {
  for (const time of [null, undefined, '', '0001-01-01T00:00:00Z', 'invalid']) {
    assert.equal(formatTime(time), '暂无记录')
    assert.equal(relativeTime(time), '暂无记录')
  }
  const now = Date.parse('2026-12-06T08:00:00Z')
  assert.equal(relativeTime('2026-12-06T08:02:00Z', now), '2 分钟后')
  assert.equal(relativeTime('2026-12-06T07:58:00Z', now), '2 分钟前')
  assert.equal(statusLabel('unknown'), '待验证')
  assert.equal(statusLabel('suspect'), '可疑')
  assert.equal(statusLabel('cooling'), '冷却中')
  assert.equal(statusLabel('removed'), '已移除')
})

test('large queues and long waits are called out without claiming saturation', () => {
  const queue = {
    running: 0,
    pending: 0,
    used: 0,
    limit: 12,
    deferred: 0,
    oldest_seconds: 0,
  }
  assert.equal(queueNotice(queue), '')
  assert.match(queueNotice({ ...queue, pending: 100 }), /积压较多/)
  assert.match(queueNotice({ ...queue, oldest_seconds: 300 }), /等待较久/)
  assert.match(queueNotice({ ...queue, openbox_background: 100 }), /不受本页预算控制/)
  assert.equal(queueNotice({ ...queue, openbox_background: null }), '')
})

test('invalid budgets are rejected rather than silently clamped', () => {
  assert.equal(settingsError({ enabled: false }), '')
  assert.equal(
    settingsError({ discovery_seconds: 30, requests_per_minute: 2, candidate_limit: 12 }),
    '',
  )
  for (const patch of [
    { discovery_seconds: 29 },
    { discovery_seconds: 601 },
    { requests_per_minute: 31 },
    { requests_per_minute: 2.5 },
    { candidate_limit: 1 },
    { candidate_limit: NaN },
  ])
    assert.ok(settingsError(patch))
})

test('an incomplete response cannot become a convincing zero-health dashboard', () => {
  for (const data of [
    null,
    {},
    { ...snapshot(), summary: {} },
    { ...snapshot(), queue: { ...snapshot().queue, used: -1 } },
  ])
    assert.throws(() => validateSnapshot(data))
  const valid = validateSnapshot(snapshot())
  assert.equal(valid.summary.healthy, 0)
  assert.deepEqual(valid.nodes, [])
  assert.deepEqual(valid.events, [])
})

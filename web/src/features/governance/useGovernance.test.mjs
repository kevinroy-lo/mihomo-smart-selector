import assert from 'node:assert/strict'
import { register } from 'node:module'
import { test } from 'node:test'
import { createRenderer } from 'vue'

register(
  'data:text/javascript,' +
    encodeURIComponent(`
export async function resolve(specifier, context, next) {
  try { return await next(specifier, context) }
  catch (error) {
    if (error?.code !== 'ERR_MODULE_NOT_FOUND' || !specifier.startsWith('.')) throw error
    try { return await next(specifier + '.ts', context) } catch {}
    throw error
  }
}
`),
)
const { useGovernance } = await import('./useGovernance.ts')
const flush = async () => {
  for (let i = 0; i < 40; i++) await Promise.resolve()
}
const snapshot = (extra = {}) => ({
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
    subscriptions: 1,
    nodes: 1,
    healthy: 0,
    unknown: 1,
    cooling: 0,
    removed: 0,
    policies: 1,
  },
  queue: { running: 0, pending: 0, used: 0, limit: 12, deferred: 0, oldest_seconds: 0 },
  nodes: [{ id: 'node-a', name: '节点甲', status: 'unknown' }],
  subscriptions: [],
  groups: [],
  events: [],
  policies: [{ id: 'policy-a', name: '策略甲', enabled: true, members: [] }],
  capabilities: { controller_read: true, candidate_probe: true, production_write: false },
  ...extra,
})

function setup(t) {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const descriptors = Object.fromEntries(
    ['window', 'document', 'navigator'].map((key) => [
      key,
      Object.getOwnPropertyDescriptor(globalThis, key),
    ]),
  )
  const document = Object.assign(new EventTarget(), { hidden: false })
  const window = new EventTarget()
  const navigator = { onLine: true }
  for (const [key, value] of Object.entries({ document, window, navigator }))
    Object.defineProperty(globalThis, key, { configurable: true, value })
  const calls = []
  t.mock.method(
    globalThis,
    'fetch',
    (url, init) =>
      new Promise((resolve, reject) => {
        calls.push({
          url,
          method: init.method || 'GET',
          body: init.body && JSON.parse(init.body),
          signal: init.signal,
          resolve: (body, status = 200) => resolve(Response.json(body, { status })),
          reject,
        })
      }),
  )
  const renderer = createRenderer({
    createComment: () => ({}),
    insert() {},
    remove() {},
    parentNode: () => null,
    nextSibling: () => null,
  })
  let state
  const app = renderer.createApp({
    setup() {
      state = useGovernance()
      return () => null
    },
  })
  app.mount({})
  t.after(() => {
    app.unmount()
    for (const [key, descriptor] of Object.entries(descriptors)) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor)
      else delete globalThis[key]
    }
  })
  return { state, calls, document, window, navigator, unmount: () => app.unmount() }
}

async function ready(t) {
  const ctx = setup(t)
  ctx.calls[0].resolve(snapshot())
  await flush()
  assert.equal(ctx.state.canProbe.value, true)
  return ctx
}

test('visible snapshots poll every 15 seconds; hidden and unmounted views abort reads and do not poll', async (t) => {
  const { state, calls, document, unmount } = await ready(t)
  t.mock.timers.tick(14999)
  assert.equal(calls.length, 1)
  t.mock.timers.tick(1)
  assert.equal(calls.length, 2)
  document.hidden = true
  document.dispatchEvent(new Event('visibilitychange'))
  assert.equal(calls[1].signal.aborted, true)
  calls[1].resolve(snapshot({ connected: false }))
  await flush()
  assert.equal(state.snapshot.value.connected, true)
  t.mock.timers.tick(60000)
  assert.equal(calls.length, 2)
  document.hidden = false
  document.dispatchEvent(new Event('visibilitychange'))
  assert.equal(calls.length, 3)
  unmount()
  assert.equal(calls[2].signal.aborted, true)
  calls[2].resolve(snapshot({ connected: false }))
  await flush()
  t.mock.timers.tick(60000)
  assert.equal(calls.length, 3)
  assert.equal(state.snapshot.value.connected, true)
})

test('pause uses PUT, explicitly sends enabled=false and waits for readback before claiming confirmation', async (t) => {
  const { state, calls } = await ready(t)
  const saving = state.saveSettings({ enabled: false })
  assert.equal(calls[1].url, '/api/v1/governance/settings')
  assert.equal(calls[1].method, 'PUT')
  assert.deepEqual(calls[1].body, { enabled: false })
  calls[1].resolve({ enabled: false })
  await flush()
  assert.equal(calls[2].method, 'GET')
  assert.equal(state.message.value, '')
  calls[2].resolve(snapshot())
  await flush()
  assert.equal(await saving, false)
  assert.match(state.actionError.value, /尚未确认/)
  assert.equal(state.message.value, '')
})

test('successful pause and resume are verified against settings readback', async (t) => {
  const { state, calls } = await ready(t)
  const pause = state.saveSettings({ enabled: false })
  calls[1].resolve({ enabled: false })
  await flush()
  const paused = snapshot()
  paused.enabled = false
  paused.settings.enabled = false
  calls[2].resolve(paused)
  await flush()
  assert.equal(await pause, true)
  assert.match(state.message.value, /回读确认暂停/)
  assert.equal(state.canProbe.value, false)
  const resume = state.saveSettings({ enabled: true })
  calls[3].resolve({ enabled: true })
  await flush()
  calls[4].resolve(snapshot())
  await flush()
  assert.equal(await resume, true)
  assert.equal(state.canProbe.value, true)
})

test('manual probes send only node_id, serialize writes and do not fabricate a healthy result', async (t) => {
  const { state, calls } = await ready(t)
  const probing = state.probe('node-a')
  assert.deepEqual(calls[1].body, { node_id: 'node-a' })
  assert.equal(calls[1].url, '/api/v1/governance/probe')
  assert.equal(calls[1].method, 'POST')
  assert.equal(await state.probe('node-a'), false)
  assert.equal(calls.length, 2)
  calls[1].resolve({ accepted: true }, 202)
  await flush()
  calls[2].resolve(snapshot({ queue: { ...snapshot().queue, pending: 1 } }))
  await flush()
  assert.equal(await probing, true)
  assert.equal(state.snapshot.value.summary.healthy, 0)
  assert.equal(state.snapshot.value.nodes[0].status, 'unknown')
  assert.match(state.message.value, /已受理/)
})

test('reconcile and recommendation changes use their real endpoints and read back exact policy state', async (t) => {
  const { state, calls } = await ready(t)
  const reconcile = state.reconcile()
  assert.equal(calls[1].url, '/api/v1/governance/reconcile')
  assert.equal(calls[1].method, 'POST')
  calls[1].resolve({ accepted: true }, 202)
  await flush()
  calls[2].resolve(snapshot())
  await flush()
  assert.equal(await reconcile, true)
  const updating = state.savePolicies([{ id: 'policy-a', enabled: false }])
  assert.equal(calls[3].url, '/api/v1/governance/policies')
  assert.equal(calls[3].method, 'PUT')
  assert.deepEqual(calls[3].body, { policies: [{ id: 'policy-a', enabled: false }] })
  calls[3].resolve([])
  await flush()
  calls[4].resolve(snapshot({ policies: [{ ...snapshot().policies[0], enabled: false }] }))
  await flush()
  assert.equal(await updating, true)
})

test('failed refresh retains observed counts, blocks actions and recovers without replaying writes', async (t) => {
  const { state, calls } = await ready(t)
  const refreshing = state.refresh()
  calls[1].resolve({ error: 'Controller offline' }, 503)
  await flush()
  assert.equal(await refreshing, false)
  assert.equal(state.snapshot.value.summary.nodes, 1)
  assert.equal(state.canProbe.value, false)
  assert.equal(await state.probe('node-a'), false)
  const retry = state.refresh()
  calls[2].resolve(snapshot())
  await flush()
  assert.equal(await retry, true)
  assert.equal(state.readError.value, '')
  assert.equal(state.canProbe.value, true)
})

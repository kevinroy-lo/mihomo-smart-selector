// Local synthetic contract data only: no production subscriptions or credentials.
export function createSignalFixture() {
  const at = Math.floor(Date.now() / 1000)
  const history = Array.from({ length: 7 }, (_, i) => ({
    d: new Date((at - (6 - i) * 86400) * 1000).toISOString().slice(0, 10),
    candidates: 12 + i,
    healthy: 6 + i,
    tier2: 3 + i,
    business: 2 + i,
  }))
  const subscriptions = [
    ['source-a', '测试来源 A', 'ok', 12, 9],
    ['source-b', '测试来源 B', 'degraded', 12, 2],
    ['source-c', '待测来源', 'untested', 0, 0],
    ['source-d', '过期来源', 'expired', 8, 0],
    ['source-e', '使用中来源', 'paused', 10, 6],
    ['public', '公益测试源', 'ok', 14, 10],
  ].map(([id, name, state, tested, healthy], i) => ({
    id,
    name,
    state,
    host: `${id}.example.invalid`,
    kind: id === 'public' ? 'public' : 'openbox',
    source: id === 'public' ? 'public' : 'private',
    enabled: false,
    candidates: 18,
    tested,
    healthy,
    tier2: Math.max(0, healthy - 2),
    business: { AI: healthy, YOUTUBE: healthy, SPOTIFY: 0, X: 0 },
    business_total: healthy,
    expire_at: state === 'expired' ? at - 86400 : at + 86400 * 20,
    traffic: { used: 3e9, total: 20e9 },
    updated_at: at,
    refresh: { at: at - 90, ok: true, error: '' },
    ratios: { days: 7, availability: 0.8, stable: 0.65, business: 0.5 },
    history: history.map((h) => ({ ...h, healthy: Math.max(0, h.healthy - i) })),
  }))
  const nodes = Array.from({ length: 6 }, (_, i) => ({
    id: `node-${i}`,
    name: `测试来源 A-${i % 2 ? '日本' : '香港'}-0${i + 1}`,
    source: '测试来源 A',
    source_class: 'private',
    region: i % 2 ? 'JP' : 'HK',
    protocol: 'ss',
    score: 90 - i,
    delay_ms: 40 + i * 15,
    success_rate: 1 - i * 0.02,
    policies: i < 3 ? ['ALL', 'AI', 'YOUTUBE'] : ['ALL', 'X'],
    verified_policies: i < 3 ? ['ALL', 'AI', 'YOUTUBE'] : ['ALL', 'X'],
    health: 'healthy',
    role: 'published',
    attempts: i === 5 ? 0 : 10,
    successes: 9,
    consecutive_failures: 0,
  }))
  const policyKeys = ['ALL', 'AI', 'YOUTUBE', 'SPOTIFY', 'X']
  const policy_members = Object.fromEntries(
    policyKeys.map((key) => [
      key,
      nodes.filter((n) => n.policies.includes(key)).map((n) => n.name),
    ]),
  )
  return {
    overview: { at, window: { days: 7 }, subscriptions },
    pool: {
      at,
      total: nodes.length,
      nodes,
      standby_total: 2,
      standby: [],
      standby_limits: { per_source: 2, total: 10 },
    },
    publication: {
      at,
      expires: at + 600,
      revision: '0123456789abcdef',
      total: nodes.length,
      cooling: 1,
      counts: Object.fromEntries(policyKeys.map((key) => [key, policy_members[key].length])),
      selection: nodes.map((n, i) => ({
        name: n.name,
        output_name: n.name,
        region: n.region,
        source_class: n.source_class,
        grade: i < 3 ? 'S' : 'A',
        score: n.score,
        policies: n.policies,
        verified_policies: n.verified_policies,
        base: {
          attempts: n.attempts,
          successes: n.successes,
          last_ms: n.delay_ms,
          success_rate: n.success_rate,
          last_at: at,
        },
      })),
      policy_groups: Object.fromEntries(
        policyKeys.map((key) => [key, key === 'ALL' ? '所有-自动' : key + '-自动']),
      ),
      policy_members,
    },
    policies: {
      revision: 'fixture-policies',
      policies: policyKeys.map((id) => ({
        id,
        name: id + ' 策略',
        services: id === 'ALL' ? [] : [id],
        custom_targets: [],
        keep: 8,
        per_source: 2,
        batch_size: 4,
        enabled: true,
      })),
      batch: { status: 'completed', total: 4, completed: 4 },
    },
  }
}

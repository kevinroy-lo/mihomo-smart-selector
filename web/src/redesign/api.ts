import { api, fetchAPI, setAPIToken } from '../shared/api/api'

export interface SubscriptionRow {
  id: string
  name: string
  host: string
  kind: 'openbox' | 'public' | string
  source: string
  enabled: boolean
  candidates: number
  tested: number
  healthy: number
  tier2: number
  business: Record<string, number>
  business_total: number
  expire_at: number
  traffic: { used: number; total: number }
  updated_at: number
  refresh: { at: number; ok: boolean; error: string }
  state: 'ok' | 'degraded' | 'dead' | 'expired' | 'paused' | 'untested'
  ratios: { days: number; availability: number; stable: number; business: number }
  history: { d: string; candidates: number; healthy: number; tier2: number; business: number }[]
}

export interface SubscriptionsOverview {
  at: number
  window: { days: number }
  subscriptions: SubscriptionRow[]
}

export interface PublicationSelection {
  name: string
  output_name: string
  region: string
  source_class: string
  grade: string | null
  score: number | null
  policies: string[]
  verified_policies: string[]
  base: {
    attempts: number
    successes: number
    last_ms: number
    success_rate: number
    last_at: number
  }
}

export interface Publication {
  at: number
  expires: number
  counts: Record<string, number>
  total: number
  cooling: number
  selection: PublicationSelection[]
  policy_groups: Record<string, string>
  policy_members: Record<string, string[]>
  revision: string
}

export interface PoolNode {
  id: string
  name: string
  source: string
  source_class: string
  subscription_ids?: string[]
  region: string
  protocol: string
  score: number | null
  delay_ms: number
  success_rate: number
  policies: string[] | null
  health: string
  role: string
  verified_policies: string[]
  attempts: number
  successes: number
  consecutive_failures: number
}

export interface Pool {
  at: number
  total: number
  nodes: PoolNode[]
  standby_total: number
  standby: PoolNode[]
  standby_limits: { per_source: number; total: number }
}

export interface ProbePolicy {
  id: string
  name: string
  region?: string
  services: string[]
  custom_targets: { name: string; url: string; expected_status: number; timeout_ms: number }[]
  keep: number
  per_source: number
  batch_size: number
  enabled: boolean
}

export interface PolicyProbeCounts {
  candidates: number
  base_healthy: number
  unmeasured: number
  passed: number
  failed: number
  stale: number
  pending: number
}

export interface PolicyDocument {
  probe_status?: { at: number; policies: Record<string, PolicyProbeCounts> } | null
  revision?: string
  policies: ProbePolicy[]
  batch?: { status: string; total: number; completed: number; error?: string }
}

export const getOverview = () => api<SubscriptionsOverview>('/subscriptions/overview')
export const getPublication = () => api<Publication>('/publication')
export const getPool = () => api<Pool>('/pool')
export const getPolicies = () => api<PolicyDocument>('/policies')
export const getHealth = () => api<{ status: string; mihomo_connected: boolean }>('/health')
export const deleteOpenBoxSubscription = (id: string, confirm: string) =>
  api<{ id: string; name: string; deleted: boolean }>(
    `/subscriptions/openbox/${encodeURIComponent(id)}/delete`,
    { method: 'POST', body: JSON.stringify({ confirm }), timeoutMs: 60000 },
  )
export const refreshOpenBoxSubscription = (id: string) =>
  api<{ id: string; refreshed: boolean }>(
    `/subscriptions/openbox/${encodeURIComponent(id)}/refresh`,
    { method: 'POST', body: '{}', timeoutMs: 60000 },
  )
export const runPolicy = (policyId: string) =>
  api<unknown>('/policies/run', { method: 'POST', body: JSON.stringify({ policy_id: policyId }) })

export function setToken(token: string) {
  setAPIToken(token)
}

export async function checkToken(token: string) {
  setAPIToken(token)
  const response = await fetchAPI('/health')
  return response.ok
}

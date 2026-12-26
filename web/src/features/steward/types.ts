export type WorkbenchMode = 'home' | 'sources' | 'policies' | 'pool' | 'publish'

export type SourceStats = {
  At: number
  Until: number
  Next: number
  Errors: number
  Healthy: number
  Candidates: number
  Tested?: number
  Failed?: number
}

export type Source = {
  id: string
  name: string
  host: string
  enabled: boolean
  kind?: string
  /** Open-Box subscriptions are listed for visibility only; edit them in Open-Box. */
  readonly?: boolean
  stats?: SourceStats
}

export type SourceBoard = {
  revision: string
  pending: boolean
  sources: Source[]
}

export type FeedSummary = {
  at: number
  expires: number
  total: number
  cooling: number
  counts: Record<string, number>
}

export type CustomProbeTarget = {
  name: string
  url: string
  expected_status: number
  timeout_ms: number
}

export type Policy = {
  id: string
  name: string
  region?: string
  services: string[]
  custom_targets: CustomProbeTarget[]
  keep: number
  per_source: number
  batch_size: number
  enabled: boolean
}

export type Batch = {
  status: 'running' | 'completed' | 'failed' | string
  policy_id?: string
  total?: number
  completed?: number
  started_at?: number
  finished_at?: number
  error?: string
}

export type PolicyBoard = {
  revision: string
  policies: Policy[]
  batch?: Batch | null
}

export type PoolNode = {
  id: string
  name: string
  source: string
  region: string
  protocol: string
  score: number | null
  delay_ms: number
  success_rate: number | null
  policies: string[]
  last_probe: number
  verified_policies?: string[]
  candidate_policies?: string[]
  attempts?: number
  successes?: number
  consecutive_failures?: number
}

export type PoolBoard = {
  at: number
  total: number
  nodes: PoolNode[]
}

export type SourceDraft = { name: string; url: string; enabled: boolean }
export type PolicyDraft = Policy

export const regions = ['', 'US', 'HK', 'JP', 'SG', 'TW', 'KR', 'UK', 'DE'] as const
export const services = [
  ['youtube', 'YouTube'],
  ['spotify', 'Spotify'],
  ['chatgpt', 'ChatGPT'],
  ['gemini', 'Gemini'],
  ['claude', 'Claude'],
] as const

export const initialPolicy = (): PolicyDraft => ({
  id: '',
  name: '',
  region: '',
  services: [],
  custom_targets: [],
  keep: 6,
  per_source: 6,
  batch_size: 12,
  enabled: true,
})

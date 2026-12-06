export type NodeStatus = 'unknown' | 'healthy' | 'suspect' | 'cooling' | 'removed'
export type Timestamp = string | null | undefined

export interface GovernanceSettings {
  enabled: boolean
  discovery_seconds: number
  requests_per_minute: number
  max_inflight: number
  candidate_limit: number
  probe_timeout_ms: number
}

export type SettingsPatch = Partial<
  Pick<
    GovernanceSettings,
    'enabled' | 'discovery_seconds' | 'requests_per_minute' | 'candidate_limit'
  >
>

export interface GovernanceSubscription {
  id: string
  name: string
  enabled: boolean | null
  node_count: number
  healthy: number
  unknown: number
  cooling: number
  last_seen?: Timestamp
  last_error?: string
  // Set when the governance layer quarantined this source automatically.
  auto_disabled?: boolean
  auto_reason?: string
}

export interface GovernanceNode {
  id: string
  name: string
  subscription_id: string
  subscription: string
  region: string
  protocol: string
  status: NodeStatus
  delay_ms?: number | null
  successes: number
  failures: number
  consecutive_failures: number
  last_probe?: Timestamp
  last_success?: Timestamp
  next_probe?: Timestamp
  first_seen?: Timestamp
}

export interface PolicyDefinition {
  id: string
  name: string
  source_group: string
  region: string
  enabled: boolean
  limit: number
}

export interface GovernancePolicy extends PolicyDefinition {
  members: string[]
  healthy_members: number
  provider_count: number
  issue?: string
  updated_at?: Timestamp
}

export type PolicyUpdate = Pick<PolicyDefinition, 'id' | 'enabled'>

export interface GovernanceEvent {
  id: string | number
  at?: Timestamp
  kind: string
  level: string
  message: string
  node_name?: string
  subscription?: string
}

export interface GovernanceSnapshot {
  enabled: boolean
  mode: 'observe' | 'govern'
  connected: boolean
  updated_at?: Timestamp
  last_error?: string
  settings: GovernanceSettings
  summary: {
    subscriptions: number
    nodes: number
    healthy: number
    unknown: number
    suspect?: number
    cooling: number
    removed: number
    policies: number
  }
  demand?: {
    tier: string
    proxied_connections: number
    effective_budget: number
    boosted: boolean
    pool_members: number
    error?: string
  }
  queue: {
    running: number
    pending: number
    used: number
    limit: number
    deferred: number
    oldest_seconds: number
    openbox_background?: number
  }
  subscriptions: GovernanceSubscription[]
  nodes: GovernanceNode[]
  policies: GovernancePolicy[]
  groups: { name: string; type: string; current: string; members: number }[]
  events: GovernanceEvent[]
  capabilities: {
    controller_read: boolean
    candidate_probe: boolean
    production_write: boolean
  }
}

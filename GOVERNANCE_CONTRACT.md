# Governance API contract

Base route `/api/v1/governance`, same authorization as existing MSS. Existing API clients use `api('/governance')`.

GET `/api/v1/governance` returns:
```
{
  enabled: true, mode: "observe"|"govern", connected: true,
  updated_at: "RFC3339", last_error: "",
  settings: { enabled: true, discovery_seconds: 60, requests_per_minute: 12, max_inflight: 1, candidate_limit: 6, probe_timeout_ms: 5000 },
  summary: { subscriptions: 10, nodes: 600, healthy: 20, unknown: 560, cooling: 20, removed: 0, policies: 4 },
  queue: { running: 0, pending: 0, used: 0, limit: 12, deferred: 0, oldest_seconds: 0, openbox_background: 0 },
  subscriptions: [{id,name,enabled,node_count,healthy,unknown,cooling,last_seen,last_error}],
  nodes: [{id,name,subscription_id,subscription,region,protocol,status:"unknown"|"healthy"|"suspect"|"cooling"|"removed", delay_ms, successes, failures, consecutive_failures,last_probe,last_success,next_probe,first_seen}],
  policies: [{id,name,source_group,region,enabled,limit,members:[],healthy_members:0,provider_count:0,issue:"",updated_at:""}],
  groups: [{name,type,current,members:0}],
  events: [{id,at,kind,level,message,node_name,subscription}],
  capabilities: { controller_read:true, candidate_probe:true, production_write:false }
}
```
Counters are actual observations; healthy must mean verified and fresh, not `alive` default. Timestamps zero may be omitted/null. UTC RFC3339.

PUT `/api/v1/governance/settings`: editable fields enabled (pause cancels in-flight), discovery_seconds 30–600, requests_per_minute 2–30, candidate_limit 2–12. Merge explicit fields, validate before write, mode cannot be activated by arbitrary request. Requests budget is real rolling count across automatic and user probes. Persistence atomic.

POST `/api/v1/governance/reconcile`: coalesces requests, returns 202 {accepted:true}. Never performs production writes, actual reconcile async.
POST `/api/v1/governance/probe`: body {node_id}; returns202{accepted:true}; same budget and 1 in-flight, dedupe/bounded queue. User cannot supply URL.
PUT `/api/v1/governance/policies`: body {policies:[...]} explicit definitions; editing recommendations only in observe mode. Existing policy definitions stable ids; API defaults from source group names. Optional if policy management UI not ready use automatic built-ins.

Backend Go package `internal/governance` self-contained, no API circular imports. Public API for integration:
```
func NewFromEnv() (*Manager,error) // returns nil,nil when OPENBOX_BASE_URL absent; state directory via GOVERNANCE_DATA_DIR; password via OPENBOX_PASSWORD_FILE
func (m *Manager) Start(ctx context.Context)
func (m *Manager) Close() error
func (m *Manager) ServeHTTP(http.ResponseWriter,*http.Request)
```
Manager's controller adapter may optionally be reusable but separate from main existing mihomo.Client. Parent adds controller transport adapter independently. Backend owns only internal/governance/*.go, not runtime/api files. Upstream gets no remote writes in initial build. Subsequent production activation goes through separately reviewed, backed-up, explicitly owned selectors; do not add uncontrolled PUT /groups writes.

Frontend owns only new features/governance and integrations App.vue/pageRoute.ts. Professional simplified-Chinese interface: overview/coverage, subscriptions, candidates, managed policy recommendations, budget, event timeline; responsive375px. Real API only, no fixtures in production. Distinguish candidate governance from production write; badge shows observe mode and boundary. Functional pause/resume/reconcile/probe. No arbitrary target/credentials in browser.

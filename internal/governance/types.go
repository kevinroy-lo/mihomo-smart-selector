package governance

import "time"

// Settings are the only operator-tunable knobs. Verification budget is a real
// rolling count; raising it raises pressure on the panel's probe queue.
type ServiceProbe struct {
	Name           string   `json:"name"`
	URL            string   `json:"url"`
	ExpectedStatus int      `json:"expected_status,omitempty"`
	Pools          []string `json:"pools,omitempty"`
}

type ServiceEvidence struct {
	Status              string     `json:"status"`
	DelayMS             int        `json:"delay_ms,omitempty"`
	Successes           int        `json:"successes,omitempty"`
	Failures            int        `json:"failures,omitempty"`
	ConsecutiveFailures int        `json:"consecutive_failures,omitempty"`
	LastProbe           *time.Time `json:"last_probe,omitempty"`
	LastSuccess         *time.Time `json:"last_success,omitempty"`
	CooldownUntil       *time.Time `json:"cooldown_until,omitempty"`
	LastReason          string     `json:"last_reason,omitempty"`
}

type Settings struct {
	Enabled                     bool                `json:"enabled"`
	DiscoverySeconds            int                 `json:"discovery_seconds"`
	RequestsPerMinute           int                 `json:"requests_per_minute"`
	MaxInflight                 int                 `json:"max_inflight"`
	CandidateLimit              int                 `json:"candidate_limit"`
	ProbeTimeoutMS              int                 `json:"probe_timeout_ms"`
	ServiceProbeIntervalSeconds int                 `json:"service_probe_interval_seconds,omitempty"`
	ServiceProbes               []ServiceProbe      `json:"service_probes,omitempty"`
	RequiredServices            map[string][]string `json:"required_services,omitempty"`
}

func DefaultSettings() Settings {
	return Settings{Enabled: true, DiscoverySeconds: 60, RequestsPerMinute: 24, MaxInflight: 2, CandidateLimit: 6, ProbeTimeoutMS: 5000}
}

func (s Settings) normalized() (Settings, bool) {
	changed := false
	if s.DiscoverySeconds == 0 {
		s.DiscoverySeconds = 60
		changed = true
	}
	if s.RequestsPerMinute == 0 {
		s.RequestsPerMinute = 24
		changed = true
	}
	if s.MaxInflight == 0 {
		s.MaxInflight = 2
		changed = true
	}
	if s.CandidateLimit == 0 {
		s.CandidateLimit = 6
		changed = true
	}
	if s.ProbeTimeoutMS == 0 {
		s.ProbeTimeoutMS = 5000
		changed = true
	}
	if s.ServiceProbeIntervalSeconds == 0 {
		s.ServiceProbeIntervalSeconds = 900
		changed = true
	}
	return s, changed
}

// NodeRecord is the durable per-candidate evidence. Identity is derived from
// the subscription id and node name; config_digest from node-info is compared
// whenever a node is re-verified so a changed endpoint cannot inherit a pass.
type NodeRecord struct {
	ID              string                     `json:"id"`
	Name            string                     `json:"name"`
	SubscriptionID  string                     `json:"subscription_id"`
	Subscription    string                     `json:"subscription"`
	Region          string                     `json:"region"`
	Protocol        string                     `json:"protocol,omitempty"`
	ConfigDigest    string                     `json:"config_digest,omitempty"`
	Status          string                     `json:"status"`
	DelayMS         int                        `json:"delay_ms"`
	Successes       int                        `json:"successes"`
	Failures        int                        `json:"failures"`
	Consecutive     int                        `json:"consecutive_failures"`
	LastProbe       *time.Time                 `json:"last_probe,omitempty"`
	LastSuccess     *time.Time                 `json:"last_success,omitempty"`
	NextProbe       *time.Time                 `json:"next_probe,omitempty"`
	FirstSeen       *time.Time                 `json:"first_seen,omitempty"`
	RemovedAt       *time.Time                 `json:"-"`
	Source          string                     `json:"source,omitempty"`
	LastReason      string                     `json:"last_reason,omitempty"`
	Services        map[string]ServiceEvidence `json:"services,omitempty"`
	Manual          bool                       `json:"manual,omitempty"`
	SubscriptionIdx int                        `json:"-"`
}

// PolicySource is a durable definition of a recommendation source (region +
// keywords). It is captured from Open-Box groups the first time they are seen,
// so disabling or deleting a source group does not stop pool replenishment.
type PolicySource struct {
	ID       string   `json:"id"`
	Name     string   `json:"name"`
	Keywords []string `json:"keywords,omitempty"`
	Members  []string `json:"members,omitempty"`
	SeenAt   string   `json:"seen_at,omitempty"`
}

type SubRecord struct {
	ID        string     `json:"id"`
	Name      string     `json:"name"`
	Enabled   *bool      `json:"enabled"`
	NodeCount int        `json:"node_count"`
	Healthy   int        `json:"healthy"`
	Unknown   int        `json:"unknown"`
	Cooling   int        `json:"cooling"`
	LastSeen  *time.Time `json:"last_seen,omitempty"`
	LastError string     `json:"last_error,omitempty"`
	// AutoDisabled is set when the governance layer quarantined this source
	// for a sustained low healthy ratio; disabling is reversible in Open-Box.
	AutoDisabled bool   `json:"auto_disabled,omitempty"`
	AutoReason   string `json:"auto_reason,omitempty"`
}

type Event struct {
	ID           int64     `json:"id"`
	At           time.Time `json:"at"`
	Kind         string    `json:"kind"`
	Level        string    `json:"level"`
	Message      string    `json:"message"`
	NodeName     string    `json:"node_name,omitempty"`
	Subscription string    `json:"subscription,omitempty"`
}

type Policy struct {
	ID             string   `json:"id"`
	Name           string   `json:"name"`
	SourceGroup    string   `json:"source_group"`
	Region         string   `json:"region"`
	Enabled        bool     `json:"enabled"`
	Limit          int      `json:"limit"`
	Members        []string `json:"members"`
	HealthyMembers int      `json:"healthy_members"`
	ProviderCount  int      `json:"provider_count"`
	Issue          string   `json:"issue,omitempty"`
	UpdatedAt      string   `json:"updated_at,omitempty"`
}

type QueueView struct {
	Running           int `json:"running"`
	Pending           int `json:"pending"`
	Used              int `json:"used"`
	Limit             int `json:"limit"`
	Deferred          int `json:"deferred"`
	OldestSeconds     int `json:"oldest_seconds"`
	OpenboxBackground int `json:"openbox_background"`
}

type Summary struct {
	Subscriptions int `json:"subscriptions"`
	Nodes         int `json:"nodes"`
	Healthy       int `json:"healthy"`
	Unknown       int `json:"unknown"`
	Cooling       int `json:"cooling"`
	Removed       int `json:"removed"`
	Manual        int `json:"manual"`
	Policies      int `json:"policies"`
}

type GroupView struct {
	Name    string `json:"name"`
	Type    string `json:"type"`
	Current string `json:"current,omitempty"`
	Members int    `json:"members"`
}

type Capabilities struct {
	ControllerRead  bool `json:"controller_read"`
	CandidateProbe  bool `json:"candidate_probe"`
	ProductionWrite bool `json:"production_write"`
}

// DemandView exposes the adaptive probe budget so the panel can explain why the
// effective allowance differs from the configured one.
type DemandView struct {
	Tier        string     `json:"tier"`
	Proxied     int        `json:"proxied_connections"`
	Budget      int        `json:"effective_budget"`
	Boosted     bool       `json:"boosted"`
	PoolMembers int        `json:"pool_members"`
	Error       string     `json:"error,omitempty"`
	At          *time.Time `json:"at,omitempty"`
}

type Snapshot struct {
	Enabled       bool         `json:"enabled"`
	Mode          string       `json:"mode"`
	Connected     bool         `json:"connected"`
	UpdatedAt     *time.Time   `json:"updated_at,omitempty"`
	LastError     string       `json:"last_error,omitempty"`
	Settings      Settings     `json:"settings"`
	Summary       Summary      `json:"summary"`
	Queue         QueueView    `json:"queue"`
	Demand        DemandView   `json:"demand"`
	Subscriptions []SubRecord  `json:"subscriptions"`
	Nodes         []NodeRecord `json:"nodes"`
	Policies      []Policy     `json:"policies"`
	Groups        []GroupView  `json:"groups"`
	Events        []Event      `json:"events"`
	Capabilities  Capabilities `json:"capabilities"`
}

// persisted is the on-disk state. It never contains subscription URLs, node
// endpoints, cookies or the panel password.
type persisted struct {
	NextApplyAt   *time.Time             `json:"next_apply_at,omitempty"`
	ApplyPending  map[string]bool        `json:"apply_pending,omitempty"`
	Version       int                    `json:"version"`
	Settings      Settings               `json:"settings"`
	UpdatedAt     *time.Time             `json:"updated_at,omitempty"`
	Subscriptions map[string]*SubRecord  `json:"subscriptions"`
	Nodes         map[string]*NodeRecord `json:"nodes"`
	Policies      []Policy               `json:"policies"`
	Events        []Event                `json:"events"`
	NextEventID   int64                  `json:"next_event_id"`
	BlockedSubs   map[string]string      `json:"blocked_subscriptions,omitempty"`
	PolicySwitch  map[string]bool        `json:"policy_overrides,omitempty"`
	Bindings      map[string]string      `json:"policy_bindings,omitempty"`
	SubGuards     map[string]*SubGuard   `json:"sub_guards,omitempty"`
	Sources       []PolicySource         `json:"sources,omitempty"`
}

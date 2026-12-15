package governance

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"time"
)

var netDialer = &net.Dialer{Timeout: 10 * time.Second, KeepAlive: 30 * time.Second}

var lowConfirmGap = 20 * time.Second

const (
	modeObserve = "observe"
	maxPending  = 32
	maxEvents   = 500
	freshWindow = 30 * time.Minute
	removedHold = 7 * 24 * time.Hour
)

// Manager owns one reconciliation loop and one probe worker set. It never
// writes groups or subscriptions: candidate verification only.
type Manager struct {
	client   *openBoxClient
	settings Settings
	stateDir string
	state    persisted

	applyMu       sync.Mutex
	mu            sync.Mutex
	groups        []panelGroup
	nodes         map[string]struct{} // ids seen in the current snapshot
	probables     map[string]bool     // ids referenced by an enabled url-test group
	subNames      map[string]string
	lastError     string
	connected     bool
	updatedAt     *time.Time
	nextReconcile time.Time
	reconcileReq  bool
	lowStreak     int
	lastLowAt     time.Time

	budget        []time.Time
	serviceBudget []time.Time
	pending       map[string]time.Time
	inflight      int
	deferred      int
	openboxBG     int
	lastProbeSub  string
	nextWake      time.Time
	nextEnforce   time.Time
	nextAutoSub   time.Time
	nextAutoApply time.Time
	nextDemand    time.Time
	demand        demandState
	poolMembers   map[string]bool
	poolNames     map[string]bool // member names, identity-independent
	shareNames    map[string]bool

	events chan struct{}
	cancel context.CancelFunc
	wg     sync.WaitGroup
	closed bool
}

// NewFromEnv returns nil,nil when the integration is not configured, so the
// upstream MSS deployment is unaffected by default.
func NewFromEnv() (*Manager, error) {
	base := strings.TrimSpace(os.Getenv("OPENBOX_BASE_URL"))
	if base == "" {
		return nil, nil
	}
	passwordFile := strings.TrimSpace(os.Getenv("OPENBOX_PASSWORD_FILE"))
	if passwordFile == "" {
		return nil, errors.New("OPENBOX_PASSWORD_FILE 未配置")
	}
	password, err := readPassword(passwordFile)
	if err != nil {
		return nil, err
	}
	client, err := newOpenBoxClient(base, password)
	if err != nil {
		return nil, err
	}
	dir := strings.TrimSpace(os.Getenv("GOVERNANCE_DATA_DIR"))
	if dir == "" {
		return nil, errors.New("GOVERNANCE_DATA_DIR 未配置")
	}
	if err := os.MkdirAll(dir, 0o750); err != nil {
		return nil, fmt.Errorf("创建治理状态目录失败: %w", err)
	}
	m := &Manager{
		client:   client,
		settings: DefaultSettings(),
		stateDir: dir,
		nodes:    map[string]struct{}{},
		subNames: map[string]string{},
		pending:  map[string]time.Time{},
		events:   make(chan struct{}, 1),
	}
	m.state = persisted{Version: 1, Settings: m.settings, Subscriptions: map[string]*SubRecord{}, Nodes: map[string]*NodeRecord{}, BlockedSubs: map[string]string{}, NextEventID: 1}
	if err := m.load(); err != nil {
		return nil, fmt.Errorf("读取治理状态失败: %w", err)
	}
	m.settings, _ = m.state.Settings.normalized()
	return m, nil
}

func (m *Manager) Start(parent context.Context) {
	m.mu.Lock()
	if m.cancel != nil || m.closed {
		m.mu.Unlock()
		return
	}
	ctx, cancel := context.WithCancel(parent)
	m.cancel = cancel
	m.mu.Unlock()
	m.wg.Add(1)
	go m.loop(ctx)
}

func (m *Manager) Close() error {
	m.mu.Lock()
	if m.closed {
		m.mu.Unlock()
		return nil
	}
	m.closed = true
	cancel := m.cancel
	m.mu.Unlock()
	if cancel != nil {
		cancel()
	}
	m.wg.Wait()
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.saveLocked()
}

func (m *Manager) loop(ctx context.Context) {
	defer m.wg.Done()
	ticker := time.NewTicker(time.Second)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
		}
		now := time.Now().UTC()
		m.mu.Lock()
		enabled := m.settings.Enabled
		due := m.dueLocked(now)
		m.mu.Unlock()
		if !enabled {
			continue
		}
		if due {
			m.reconcile(ctx)
		}
		if m.nextDemand.IsZero() || !now.Before(m.nextDemand) {
			m.nextDemand = now.Add(demandInterval)
			go m.sampleDemand(ctx)
		}
		m.maybeProbe(ctx)
		if writesEnabled() && (m.nextAutoSub.IsZero() || !now.Before(m.nextAutoSub)) {
			m.nextAutoSub = now.Add(2 * time.Minute)
			m.autoDisableSubs(ctx)
		}
		if writesEnabled() && autoApplyEnabled() && (m.nextAutoApply.IsZero() || !now.Before(m.nextAutoApply)) {
			m.autopilot(ctx)
		}
		if writesEnabled() && (m.nextEnforce.IsZero() || !now.Before(m.nextEnforce)) {
			m.nextEnforce = now.Add(30 * time.Second)
			m.enforceBindings(ctx)
		}
	}
}

// dueLocked re-arms the deadline only when a reconciliation may run. Re-arming
// on every idle tick would push the next run forward forever.
func (m *Manager) dueLocked(now time.Time) bool {
	if m.nextReconcile.IsZero() || !now.Before(m.nextReconcile) || m.reconcileReq {
		m.reconcileReq = false
		m.nextReconcile = now.Add(time.Duration(m.settings.DiscoverySeconds) * time.Second)
		return true
	}
	return false
}

// RequestReconcile coalesces manual refresh requests into the next tick.
func (m *Manager) RequestReconcile() {
	m.mu.Lock()
	m.reconcileReq = true
	m.mu.Unlock()
	select {
	case m.events <- struct{}{}:
	default:
	}
}

func (m *Manager) reconcile(ctx context.Context) {
	runCtx, cancel := context.WithTimeout(ctx, 25*time.Second)
	defer cancel()
	groups, gErr := m.client.groups(runCtx)
	if gErr != nil {
		m.fail("读取面板分组失败: " + gErr.Error())
		return
	}
	subs, sErr := m.client.subscriptions(runCtx)
	if sErr != nil {
		m.fail("读取订阅目录失败: " + sErr.Error())
		return
	}
	latency, lErr := m.client.latencyHistory(runCtx)
	if lErr != nil {
		latency = nil
	}
	stats, qErr := m.client.probeQueue(runCtx)
	if qErr != nil {
		stats = probeStats{}
	}
	now := time.Now().UTC()

	m.mu.Lock()
	defer m.mu.Unlock()
	if m.closed {
		return
	}
	m.deferred = 0
	previous := len(m.state.Nodes)
	observed := map[string]*panelNode{}
	for i := range groups.AvailableNodes {
		node := groups.AvailableNodes[i]
		if node.Name == "" || node.SubscriptionID == "" {
			continue
		}
		nodeCopy := node
		observed[nodeID(&nodeCopy)] = &groups.AvailableNodes[i]
	}
	// A sudden collapse is more likely a half-written refresh than a real mass
	// removal. Require a second low snapshot before tombstoning the catalog.
	if previous >= 20 && len(observed)*2 < previous {
		if m.lowStreak == 0 || now.Sub(m.lastLowAt) < lowConfirmGap {
			m.lowStreak++
			m.lastLowAt = now
			m.lastError = fmt.Sprintf("目录条目从 %d 骤降到 %d，等待二次确认后再判定移除", previous, len(observed))
			return
		}
	}
	m.lowStreak = 0

	subIDs := map[string]bool{}
	for _, s := range subs {
		subIDs[s.ID] = true
	}
	for id, node := range observed {
		rec := m.state.Nodes[id]
		if rec == nil {
			rec = &NodeRecord{ID: id, FirstSeen: ptr(now), Status: "unknown", Source: "catalog"}
			m.state.Nodes[id] = rec
			m.appendEventLocked(now, "discovered", "info", "新节点进入候选目录", node.Name, node.Subscription)
		}
		rec.Name, rec.Region = node.Name, node.Region
		rec.SubscriptionID, rec.Subscription = node.SubscriptionID, node.Subscription
		// Chain/manual proxies are not part of any subscription: keep them out
		// of health math so they never look like dead nodes.
		rec.Manual = len(subIDs) > 0 && !subIDs[node.SubscriptionID]
		rec.RemovedAt = nil
		rec.SubscriptionIdx = 0
		if rec.Status == "removed" {
			rec.Status = "unknown"
		}
		if at, delay, ok := latestLatency(latency[node.Name], now); ok {
			rec.Source = "openbox"
			rec.DelayMS = delay
			rec.LastProbe = ptr(at)
			if delay > 0 {
				rec.LastSuccess = ptr(at)
				rec.Successes++
				rec.Consecutive = 0
				rec.Status = "healthy"
				rec.NextProbe = ptr(at.Add(30 * time.Minute))
			} else if rec.Status == "healthy" {
				rec.Status = "unknown"
			}
		}
		if rec.Status == "unknown" && rec.NextProbe == nil {
			rec.NextProbe = ptr(now)
		}
	}
	// Tombstone vanished nodes; keep them visible for a bounded window.
	for id, rec := range m.state.Nodes {
		if _, ok := observed[id]; ok {
			continue
		}
		if rec.Status != "removed" {
			rec.Status = "removed"
			rec.RemovedAt = ptr(now)
			m.appendEventLocked(now, "removed", "warn", "节点已从订阅目录消失", rec.Name, rec.Subscription)
		} else if rec.RemovedAt != nil && now.Sub(*rec.RemovedAt) > removedHold {
			delete(m.state.Nodes, id)
		}
	}
	m.nodes = map[string]struct{}{}
	for id := range observed {
		m.nodes[id] = struct{}{}
	}
	m.subNames = map[string]string{}
	m.state.Subscriptions = map[string]*SubRecord{}
	for _, sub := range subs {
		rec := &SubRecord{ID: sub.ID, Name: sub.Name, Enabled: sub.Enabled, NodeCount: sub.NodeCount}
		if sub.UpdatedAt > 0 {
			rec.LastSeen = ptr(time.UnixMilli(sub.UpdatedAt).UTC())
		}
		if sub.LastError != "" {
			rec.LastError = "上次刷新失败；沿用最后有效目录"
		}
		m.subNames[sub.ID] = sub.Name
		m.state.Subscriptions[sub.ID] = rec
	}
	for _, rec := range m.state.Nodes {
		if rec.Status == "removed" {
			continue
		}
		sub := m.state.Subscriptions[rec.SubscriptionID]
		if sub == nil {
			continue
		}
		switch rec.Status {
		case "healthy":
			sub.Healthy++
		case "cooling":
			sub.Cooling++
		default:
			sub.Unknown++
		}
	}
	for id, reason := range m.state.BlockedSubs {
		if sub := m.state.Subscriptions[id]; sub != nil {
			sub.LastError = reason
		}
	}
	m.groups = groups.Groups
	m.shareNames = m.sharePayloadNames()
	m.poolMembers = map[string]bool{}
	m.poolNames = map[string]bool{}
	byName := map[string]string{}
	for id, rec := range m.state.Nodes {
		if rec != nil {
			byName[rec.Name] = id
		}
	}
	for _, g := range groups.Groups {
		if !strings.HasPrefix(g.Name, "Steward-") {
			continue
		}
		for _, member := range g.Members {
			if member == "" {
				continue
			}
			m.poolNames[member] = true
			if id, ok := byName[member]; ok {
				m.poolMembers[id] = true
			}
		}
	}
	m.rememberSourcesLocked(groups.Groups, now)
	m.probables = m.sampleableNodesLocked()
	m.state.Policies = m.recommendPoliciesLocked(now)
	m.updatedAt = ptr(now)
	m.state.UpdatedAt = m.updatedAt
	m.connected = true
	m.lastError = ""
	m.openboxBG = stats.Background
	if qErr == nil {
		m.appendEventLocked(now, "reconciled", "info", fmt.Sprintf("目录对账完成：%d 节点 / %d 订阅", len(observed), len(subs)), "", "")
	}
	_ = m.saveLocked()
}

// rememberSourcesLocked keeps the recommendation source definitions even after
// the operator disables the corresponding Open-Box group.
func (m *Manager) rememberSourcesLocked(groups []panelGroup, now time.Time) {
	index := map[string]int{}
	for i, s := range m.state.Sources {
		index[s.Name] = i
	}
	for _, g := range groups {
		if !strings.EqualFold(g.Type, "urltest") || strings.HasPrefix(g.Name, "Steward-") {
			continue
		}
		s := PolicySource{ID: g.ID, Name: g.Name, Keywords: g.Keywords, Members: g.Members, SeenAt: now.Format(time.RFC3339)}
		if i, ok := index[g.Name]; ok {
			m.state.Sources[i] = s
		} else {
			index[g.Name] = len(m.state.Sources)
			m.state.Sources = append(m.state.Sources, s)
		}
	}
}

// sampleableNodesLocked is every node from an enabled source. Group membership
// is irrelevant: governance samples subscriptions, not Open-Box groups, so a
// paused group cannot blind health evidence or source evaluation.
func (m *Manager) sampleableNodesLocked() map[string]bool {
	out := map[string]bool{}
	for id, rec := range m.state.Nodes {
		if rec.Status == "removed" {
			continue
		}
		if sub := m.state.Subscriptions[rec.SubscriptionID]; sub != nil && sub.Enabled != nil && !*sub.Enabled {
			continue
		}
		out[id] = true
	}
	return out
}

func (m *Manager) fail(message string) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.lastError == message {
		return
	}
	m.lastError = message
	m.connected = false
	m.appendEventLocked(time.Now().UTC(), "panel", "warn", message, "", "")
	_ = m.saveLocked()
}

func nodeID(n *panelNode) string {
	sum := sha256.Sum256([]byte(n.SubscriptionID + "\x00" + n.Name))
	return hex.EncodeToString(sum[:8])
}

func latestLatency(samples []latencySample, now time.Time) (time.Time, int, bool) {
	var best latencySample
	var bestAt time.Time
	for _, s := range samples {
		if !strings.Contains(s.URL, "gstatic.com/generate_204") {
			continue
		}
		t, err := time.Parse(time.RFC3339Nano, s.Time)
		if err != nil || now.Sub(t) > freshWindow || now.Sub(t) < 0 {
			continue
		}
		if t.After(bestAt) {
			best, bestAt = s, t
		}
	}
	if bestAt.IsZero() {
		return time.Time{}, 0, false
	}
	return bestAt, best.Delay, true
}

func ptr[T any](v T) *T { return &v }

func (m *Manager) appendEventLocked(now time.Time, kind, level, message, node, sub string) {
	id := m.state.NextEventID
	m.state.NextEventID = id + 1
	m.state.Events = append(m.state.Events, Event{ID: id, At: now, Kind: kind, Level: level, Message: message, NodeName: node, Subscription: sub})
	if len(m.state.Events) > maxEvents {
		m.state.Events = append([]Event(nil), m.state.Events[len(m.state.Events)-maxEvents:]...)
	}
}

func (m *Manager) load() error {
	data, err := os.ReadFile(filepath.Join(m.stateDir, "state.json"))
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	if err != nil {
		return err
	}
	var p persisted
	if err := jsonUnmarshal(data, &p); err != nil {
		return err
	}
	if p.Nodes == nil {
		p.Nodes = map[string]*NodeRecord{}
	}
	if p.Subscriptions == nil {
		p.Subscriptions = map[string]*SubRecord{}
	}
	if p.BlockedSubs == nil {
		p.BlockedSubs = map[string]string{}
	}
	if p.PolicySwitch == nil {
		p.PolicySwitch = map[string]bool{}
	}
	if p.Bindings == nil {
		p.Bindings = map[string]string{}
	}
	if p.NextEventID == 0 {
		p.NextEventID = 1
	}
	m.state = p
	if p.NextApplyAt != nil {
		m.nextAutoApply = *p.NextApplyAt
	}
	m.settings = p.Settings
	m.updatedAt = p.UpdatedAt
	return nil
}

// saveLocked writes through a temporary file so a crash cannot leave a partial
// JSON state. Caller must hold m.mu.
func (m *Manager) saveLocked() error {
	m.state.Settings = m.settings
	m.state.UpdatedAt = m.updatedAt
	data, err := jsonMarshal(m.state)
	if err != nil {
		return err
	}
	tmp := filepath.Join(m.stateDir, "state.json.tmp")
	if err := os.WriteFile(tmp, data, 0o600); err != nil {
		return err
	}
	return os.Rename(tmp, filepath.Join(m.stateDir, "state.json"))
}

func (m *Manager) snapshotLocked() Snapshot {
	now := time.Now().UTC()
	budget, boosted := m.effectiveBudgetLocked(now)
	demand := DemandView{
		Tier:        m.demand.Tier,
		Proxied:     m.demand.Proxied,
		Budget:      budget,
		Boosted:     boosted,
		PoolMembers: len(m.poolMembers),
		Error:       m.demand.Err,
	}
	if !m.demand.At.IsZero() {
		demand.At = ptr(m.demand.At)
	}
	if demand.Tier == "" {
		demand.Tier = tierNormal
	}
	nodes := make([]NodeRecord, 0, len(m.state.Nodes))
	summary := Summary{Subscriptions: len(m.state.Subscriptions), Policies: len(m.state.Policies)}
	for _, rec := range m.state.Nodes {
		copied := *rec
		if rec.Manual {
			copied.Status = "manual"
			summary.Manual++
			nodes = append(nodes, copied)
			continue
		}
		switch {
		case rec.Status == "removed":
			summary.Removed++
		case rec.Status == "healthy" && rec.LastSuccess != nil && now.Sub(*rec.LastSuccess) <= freshWindow:
			summary.Healthy++
		case rec.Status == "cooling":
			summary.Cooling++
		default:
			copied.Status = "unknown"
			summary.Unknown++
		}
		nodes = append(nodes, copied)
	}
	summary.Nodes = len(nodes)
	sort.Slice(nodes, func(i, j int) bool {
		di, dj := nodes[i].DelayMS, nodes[j].DelayMS
		if nodes[i].Status == "healthy" && nodes[j].Status == "healthy" && di != dj {
			return di < dj
		}
		if nodes[i].Status != nodes[j].Status {
			return nodes[i].Status < nodes[j].Status
		}
		return strings.ToLower(nodes[i].Name) < strings.ToLower(nodes[j].Name)
	})
	subs := make([]SubRecord, 0, len(m.state.Subscriptions))
	for id, s := range m.state.Subscriptions {
		copied := *s
		if g := m.state.SubGuards[id]; g != nil && g.AutoDisabledAt != nil {
			copied.AutoDisabled = true
			copied.AutoReason = g.LastReason
		}
		subs = append(subs, copied)
	}
	sort.Slice(subs, func(i, j int) bool { return strings.ToLower(subs[i].Name) < strings.ToLower(subs[j].Name) })
	groups := make([]GroupView, 0, len(m.groups))
	for _, g := range m.groups {
		groups = append(groups, GroupView{Name: g.Name, Type: g.Type, Members: len(g.Members)})
	}
	sort.Slice(groups, func(i, j int) bool { return strings.ToLower(groups[i].Name) < strings.ToLower(groups[j].Name) })
	events := append([]Event(nil), m.state.Events...)
	for i, j := 0, len(events)-1; i < j; i, j = i+1, j-1 {
		events[i], events[j] = events[j], events[i]
	}
	if len(events) > 80 {
		events = events[:80]
	}
	pending := 0
	var oldest time.Duration
	for _, at := range m.pending {
		pending++
		if d := now.Sub(at); d > oldest {
			oldest = d
		}
	}
	return Snapshot{
		Enabled:       m.settings.Enabled,
		Mode:          modeObserve,
		Connected:     m.connected,
		UpdatedAt:     m.updatedAt,
		LastError:     m.lastError,
		Settings:      m.settings,
		Summary:       summary,
		Queue:         QueueView{Running: m.inflight, Pending: pending, Used: m.usedBudgetLocked(now), Limit: budget, Deferred: m.deferred, OldestSeconds: int(oldest.Seconds()), OpenboxBackground: m.openboxBG},
		Demand:        demand,
		Subscriptions: subs,
		Nodes:         nodes,
		Policies:      append([]Policy(nil), m.state.Policies...),
		Groups:        groups,
		Events:        events,
		Capabilities:  Capabilities{ControllerRead: m.connected, CandidateProbe: true, ProductionWrite: writesEnabled()},
	}
}

func (m *Manager) Snapshot() Snapshot {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.snapshotLocked()
}

func (m *Manager) names() map[string]string {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := make(map[string]string, len(m.subNames))
	for k, v := range m.subNames {
		out[k] = v
	}
	return out
}

func (m *Manager) eventSignal() <-chan struct{} { return m.events }

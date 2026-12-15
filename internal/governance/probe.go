package governance

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"math/rand"
	"net/http"
	"net/url"
	"sort"
	"strings"
	"time"
)

func jsonMarshal(v any) ([]byte, error)   { return json.Marshal(v) }
func jsonUnmarshal(b []byte, v any) error { return json.Unmarshal(b, v) }

func (m *Manager) usedBudgetLocked(now time.Time) int {
	cut := now.Add(-time.Minute)
	kept := m.budget[:0]
	for _, at := range m.budget {
		if at.After(cut) {
			kept = append(kept, at)
		}
	}
	m.budget = kept
	return len(m.budget)
}

// takeBudgetLocked reserves one probe slot. A managed pool member may overshoot
// the tier budget by up to failoverBoost so L1 freshness is never starved by a
// quiet-hour budget cut; everything else respects the tier allowance.
func (m *Manager) takeBudgetLocked(now time.Time, poolCritical bool) bool {
	limit, _ := m.effectiveBudgetLocked(now)
	used := m.usedBudgetLocked(now)
	if poolCritical {
		if used >= limit+failoverBoost {
			return false
		}
	} else if used >= limit {
		return false
	}
	m.budget = append(m.budget, now)
	return true
}

// RequestProbe queues one manual re-verification inside the same budget.
func (m *Manager) RequestProbe(id string) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	rec := m.state.Nodes[id]
	if rec == nil || rec.Status == "removed" {
		return fmt.Errorf("节点不存在或已移除")
	}
	if _, ok := m.pending[id]; ok {
		return nil
	}
	if len(m.pending) >= maxPending {
		return fmt.Errorf("待验证队列已满，请稍后重试")
	}
	m.pending[id] = time.Now().UTC()
	return nil
}

func (m *Manager) maybeProbe(parent context.Context) {
	m.mu.Lock()
	if m.closed || !m.settings.Enabled || m.inflight >= m.settings.MaxInflight {
		m.mu.Unlock()
		return
	}
	now := time.Now().UTC()
	// Do not add probes while the kernel's own background queue is deep.
	if m.openboxBG >= 24 {
		m.deferred++
		m.nextWake = now.Add(20 * time.Second)
		m.mu.Unlock()
		return
	}
	id, manual := m.pickLocked(now)
	if id == "" {
		m.mu.Unlock()
		return
	}
	rec := m.state.Nodes[id]
	critical := rec != nil && m.poolMembers[id] &&
		(rec.LastProbe == nil || now.Sub(*rec.LastProbe) >= poolFreshSLA)
	if !m.takeBudgetLocked(now, critical) {
		if rec != nil {
			rec.NextProbe = ptr(now.Add(10 * time.Second))
		}
		m.mu.Unlock()
		return
	}
	rec.SubscriptionIdx = 0
	m.lastProbeSub = rec.SubscriptionID
	if manual {
		delete(m.pending, id)
	}
	rec.NextProbe = nil
	m.inflight++
	m.mu.Unlock()

	m.wg.Add(1)
	go func() {
		defer m.wg.Done()
		// A pool node with a service probe runs two sequential panel requests;
		// the budget must cover both or the second one is aborted by our own
		// deadline and misread as a service failure.
		budgetMS := m.settings.ProbeTimeoutMS + 8000
		if len(m.settings.ServiceProbes) > 0 {
			budgetMS += m.settings.ProbeTimeoutMS + 6000
		}
		ctx, cancel := context.WithTimeout(parent, time.Duration(budgetMS)*time.Millisecond)
		defer cancel()
		m.probeOne(ctx, id)
	}()
}

// pickLocked prefers manual requests, then cooling nodes that are due, then
// never-probed nodes; subscription rotation avoids starving one provider.
func (m *Manager) pickLocked(now time.Time) (string, bool) {
	// Manual requests win over the scheduler regardless of how long they have
	// waited: a 5-second window used to silently drop them on a busy tick.
	for id := range m.pending {
		return id, true
	}
	type cand struct {
		id       string
		score    float64
		critical bool
		sub      string
	}
	var all []cand
	for id, rec := range m.state.Nodes {
		if rec.Status == "removed" || rec.Manual || !m.probables[id] {
			continue
		}
		if rec.NextProbe != nil && now.Before(*rec.NextProbe) {
			continue
		}
		// A node that keeps failing would otherwise consume budget forever:
		// after 8 consecutive failures, park it for six hours unless it is a
		// managed pool member (pools need a working member more than they need
		// to save a probe).
		if rec.Consecutive >= 8 && rec.LastProbe != nil && now.Sub(*rec.LastProbe) < 6*time.Hour && !m.poolMembers[id] && !m.poolNames[rec.Name] {
			continue
		}
		age := 24 * time.Hour
		if rec.LastProbe != nil {
			age = now.Sub(*rec.LastProbe)
		}
		critical := (m.poolMembers[id] || m.poolNames[rec.Name]) && age >= poolFreshSLA
		switch rec.Status {
		case "healthy":
			// Healthy non-pool nodes wait for the 30-minute staleness sweep.
			if !critical && rec.LastSuccess != nil && now.Sub(*rec.LastSuccess) <= freshWindow {
				continue
			}
		}
		score := urgencyScore(rec, age, m.poolMembers[id] || m.poolNames[rec.Name], now)
		if rec.SubscriptionID == m.lastProbeSub {
			score -= 25 // fairness: avoid probing one source back-to-back
		}
		all = append(all, cand{id: id, score: score, critical: critical, sub: rec.SubscriptionID})
	}
	if len(all) == 0 {
		return "", false
	}
	sort.Slice(all, func(i, j int) bool {
		if all[i].score != all[j].score {
			return all[i].score > all[j].score
		}
		return all[i].id < all[j].id
	})
	return all[0].id, false
}

// urgencyScore ranks a probe by how much the decision depends on fresh data:
// managed members past their SLA first, then nodes whose state is unknown or
// cooling (a coin flip is worth a probe), then merely stale nodes.
func urgencyScore(rec *NodeRecord, age time.Duration, pool bool, now time.Time) float64 {
	score := 0.0
	if pool {
		score += 100
		if age >= poolFreshSLA {
			score += 60 * float64(age-poolFreshSLA) / float64(poolFreshSLA)
		}
	}
	switch rec.Status {
	case "cooling":
		score += 55
	case "unknown", "":
		score += 40
	case "healthy":
		score += 5
	}
	if rec.LastProbe == nil {
		score += 35
	}
	// Uncertainty: a node with a mixed record is closer to the decision
	// boundary than one that has been dead for hours.
	total := rec.Successes + rec.Failures
	if total > 0 {
		rate := float64(rec.Successes) / float64(total)
		score += 25 * (1 - math.Abs(rate-0.5)*2)
	}
	// Age term, capped at one hour so ancient entries cannot dominate forever.
	if hours := age.Hours(); hours > 0 {
		if hours > 1 {
			hours = 1
		}
		score += 10 * hours
	}
	return score
}

func (m *Manager) serviceProbeDueLocked(rec *NodeRecord, now time.Time) bool {
	_, ok := m.nextServiceProbeLocked(rec, now)
	return ok
}

// nextServiceProbeLocked deliberately returns one target. A baseline probe is
// already in flight for this node; running every configured service here would
// multiply the old budget by the number of services.
func (m *Manager) nextServiceProbeLocked(rec *NodeRecord, now time.Time) (ServiceProbe, bool) {
	if rec == nil || len(m.settings.ServiceProbes) == 0 {
		return ServiceProbe{}, false
	}
	// Pool membership is decided by node name, not by record id: the same name
	// can exist under an older subscription identity whose record is a
	// tombstone, and id-based matching would silently skip those members.
	if len(m.poolMembers) > 0 && !m.poolMembers[rec.ID] && !m.poolNames[rec.Name] {
		return ServiceProbe{}, false
	}
	interval := time.Duration(m.settings.ServiceProbeIntervalSeconds) * time.Second
	if interval <= 0 {
		interval = 15 * time.Minute
	}
	due := make([]ServiceProbe, 0, len(m.settings.ServiceProbes))
	for _, probe := range m.settings.ServiceProbes {
		if !serviceProbeApplies(probe, rec, m.poolTagsLocked(rec)) {
			continue
		}
		ev, ok := rec.Services[probe.Name]
		if !ok || ev.LastProbe == nil || now.Sub(*ev.LastProbe) >= interval {
			due = append(due, probe)
		}
	}
	if len(due) == 0 {
		return ServiceProbe{}, false
	}
	idx := (rec.Successes + rec.Failures) % len(due)
	return due[idx], true
}

// poolTagsLocked returns the region labels a node belongs to. A node's own
// region field is often empty in the panel catalogue, so the managed pool it
// sits in is the reliable signal of which business probe applies.
func (m *Manager) poolTagsLocked(rec *NodeRecord) []string {
	tags := make([]string, 0, 3)
	seen := map[string]bool{}
	add := func(tag string) {
		if tag == "" || seen[tag] {
			return
		}
		seen[tag] = true
		tags = append(tags, tag)
	}
	add(strings.TrimSpace(rec.Region))
	for _, g := range m.groups {
		if !strings.HasPrefix(g.Name, "Steward-") || g.Name == allPool {
			continue
		}
		for _, member := range g.Members {
			if member != rec.Name {
				continue
			}
			region := strings.TrimSuffix(strings.TrimPrefix(g.Name, "Steward-"), "-自动")
			add(region)
			break
		}
	}
	return tags
}

func serviceProbeApplies(probe ServiceProbe, rec *NodeRecord, tags []string) bool {
	if len(probe.Pools) == 0 {
		return true
	}
	for _, pool := range probe.Pools {
		want := strings.TrimSpace(pool)
		if strings.EqualFold(want, "所有") {
			return true
		}
		for _, tag := range tags {
			if strings.EqualFold(want, tag) {
				return true
			}
		}
	}
	return false
}

func serviceProbeInconclusive(err error, expectedStatus int) bool {
	if err == nil {
		return false
	}
	// A client-side deadline or transport failure means the panel never
	// answered: it says nothing about the service, so it must never count as
	// a service failure.
	if errors.Is(err, context.DeadlineExceeded) || errors.Is(err, context.Canceled) {
		return true
	}
	var urlErr *url.Error
	if errors.As(err, &urlErr) {
		return true
	}
	var panelErr *panelHTTPError
	if errors.As(err, &panelErr) {
		if panelErr.Status == http.StatusForbidden || panelErr.Status == http.StatusTooManyRequests {
			return true
		}
		detail := strings.ToLower(panelErr.Detail)
		if expectedStatus == http.StatusNoContent && panelErr.Status == http.StatusServiceUnavailable && strings.Contains(detail, "unexpected status") {
			return true
		}
		if panelErr.Status == http.StatusServiceUnavailable &&
			(strings.Contains(detail, "unexpected status 403") || strings.Contains(detail, "unexpected status 429")) {
			return true
		}
	}
	text := strings.ToLower(err.Error())
	return (strings.Contains(text, "tls") && strings.Contains(text, "eof")) ||
		strings.Contains(text, "unexpected eof") || strings.HasSuffix(text, " eof")
}

func (m *Manager) takeServiceBudgetLocked(now time.Time) bool {
	cut := now.Add(-time.Minute)
	kept := m.serviceBudget[:0]
	for _, at := range m.serviceBudget {
		if at.After(cut) {
			kept = append(kept, at)
		}
	}
	m.serviceBudget = kept
	// Service probes reserve a slice of the existing allowance. With 24 pool
	// members and four regional targets, a sixth is too thin to cover every
	// region inside one cycle; a third still leaves the bulk for failover.
	limit := m.settings.RequestsPerMinute / 3
	if limit < 1 {
		limit = 1
	}
	if len(m.serviceBudget) >= limit {
		return false
	}
	// Service probes are a reserved slice of the existing budget. They never
	// increase the configured per-minute allowance.
	if used := m.usedBudgetLocked(now); used >= m.settings.RequestsPerMinute {
		return false
	}
	m.serviceBudget = append(m.serviceBudget, now)
	m.budget = append(m.budget, now)
	return true
}

func (m *Manager) configuredServiceProbes() []ServiceProbe {
	m.mu.Lock()
	defer m.mu.Unlock()
	return append([]ServiceProbe(nil), m.settings.ServiceProbes...)
}

func (m *Manager) runServiceProbe(ctx context.Context, name string, probe ServiceProbe, timeout int, previous ServiceEvidence) ServiceEvidence {
	at := time.Now().UTC()
	delay, err := m.client.delayExpected(ctx, name, probe.URL, timeout, probe.ExpectedStatus)
	ev := previous
	ev.LastProbe = ptr(at)
	ev.DelayMS = delay
	switch {
	case err == nil && delay > 0:
		ev.Status = "healthy"
		ev.Successes++
		ev.ConsecutiveFailures = 0
		ev.LastSuccess = ptr(at)
		ev.CooldownUntil = nil
		ev.LastReason = ""
	case serviceProbeInconclusive(err, probe.ExpectedStatus):
		// A TLS EOF, panel queue error, or one 403/429 is evidence of neither
		// service failure nor node failure. Preserve the last known success.
		ev.Status = "unknown"
		ev.LastReason = "业务探测结果不确定：" + err.Error()
	default:
		ev.Status = "cooling"
		ev.Failures++
		ev.ConsecutiveFailures++
		ev.CooldownUntil = ptr(at.Add(time.Minute))
		ev.LastReason = "业务目标未达到预期：" + err.Error()
	}
	return ev
}
func (m *Manager) probeOne(ctx context.Context, id string) {
	m.mu.Lock()
	rec := m.state.Nodes[id]
	if rec == nil {
		m.inflight--
		m.mu.Unlock()
		return
	}
	name, sub := rec.Name, rec.Subscription
	timeout := m.settings.ProbeTimeoutMS
	m.mu.Unlock()

	digest := ""
	if info, err := m.client.nodeInfo(ctx, name); err == nil {
		sum := sha256.New()
		for _, family := range []string{"v4", "v6"} {
			for _, addr := range info.Addresses[family] {
				sum.Write([]byte(addr + ","))
			}
		}
		fmt.Fprintf(sum, "|%d|", info.Port)
		for _, p := range info.Protocol {
			sum.Write([]byte(p + ","))
		}
		digest = hex.EncodeToString(sum.Sum(nil)[:8])
	}
	delay, err := m.client.delay(ctx, name, "https://www.gstatic.com/generate_204", timeout)
	var serviceProbe ServiceProbe
	serviceDue := false
	m.mu.Lock()
	serviceProbe, serviceDue = m.nextServiceProbeLocked(m.state.Nodes[id], time.Now().UTC())
	if serviceDue && !m.takeServiceBudgetLocked(time.Now().UTC()) {
		serviceDue = false
	}
	m.mu.Unlock()
	var serviceEvidence *ServiceEvidence
	if serviceDue {
		m.mu.Lock()
		previous := ServiceEvidence{}
		if rec := m.state.Nodes[id]; rec != nil && rec.Services != nil {
			previous = rec.Services[serviceProbe.Name]
		}
		m.mu.Unlock()
		updated := m.runServiceProbe(ctx, name, serviceProbe, timeout, previous)
		serviceEvidence = &updated
	}

	m.mu.Lock()
	defer m.mu.Unlock()
	m.inflight--
	m.maybeWakeLocked()
	rec = m.state.Nodes[id]
	if rec == nil {
		return
	}
	now := time.Now().UTC()
	rec.LastProbe = ptr(now)
	if serviceEvidence != nil {
		if rec.Services == nil {
			rec.Services = map[string]ServiceEvidence{}
		}
		rec.Services[serviceProbe.Name] = *serviceEvidence
	}
	if digest != "" && rec.ConfigDigest != "" && digest != rec.ConfigDigest {
		rec.ConfigDigest = digest
		rec.Status = "unknown"
		m.appendEventLocked(now, "config-changed", "warn", "节点连接参数已变化，重新验证", name, sub)
	} else if digest != "" {
		rec.ConfigDigest = digest
	}
	if err == nil && delay > 0 {
		rec.Status = "healthy"
		rec.DelayMS = delay
		rec.Successes++
		rec.Consecutive = 0
		rec.LastSuccess = ptr(now)
		if m.poolMembers[id] {
			rec.NextProbe = ptr(now.Add(poolFreshSLA))
		} else {
			rec.NextProbe = ptr(now.Add(30 * time.Minute))
		}
		rec.Source = "steward"
		rec.LastReason = ""
	} else if isMissingProxy(err) {
		// 404 from the delay endpoint means the controller has no such proxy:
		// the subscription was disabled or its group is no longer enabled.
		// Retrying every minute would just burn the budget.
		rec.Status = "unknown"
		rec.LastReason = "面板中不存在该节点（订阅停用或分组未启用）"
		rec.NextProbe = ptr(now.Add(6 * time.Hour))
	} else if probeInconclusive(err) {
		// The panel/transport failed, so we learned nothing about the node.
		// Counting this as a node failure used to park perfectly good nodes for
		// six hours whenever Open-Box hiccuped (e.g. during an apply/restart).
		rec.LastReason = "探测中断（不计失败）：" + err.Error()
		rec.NextProbe = ptr(now.Add(time.Minute))
	} else {
		reason := "探测失败或超时"
		rec.Failures++
		rec.Consecutive++
		rec.DelayMS = 0
		rec.Status = "cooling"
		rec.Source = "steward"
		rec.LastReason = reason
		backoff := 60 * time.Second << min(rec.Consecutive-1, 6)
		if m.poolMembers[id] && backoff > 10*time.Minute {
			backoff = 10 * time.Minute
		}
		jitter := time.Duration(rand.Int63n(int64(backoff / 5)))
		rec.NextProbe = ptr(now.Add(backoff - backoff/10 + jitter))
		if rec.Consecutive == 1 && m.poolMembers[id] {
			m.demand.BoostUntil = now.Add(boostWindow)
		}
		if rec.Consecutive == 2 && rec.Successes > 0 {
			m.appendEventLocked(now, "unhealthy", "warn", "候选连续两次验证失败，进入退避", name, sub)
		}
	}
	_ = m.saveLocked()
}

// maybeWakeLocked lets a queued manual request start without waiting a tick.
func (m *Manager) maybeWakeLocked() {
	select {
	case m.events <- struct{}{}:
	default:
	}
}

// probeInconclusive reports whether the probe told us nothing about the node.
// A 504/408 from the delay endpoint means the node itself timed out (a real
// failure); 4xx/5xx codes and transport errors mean the panel or network broke.
func probeInconclusive(err error) bool {
	var timeoutErr *nodeTimeoutError
	if errors.As(err, &timeoutErr) {
		return false
	}
	var panelErr *panelHTTPError
	if errors.As(err, &panelErr) {
		// Open-Box reports a node that cannot be dialed as 503 with the node's
		// own error body ("... connect error: ..."), and a probe timeout as 504.
		// Both are node-level facts. 400/404 (bad tag) and 500/502 (panel bug)
		// tell us nothing about the node.
		switch panelErr.Status {
		case http.StatusServiceUnavailable, http.StatusGatewayTimeout, http.StatusRequestTimeout:
			return false
		default:
			return true
		}
	}
	return true // transport errors and malformed responses never prove the node is dead
}

func isMissingProxy(err error) bool {
	var panelErr *panelHTTPError
	return errors.As(err, &panelErr) && panelErr.Status == http.StatusNotFound
}

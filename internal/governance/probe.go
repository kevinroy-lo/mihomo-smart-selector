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
	"sort"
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
		ctx, cancel := context.WithTimeout(parent, time.Duration(m.settings.ProbeTimeoutMS+8000)*time.Millisecond)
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
		if rec.Consecutive >= 8 && rec.LastProbe != nil && now.Sub(*rec.LastProbe) < 6*time.Hour && !m.poolMembers[id] {
			continue
		}
		age := 24 * time.Hour
		if rec.LastProbe != nil {
			age = now.Sub(*rec.LastProbe)
		}
		critical := m.poolMembers[id] && age >= poolFreshSLA
		switch rec.Status {
		case "healthy":
			// Healthy non-pool nodes wait for the 30-minute staleness sweep.
			if !critical && rec.LastSuccess != nil && now.Sub(*rec.LastSuccess) <= freshWindow {
				continue
			}
		}
		score := urgencyScore(rec, age, m.poolMembers[id], now)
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

package governance

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math/rand"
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

func (m *Manager) takeBudgetLocked(now time.Time) bool {
	if m.usedBudgetLocked(now) >= m.settings.RequestsPerMinute {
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
	if !m.takeBudgetLocked(now) {
		rec := m.state.Nodes[id]
		if rec != nil {
			rec.NextProbe = ptr(now.Add(10 * time.Second))
		}
		m.mu.Unlock()
		return
	}
	rec := m.state.Nodes[id]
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
	for id, at := range m.pending {
		if now.Sub(at) < 5*time.Second {
			return id, true
		}
	}
	type cand struct {
		id      string
		cooling bool
		never   bool
		last    time.Time
		sub     string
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
		// after 8 consecutive failures, park it for six hours.
		if rec.Consecutive >= 8 && rec.LastProbe != nil && now.Sub(*rec.LastProbe) < 6*time.Hour {
			continue
		}
		switch rec.Status {
		case "cooling":
		case "healthy":
			// Healthy nodes are re-verified only on explicit request or when stale.
			if rec.LastSuccess != nil && now.Sub(*rec.LastSuccess) <= freshWindow {
				continue
			}
		default:
		}
		var last time.Time
		if rec.LastProbe != nil {
			last = *rec.LastProbe
		}
		all = append(all, cand{id: id, cooling: rec.Status == "cooling", never: rec.LastProbe == nil, last: last, sub: rec.SubscriptionID})
	}
	if len(all) == 0 {
		return "", false
	}
	sort.Slice(all, func(i, j int) bool {
		a, b := all[i], all[j]
		if a.cooling != b.cooling {
			return a.cooling
		}
		if a.never != b.never {
			return a.never
		}
		if !a.last.Equal(b.last) {
			return a.last.Before(b.last)
		}
		return a.id < b.id
	})
	for _, c := range all {
		if c.sub != m.lastProbeSub {
			return c.id, false
		}
	}
	return all[0].id, false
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
		rec.NextProbe = ptr(now.Add(30 * time.Minute))
		rec.Source = "steward"
		rec.LastReason = ""
	} else {
		reason := "探测失败或超时"
		if err != nil {
			reason = err.Error()
		}
		rec.Failures++
		rec.Consecutive++
		rec.DelayMS = 0
		rec.Status = "cooling"
		rec.Source = "steward"
		rec.LastReason = reason
		backoff := 60 * time.Second << min(rec.Consecutive-1, 6)
		jitter := time.Duration(rand.Int63n(int64(backoff / 5)))
		rec.NextProbe = ptr(now.Add(backoff - backoff/10 + jitter))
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

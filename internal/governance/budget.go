package governance

import (
	"context"
	"time"
)

// Demand tiers scale the probe budget by what the LAN is actually doing.
// A clock-based schedule guesses; the live connection count does not.
const (
	tierIdle   = "idle"
	tierNormal = "normal"
	tierBusy   = "busy"

	poolFreshSLA   = 150 * time.Second // L1: managed members are re-verified this often
	failoverBoost  = 6                 // extra probes/min right after a pool member fails
	boostWindow    = 5 * time.Minute
	demandInterval = 30 * time.Second
	tierHysteresis = 2 // consecutive samples before a tier switch
)

type demandState struct {
	Tier       string
	Proxied    int
	At         time.Time
	Streak     int
	BoostUntil time.Time
	Boosted    bool
	Err        string
}

// tierFor maps proxied connection count to a probe budget. Thresholds are
// deliberately conservative: below 8 proxied connections the LAN is idle and
// scanning can slow down; above 60 it is busy and extra probes would only
// compete with the kernel for CPU.
func tierFor(proxied int) string {
	switch {
	case proxied < 8:
		return tierIdle
	case proxied >= 60:
		return tierBusy
	default:
		return tierNormal
	}
}

// budgetForTier returns the per-minute probe budget for a tier.
// Busy is capped at the configured budget: raising it further just steals CPU
// from the kernel instead of making failover faster.
func budgetForTier(tier string, configured int) int {
	switch tier {
	case tierIdle:
		if configured <= 18 {
			return configured
		}
		return 18
	default:
		return configured
	}
}

// sampleDemand reads the live controller connection count and updates the tier
// with hysteresis so a burst of downloads does not flip the budget every cycle.
func (m *Manager) sampleDemand(ctx context.Context) {
	runCtx, cancel := context.WithTimeout(ctx, 8*time.Second)
	defer cancel()
	proxied, err := m.client.proxiedConnections(runCtx)

	m.mu.Lock()
	defer m.mu.Unlock()
	now := time.Now().UTC()
	m.demand.At = now
	if err != nil {
		m.demand.Err = err.Error()
		return
	}
	m.demand.Err = ""
	m.demand.Proxied = proxied
	next := tierFor(proxied)
	if next == m.demand.Tier {
		m.demand.Streak = 0
		return
	}
	if m.demand.Tier == "" {
		m.demand.Tier = next
		m.demand.Streak = 0
		return
	}
	m.demand.Streak++
	if m.demand.Streak < tierHysteresis {
		return
	}
	m.demand.Tier = next
	m.demand.Streak = 0
	m.appendEventLocked(now, "budget", "info", "探测档位切换到 "+next, "", "")
}

// effectiveBudgetLocked resolves the current per-minute allowance and whether
// the failover boost is active. Pool freshness always wins: the caller may
// exceed the allowance by up to failoverBoost for managed members.
func (m *Manager) effectiveBudgetLocked(now time.Time) (int, bool) {
	tier := m.demand.Tier
	if tier == "" {
		tier = tierNormal
	}
	budget := budgetForTier(tier, m.settings.RequestsPerMinute)
	boosted := now.Before(m.demand.BoostUntil)
	if boosted && budget < m.settings.RequestsPerMinute+failoverBoost {
		budget += failoverBoost
	}
	return budget, boosted
}

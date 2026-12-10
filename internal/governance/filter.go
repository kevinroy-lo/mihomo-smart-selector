package governance

import (
	"os"
	"sort"
	"strconv"
	"strings"
	"time"
)

// MobileFilter is the compact, client-facing view of the managed pools. It
// exists so a subscription gateway can offer phones the same pre-selection the
// kernel uses, without having to understand the governance state file.
type MobileFilter struct {
	GeneratedAt  string              `json:"generated_at"`
	PoolInterval string              `json:"pool_interval"`
	Allowed      []string            `json:"allowed"`
	Pools        map[string][]string `json:"pools"`
	Reserve      []string            `json:"reserve,omitempty"`
	Disabled     []string            `json:"disabled_sources,omitempty"`
	Counts       map[string]int      `json:"counts"`
}

// reserveSize caps how many healthy nodes outside the managed pools are offered
// to clients. Pools only hold a handful of members each, so without a reserve a
// phone can end up with a dozen nodes while the catalogue has hundreds healthy.
func reserveSize() int {
	raw := strings.TrimSpace(os.Getenv("GOVERNANCE_MOBILE_RESERVE"))
	if raw == "" {
		return 30
	}
	n, err := strconv.Atoi(raw)
	if err != nil || n < 0 {
		return 30
	}
	return n
}

// MobileFilterLocked returns the healthy members of every managed pool plus a
// delay-ranked reserve, so a client subscription stays useful when a pool has
// thinned out. Only healthy members are listed: a phone subscription should not
// carry nodes the desktop would not use.
func (m *Manager) MobileFilter() MobileFilter {
	m.mu.Lock()
	defer m.mu.Unlock()
	out := MobileFilter{
		GeneratedAt: time.Now().UTC().Format(time.RFC3339),
		Pools:       map[string][]string{},
		Counts:      map[string]int{},
	}
	seen := map[string]bool{}
	byName := make(map[string]*NodeRecord, len(m.state.Nodes))
	for _, rec := range m.state.Nodes {
		if rec != nil {
			byName[rec.Name] = rec
		}
	}
	for _, g := range m.groups {
		if !strings.HasPrefix(g.Name, "Steward-") {
			continue
		}
		members := []string{}
		for _, name := range m.managedLeavesLocked(g.Name, map[string]bool{}) {
			rec := byName[name]
			if rec == nil || rec.RemovedAt != nil || rec.Status != "healthy" {
				continue
			}
			members = append(members, name)
			if !seen[name] {
				seen[name] = true
				out.Allowed = append(out.Allowed, name)
			}
		}
		if len(members) > 0 {
			sort.Strings(members)
			out.Pools[g.Name] = members
		}
		out.Counts["pools"]++
	}

	// Reserve: freshly verified healthy nodes the pools did not cover, ranked by
	// recency then delay, spread across subscriptions so one airport cannot fill
	// the whole list.
	if limit := reserveSize(); limit > 0 {
		type candidate struct {
			name   string
			delay  int
			subID  string
			lastOK time.Time
		}
		var candidates []candidate
		for _, rec := range m.state.Nodes {
			if rec == nil || rec.Manual || rec.RemovedAt != nil || rec.Status != "healthy" || seen[rec.Name] {
				continue
			}
			if sub := m.state.Subscriptions[rec.SubscriptionID]; sub != nil && sub.Enabled != nil && !*sub.Enabled {
				continue
			}
			c := candidate{name: rec.Name, delay: rec.DelayMS, subID: rec.SubscriptionID}
			if rec.LastSuccess != nil {
				c.lastOK = *rec.LastSuccess
			}
			candidates = append(candidates, c)
		}
		sort.Slice(candidates, func(i, j int) bool {
			a, b := candidates[i], candidates[j]
			if !a.lastOK.Equal(b.lastOK) {
				return a.lastOK.After(b.lastOK)
			}
			if (a.delay <= 0) != (b.delay <= 0) {
				return a.delay > 0
			}
			if a.delay != b.delay {
				return a.delay < b.delay
			}
			return strings.ToLower(a.name) < strings.ToLower(b.name)
		})
		perSub := map[string]int{}
		for _, c := range candidates {
			if len(out.Reserve) >= limit {
				break
			}
			if perSub[c.subID] >= 2 {
				continue
			}
			perSub[c.subID]++
			out.Reserve = append(out.Reserve, c.name)
			seen[c.name] = true
			out.Allowed = append(out.Allowed, c.name)
		}
	}

	sort.Strings(out.Allowed)
	out.Counts["allowed"] = len(out.Allowed)
	out.Counts["reserve"] = len(out.Reserve)
	for id, s := range m.state.Subscriptions {
		if g := m.state.SubGuards[id]; g != nil && g.AutoDisabledAt != nil {
			out.Disabled = append(out.Disabled, s.Name)
		} else if s.Enabled != nil && !*s.Enabled {
			out.Disabled = append(out.Disabled, s.Name)
		}
	}
	sort.Strings(out.Disabled)
	out.PoolInterval = "120s"
	return out
}

package governance

import (
	"sort"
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
	Disabled     []string            `json:"disabled_sources,omitempty"`
	Counts       map[string]int      `json:"counts"`
}

// MobileFilterLocked returns the healthy members of every managed pool. Only
// members that the governance layer currently regards as healthy are listed:
// a phone subscription should not carry nodes the desktop would not use.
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
		for _, name := range g.Members {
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
	sort.Strings(out.Allowed)
	out.Counts["allowed"] = len(out.Allowed)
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

package governance

import (
	"context"
	"fmt"
	"os"
	"strings"
	"time"
)

// autoApplyEnabled turns pool maintenance from an operator action into a
// background duty. It is opt-in on top of GOVERNANCE_APPLY so a deployment can
// keep the manual confirm gate while still probing.
func autoApplyEnabled() bool {
	return strings.EqualFold(strings.TrimSpace(os.Getenv("GOVERNANCE_AUTO_APPLY")), "true")
}

// autoApplyNeededLocked reports why the managed pools no longer match the live
// catalogue. It only inspects pools owned by the steward; native Open-Box
// groups are never touched.
func (m *Manager) autoApplyNeededLocked() (bool, string) {
	if len(m.state.Bindings) == 0 {
		return false, ""
	}
	pools := 0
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
		pools++
		if hierarchyEnabled() && (g.Name == aiPool || g.Name == allPool) {
			continue // selectors contain groups, not NodeRecords
		}
		healthy, dangling := 0, 0
		for _, member := range g.Members {
			rec, ok := byName[member]
			if !ok || rec.RemovedAt != nil {
				dangling++
				continue
			}
			if rec.Status == "healthy" {
				healthy++
			}
		}
		if dangling > 0 {
			return true, fmt.Sprintf("%s 有 %d 个失效成员", g.Name, dangling)
		}
		// Pools are meant to hold 4-6 members; a pool sitting at 2-3 healthy
		// members still works for the kernel but starves anything that reads the
		// pool as a list (phones, per-region bindings), so top it up earlier.
		floor := 4
		if len(g.Members) < floor {
			floor = len(g.Members)
		}
		if floor > 0 && healthy < floor {
			return true, fmt.Sprintf("%s 仅 %d 个健康成员", g.Name, healthy)
		}
	}
	if hierarchyEnabled() {
		for _, p := range m.state.Policies {
			if !p.Enabled || len(p.Members) == 0 {
				continue
			}
			for _, g := range m.groups {
				if g.Name != "Steward-"+p.Name || g.Name == allPool {
					continue
				}
				want := m.mergeMembers(p, g.Members, m.liveNamesLocked())
				if !sameMemberSet(g.Members, want) {
					return true, fmt.Sprintf("%s 成员集合已漂移（当前 %d，目标 %d）", g.Name, len(uniqueMembers(g.Members)), len(uniqueMembers(want)))
				}
			}
		}
	}
	if pools == 0 {
		return true, "受管池缺失"
	}
	return false, ""
}

func sameMemberSet(a, b []string) bool {
	left, right := uniqueMembers(a), uniqueMembers(b)
	if len(left) != len(right) {
		return false
	}
	seen := make(map[string]bool, len(left))
	for _, member := range left {
		seen[member] = true
	}
	for _, member := range right {
		if !seen[member] {
			return false
		}
	}
	return true
}

func uniqueMembers(members []string) []string {
	seen := make(map[string]bool, len(members))
	out := make([]string, 0, len(members))
	for _, member := range members {
		if member == "" || seen[member] {
			continue
		}
		seen[member] = true
		out = append(out, member)
	}
	return out
}

// autopilot rebuilds the managed pools when they drift from the catalogue. It
// reuses the operator's bindings, writes a snapshot first, and rate-limits
// itself so a broken upstream cannot turn into a write loop.
func (m *Manager) autopilot(ctx context.Context) {
	if !writesEnabled() || !autoApplyEnabled() {
		return
	}
	now := time.Now().UTC()
	m.mu.Lock()
	if !m.settings.Enabled {
		m.mu.Unlock()
		return
	}
	if !m.nextAutoApply.IsZero() && now.Before(m.nextAutoApply) {
		m.mu.Unlock()
		return
	}
	need, reason := m.autoApplyNeededLocked()
	bindings := make(map[string]string, len(m.state.Bindings))
	for k, v := range m.state.Bindings {
		bindings[k] = v
	}
	if len(bindings) == 0 {
		m.mu.Unlock()
		return
	}
	if !need {
		reason = "周期核对面板实际成员、参数和绑定"
	}
	m.mu.Unlock()

	res, err := m.apply(ctx, ApplyRequest{Confirm: true, Bindings: bindings}, true)
	m.mu.Lock()
	defer m.mu.Unlock()
	if err != nil {
		m.nextAutoApply = time.Now().UTC().Add(60 * time.Minute)
		m.state.NextApplyAt = ptr(m.nextAutoApply)
		m.appendEventLocked(now, "autopilot", "warn", "自动补池失败（60 分钟后再试）："+reason+"；"+err.Error(), "", "")
		_ = m.saveLocked()
		return
	}
	m.nextAutoApply = time.Now().UTC().Add(15 * time.Minute)
	m.state.NextApplyAt = ptr(m.nextAutoApply)
	m.appendEventLocked(now, "autopilot", "info", fmt.Sprintf("自动池维护：%s（%s）", reason, res.writeSummary()), "", "")
	_ = m.saveLocked()
}

// mergePoolMembersLocked keeps a managed pool at its configured size even when a
// region has fewer fresh candidates: recommended members win, then current
// members the panel still offers fill the rest, capped at the policy limit.
func (m *Manager) mergePoolMembersLocked(p Policy, current []string) []string {
	return m.mergeMembers(p, current, nil)
}

// mergeMembers is the pure core, shared by apply (which passes the live
// controller proxy set) and the drift check.
func (m *Manager) mergeMembers(p Policy, current []string, live map[string]bool) []string {
	limit := p.Limit
	if limit <= 0 || limit > 6 {
		limit = 6
	}
	out := make([]string, 0, limit)
	seen := map[string]bool{}
	add := func(name string) bool {
		if name == "" || seen[name] || len(out) >= limit {
			return false
		}
		seen[name] = true
		out = append(out, name)
		return true
	}
	for _, name := range p.Members {
		add(name)
	}
	for _, name := range current {
		if live != nil && !live[name] {
			continue
		}
		add(name)
	}
	if len(out) < limit {
		// Healthy supply in a small region can be temporarily short. Fill the
		// remaining slots with nodes the panel still offers and that have not
		// proven dead, so the pool keeps its size without any extra probing.
		for _, rec := range m.state.Nodes {
			if rec == nil || rec.Manual || rec.RemovedAt != nil || rec.Status == "removed" || rec.Status == "cooling" {
				continue
			}
			if live != nil && !live[rec.Name] {
				continue
			}
			if p.Region != "" && rec.Region != "" && rec.Region != p.Region {
				continue
			}
			add(rec.Name)
		}
	}
	return out
}

// liveNamesLocked returns node names observed in the last reconcile snapshot.
func (m *Manager) liveNamesLocked() map[string]bool {
	out := make(map[string]bool, len(m.nodes))
	for id := range m.nodes {
		if rec := m.state.Nodes[id]; rec != nil {
			out[rec.Name] = true
		}
	}
	return out
}

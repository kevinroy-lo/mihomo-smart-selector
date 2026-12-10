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
				if len(g.Members) != len(p.Members) {
					return true, fmt.Sprintf("%s 候选数 %d→%d", g.Name, len(g.Members), len(p.Members))
				}
			}
		}
	}
	if pools == 0 {
		return true, "受管池缺失"
	}
	return false, ""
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
	if !need {
		m.mu.Unlock()
		return
	}
	m.mu.Unlock()

	res, err := m.Apply(ctx, ApplyRequest{Confirm: true, Bindings: bindings})
	m.mu.Lock()
	defer m.mu.Unlock()
	if err != nil {
		m.nextAutoApply = now.Add(60 * time.Minute)
		m.appendEventLocked(now, "autopilot", "warn", "自动补池失败（60 分钟后再试）："+reason+"；"+err.Error(), "", "")
		return
	}
	m.nextAutoApply = now.Add(15 * time.Minute)
	m.appendEventLocked(now, "autopilot", "info", fmt.Sprintf("自动补池：%s（%d 组，备份 %s）", reason, len(res.Groups), res.Backup), "", "")
}

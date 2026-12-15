package governance

import (
	"context"
	"fmt"
	"os"
	"strconv"
	"strings"
	"time"
)

// SubGuard remembers why a subscription was auto-disabled and how many
// consecutive bad evaluations it has had, so the decision is auditable and
// does not fight an operator who re-enables it by hand.
const evidenceWindow = 24 * time.Hour

type SubGuard struct {
	BadStreak      int        `json:"bad_streak,omitempty"`
	Evidence       int        `json:"evidence,omitempty"`
	Healthy        int        `json:"healthy,omitempty"`
	Total          int        `json:"total,omitempty"`
	AutoDisabledAt *time.Time `json:"auto_disabled_at,omitempty"`
	LastReason     string     `json:"last_reason,omitempty"`
	GraceUntil     *time.Time `json:"grace_until,omitempty"`
}

type autoSubConfig struct {
	Enabled     bool
	MinNodes    int
	MaxHealthy  float64
	MinEvidence float64
	Streak      int
	Grace       time.Duration
	Recheck     time.Duration
	// MinHealthy 是绝对健康数下限：比例再低，只要还有这么多可用出口就不停用，
	// 否则会把受管池的供给一次性抽干（免费源整体比例普遍偏低）。
	MinHealthy int
}

func envFloat(key string, def float64) float64 {
	if v, err := strconv.ParseFloat(strings.TrimSpace(os.Getenv(key)), 64); err == nil && v > 0 {
		return v
	}
	return def
}

func envInt(key string, def int) int {
	if v, err := strconv.Atoi(strings.TrimSpace(os.Getenv(key))); err == nil && v > 0 {
		return v
	}
	return def
}

func autoSubConfigFromEnv() autoSubConfig {
	return autoSubConfig{
		Enabled:     strings.EqualFold(os.Getenv("GOVERNANCE_AUTO_DISABLE"), "true"),
		MinNodes:    envInt("GOVERNANCE_AUTO_DISABLE_MIN_NODES", 8),
		MaxHealthy:  envFloat("GOVERNANCE_AUTO_DISABLE_MAX_HEALTHY_RATIO", 0.50),
		MinEvidence: envFloat("GOVERNANCE_AUTO_DISABLE_MIN_EVIDENCE", 0.60),
		Streak:      envInt("GOVERNANCE_AUTO_DISABLE_STREAK", 3),
		Grace:       time.Duration(envInt("GOVERNANCE_AUTO_DISABLE_GRACE_HOURS", 24)) * time.Hour,
		Recheck:     time.Duration(envInt("GOVERNANCE_AUTO_DISABLE_RECHECK_HOURS", 72)) * time.Hour,
		MinHealthy:  envInt("GOVERNANCE_AUTO_DISABLE_MIN_HEALTHY", 40),
	}
}

// subThresholds lets a big source survive a bad patch that would end a small
// one: 200+ nodes at 40% still carries 80 usable exits, while a 10-node source
// at 40% is effectively dead. Small sources also need more evidence before a
// kill decision because a single probe wave can skew them.
type subThresholds struct {
	MaxHealthy  float64
	MinEvidence float64
	Streak      int
	Tier        string
}

func thresholdsFor(total int, cfg autoSubConfig) subThresholds {
	switch {
	case total >= 120:
		return subThresholds{MaxHealthy: 0.35, MinEvidence: 0.70, Streak: 4, Tier: "大源"}
	case total < 30:
		return subThresholds{MaxHealthy: 0.45, MinEvidence: 0.60, Streak: cfg.Streak, Tier: "小源"}
	default:
		return subThresholds{MaxHealthy: cfg.MaxHealthy, MinEvidence: cfg.MinEvidence, Streak: cfg.Streak, Tier: "中源"}
	}
}

type subAction struct {
	ID      string
	Name    string
	Enable  bool
	Reason  string
	Guard   SubGuard
	Healthy int
	Total   int
}

// autoDisableSubs is a separate pass after reconciliation: it evaluates each
// enabled subscription on evidence the governance layer actually collected
// (healthy vs cooling), never on "unknown", and disables only after the bad
// verdict repeats. Disabling keeps the URL and is reversible in Open-Box.
func (m *Manager) autoDisableSubs(parent context.Context) {
	cfg := autoSubConfigFromEnv()
	if !cfg.Enabled || !writesEnabled() {
		return
	}
	now := time.Now().UTC()
	// Panel is the source of truth for "enabled": the operator may toggle a
	// source there at any time, and the local state can lag by one cycle.
	live := map[string]bool{}
	subCtx, subCancel := context.WithTimeout(parent, 15*time.Second)
	if subs, err := m.client.subscriptions(subCtx); err == nil {
		for _, s := range subs {
			live[s.ID] = s.Enabled == nil || *s.Enabled
		}
	}
	subCancel()
	type stat struct {
		name           string
		enabled        bool
		total          int
		probed, recent int
	}
	stats := map[string]*stat{}
	m.mu.Lock()
	for id, rec := range m.state.Subscriptions {
		s := &stat{name: rec.Name, enabled: rec.Enabled == nil || *rec.Enabled}
		stats[id] = s
	}
	for _, node := range m.state.Nodes {
		if node.RemovedAt != nil {
			continue
		}
		s := stats[node.SubscriptionID]
		if s == nil {
			continue
		}
		s.total++
		// "Probed" and "recent success" use timestamps, not the derived status:
		// status decays to unknown once evidence ages out, which would make an
		// old-but-working node look dead.
		if node.LastProbe != nil && now.Sub(*node.LastProbe) <= evidenceWindow {
			s.probed++
		}
		if node.LastSuccess != nil && now.Sub(*node.LastSuccess) <= evidenceWindow {
			s.recent++
		}
	}
	enabledCount := 0
	for id, s := range stats {
		if v, ok := live[id]; ok {
			s.enabled = v
		}
		if s.enabled {
			enabledCount++
		}
	}
	var actions []subAction
	for id, s := range stats {
		guard := SubGuard{}
		if existing := m.state.SubGuards[id]; existing != nil {
			guard = *existing
		}
		evidence := s.probed
		// Operator re-enabled a subscription we had quarantined: back off.
		if s.enabled && guard.AutoDisabledAt != nil {
			until := now.Add(cfg.Grace)
			guard.AutoDisabledAt = nil
			guard.GraceUntil = &until
			guard.BadStreak = 0
			guard.LastReason = "操作者已手动恢复订阅，治理层暂停自动判定"
			actions = append(actions, subAction{ID: id, Name: s.name, Guard: guard, Reason: "re-enabled-by-operator"})
			continue
		}
		// Quarantined long enough: re-open once for a fresh evaluation.
		if !s.enabled && guard.AutoDisabledAt != nil && now.Sub(*guard.AutoDisabledAt) >= cfg.Recheck {
			actions = append(actions, subAction{ID: id, Name: s.name, Enable: true, Guard: guard, Reason: "recheck"})
			continue
		}
		if !s.enabled || (guard.GraceUntil != nil && now.Before(*guard.GraceUntil)) {
			if guard.GraceUntil != nil && !now.Before(*guard.GraceUntil) {
				guard.GraceUntil = nil
			}
			actions = append(actions, subAction{ID: id, Name: s.name, Guard: guard})
			continue
		}
		tier := thresholdsFor(s.total, cfg)
		minEvidence := int(float64(s.total) * tier.MinEvidence)
		if minEvidence < cfg.MinNodes {
			minEvidence = cfg.MinNodes
		}
		guard.Evidence, guard.Healthy, guard.Total = evidence, s.recent, s.total
		switch {
		case s.total < cfg.MinNodes || evidence < minEvidence:
			// Not enough of the source has been sampled: never guess.
			guard.BadStreak = 0
		case float64(s.recent)/float64(s.total) > tier.MaxHealthy:
			guard.BadStreak = 0
		case cfg.MinHealthy > 0 && s.recent >= cfg.MinHealthy:
			// 绝对健康数达标：比例低但可用出口仍多，停用会抽干受管池供给。
			guard.BadStreak = 0
		default:
			guard.BadStreak++
			if guard.BadStreak >= tier.Streak && enabledCount > 1 {
				guard.LastReason = fmt.Sprintf("近 %d 小时成功 %d/%d（%.0f%%），连续 %d 次判定（%s档，阈值 %.0f%%）", int(evidenceWindow.Hours()), s.recent, s.total, 100*float64(s.recent)/float64(s.total), guard.BadStreak, tier.Tier, 100*tier.MaxHealthy)
				actions = append(actions, subAction{ID: id, Name: s.name, Guard: guard, Reason: "disable", Healthy: s.recent, Total: s.total})
				enabledCount--
				continue
			}
		}
		actions = append(actions, subAction{ID: id, Name: s.name, Guard: guard})
	}
	m.mu.Unlock()

	if len(actions) == 0 {
		return
	}
	changed := false
	var toggled []subAction
	for _, a := range actions {
		if a.Reason == "disable" || a.Reason == "recheck" {
			ctx, cancel := context.WithTimeout(parent, 20*time.Second)
			err := m.client.setSubscriptionEnabled(ctx, a.ID, a.Enable)
			cancel()
			if err != nil {
				m.mu.Lock()
				m.appendEventLocked(now, "auto-disable", "warn", fmt.Sprintf("自动%s订阅失败：%v", map[bool]string{true: "恢复", false: "停用"}[a.Enable], err), "", a.Name)
				_ = m.saveLocked()
				m.mu.Unlock()
				continue
			}
			toggled = append(toggled, a)
		}
	}
	// Verify against the panel before claiming success.
	var verify map[string]bool
	if len(toggled) > 0 {
		ctx, cancel := context.WithTimeout(parent, 20*time.Second)
		subs, err := m.client.subscriptions(ctx)
		cancel()
		if err == nil {
			verify = map[string]bool{}
			for _, s := range subs {
				verify[s.ID] = s.Enabled == nil || *s.Enabled
			}
		}
	}
	disabledAny := false
	m.mu.Lock()
	if m.state.SubGuards == nil {
		m.state.SubGuards = map[string]*SubGuard{}
	}
	for _, a := range actions {
		g := a.Guard
		if a.Reason == "disable" || a.Reason == "recheck" {
			ok := true
			if verify != nil {
				want := a.Enable
				if v, seen := verify[a.ID]; seen && v != want {
					ok = false
				}
			}
			if !ok {
				m.appendEventLocked(now, "auto-disable", "warn", "面板回读与期望不一致，本次不记录状态", "", a.Name)
				m.state.SubGuards[a.ID] = &g
				changed = true
				continue
			}
			if a.Reason == "disable" {
				at := now
				g.AutoDisabledAt = &at
				g.BadStreak = 0
				disabledAny = true
				if rec := m.state.Subscriptions[a.ID]; rec != nil {
					off := false
					rec.Enabled = &off
				}
				m.appendEventLocked(now, "auto-disable", "warn", "订阅健康率过低，已自动停用："+g.LastReason+"；恢复可在 Open-Box 重新启用", "", a.Name)
			} else {
				g.AutoDisabledAt = nil
				until := now.Add(cfg.Grace)
				g.GraceUntil = &until
				g.LastReason = "冷却期满，重新启用评估"
				if rec := m.state.Subscriptions[a.ID]; rec != nil {
					on := true
					rec.Enabled = &on
				}
				m.appendEventLocked(now, "auto-disable", "info", "冷却期满，已重新启用订阅做一次评估", "", a.Name)
			}
			changed = true
		}
		m.state.SubGuards[a.ID] = &g
	}
	if changed {
		_ = m.saveLocked()
	}
	bindings := make(map[string]string, len(m.state.Bindings))
	for k, v := range m.state.Bindings {
		bindings[k] = v
	}
	m.mu.Unlock()
	// A quarantined source vanishes from the pool, so the curated groups must be
	// rebuilt immediately; otherwise a Steward group can be left with dangling
	// members. Bindings are preserved, and the host DNS guard restores 5335.
	if disabledAny && len(bindings) > 0 {
		ctx, cancel := context.WithTimeout(parent, 90*time.Second)
		defer cancel()
		if _, err := m.apply(ctx, ApplyRequest{Confirm: true, Bindings: bindings}, true); err != nil {
			m.mu.Lock()
			m.appendEventLocked(time.Now().UTC(), "auto-disable", "warn", "自动停用后重建受管池失败："+err.Error(), "", "")
			_ = m.saveLocked()
			m.mu.Unlock()
		}
	}
}

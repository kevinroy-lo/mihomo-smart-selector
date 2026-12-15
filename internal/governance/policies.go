package governance

import (
	"context"
	"fmt"
	"os"
	"sort"
	"strings"
	"time"
)

func (m *Manager) serviceRequirementSatisfied(rec *NodeRecord, pool string) bool {
	required := m.settings.RequiredServices[pool]
	if len(required) == 0 {
		return true
	}
	for _, name := range required {
		ev, ok := rec.Services[name]
		if !ok || ev.LastSuccess == nil || time.Since(*ev.LastSuccess) > freshWindow || ev.ConsecutiveFailures >= 2 {
			return false
		}
	}
	return true
}

// recommendPoliciesLocked derives per-group shortlists from fresh evidence.
// Nothing here is applied to the panel; the list is a reviewable recommendation.
func (m *Manager) recommendPoliciesLocked(now time.Time) []Policy {
	limit := m.settings.CandidateLimit
	if limit < 1 {
		limit = 6
	}
	// Prefer durable source definitions: they survive the operator disabling or
	// deleting the original Open-Box group.
	sources := m.state.Sources
	if len(sources) == 0 {
		for _, g := range m.groups {
			if strings.EqualFold(g.Type, "urltest") && !strings.HasPrefix(g.Name, "Steward-") {
				sources = append(sources, PolicySource{ID: g.ID, Name: g.Name, Keywords: g.Keywords, Members: g.Members})
			}
		}
	}
	var out []Policy
	for _, s := range sources {
		if hierarchyEnabled() && s.Name != "美国-自动" && s.Name != "香港-自动" && s.Name != "日本-自动" && s.Name != "新加坡-自动" {
			continue
		}
		g := panelGroup{ID: s.ID, Name: s.Name, Type: "urltest", Keywords: s.Keywords, Members: s.Members}
		if !strings.EqualFold(g.Type, "urltest") || strings.HasPrefix(g.Name, "Steward-") {
			continue
		}
		plimit := m.candidateLimitForLocked(g.Name, limit)
		p := Policy{
			ID:          g.ID,
			Name:        g.Name,
			SourceGroup: g.Name,
			Enabled:     g.Enabled == nil || *g.Enabled,
			Limit:       plimit,
			UpdatedAt:   now.Format(time.RFC3339),
		}
		// Recommendations must not silently undo an operator's explicit pause.
		if value, ok := m.state.PolicySwitch[g.ID]; ok {
			p.Enabled = value
		}
		if len(g.Keywords) > 0 {
			p.Region = g.Keywords[0]
		}
		members := map[string]bool{}
		for _, name := range g.Members {
			members[name] = true
		}
		var candidates []*NodeRecord
		for _, rec := range m.state.Nodes {
			if rec.Status == "removed" || rec.Manual {
				continue
			}
			if len(m.shareNames) > 0 && !m.shareNames[rec.Name] {
				continue
			}
			if sub := m.state.Subscriptions[rec.SubscriptionID]; sub != nil && sub.Enabled != nil && !*sub.Enabled {
				continue
			}
			if len(members) > 0 {
				if !members[rec.Name] {
					continue
				}
			} else if len(g.Keywords) > 0 && !matchesKeywords(rec, g.Keywords) {
				continue
			}
			candidates = append(candidates, rec)
		}
		sort.Slice(candidates, func(i, j int) bool {
			a, b := candidates[i], candidates[j]
			if (a.Status == "healthy") != (b.Status == "healthy") {
				return a.Status == "healthy"
			}
			if a.Status == "healthy" && b.Status == "healthy" && a.DelayMS != b.DelayMS {
				return a.DelayMS < b.DelayMS
			}
			return strings.ToLower(a.Name) < strings.ToLower(b.Name)
		})
		perSub := map[string]int{}
		providers := map[string]bool{}
		for _, rec := range candidates {
			if !m.serviceRequirementSatisfied(rec, g.Name) {
				continue
			}
			if rec.Status != "healthy" || rec.LastSuccess == nil || now.Sub(*rec.LastSuccess) > freshWindow {
				continue
			}
			providers[rec.SubscriptionID] = true
			if perSub[rec.SubscriptionID] >= 2 || len(p.Members) >= plimit {
				continue
			}
			perSub[rec.SubscriptionID]++
			p.Members = append(p.Members, rec.Name)
		}
		if hierarchyEnabled() && p.HealthyMembers < plimit {
			// First spread across sources; fill remaining slots from already
			// verified candidates when a small region has fewer than 3 sources.
			chosen := map[string]bool{}
			for _, name := range p.Members {
				chosen[name] = true
			}
			for _, rec := range candidates {
				if len(p.Members) >= plimit {
					break
				}
				if chosen[rec.Name] || !m.serviceRequirementSatisfied(rec, g.Name) || rec.Status != "healthy" || rec.LastSuccess == nil || now.Sub(*rec.LastSuccess) > freshWindow {
					continue
				}
				p.Members = append(p.Members, rec.Name)
				chosen[rec.Name] = true
			}
		}
		p.HealthyMembers = len(p.Members)
		p.ProviderCount = len(providers)
		if p.HealthyMembers == 0 {
			p.Issue = "暂无新鲜验证通过的候选；等待候选探测或检查来源"
		} else if p.HealthyMembers < plimit {
			p.Issue = "候选不足：来自单一来源或多数节点尚未验证"
		}
		out = append(out, p)
	}
	sort.Slice(out, func(i, j int) bool { return strings.ToLower(out[i].Name) < strings.ToLower(out[j].Name) })
	return out
}

// candidateLimitForLocked widens or narrows the candidate list by how hungry
// the matching managed pool is: a full pool wastes probes on extra candidates,
// a starving pool needs a wider net to refill.
func (m *Manager) candidateLimitForLocked(sourceGroup string, fallback int) int {
	if hierarchyEnabled() {
		return fallback
	}
	return legacyAdaptiveCandidateLimitUnused(m, sourceGroup, fallback)
}

// sharePayloadNames returns node tags present in the Open-Box share that feeds
// phones. Pools must only pick from this set: a pool member absent from the
// share makes the mobile subscription fail closed (502) instead of degrading.
func (m *Manager) sharePayloadNames() map[string]bool {
	out := map[string]bool{}
	if !hierarchyEnabled() {
		return nil
	}
	token := strings.TrimSpace(os.Getenv("GOVERNANCE_SHARE_TOKEN"))
	if token == "" {
		return nil
	}
	raw, err := m.client.getRaw(context.Background(), "/sub/"+token)
	if err != nil || len(raw) == 0 {
		return nil
	}
	if list, ok := raw["outbounds"].([]any); ok {
		for _, item := range list {
			if ob, ok := item.(map[string]any); ok {
				if tag := strings.TrimSpace(fmt.Sprint(ob["tag"])); tag != "" {
					out[tag] = true
				}
			}
		}
	}
	if len(out) == 0 {
		return nil
	}
	return out
}

func legacyAdaptiveCandidateLimitUnused(m *Manager, sourceGroup string, fallback int) int {
	name := "Steward-" + sourceGroup
	for _, g := range m.groups {
		if g.Name != name {
			continue
		}
		healthy := 0
		for _, member := range g.Members {
			for _, rec := range m.state.Nodes {
				if rec != nil && rec.Name == member && rec.Status == "healthy" {
					healthy++
					break
				}
			}
		}
		switch {
		case healthy >= 5:
			if fallback > 4 {
				return 4
			}
		case healthy >= 3:
			return clampLimit(fallback, 5, 7)
		default:
			return clampLimit(fallback+3, 8, 10)
		}
		break
	}
	return fallback
}

func clampLimit(v, lo, hi int) int {
	if v < lo {
		return lo
	}
	if v > hi {
		return hi
	}
	return v
}

// relevantNodesLocked marks nodes an enabled url-test group would consider.
// Other nodes stay visible as unknown but are never probed by governance.
func (m *Manager) relevantNodesLocked(groups []panelGroup) map[string]bool {
	out := map[string]bool{}
	for _, g := range groups {
		if !strings.EqualFold(g.Type, "urltest") || (g.Enabled != nil && !*g.Enabled) {
			continue
		}
		members := map[string]bool{}
		for _, name := range g.Members {
			members[name] = true
		}
		for id, rec := range m.state.Nodes {
			if rec.Status == "removed" || rec.Manual {
				continue
			}
			if len(members) > 0 {
				if members[rec.Name] {
					out[id] = true
				}
			} else if len(g.Keywords) == 0 || matchesKeywords(rec, g.Keywords) {
				out[id] = true
			}
		}
	}
	return out
}

func matchesKeywords(rec *NodeRecord, keywords []string) bool {
	haystack := strings.ToLower(rec.Name + " " + rec.Region)
	for _, kw := range keywords {
		if kw = strings.ToLower(strings.TrimSpace(kw)); kw != "" && strings.Contains(haystack, kw) {
			return true
		}
	}
	return false
}

// saveSettings validates and persists an update, returning the applied copy.
func (m *Manager) saveSettings(next Settings) (Settings, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if next.DiscoverySeconds < 30 || next.DiscoverySeconds > 600 {
		return Settings{}, errString("对账间隔必须在 30–600 秒之间")
	}
	if next.RequestsPerMinute < 2 || next.RequestsPerMinute > 30 {
		return Settings{}, errString("每分钟探测预算必须在 2–30 之间")
	}
	if next.MaxInflight < 1 || next.MaxInflight > 2 {
		return Settings{}, errString("并发探测上限必须在 1–2 之间")
	}
	if next.CandidateLimit < 2 || next.CandidateLimit > 12 {
		return Settings{}, errString("候选上限必须在 2–12 之间")
	}
	if next.ProbeTimeoutMS < 2000 || next.ProbeTimeoutMS > 15000 {
		return Settings{}, errString("探测超时必须在 2000–15000 毫秒之间")
	}
	if next.ServiceProbeIntervalSeconds < 300 || next.ServiceProbeIntervalSeconds > 86400 {
		return Settings{}, errString("业务探测间隔必须在 300–86400 秒之间")
	}
	if len(next.ServiceProbes) > 16 {
		return Settings{}, errString("业务探测目标最多 16 个")
	}
	seen := map[string]bool{}
	for _, probe := range next.ServiceProbes {
		if strings.TrimSpace(probe.Name) == "" || len(probe.Name) > 64 || strings.TrimSpace(probe.URL) == "" || len(probe.URL) > 512 {
			return Settings{}, errString("业务探测名称或 URL 无效")
		}
		if probe.ExpectedStatus != 0 && (probe.ExpectedStatus < 200 || probe.ExpectedStatus > 599) {
			return Settings{}, errString("业务探测 HTTP 状态码必须在 200–599 之间")
		}
		if seen[probe.Name] {
			return Settings{}, errString("业务探测名称不能重复")
		}
		seen[probe.Name] = true
	}
	m.settings = next
	if !next.Enabled {
		m.deferred = 0
	}
	if err := m.saveLocked(); err != nil {
		return Settings{}, err
	}
	return next, nil
}

type errString string

func (e errString) Error() string { return string(e) }

func (m *Manager) setPolicyEnabled(id string, enabled bool) ([]Policy, error) {
	m.mu.Lock()
	defer m.mu.Unlock()
	found := false
	if m.state.PolicySwitch == nil {
		m.state.PolicySwitch = map[string]bool{}
	}
	m.state.PolicySwitch[id] = enabled
	for i := range m.state.Policies {
		if m.state.Policies[i].ID == id {
			m.state.Policies[i].Enabled = enabled
			m.state.Policies[i].UpdatedAt = time.Now().UTC().Format(time.RFC3339)
			found = true
		}
	}
	if !found {
		return nil, errString("策略不存在")
	}
	if err := m.saveLocked(); err != nil {
		return nil, err
	}
	return append([]Policy(nil), m.state.Policies...), nil
}

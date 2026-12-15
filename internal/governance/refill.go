package governance

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strings"
	"time"
)

// A mobile export accepts fresh positive controller evidence, not mere presence.
// Visibility absent from older controllers remains unknown, not hidden.
func positiveProxy(p controllerProxy, now time.Time) bool {
	if p.Alive == nil || !*p.Alive || (p.Hidden != nil && *p.Hidden) || len(p.History) == 0 {
		return false
	}
	h := p.History[len(p.History)-1]
	at, e := time.Parse(time.RFC3339Nano, h.Time)
	age := now.Sub(at)
	return e == nil && h.Delay > 0 && age >= -time.Minute && age <= 15*time.Minute
}
func (m *Manager) refillMembers(p Policy, current []string, px map[string]controllerProxy, now time.Time) []string {
	m.mu.Lock()
	defer m.mu.Unlock()
	byName := map[string]*NodeRecord{}
	var source *PolicySource
	for i := range m.state.Sources {
		if m.state.Sources[i].ID == p.ID {
			source = &m.state.Sources[i]
			break
		}
	}
	for id, r := range m.state.Nodes {
		if r == nil || r.Manual || r.RemovedAt != nil || r.Status != "healthy" || r.LastSuccess == nil || now.Sub(*r.LastSuccess) > freshWindow || now.Sub(*r.LastSuccess) < -time.Minute {
			continue
		}
		if len(m.nodes) > 0 {
			if _, ok := m.nodes[id]; !ok {
				continue
			}
		}
		if m.state.BlockedSubs[r.SubscriptionID] != "" {
			continue
		}
		if s := m.state.Subscriptions[r.SubscriptionID]; s != nil && s.Enabled != nil && !*s.Enabled {
			continue
		}
		if len(m.shareNames) > 0 && !m.shareNames[r.Name] {
			continue
		}
		if !positiveProxy(px[r.Name], now) || !m.serviceRequirementSatisfied(r, p.SourceGroup) {
			continue
		}
		if source != nil {
			if len(source.Members) > 0 {
				found := false
				for _, n := range source.Members {
					if n == r.Name {
						found = true
					}
				}
				if !found {
					continue
				}
			} else if len(source.Keywords) > 0 && !matchesKeywords(r, source.Keywords) {
				continue
			}
		} else if p.Region != "" && r.Region != "" && !strings.EqualFold(p.Region, r.Region) {
			continue
		}
		if prev := byName[r.Name]; prev == nil || r.LastSuccess.After(*prev.LastSuccess) || (r.LastSuccess.Equal(*prev.LastSuccess) && r.ID < prev.ID) {
			byName[r.Name] = r
		}
	}
	limit := p.Limit
	if limit <= 0 || limit > 6 {
		limit = 6
	}
	out := []string{}
	seen := map[string]bool{}
	add := func(n string) {
		if byName[n] != nil && !seen[n] && len(out) < limit {
			out = append(out, n)
			seen[n] = true
		}
	}
	for _, n := range p.Members {
		add(n)
	}
	for _, n := range current {
		add(n)
	}
	extra := make([]*NodeRecord, 0, len(byName))
	for _, r := range byName {
		extra = append(extra, r)
	}
	sort.Slice(extra, func(i, j int) bool {
		if extra[i].DelayMS != extra[j].DelayMS {
			return extra[i].DelayMS < extra[j].DelayMS
		}
		return extra[i].Name < extra[j].Name
	})
	if len(current) > 0 {
		for _, r := range extra {
			add(r.Name)
		}
	}
	return out
}
func stableMembers(current, want []string) []string {
	allowed := map[string]bool{}
	for _, n := range want {
		allowed[n] = true
	}
	out := []string{}
	seen := map[string]bool{}
	for _, list := range [][]string{current, want} {
		for _, n := range list {
			if allowed[n] && !seen[n] {
				out = append(out, n)
				seen[n] = true
			}
		}
	}
	return out
}

// JSON round-trip normalizes number and list representations. Only empty list
// defaults omitted by Open-Box are equivalent; ordered members stay ordered.
func groupsEqual(a, b []any) bool {
	normalize := func(x []any) any {
		raw, _ := json.Marshal(x)
		var copy []any
		_ = json.Unmarshal(raw, &copy)
		for _, v := range copy {
			if g, ok := v.(map[string]any); ok {
				for _, k := range []string{"keywords", "subscriptionIds"} {
					v, ok := g[k]
					if !ok || v == nil {
						delete(g, k)
					} else if s, ok := v.([]any); ok && len(s) == 0 {
						delete(g, k)
					}
				}
			}
		}
		return copy
	}
	return reflect.DeepEqual(normalize(a), normalize(b))
}
func preserveHierarchy(before, after []any) []any {
	old := map[string]map[string]any{}
	for _, v := range before {
		if g, ok := v.(map[string]any); ok {
			old[fmt.Sprint(g["name"])] = g
		}
	}
	for i, v := range after {
		g, ok := v.(map[string]any)
		if !ok {
			continue
		}
		name := fmt.Sprint(g["name"])
		if name != aiPool && name != allPool {
			continue
		}
		base := old[name]
		if base == nil {
			continue
		}
		n := map[string]any{}
		for k, v := range base {
			n[k] = v
		}
		for _, k := range []string{"name", "type", "mode", "members", "interval", "tolerance", "testUrl", "expectedStatus", "keywords", "subscriptionIds"} {
			if v, ok := g[k]; ok {
				n[k] = v
			}
		}
		after[i] = n
	}
	return after
}
func (m *Manager) pendingApply(path string) bool {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.state.ApplyPending[path]
}
func (m *Manager) setApplyPending(path string, on bool) error {
	m.mu.Lock()
	defer m.mu.Unlock()
	if m.state.ApplyPending == nil {
		m.state.ApplyPending = map[string]bool{}
	}
	if on {
		m.state.ApplyPending[path] = true
	} else {
		delete(m.state.ApplyPending, path)
	}
	return m.saveLocked()
}
func (m *Manager) writeManaged(ctx context.Context, path string, body any) error {
	if err := m.setApplyPending(path, true); err != nil {
		return fmt.Errorf("保留待确认状态失败: %w", err)
	}
	return m.client.put(ctx, path, body)
}
func (m *Manager) applySnapshot(kind string, payload any) (string, error) {
	data, e := json.MarshalIndent(payload, "", "  ")
	if e != nil {
		return "", e
	}
	f, e := os.CreateTemp(m.stateDir, "apply-"+kind+"-"+time.Now().UTC().Format("20060102T150405Z")+"-*.json")
	if e != nil {
		return "", e
	}
	path := f.Name()
	if _, e = f.Write(data); e != nil {
		f.Close()
		return "", e
	}
	if e = f.Sync(); e != nil {
		f.Close()
		return "", e
	}
	e = f.Close()
	return filepath.Clean(path), e
}

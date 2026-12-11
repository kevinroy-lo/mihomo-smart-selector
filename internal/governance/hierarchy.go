package governance

import (
	"fmt"
	"os"
	"sort"
	"strings"
)

const aiPool = "Steward-AI-通用"
const allPool = "Steward-所有-自动"

func hierarchyEnabled() bool { return os.Getenv("GOVERNANCE_HIERARCHY") == "true" }
func retiredPool(n string) bool {
	return n == "Steward-韩国-自动" || n == "Steward-AI-欧洲" || n == "Steward-AI"
}

// reconcileHierarchy is opt-in and preserves every non-Steward group.
func reconcileHierarchy(groups []any) []any {
	if !hierarchyEnabled() {
		return groups
	}
	var out []any
	names := map[string]bool{}
	for _, item := range groups {
		g, ok := item.(map[string]any)
		if !ok {
			out = append(out, item)
			continue
		}
		n := fmt.Sprint(g["name"])
		if retiredPool(n) || n == aiPool || n == allPool {
			continue
		}
		out = append(out, g)
		if strings.HasPrefix(n, "Steward-") && g["enabled"] != false {
			names[n] = true
		}
	}
	ai := []string{}
	for _, n := range []string{"Steward-日本-自动", "Steward-新加坡-自动", "Steward-美国-自动"} {
		if names[n] {
			ai = append(ai, n)
		}
	}
	out = append(out, selectorGroup("steward-ai-general", aiPool, ai))
	all := map[string]bool{}
	for _, item := range out {
		g, ok := item.(map[string]any)
		if !ok || !names[fmt.Sprint(g["name"])] {
			continue
		}
		for _, member := range groupMembers(g["members"]) {
			// Managed regional pools contain leaf node names only. Refuse
			// to turn a nested group into a candidate of the global test.
			if !strings.HasPrefix(member, "Steward-") {
				all[member] = true
			}
		}
	}
	members := make([]string, 0, len(all))
	for n := range all {
		members = append(members, n)
	}
	sort.Strings(members)
	g := selectorGroup("steward-all-auto", allPool, members)
	g["type"], g["interval"], g["tolerance"] = "urltest", "600s", 100
	g["testUrl"], g["expectedStatus"] = "http://www.gstatic.com/generate_204", ""
	return append(out, g)
}

func (m *Manager) managedLeavesLocked(name string, visiting map[string]bool) []string {
	if visiting[name] {
		return nil
	}
	visiting[name] = true
	defer delete(visiting, name)
	seen := map[string]bool{}
	var out []string
	for _, g := range m.groups {
		if g.Name != name || (g.Enabled != nil && !*g.Enabled) {
			continue
		}
		for _, member := range g.Members {
			children := []string{member}
			if strings.HasPrefix(member, "Steward-") {
				children = m.managedLeavesLocked(member, visiting)
			}
			for _, n := range children {
				if !seen[n] {
					seen[n] = true
					out = append(out, n)
				}
			}
		}
	}
	return out
}

func groupMembers(value any) []string {
	switch v := value.(type) {
	case []string:
		return v
	case []any:
		out := make([]string, 0, len(v))
		for _, member := range v {
			if n, ok := member.(string); ok && n != "" {
				out = append(out, n)
			}
		}
		return out
	}
	return nil
}

func selectorGroup(id, name string, members []string) map[string]any {
	return map[string]any{"id": id, "name": name, "type": "selector", "mode": "static", "enabled": true, "members": toAny(members), "keywords": []any{}, "icon": "brand:openai"}
}

package governance

import "testing"

func TestManagedHierarchy(t *testing.T) {
	t.Setenv("GOVERNANCE_HIERARCHY", "true")
	var groups []any
	for _, n := range []string{"native", "Steward-日本-自动", "Steward-新加坡-自动", "Steward-美国-自动", "Steward-香港-自动", "Steward-韩国-自动", "Steward-AI-欧洲", allPool} {
		groups = append(groups, map[string]any{"name": n, "enabled": true, "members": []any{"node-" + n, "shared"}})
	}
	got := reconcileHierarchy(groups)
	seen := map[string]map[string]any{}
	for _, v := range got {
		g := v.(map[string]any)
		seen[g["name"].(string)] = g
	}
	if len(seen) != 7 || seen["native"] == nil {
		t.Fatalf("unexpected groups: %v", seen)
	}
	if seen["Steward-韩国-自动"] != nil || seen["Steward-AI-欧洲"] != nil {
		t.Fatal("retired pools remain")
	}
	if len(seen[aiPool]["members"].([]any)) != 3 || len(seen[allPool]["members"].([]any)) != 5 {
		t.Fatal("incomplete hierarchy")
	}
	if seen[allPool]["type"] != "urltest" || seen[allPool]["interval"] != "600s" {
		t.Fatal("global pool is not automatic")
	}
	for _, n := range groupMembers(seen[allPool]["members"]) {
		if n == aiPool || seen[n] != nil {
			t.Fatal("global pool contains child group", n)
		}
	}
	m := &Manager{}
	if m.candidateLimitForLocked("日本-自动", 6) != 6 {
		t.Fatal("candidate width changed")
	}
	// Applying the hierarchy twice cannot duplicate names or introduce cycles.
	if len(reconcileHierarchy(got)) != len(got) {
		t.Fatal("not idempotent")
	}
}

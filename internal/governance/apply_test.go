package governance

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestApplyWritesOnlyStewardGroupsAndBindsPolicy(t *testing.T) {
	f := &fakePanel{}
	f.groups = groupFixture("A | 美国-01", "A | 美国-02", "B | 美国-03", "B | 美国-04", "A | 美国-05")
	// A template group carrying fields the governance layer must preserve.
	f.groups.Groups = append(f.groups.Groups, panelGroup{ID: "legacy", Name: "旧组", Type: "selector", Mode: "dynamic", Interval: "600s"})
	f.profile = map[string]any{"routing": map[string]any{"policies": []any{
		map[string]any{"name": "ChatGPT", "default": "美国-自动"},
		map[string]any{"name": "Netflix", "default": "所有-自动"},
	}}}
	now := time.Now().UTC()
	f.latency = map[string][]latencySample{}
	for _, n := range f.groups.AvailableNodes {
		f.latency[n.Name] = []latencySample{{Time: now.Add(-time.Minute).Format(time.RFC3339Nano), Delay: 200, URL: "http://www.gstatic.com/generate_204"}}
	}
	m := newTestManager(t, f)
	t.Setenv("GOVERNANCE_APPLY", "true")
	m.reconcile(context.Background())
	if _, err := m.Apply(context.Background(), ApplyRequest{Confirm: false}); err == nil {
		t.Fatal("apply without confirm must be refused")
	}
	res, err := m.Apply(context.Background(), ApplyRequest{Confirm: true, Bindings: map[string]string{"ChatGPT": "Steward-美国-自动"}})
	if err != nil {
		t.Fatal(err)
	}
	if !res.Verified || len(res.Groups) != 1 || res.Bound["ChatGPT"] != "Steward-美国-自动" {
		t.Fatalf("unexpected result %+v", res)
	}
	if _, err := os.Stat(filepath.Join(m.stateDir, filepath.Base(res.Backup))); err != nil {
		t.Fatalf("missing backup: %v", err)
	}
	var steward, legacy bool
	for _, g := range m.state.Policies {
		_ = g
	}
	raw, _ := json.Marshal(f.putGroups["groups"])
	if !containsAll(string(raw), `"id":"steward-g1"`, `"name":"Steward-美国-自动"`, `"id":"legacy"`, `"mode":"dynamic"`) {
		t.Fatalf("groups payload lost structure: %s", raw)
	}
	for _, g := range f.groups.Groups {
		if g.ID == "steward-g1" {
			steward = len(g.Members) == 4
		}
		if g.ID == "legacy" && g.Mode == "dynamic" {
			legacy = true
		}
	}
	if !steward || !legacy {
		t.Fatalf("steward=%v legacy=%v", steward, legacy)
	}
	if got := f.putProfile["routing"].(map[string]any)["policies"].([]any)[0].(map[string]any)["default"]; got != "Steward-美国-自动" {
		t.Fatalf("profile default not bound: %v", got)
	}
}

func containsAll(s string, parts ...string) bool {
	for _, p := range parts {
		if !contains(s, p) {
			return false
		}
	}
	return true
}

func contains(s, sub string) bool {
	for i := 0; i+len(sub) <= len(s); i++ {
		if s[i:i+len(sub)] == sub {
			return true
		}
	}
	return false
}

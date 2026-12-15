package governance

import (
	"strings"
	"testing"
	"time"
)

func autopilotManager(nodes map[string]*NodeRecord, groups []panelGroup) *Manager {
	m := &Manager{
		groups: groups,
		state: persisted{
			Bindings: map[string]string{"ChatGPT": "Steward-美国-自动"},
			Nodes:    nodes,
		},
	}
	return m
}

func TestAutopilotNeededWhenPoolStarves(t *testing.T) {
	nodes := map[string]*NodeRecord{
		"id-1": {ID: "id-1", Name: "A | 美国-01", Status: "healthy"},
		"id-2": {ID: "id-2", Name: "A | 美国-02", Status: "cooling"},
		"id-3": {ID: "id-3", Name: "A | 美国-03", Status: "cooling"},
	}
	m := autopilotManager(nodes, []panelGroup{{
		Name: "Steward-美国-自动", Members: []string{"A | 美国-01", "A | 美国-02", "A | 美国-03"},
	}})
	need, reason := m.autoApplyNeededLocked()
	if !need || !strings.Contains(reason, "健康成员") {
		t.Fatalf("expected starvation top-up, got %v %q", need, reason)
	}
}

func TestAutopilotNeededWhenMemberVanished(t *testing.T) {
	nodes := map[string]*NodeRecord{
		"id-1": {ID: "id-1", Name: "A | 美国-01", Status: "healthy"},
		"id-2": {ID: "id-2", Name: "A | 美国-02", Status: "healthy"},
	}
	m := autopilotManager(nodes, []panelGroup{{
		Name: "Steward-美国-自动", Members: []string{"A | 美国-01", "A | 美国-02", "A | 美国-09"},
	}})
	need, reason := m.autoApplyNeededLocked()
	if !need || !strings.Contains(reason, "失效成员") {
		t.Fatalf("expected dangling top-up, got %v %q", need, reason)
	}
}

func TestAutopilotIdleWhenPoolsHealthy(t *testing.T) {
	nodes := map[string]*NodeRecord{
		"id-1": {ID: "id-1", Name: "A | 美国-01", Status: "healthy"},
		"id-2": {ID: "id-2", Name: "A | 美国-02", Status: "healthy"},
		"id-3": {ID: "id-3", Name: "A | 美国-03", Status: "healthy"},
	}
	m := autopilotManager(nodes, []panelGroup{{
		Name: "Steward-美国-自动", Members: []string{"A | 美国-01", "A | 美国-02", "A | 美国-03"},
	}})
	if need, reason := m.autoApplyNeededLocked(); need {
		t.Fatalf("expected idle pools, got %q", reason)
	}
}

func TestAutopilotIgnoresUnmanagedGroups(t *testing.T) {
	m := autopilotManager(map[string]*NodeRecord{}, []panelGroup{{Name: "美国-自动", Members: []string{"gone"}}})
	m.state.Bindings = nil
	if need, _ := m.autoApplyNeededLocked(); need {
		t.Fatal("without bindings the autopilot must stay dormant")
	}
}

func TestSameMemberSetComparesContentsAndIgnoresOrder(t *testing.T) {
	if !sameMemberSet([]string{"a", "b", "b"}, []string{"b", "a"}) {
		t.Fatal("same members in a different order should match")
	}
	if sameMemberSet([]string{"a", "b", "c"}, []string{"a", "b", "d"}) {
		t.Fatal("same-sized pools with a replaced member must drift")
	}
}

func TestAutopilotDetectsReplacementWithSamePoolSize(t *testing.T) {
	t.Setenv("GOVERNANCE_HIERARCHY", "true")
	nodes := map[string]*NodeRecord{
		"id-1": {ID: "id-1", Name: "A | 美国-01", Status: "healthy"},
		"id-2": {ID: "id-2", Name: "A | 美国-02", Status: "healthy"},
		"id-3": {ID: "id-3", Name: "A | 美国-03", Status: "healthy"},
		"id-4": {ID: "id-4", Name: "A | 美国-04", Status: "healthy"},
	}
	m := autopilotManager(nodes, []panelGroup{{
		Name: "Steward-美国-自动", Members: []string{"A | 美国-01", "A | 美国-02", "A | 美国-04"},
	}})
	m.state.Policies = []Policy{{Name: "美国-自动", Enabled: true, Members: []string{"A | 美国-01", "A | 美国-02", "A | 美国-03"}}}
	need, reason := m.autoApplyNeededLocked()
	if !need || !strings.Contains(reason, "成员集合") {
		t.Fatalf("same-sized replacement must be detected, got %v %q", need, reason)
	}
}

func TestMergePoolMembersKeepsSizeWhenCandidatesAreThin(t *testing.T) {
	nodes := map[string]*NodeRecord{
		"id-1": {ID: "id-1", Name: "A | 日本-01", Status: "healthy"},
		"id-2": {ID: "id-2", Name: "B | 日本-02", Status: "healthy"},
		"id-3": {ID: "id-3", Name: "C | 日本-03", Status: "cooling"},
	}
	m := &Manager{state: persisted{Nodes: nodes}, nodes: map[string]struct{}{"id-1": {}, "id-2": {}, "id-3": {}}}
	p := Policy{Name: "日本-自动", Enabled: true, Limit: 6, Members: []string{"A | 日本-01", "B | 日本-02"}}
	got := m.mergeMembers(p, []string{"A | 日本-01", "C | 日本-03", "gone-node", "B | 日本-02"}, map[string]bool{"A | 日本-01": true, "B | 日本-02": true, "C | 日本-03": true})
	if len(got) != 3 {
		t.Fatalf("pool must keep recommended+existing members, got %v", got)
	}
	if got[0] != "A | 日本-01" || got[1] != "B | 日本-02" {
		t.Fatalf("recommended members must come first, got %v", got)
	}
	for _, n := range got {
		if n == "gone-node" {
			t.Fatal("a member absent from the live catalogue must never be retained")
		}
	}
	// Cap: a full current pool plus extra candidates stays at 6.
	full := []string{"n1", "n2", "n3", "n4", "n5", "n6"}
	m.state.Nodes = map[string]*NodeRecord{}
	m.nodes = map[string]struct{}{}
	for _, n := range full {
		m.state.Nodes[n] = &NodeRecord{ID: n, Name: n, Status: "healthy"}
		m.nodes[n] = struct{}{}
	}
	p.Members = []string{"n1"}
	if got := m.mergeMembers(p, full, nil); len(got) != 6 {
		t.Fatalf("pool must cap at 6, got %d %v", len(got), got)
	}
}

func TestMergePoolMembersKeepsNameWhoseOldIdentityWasTombstoned(t *testing.T) {
	now := time.Now().UTC()
	nodes := map[string]*NodeRecord{
		"old": {ID: "old", Name: "美国-18", Status: "removed", RemovedAt: &now},
		"new": {ID: "new", Name: "美国-18", Status: "healthy"},
	}
	m := &Manager{state: persisted{Nodes: nodes}, nodes: map[string]struct{}{"new": {}}}
	p := Policy{Name: "美国-自动", Enabled: true, Limit: 6, Members: []string{"美国-18"}}
	got := m.mergeMembers(p, []string{"美国-18"}, map[string]bool{"美国-18": true})
	if len(got) != 1 || got[0] != "美国-18" {
		t.Fatalf("a name still offered by the panel must be kept, got %v", got)
	}
	// And a name that left the catalogue entirely is dropped.
	delete(m.state.Nodes, "new")
	m.nodes = map[string]struct{}{}
	if got := m.mergeMembers(p, []string{"美国-18"}, map[string]bool{}); len(got) != 1 {
		t.Fatalf("recommended member stays even if not in map, got %v", got)
	}
}

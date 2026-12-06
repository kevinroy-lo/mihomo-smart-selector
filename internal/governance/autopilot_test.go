package governance

import (
	"strings"
	"testing"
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

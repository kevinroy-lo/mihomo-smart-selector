package governance

import (
	"context"
	"testing"
	"time"
)

// A disabled Open-Box group must still be a recommendation source once it has
// been captured, otherwise pausing the panel group starves the curated pools.
func TestDisabledSourceGroupStillRecommendable(t *testing.T) {
	off := false
	f := &fakePanel{}
	f.groups = groupFixture("A | 美国-01", "A | 美国-02", "B | 美国-03", "B | 美国-04", "A | 美国-05")
	f.groups.Groups[0].Enabled = &off // 美国-自动 appears in the panel but is paused
	f.subs = []panelSub{{ID: "s1", Name: "subA"}, {ID: "s2", Name: "subB"}}
	now := time.Now().UTC()
	f.latency = map[string][]latencySample{}
	for _, n := range f.groups.AvailableNodes {
		f.latency[n.Name] = []latencySample{{Time: now.Add(-time.Minute).Format(time.RFC3339Nano), Delay: 200, URL: "http://www.gstatic.com/generate_204"}}
	}
	m := newTestManager(t, f)
	m.reconcile(context.Background())

	if len(m.state.Sources) == 0 {
		t.Fatal("disabled group must be remembered as a source")
	}
	found := false
	for _, p := range m.state.Policies {
		if p.SourceGroup == "美国-自动" && p.HealthyMembers > 0 {
			found = true
		}
	}
	if !found {
		t.Fatalf("paused source must still produce a policy, got %+v", m.state.Policies)
	}

	// Nodes of a disabled subscription must not consume probe budget.
	on, off2 := true, false
	m.state.Subscriptions["s2"].Enabled = &off2
	m.state.Subscriptions["s1"].Enabled = &on
	sampleable := m.sampleableNodesLocked()
	for id := range sampleable {
		if m.state.Nodes[id].SubscriptionID == "s2" {
			t.Fatal("paused subscription nodes must not be sampled")
		}
	}
}

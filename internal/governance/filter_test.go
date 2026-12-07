package governance

import (
	"os"
	"testing"
	"time"
)

// The mobile filter used to expose pool members only, which left phones with a
// handful of nodes whenever a pool thinned out. The reserve keeps the list
// useful without letting one subscription dominate it.
func TestMobileFilterReserve(t *testing.T) {
	t.Setenv("GOVERNANCE_MOBILE_RESERVE", "4")
	m := &Manager{state: persisted{
		Nodes: map[string]*NodeRecord{},
		Subscriptions: map[string]*SubRecord{
			"s1": {ID: "s1", Name: "sub1", Enabled: ptr(true)},
			"s2": {ID: "s2", Name: "sub2", Enabled: ptr(true)},
		},
	}}
	now := time.Now().UTC()
	add := func(id, name, sub string, status string, delay int) {
		m.state.Nodes[id] = &NodeRecord{ID: id, Name: name, SubscriptionID: sub,
			Status: status, DelayMS: delay, LastSuccess: ptr(now)}
	}
	// one pool member, then plenty of healthy candidates outside the pool
	add("p1", "pool-a", "s1", "healthy", 50)
	for i := 0; i < 5; i++ {
		add("a"+string(rune('0'+i)), "a-"+string(rune('0'+i)), "s1", "healthy", 100+i)
		add("b"+string(rune('0'+i)), "b-"+string(rune('0'+i)), "s2", "healthy", 200+i)
	}
	add("dead", "cooling-node", "s1", "cooling", 0)
	m.groups = []panelGroup{{Name: "Steward-美国-自动", Members: []string{"pool-a", "gone"}}}

	out := m.MobileFilter()
	if len(out.Pools["Steward-美国-自动"]) != 1 {
		t.Fatalf("pool should keep only healthy members, got %v", out.Pools)
	}
	if len(out.Reserve) != 4 {
		t.Fatalf("reserve size should honour the cap, got %d (%v)", len(out.Reserve), out.Reserve)
	}
	perSub := map[string]int{}
	for _, name := range out.Allowed {
		for id, rec := range m.state.Nodes {
			if rec.Name == name {
				perSub[rec.SubscriptionID]++
				_ = id
			}
		}
	}
	for sub, n := range perSub {
		if n > 3 { // 1 pool member + max 2 reserve per subscription
			t.Fatalf("subscription %s contributed %d names", sub, n)
		}
	}
	for _, name := range out.Allowed {
		if name == "cooling-node" {
			t.Fatal("cooling nodes must never reach the client list")
		}
	}
	_ = os.Getenv("GOVERNANCE_MOBILE_RESERVE")
}

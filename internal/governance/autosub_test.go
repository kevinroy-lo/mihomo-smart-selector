package governance

import (
	"context"
	"testing"
	"time"
)

func setAutoEnv(t *testing.T) {
	t.Helper()
	t.Setenv("GOVERNANCE_APPLY", "true")
	t.Setenv("GOVERNANCE_AUTO_DISABLE", "true")
	t.Setenv("GOVERNANCE_AUTO_DISABLE_MIN_NODES", "5")
	t.Setenv("GOVERNANCE_AUTO_DISABLE_MAX_HEALTHY_RATIO", "0.2")
	t.Setenv("GOVERNANCE_AUTO_DISABLE_MIN_EVIDENCE", "0.6")
	t.Setenv("GOVERNANCE_AUTO_DISABLE_STREAK", "3")
	t.Setenv("GOVERNANCE_AUTO_DISABLE_GRACE_HOURS", "24")
	t.Setenv("GOVERNANCE_AUTO_DISABLE_RECHECK_HOURS", "72")
}

func seedSub(m *Manager, id, name string, healthy, cooling, unknown int) {
	if m.state.Subscriptions == nil {
		m.state.Subscriptions = map[string]*SubRecord{}
	}
	if m.state.Nodes == nil {
		m.state.Nodes = map[string]*NodeRecord{}
	}
	enabled := true
	m.state.Subscriptions[id] = &SubRecord{ID: id, Name: name, Enabled: &enabled, NodeCount: healthy + cooling + unknown}
	now := time.Now().UTC()
	add := func(status string, n int) {
		for i := 0; i < n; i++ {
			key := id + "/" + status + "-" + now.Format("150405.000000000") + "-" + string(rune('a'+i))
			rec := &NodeRecord{ID: key, Name: key, SubscriptionID: id, Subscription: name, Status: status}
			switch status {
			case "healthy":
				rec.LastProbe, rec.LastSuccess = &now, &now
			case "cooling":
				rec.LastProbe = &now
			}
			m.state.Nodes[key] = rec
		}
	}
	add("healthy", healthy)
	add("cooling", cooling)
	add("unknown", unknown)
}

func TestAutoDisableQuarantinesConsistentlyDeadSubscription(t *testing.T) {
	f := &fakePanel{subs: []panelSub{{ID: "bad", Name: "dead"}, {ID: "good", Name: "ok"}}}
	m := newTestManager(t, f)
	setAutoEnv(t)
	seedSub(m, "bad", "dead", 1, 9, 0)
	seedSub(m, "good", "ok", 8, 2, 0)

	for i := 0; i < 3; i++ {
		m.autoDisableSubs(context.Background())
	}
	var badEnabled, goodEnabled *bool
	for _, s := range f.subs {
		if s.ID == "bad" {
			badEnabled = s.Enabled
		}
		if s.ID == "good" {
			goodEnabled = s.Enabled
		}
	}
	if badEnabled == nil || *badEnabled {
		t.Fatalf("dead subscription should be disabled, got %v", badEnabled)
	}
	if goodEnabled != nil && !*goodEnabled {
		t.Fatalf("healthy subscription must stay enabled, got %v", goodEnabled)
	}
	snap := m.Snapshot()
	for _, s := range snap.Subscriptions {
		if s.ID == "bad" && (!s.AutoDisabled || s.AutoReason == "") {
			t.Fatalf("snapshot should expose auto-disable reason, got %+v", s)
		}
	}
	if g := m.state.SubGuards["bad"]; g == nil || g.AutoDisabledAt == nil {
		t.Fatal("guard must persist auto-disabled timestamp")
	}
}

func TestAutoDisableRequiresEvidenceAndRespectsOperator(t *testing.T) {
	f := &fakePanel{subs: []panelSub{{ID: "quiet", Name: "quiet"}, {ID: "good", Name: "ok"}}}
	m := newTestManager(t, f)
	setAutoEnv(t)
	seedSub(m, "quiet", "quiet", 0, 0, 10) // never probed: unknown is not evidence
	seedSub(m, "good", "ok", 8, 2, 0)
	for i := 0; i < 5; i++ {
		m.autoDisableSubs(context.Background())
	}
	for _, s := range f.subs {
		if s.ID == "quiet" && s.Enabled != nil && !*s.Enabled {
			t.Fatal("unknown-only subscription must not be disabled")
		}
	}

	// Operator re-enables a quarantined source: governance backs off.
	seedSub(m, "dead2", "dead2", 0, 10, 0)
	f.subs = append(f.subs, panelSub{ID: "dead2", Name: "dead2"})
	for i := 0; i < 3; i++ {
		m.autoDisableSubs(context.Background())
	}
	on := true
	for i := range f.subs {
		if f.subs[i].ID == "dead2" {
			f.subs[i].Enabled = &on
		}
	}
	m.autoDisableSubs(context.Background())
	guard := m.state.SubGuards["dead2"]
	if guard == nil || guard.AutoDisabledAt != nil || guard.GraceUntil == nil {
		t.Fatalf("operator override must clear auto-disable and start grace, got %+v", guard)
	}
	for i := 0; i < 4; i++ {
		m.autoDisableSubs(context.Background())
		if g := m.state.SubGuards["dead2"]; g != nil && g.AutoDisabledAt != nil {
			t.Fatal("must not re-disable during grace window")
		}
	}

	// After the recheck window the source is re-opened once for evaluation.
	past := time.Now().UTC().Add(-73 * time.Hour)
	m.state.SubGuards["dead2"] = &SubGuard{AutoDisabledAt: &past, LastReason: "test"}
	for i := range f.subs {
		if f.subs[i].ID == "dead2" {
			off := false
			f.subs[i].Enabled = &off
		}
	}
	m.autoDisableSubs(context.Background())
	for _, s := range f.subs {
		if s.ID == "dead2" && (s.Enabled == nil || !*s.Enabled) {
			t.Fatal("recheck window should re-enable the subscription")
		}
	}
}

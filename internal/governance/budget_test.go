package governance

import (
	"testing"
	"time"
)

func TestTierThresholds(t *testing.T) {
	cases := map[int]string{0: tierIdle, 7: tierIdle, 8: tierNormal, 59: tierNormal, 60: tierBusy, 300: tierBusy}
	for proxied, want := range cases {
		if got := tierFor(proxied); got != want {
			t.Fatalf("proxied %d: got %s want %s", proxied, got, want)
		}
	}
}

func TestIdleTierCutsBudgetButBusyDoesNotRaiseIt(t *testing.T) {
	if got := budgetForTier(tierIdle, 30); got != 18 {
		t.Fatalf("idle budget = %d want 18", got)
	}
	if got := budgetForTier(tierBusy, 30); got != 30 {
		t.Fatalf("busy budget = %d want 30", got)
	}
	if got := budgetForTier(tierIdle, 12); got != 12 {
		t.Fatalf("idle budget must never exceed the configured value, got %d", got)
	}
}

func TestEffectiveBudgetHonoursBoost(t *testing.T) {
	m := &Manager{settings: Settings{RequestsPerMinute: 30}}
	m.demand = demandState{Tier: tierIdle}
	budget, boosted := m.effectiveBudgetLocked(time.Now().UTC())
	if budget != 18 || boosted {
		t.Fatalf("idle: %d %v", budget, boosted)
	}
	m.demand.BoostUntil = time.Now().UTC().Add(time.Minute)
	budget, boosted = m.effectiveBudgetLocked(time.Now().UTC())
	if !boosted || budget != 24 {
		t.Fatalf("boosted: %d %v", budget, boosted)
	}
}

func TestUrgencyPrefersOverduePoolMember(t *testing.T) {
	now := time.Now().UTC()
	old := now.Add(-5 * time.Minute)
	pool := &NodeRecord{Name: "pool", Status: "healthy", LastProbe: &old, LastSuccess: &old, Successes: 10, Failures: 1}
	cooling := &NodeRecord{Name: "cooling", Status: "cooling", LastProbe: &old, Successes: 1, Failures: 3}
	healthy := &NodeRecord{Name: "healthy", Status: "healthy", LastProbe: &old, LastSuccess: &old, Successes: 20, Failures: 0}
	scorePool := urgencyScore(pool, 5*time.Minute, true, now)
	scoreCooling := urgencyScore(cooling, 5*time.Minute, false, now)
	scoreHealthy := urgencyScore(healthy, 5*time.Minute, false, now)
	if scorePool <= scoreCooling {
		t.Fatalf("overdue pool member must outrank a cooling node: %.1f vs %.1f", scorePool, scoreCooling)
	}
	if scoreCooling <= scoreHealthy {
		t.Fatalf("cooling node must outrank a proven healthy one: %.1f vs %.1f", scoreCooling, scoreHealthy)
	}
}

func TestCandidateLimitShrinksForFullPool(t *testing.T) {
	full := &Manager{}
	full.groups = []panelGroup{{Name: "Steward-美国-自动", Members: []string{"a", "b", "c", "d", "e", "f"}}}
	full.state.Nodes = map[string]*NodeRecord{}
	for _, name := range []string{"a", "b", "c", "d", "e", "f"} {
		full.state.Nodes["id-"+name] = &NodeRecord{Name: name, Status: "healthy"}
	}
	if got := full.candidateLimitForLocked("美国-自动", 6); got != 4 {
		t.Fatalf("full pool limit = %d want 4", got)
	}
	starved := &Manager{}
	starved.groups = []panelGroup{{Name: "Steward-日本-自动", Members: []string{"x"}}}
	starved.state.Nodes = map[string]*NodeRecord{"id-x": {Name: "x", Status: "cooling"}}
	if got := starved.candidateLimitForLocked("日本-自动", 6); got != 9 {
		t.Fatalf("starved pool limit = %d want 9", got)
	}
}

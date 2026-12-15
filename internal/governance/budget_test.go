package governance

import (
	"context"
	"errors"
	"net/http"
	"net/url"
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

func TestServiceProbeRotationUsesOneTargetAndSharedBudget(t *testing.T) {
	m := &Manager{settings: Settings{RequestsPerMinute: 24, ServiceProbeIntervalSeconds: 900}}
	rec := &NodeRecord{ID: "id", Region: "香港", Services: map[string]ServiceEvidence{}}
	m.poolMembers = map[string]bool{"id": true}
	m.settings.ServiceProbes = []ServiceProbe{
		{Name: "youtube", URL: "https://www.gstatic.com/generate_204", ExpectedStatus: 204, Pools: []string{"香港"}},
		{Name: "spotify", URL: "https://open.spotify.com/", ExpectedStatus: 200, Pools: []string{"香港"}},
	}
	probe, ok := m.nextServiceProbeLocked(rec, time.Now().UTC())
	if !ok || probe.Name != "youtube" {
		t.Fatalf("first due service = %+v, ok=%v", probe, ok)
	}
	want := m.settings.RequestsPerMinute / 3
	for i := 0; i < want; i++ {
		if !m.takeServiceBudgetLocked(time.Now().UTC()) {
			t.Fatalf("service slot %d/%d should be available", i+1, want)
		}
	}
	if m.takeServiceBudgetLocked(time.Now().UTC()) {
		t.Fatalf("service budget must be capped at %d per minute", want)
	}
	if len(m.budget) != want || len(m.serviceBudget) != want {
		t.Fatalf("service probes must consume shared slots: budget=%d service=%d want=%d", len(m.budget), len(m.serviceBudget), want)
	}
}

func TestServiceProbeInconclusiveFailuresAreNotNodeFailures(t *testing.T) {
	cases := []error{
		&panelHTTPError{Path: "/delay", Status: 403},
		&panelHTTPError{Path: "/delay", Status: 429},
		&panelHTTPError{Path: "/delay", Status: 503, Detail: `{"error":"unexpected status 403"}`},
		errors.New("remote error: tls: unexpected EOF"),
		context.DeadlineExceeded,
		&url.Error{Op: "Get", URL: "http://panel/delay", Err: context.DeadlineExceeded},
	}
	for _, err := range cases {
		if !serviceProbeInconclusive(err, 0) {
			t.Fatalf("expected inconclusive service result for %v", err)
		}
	}
	if serviceProbeInconclusive(&panelHTTPError{Path: "/delay", Status: 503, Detail: "unexpected status 200"}, 0) {
		t.Fatal("unexpected 200 must remain a real service mismatch")
	}
	if !serviceProbeInconclusive(&panelHTTPError{Path: "/delay", Status: 503, Detail: "unexpected status 200"}, http.StatusNoContent) {
		t.Fatal("a single generate_204 mismatch must remain inconclusive")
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

func TestServiceProbeAppliesFromPoolMembershipWhenRegionIsEmpty(t *testing.T) {
	m := &Manager{groups: []panelGroup{
		{Name: "Steward-美国-自动", Members: []string{"美国-18"}},
		{Name: "Steward-新加坡-自动", Members: []string{"新加坡-06"}},
	}}
	rec := &NodeRecord{ID: "id", Name: "美国-18", Region: ""}
	tags := m.poolTagsLocked(rec)
	if !serviceProbeApplies(ServiceProbe{Name: "chatgpt", Pools: []string{"美国"}}, rec, tags) {
		t.Fatalf("probe must apply via pool membership, tags=%v", tags)
	}
	if serviceProbeApplies(ServiceProbe{Name: "gemini", Pools: []string{"日本"}}, rec, tags) {
		t.Fatal("a probe for another region must not apply")
	}
	sg := &NodeRecord{ID: "id2", Name: "新加坡-06", Region: ""}
	if !serviceProbeApplies(ServiceProbe{Name: "spotify", Pools: []string{"新加坡"}}, sg, m.poolTagsLocked(sg)) {
		t.Fatal("singapore member must match its own pool")
	}
}

package governance

import "testing"

func TestPoolIntervalAdaptsToHealth(t *testing.T) {
	cases := []struct {
		name     string
		healthy  int
		members  int
		expected string
	}{
		{"healthy full pool", 6, 6, "120s"},
		{"half pool", 3, 5, "90s"},
		{"starving pool", 1, 5, "60s"},
		{"small healthy pool", 3, 3, "90s"},
		{"empty pool", 0, 0, "120s"},
	}
	for _, tc := range cases {
		p := Policy{Members: make([]string, tc.members), HealthyMembers: tc.healthy}
		if got := poolInterval(p); got != tc.expected {
			t.Fatalf("%s: got %s want %s", tc.name, got, tc.expected)
		}
	}
}

func TestThresholdsScaleWithSourceSize(t *testing.T) {
	cfg := autoSubConfig{MaxHealthy: 0.50, MinEvidence: 0.60, Streak: 3}
	large := thresholdsFor(282, cfg)
	if large.MaxHealthy != 0.35 || large.Streak != 4 {
		t.Fatalf("large source thresholds = %+v", large)
	}
	medium := thresholdsFor(66, cfg)
	if medium.MaxHealthy != 0.50 || medium.Streak != 3 {
		t.Fatalf("medium source thresholds = %+v", medium)
	}
	small := thresholdsFor(21, cfg)
	if small.MaxHealthy != 0.45 || small.Streak != 3 {
		t.Fatalf("small source thresholds = %+v", small)
	}
}

func TestLargeSourceSurvivesRatioThatKillsSmallOne(t *testing.T) {
	cfg := autoSubConfig{MaxHealthy: 0.50, MinEvidence: 0.60, Streak: 3}
	ratio := 0.40
	if ratio <= thresholdsFor(282, cfg).MaxHealthy {
		t.Fatal("a 282-node source at 40% must not be disabled")
	}
	if ratio > thresholdsFor(21, cfg).MaxHealthy {
		t.Fatal("a 21-node source at 40% should be marked bad")
	}
}

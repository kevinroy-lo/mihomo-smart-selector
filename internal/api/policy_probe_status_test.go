package api

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestPolicyProbeStatusSanitizedAndFresh(t *testing.T) {
	root := t.TempDir()
	t.Setenv("STEWARD_FEED_DIR", root)
	path := filepath.Join(root, "policy-probe-status.json")
	now := time.Now().Unix()
	for _, test := range []struct {
		name, raw string
		ok        bool
	}{
		{"unknown", "{}", false},
		{"fresh", fmt.Sprintf(`{"at":%d,"policies":{"X":{"candidates":4,"base_healthy":4,"passed":1,"failed":1,"unmeasured":2}},"password":"must-not-leak"}`, now), true},
		{"stale", fmt.Sprintf(`{"at":%d,"policies":{}}`, now-700), false},
		{"negative", fmt.Sprintf(`{"at":%d,"policies":{"X":{"candidates":-1}}}`, now), false},
		{"contradictory", fmt.Sprintf(`{"at":%d,"policies":{"X":{"candidates":1,"passed":2}}}`, now), false},
	} {
		t.Run(test.name, func(t *testing.T) {
			if err := os.WriteFile(path, []byte(test.raw), 0600); err != nil {
				t.Fatal(err)
			}
			got := readPolicyProbeStatus()
			if (got != nil) != test.ok {
				t.Fatalf("got %#v", got)
			}
			b, _ := json.Marshal(got)
			if strings.Contains(string(b), "must-not-leak") {
				t.Fatal("leaked unknown fields")
			}
		})
	}
}

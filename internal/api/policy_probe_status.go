package api

import (
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"time"
)

// Only aggregate evidence is exposed; raw node configs and target URLs never
// cross this boundary. Missing/old evidence is unknown, not a failed probe.
type policyProbeCounts struct {
	Candidates  int `json:"candidates"`
	BaseHealthy int `json:"base_healthy"`
	Unmeasured  int `json:"unmeasured"`
	Passed      int `json:"passed"`
	Failed      int `json:"failed"`
	Stale       int `json:"stale"`
	Pending     int `json:"pending"`
}
type policyProbeStatus struct {
	At       int64                        `json:"at"`
	Policies map[string]policyProbeCounts `json:"policies"`
}

func readPolicyProbeStatus() *policyProbeStatus {
	f, err := os.Open(filepath.Join(os.Getenv("STEWARD_FEED_DIR"), "policy-probe-status.json"))
	if err != nil {
		return nil
	}
	defer f.Close()
	var status policyProbeStatus
	dec := json.NewDecoder(io.LimitReader(f, 65537))
	if dec.Decode(&status) != nil || dec.Decode(&struct{}{}) != io.EOF {
		return nil
	}
	now := time.Now().Unix()
	if status.At <= 0 || status.At > now+60 || now-status.At > 600 || len(status.Policies) > 16 {
		return nil
	}
	for id, c := range status.Policies {
		if !policyIDPattern.MatchString(id) {
			return nil
		}
		for _, n := range []int{c.Candidates, c.BaseHealthy, c.Unmeasured, c.Passed, c.Failed, c.Stale, c.Pending} {
			if n < 0 || n > 100000 {
				return nil
			}
		}
		if c.BaseHealthy > c.Candidates || c.Passed+c.Failed+c.Unmeasured+c.Stale+c.Pending > c.Candidates {
			return nil
		}
	}
	return &status
}

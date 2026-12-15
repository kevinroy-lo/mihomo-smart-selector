package governance

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"
)

// A local HTTP transport simulates a panel that may persist a PUT before its
// reload fails. The baseline overlay uses exactly these requests and checks.
type refillPanel struct {
	*fakePanel
	proxies        map[string]any
	offline        bool
	failPath       string
	refuseReadback bool
	puts           []string
}

const regionName = "Steward-美国-自动"

func fixtureRefill(t *testing.T) (*Manager, *refillPanel) {
	t.Helper()
	for _, k := range []string{"GOVERNANCE_APPLY", "GOVERNANCE_AUTO_APPLY", "GOVERNANCE_HIERARCHY"} {
		t.Setenv(k, "true")
	}
	t.Setenv("GOVERNANCE_SHARE_TOKEN", "")
	f := &refillPanel{fakePanel: &fakePanel{}, proxies: map[string]any{}}
	f.groups = groupFixture("A", "B", "C", "D")
	f.groups.Groups = append(f.groups.Groups,
		panelGroup{ID: "steward-g1", Name: regionName, Type: "urltest", Mode: "static", Enabled: ptr(true), Members: []string{"D", "C", "B", "A"}, Interval: "120s", TestURL: "http://www.gstatic.com/generate_204"},
		panelGroup{ID: "steward-ai-general", Name: aiPool, Type: "selector", Mode: "static", Members: []string{regionName}, Enabled: ptr(true)},
		panelGroup{ID: "steward-all-auto", Name: allPool, Type: "urltest", Mode: "static", Members: []string{"A", "B", "C", "D"}, Interval: "600s", TestURL: "http://www.gstatic.com/generate_204", Enabled: ptr(true)})
	f.profile = map[string]any{"routing": map[string]any{"policies": []any{map[string]any{"name": "ChatGPT", "default": regionName, "keep": "user"}, map[string]any{"name": "unmanaged", "default": "DIRECT"}}}}
	m := newTestManager(t, f.fakePanel)
	h := f.handler(t)
	m.client.http.Transport = panelTransport{http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		path := r.URL.Path
		if path == "/api/controller/proxies" {
			if f.offline {
				http.Error(w, "down", 503)
				return
			}
			_ = json.NewEncoder(w).Encode(map[string]any{"proxies": f.proxies})
			return
		}
		if r.Method == http.MethodPut {
			f.puts = append(f.puts, filepath.Base(path))
			old := f.groups.Groups
			rec := httptest.NewRecorder()
			h(rec, r)
			if f.refuseReadback && strings.HasSuffix(path, "/groups") {
				f.groups.Groups = old
			}
			if f.failPath == filepath.Base(path) {
				f.failPath = ""
				_, _ = w.Write([]byte(`{"applied":{"ok":false,"message":"test failure"}}`))
				return
			}
			w.WriteHeader(rec.Code)
			_, _ = w.Write(rec.Body.Bytes())
			return
		}
		if r.Method == http.MethodGet && path == "/api/openbox/groups" {
			// Model omitted empty fields, panel defaults, and opaque metadata.
			b, _ := json.Marshal(f.groups)
			var payload map[string]any
			_ = json.Unmarshal(b, &payload)
			for _, v := range payload["groups"].([]any) {
				g := v.(map[string]any)
				if g["type"] == "urltest" {
					g["tolerance"] = 50
				}
				if g["name"] == allPool {
					g["tolerance"] = 100
					g["expectedStatus"] = ""
				}
				g["opaque"] = "preserve"
				delete(g, "subscriptionIds")
			}
			_ = json.NewEncoder(w).Encode(payload)
			return
		}
		h(w, r)
	})}
	m.groups = slices.Clone(f.groups.Groups)
	m.settings.Enabled = true
	m.connected = true
	m.updatedAt = ptr(time.Now().UTC())
	m.nodes = map[string]struct{}{}
	m.state.Bindings = map[string]string{"ChatGPT": regionName}
	m.state.Sources = []PolicySource{{ID: "g1", Name: "美国-自动", Keywords: []string{"us", "美国"}}}
	m.state.Policies = []Policy{{ID: "g1", Name: "美国-自动", SourceGroup: "美国-自动", Region: "us", Enabled: true, Limit: 4, HealthyMembers: 4, ProviderCount: 2, Members: []string{"A", "B", "C", "D"}}}
	m.shareNames = map[string]bool{}
	for i, n := range []string{"A", "B", "C", "D", "E", "F"} {
		id := []string{"s1", "s2"}[i%2]
		m.state.Subscriptions[id] = &SubRecord{ID: id, Enabled: ptr(true)}
		m.state.Nodes[n] = &NodeRecord{ID: n, Name: n, SubscriptionID: id, Region: "美国", Status: "healthy", LastSuccess: ptr(time.Now().UTC()), DelayMS: 10 + i}
		m.nodes[n] = struct{}{}
		m.shareNames[n] = true
		f.proxies[n] = map[string]any{"alive": true, "type": "Test", "history": []any{map[string]any{"delay": 10 + i, "time": time.Now().UTC()}}}
	}
	return m, f
}
func (f *refillPanel) expect(t *testing.T, want ...string) {
	t.Helper()
	t.Logf("PUT_COUNTS %s got=%v want=%v", t.Name(), f.puts, want)
	if !slices.Equal(f.puts, want) {
		t.Errorf("PUT got=%v want=%v", f.puts, want)
	}
}
func (f *refillPanel) rule() map[string]any {
	return f.profile["routing"].(map[string]any)["policies"].([]any)[0].(map[string]any)
}
func TestRefillNoopOnStaleTrigger(t *testing.T) {
	m, f := fixtureRefill(t)
	m.groups[1].Members = []string{"gone"}
	m.autopilot(context.Background())
	f.expect(t)
	checkWriteEvents(t, m, "核对一致，未写入面板")
	if !slices.Equal(f.groups.Groups[1].Members, []string{"D", "C", "B", "A"}) {
		t.Error("automatic reorder")
	}
	if paths, _ := filepath.Glob(filepath.Join(m.stateDir, "apply-groups-*.json")); len(paths) > 0 {
		t.Error("snapshot on no-op")
	}
	if time.Until(m.nextAutoApply) < 14*time.Minute {
		t.Error("audit throttle missing on no-op")
	}
}
func TestRefillManualOrder(t *testing.T) {
	m, f := fixtureRefill(t)
	res, e := m.Apply(context.Background(), ApplyRequest{Confirm: true, Bindings: m.state.Bindings})
	if e != nil || !res.Verified || !slices.Equal(f.groups.Groups[1].Members, []string{"A", "B", "C", "D"}) {
		t.Fatalf("manual apply: %v", e)
	}
	f.expect(t, "groups")
}
func TestRefillRealChange(t *testing.T) {
	m, f := fixtureRefill(t)
	m.state.Policies[0].Members = []string{"A", "B", "C", "E"}
	m.autopilot(context.Background())
	f.expect(t, "groups")
	checkWriteEvents(t, m, "仅写入分组")
	if !sameMemberSet(f.groups.Groups[1].Members, []string{"A", "B", "C", "E"}) || f.groups.Groups[3].Interval != "600s" {
		t.Error("real replacement/global interval lost")
	}
	if f.putGroups != nil {
		for _, o := range f.putGroups["groups"].([]any) {
			if o.(map[string]any)["opaque"] != "preserve" {
				t.Error("metadata lost")
			}
		}
	}
}
func TestRefillProfileOnly(t *testing.T) {
	m, f := fixtureRefill(t)
	f.rule()["default"] = "DIRECT"
	m.autopilot(context.Background())
	f.expect(t, "profile")
	checkWriteEvents(t, m, "仅写入策略")
	if f.rule()["default"] != regionName || f.rule()["keep"] != "user" {
		t.Error("binding drift")
	}
}
func TestRefillParameterOnly(t *testing.T) {
	m, f := fixtureRefill(t)
	f.groups.Groups[1].Interval = "60s"
	m.autopilot(context.Background())
	f.expect(t, "groups")
	if f.groups.Groups[1].Interval != "120s" || f.groups.Groups[1].Members[0] != "D" {
		t.Error("must preserve current ordering while fixing interval")
	}
}
func TestRefillHealth(t *testing.T) {
	for _, bad := range []string{"offline", "hidden", "absent", "failed", "expired", "unknown", "cooling", "missing-share", "stale", "blocked", "disabled", "manual", "removed", "required"} {
		t.Run(bad, func(t *testing.T) {
			m, f := fixtureRefill(t)
			m.groups[1].Members = []string{"gone"}
			p := f.proxies["D"].(map[string]any)
			n := m.state.Nodes["D"]
			switch bad {
			case "offline":
				p["alive"] = false
			case "hidden":
				p["hidden"] = true
			case "absent":
				delete(f.proxies, "D")
			case "failed":
				p["history"] = []any{map[string]any{"time": time.Now(), "delay": 0}}
			case "expired":
				p["history"] = []any{map[string]any{"time": time.Now().Add(-time.Hour), "delay": 12}}
			case "unknown":
				delete(p, "alive")
			case "cooling":
				n.Status = "cooling"
			case "missing-share":
				delete(m.shareNames, "D")
			case "stale":
				n.LastSuccess = ptr(time.Now().Add(-time.Hour))
			case "blocked":
				n.SubscriptionID = "s3"
				m.state.BlockedSubs = map[string]string{"s3": "blocked"}
			case "disabled":
				n.SubscriptionID = "s3"
				m.state.Subscriptions["s3"] = &SubRecord{Enabled: ptr(false)}
			case "manual":
				n.Manual = true
			case "removed":
				n.RemovedAt = ptr(time.Now())
			case "required":
				m.settings.RequiredServices = map[string][]string{"美国-自动": {"web"}}
				for _, r := range m.state.Nodes {
					if r != n {
						r.Services = map[string]ServiceEvidence{"web": {LastSuccess: ptr(time.Now())}}
					}
				}
			}
			m.autopilot(context.Background())
			got := f.groups.Groups[1].Members
			if slices.Contains(got, "D") || !sameMemberSet(got, []string{"A", "B", "C", "E"}) {
				t.Errorf("bad refill %v", got)
			}
			f.expect(t, "groups")
		})
	}
}
func TestRefillThinPool(t *testing.T) {
	m, f := fixtureRefill(t)
	for _, n := range []string{"C", "D", "E", "F"} {
		f.proxies[n].(map[string]any)["alive"] = false
	}
	m.autopilot(context.Background())
	f.expect(t, "groups")
	if !sameMemberSet(f.groups.Groups[1].Members, []string{"A", "B"}) || !sameMemberSet(f.groups.Groups[3].Members, []string{"A", "B"}) {
		t.Error("padding with dead nodes")
	}
}
func TestRefillUnavailable(t *testing.T) {
	for _, mode := range []string{"offline", "empty", "no-healthy", "missing-share", "paused", "cooldown"} {
		t.Run(mode, func(t *testing.T) {
			m, f := fixtureRefill(t)
			m.groups[1].Members = []string{"gone"}
			switch mode {
			case "offline":
				f.offline = true
			case "empty":
				f.proxies = nil
			case "no-healthy":
				for _, entry := range f.proxies {
					entry.(map[string]any)["alive"] = false
				}
			case "missing-share":
				t.Setenv("GOVERNANCE_SHARE_TOKEN", "test")
				m.shareNames = nil
			case "paused":
				m.settings.Enabled = false
			case "cooldown":
				m.nextAutoApply = time.Now().Add(time.Hour)
			}
			m.autopilot(context.Background())
			f.expect(t)
		})
	}
}
func TestRefillRetry(t *testing.T) {
	for _, path := range []string{"groups", "profile"} {
		t.Run(path, func(t *testing.T) {
			m, f := fixtureRefill(t)
			f.failPath = path
			if path == "groups" {
				m.state.Policies[0].Members = []string{"E", "B", "C", "D"}
			} else {
				f.rule()["default"] = "DIRECT"
			}
			m.autopilot(context.Background())
			f.expect(t, path)
			if time.Until(m.nextAutoApply) < 59*time.Minute {
				t.Error("failure cooldown missing")
			}
			m.groups = slices.Clone(f.groups.Groups)
			m.autopilot(context.Background())
			f.expect(t, path)
			m.nextAutoApply = time.Time{}
			m.autopilot(context.Background())
			f.expect(t, path, path)
			if time.Until(m.nextAutoApply) > 16*time.Minute {
				t.Error("success cooldown")
			}
			m.nextAutoApply = time.Time{}
			m.autopilot(context.Background())
			f.expect(t, path, path)
		})
	}
}
func TestRefillReadback(t *testing.T) {
	m, f := fixtureRefill(t)
	f.refuseReadback = true
	r, e := m.Apply(context.Background(), ApplyRequest{Confirm: true})
	if e == nil || r.Verified {
		t.Fatal("stale readback accepted")
	}
}

func TestRefillSafetyPreflight(t *testing.T) {
	for _, mode := range []string{"binding-missing", "catalog-stale", "catalog-offline", "group-paused", "group-fallback", "future-probe"} {
		t.Run(mode, func(t *testing.T) {
			m, f := fixtureRefill(t)
			switch mode {
			case "binding-missing":
				m.state.Policies[0].Members = []string{"E", "B", "C", "D"}
				m.state.Bindings["missing"] = regionName
			case "catalog-stale":
				m.updatedAt = ptr(time.Now().Add(-time.Hour))
			case "catalog-offline":
				m.connected = false
			case "group-paused":
				f.groups.Groups[1].Enabled = ptr(false)
			case "group-fallback":
				f.groups.Groups[1].Type = "fallback"
			case "future-probe":
				for _, p := range f.proxies {
					p.(map[string]any)["history"] = []any{map[string]any{"time": time.Now().Add(time.Hour), "delay": 20}}
				}
			}
			m.autopilot(context.Background())
			f.expect(t)
		})
	}
}
func TestRefillRetrySurvivesRestart(t *testing.T) {
	m, f := fixtureRefill(t)
	f.failPath = "groups"
	m.state.Policies[0].Members = []string{"E", "B", "C", "D"}
	m.autopilot(context.Background())
	f.expect(t, "groups")
	restarted, err := NewFromEnv()
	if err != nil {
		t.Fatal(err)
	}
	restarted.client.http.Transport = m.client.http.Transport
	restarted.connected = true
	restarted.updatedAt = ptr(time.Now())
	restarted.nodes = m.nodes
	restarted.shareNames = m.shareNames
	restarted.groups = slices.Clone(f.groups.Groups)
	restarted.autopilot(context.Background())
	f.expect(t, "groups")
	if time.Until(restarted.nextAutoApply) < 59*time.Minute {
		t.Error("restart lost failure cooldown")
	}
	restarted.nextAutoApply = time.Time{}
	restarted.autopilot(context.Background())
	f.expect(t, "groups", "groups")
	restarted.nextAutoApply = time.Time{}
	restarted.autopilot(context.Background())
	f.expect(t, "groups", "groups")
}

func checkWriteEvents(t *testing.T, m *Manager, want string) {
	t.Helper()
	counts := map[string]int{}
	for _, e := range m.state.Events {
		if e.Kind == "apply" || e.Kind == "autopilot" {
			counts[e.Kind]++
			if !strings.Contains(e.Message, want) {
				t.Errorf("%s expected %s, got %s", e.Kind, want, e.Message)
			}
		}
	}
	if counts["apply"] != 1 || counts["autopilot"] != 1 {
		t.Fatalf("unexpected event counts %v", counts)
	}
}
func TestWriteBothAudit(t *testing.T) {
	m, f := fixtureRefill(t)
	f.groups.Groups[1].Interval = "60s"
	f.rule()["default"] = "DIRECT"
	m.autopilot(context.Background())
	f.expect(t, "groups", "profile")
	checkWriteEvents(t, m, "已写入分组和策略")
}

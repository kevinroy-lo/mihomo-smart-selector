package governance

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

type fakePanel struct {
	mu         sync.Mutex
	groups     groupResponse
	subs       []panelSub
	latency    map[string][]latencySample
	delayErr   map[string]bool
	delayOK    map[string]int
	loginFail  bool
	profile    map[string]any
	putGroups  map[string]any
	putProfile map[string]any
	delays     atomic.Int32
	logins     atomic.Int32
}

func (f *fakePanel) handler(t *testing.T) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/api/auth/login" {
			f.logins.Add(1)
			if r.Header.Get("Origin") == "" || r.Header.Get("Referer") == "" {
				t.Error("Open-Box login requires same-origin headers")
				http.Error(w, "cross origin", http.StatusForbidden)
				return
			}
			if f.loginFail {
				http.Error(w, "bad", http.StatusUnauthorized)
				return
			}
			http.SetCookie(w, &http.Cookie{Name: "ob", Value: "1", Path: "/"})
			_, _ = w.Write([]byte(`{"authenticated":true}`))
			return
		}
		if _, err := r.Cookie("ob"); err != nil {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		f.mu.Lock()
		defer f.mu.Unlock()
		switch {
		case strings.HasPrefix(r.URL.Path, "/api/openbox/subscriptions/") && r.Method == http.MethodPut:
			id := strings.TrimPrefix(r.URL.Path, "/api/openbox/subscriptions/")
			var body struct {
				Enabled *bool `json:"enabled"`
			}
			_ = json.NewDecoder(r.Body).Decode(&body)
			for i := range f.subs {
				if f.subs[i].ID == id && body.Enabled != nil {
					f.subs[i].Enabled = body.Enabled
				}
			}
			_, _ = w.Write([]byte(`{"changed":true}`))
		case r.URL.Path == "/api/openbox/groups" && r.Method == http.MethodPut:
			var body map[string]any
			_ = json.NewDecoder(r.Body).Decode(&body)
			f.putGroups = body
			if gs, ok := body["groups"].([]any); ok {
				f.groups.Groups = nil
				for _, item := range gs {
					raw, _ := json.Marshal(item)
					var g panelGroup
					_ = json.Unmarshal(raw, &g)
					f.groups.Groups = append(f.groups.Groups, g)
				}
			}
			_, _ = w.Write([]byte(`{"applied":{"ok":true,"changed":1}}`))
		case r.URL.Path == "/api/openbox/profile" && r.Method == http.MethodPut:
			var body map[string]any
			_ = json.NewDecoder(r.Body).Decode(&body)
			f.putProfile = body
			f.profile = body
			_, _ = w.Write([]byte(`{"applied":{"ok":true,"changed":1}}`))
		case r.URL.Path == "/api/openbox/profile":
			_ = json.NewEncoder(w).Encode(map[string]any{"profile": f.profile})
		case r.URL.Path == "/api/openbox/groups":
			if f.putGroups != nil {
				raw, _ := json.Marshal(f.groups)
				var out map[string]any
				_ = json.Unmarshal(raw, &out)
				out["groups"] = f.putGroups["groups"]
				_ = json.NewEncoder(w).Encode(out)
			} else {
				_ = json.NewEncoder(w).Encode(f.groups)
			}
		case r.URL.Path == "/api/openbox/subscriptions":
			_ = json.NewEncoder(w).Encode(map[string]any{"subscriptions": f.subs})
		case r.URL.Path == "/api/openbox/latency-history":
			_ = json.NewEncoder(w).Encode(map[string]any{"history": f.latency})
		case r.URL.Path == "/api/controller/proxies":
			proxies := map[string]any{}
			for _, n := range f.groups.AvailableNodes {
				h := f.latency[n.Name]
				alive := len(h) > 0 && h[len(h)-1].Delay > 0
				proxies[n.Name] = map[string]any{"alive": alive, "history": h}
			}
			_ = json.NewEncoder(w).Encode(map[string]any{"proxies": proxies})
		case r.URL.Path == "/api/controller/openbox/probes":
			_ = json.NewEncoder(w).Encode(probeStats{Background: 2, Running: 1, Limit: 4})
		case strings.HasPrefix(r.URL.Path, "/api/openbox/node-info/"):
			name := strings.TrimPrefix(r.URL.Path, "/api/openbox/node-info/")
			_ = json.NewEncoder(w).Encode(nodeInfo{Addresses: map[string][]string{"v4": {"203.0.113.9"}}, Port: 443, Protocol: []string{"vless"}})
			_ = name
		case strings.Contains(r.URL.Path, "/delay"):
			f.delays.Add(1)
			name := strings.Split(r.URL.Path, "/")[4]
			if f.delayErr[name] {
				http.Error(w, "timeout", http.StatusGatewayTimeout)
				return
			}
			d := f.delayOK[name]
			if d == 0 {
				d = 120
			}
			_ = json.NewEncoder(w).Encode(map[string]int{"delay": d})
		default:
			http.NotFound(w, r)
		}
	}
}

// Exercise the HTTP client and the fake handler without opening any sockets.
type panelTransport struct{ http.Handler }

func (p panelTransport) RoundTrip(req *http.Request) (*http.Response, error) {
	if req.Body != nil {
		defer req.Body.Close()
	}
	if err := req.Context().Err(); err != nil {
		return nil, err
	}
	rec := httptest.NewRecorder()
	p.ServeHTTP(rec, req)
	return rec.Result(), nil
}

func newTestManager(t *testing.T, f *fakePanel) *Manager {
	t.Helper()
	dir := t.TempDir()
	pw := filepath.Join(dir, "pw")
	if err := os.WriteFile(pw, []byte("secret\n"), 0600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("OPENBOX_BASE_URL", "http://panel.invalid")
	t.Setenv("OPENBOX_PASSWORD_FILE", pw)
	t.Setenv("GOVERNANCE_DATA_DIR", filepath.Join(dir, "state"))
	m, err := NewFromEnv()
	if err != nil {
		t.Fatal(err)
	}
	if m == nil {
		t.Fatal("manager disabled despite configuration")
	}
	m.client.http.Transport = panelTransport{f.handler(t)}
	t.Cleanup(func() { _ = m.Close() })
	return m
}

func groupFixture(names ...string) groupResponse {
	nodes := make([]panelNode, 0, len(names))
	for i, name := range names {
		nodes = append(nodes, panelNode{Name: name, Region: "美国", Subscription: "subA", SubscriptionID: []string{"s1", "s2"}[i%2]})
	}
	return groupResponse{
		Groups:         []panelGroup{{ID: "g1", Name: "美国-自动", Type: "urltest", Keywords: []string{"美国"}}},
		AvailableNodes: nodes,
		Subscriptions:  []SubRecord{{ID: "s1", Name: "subA"}, {ID: "s2", Name: "subB"}},
	}
}

func TestReconcileUsesFreshKernelEvidenceAndReconcilesAddRemove(t *testing.T) {
	f := &fakePanel{groups: groupFixture("A | 美国-01", "A | 美国-02", "B | 美国-03")}
	f.subs = []panelSub{{ID: "s1", Name: "subA", NodeCount: 2}, {ID: "s2", Name: "subB", NodeCount: 1}}
	now := time.Now().UTC()
	f.latency = map[string][]latencySample{
		"A | 美国-01": {{Time: now.Add(-2 * time.Minute).Format(time.RFC3339Nano), Delay: 180, URL: "http://www.gstatic.com/generate_204"}},
		"A | 美国-02": {{Time: now.Add(-40 * time.Minute).Format(time.RFC3339Nano), Delay: 90, URL: "http://www.gstatic.com/generate_204"}},
	}
	m := newTestManager(t, f)
	m.reconcile(context.Background())
	snap := m.Snapshot()
	if snap.Summary.Nodes != 3 || snap.Summary.Healthy != 1 || snap.Summary.Unknown != 2 {
		t.Fatalf("unexpected summary: %+v", snap.Summary)
	}
	if f.delays.Load() != 0 {
		t.Fatalf("reconcile must not probe, got %d delay calls", f.delays.Load())
	}
	if snap.Mode != "observe" || snap.Capabilities.ProductionWrite {
		t.Fatal("observe mode must not claim production writes")
	}

	f.mu.Lock()
	f.groups = groupFixture("A | 美国-01", "A | 美国-02")
	f.mu.Unlock()
	m.reconcile(context.Background())
	snap = m.Snapshot()
	if snap.Summary.Removed != 1 || snap.Summary.Nodes != 3 {
		t.Fatalf("removed node must stay visible: %+v", snap.Summary)
	}
}

func TestSuddenCatalogCollapseRequiresConfirmation(t *testing.T) {
	many := make([]string, 20)
	for i := range many {
		many[i] = "N | 美国-" + string(rune('A'+i))
	}
	f := &fakePanel{groups: groupFixture(many...)}
	m := newTestManager(t, f)
	m.reconcile(context.Background())
	if got := m.Snapshot().Summary.Nodes; got != 20 {
		t.Fatalf("setup nodes=%d", got)
	}
	f.mu.Lock()
	f.groups = groupFixture("N | 美国-A")
	f.mu.Unlock()
	old := lowConfirmGap
	lowConfirmGap = 0
	defer func() { lowConfirmGap = old }()
	m.reconcile(context.Background())
	snap := m.Snapshot()
	if snap.Summary.Removed != 0 {
		t.Fatalf("single low snapshot must not tombstone: %+v", snap.Summary)
	}
	if !strings.Contains(snap.LastError, "骤降") {
		t.Fatalf("expected collapse warning, got %q", snap.LastError)
	}
	m.reconcile(context.Background())
	if got := m.Snapshot().Summary.Removed; got != 19 {
		t.Fatalf("second low snapshot should accept removal, removed=%d", got)
	}
}

func TestCandidateProbeBackoffBudgetAndPause(t *testing.T) {
	f := &fakePanel{groups: groupFixture("A | 美国-01"), delayErr: map[string]bool{"A | 美国-01": true}}
	m := newTestManager(t, f)
	settings := m.settings
	settings.RequestsPerMinute = 2
	if _, err := m.saveSettings(settings); err != nil {
		t.Fatal(err)
	}
	m.reconcile(context.Background())
	for range 2 {
		m.maybeProbe(context.Background())
		deadline := time.Now().Add(4 * time.Second)
		for time.Now().Before(deadline) && f.delays.Load() == 0 {
			time.Sleep(20 * time.Millisecond)
		}
		time.Sleep(150 * time.Millisecond)
	}
	snap := m.Snapshot()
	if snap.Nodes[0].Status != "cooling" || snap.Nodes[0].Consecutive < 1 {
		t.Fatalf("failure must cool down: %+v", snap.Nodes[0])
	}
	if snap.Nodes[0].NextProbe == nil || !snap.Nodes[0].NextProbe.After(time.Now().UTC()) {
		t.Fatal("cooling node must have a future retry")
	}
	if f.delays.Load() > 2 {
		t.Fatalf("budget exceeded: %d probes", f.delays.Load())
	}

	settings.Enabled = false
	if _, err := m.saveSettings(settings); err != nil {
		t.Fatal(err)
	}
	before := f.delays.Load()
	m.maybeProbe(context.Background())
	time.Sleep(100 * time.Millisecond)
	if f.delays.Load() != before {
		t.Fatal("paused manager must not probe")
	}
}

func TestOptionalServiceEvidenceAndRequiredPool(t *testing.T) {
	f := &fakePanel{groups: groupFixture("A | 美国-01")}
	m := newTestManager(t, f)
	m.settings.ServiceProbes = []ServiceProbe{{Name: "youtube", URL: "https://www.youtube.com/generate_204"}}
	m.settings.RequiredServices = map[string][]string{"美国-自动": {"youtube"}}
	m.reconcile(context.Background())
	m.maybeProbe(context.Background())
	deadline := time.Now().Add(4 * time.Second)
	for time.Now().Before(deadline) {
		snap := m.Snapshot()
		if len(snap.Nodes) == 1 && snap.Nodes[0].Services["youtube"].Status == "healthy" {
			break
		}
		time.Sleep(20 * time.Millisecond)
	}
	snap := m.Snapshot()
	if snap.Nodes[0].Services["youtube"].Status != "healthy" {
		t.Fatalf("service evidence missing: %+v", snap.Nodes[0])
	}
	m.reconcile(context.Background())
	if len(m.Snapshot().Policies) != 1 || len(m.Snapshot().Policies[0].Members) != 1 {
		t.Fatalf("required service should keep the verified node: %+v", m.Snapshot().Policies)
	}
}

func TestPanelFailureKeepsCatalogAndRedactsSecrets(t *testing.T) {
	f := &fakePanel{groups: groupFixture("A | 美国-01")}
	m := newTestManager(t, f)
	m.reconcile(context.Background())
	f.mu.Lock()
	f.loginFail = true
	f.mu.Unlock()
	// Force a fresh login attempt by dropping the in-memory cookie.
	m.client.mu.Lock()
	m.client.cookies = nil
	m.client.mu.Unlock()
	m.reconcile(context.Background())
	snap := m.Snapshot()
	if snap.Summary.Nodes != 1 || !strings.Contains(snap.LastError, "面板") {
		t.Fatalf("catalog must survive panel failure: %+v %q", snap.Summary, snap.LastError)
	}
	raw, err := json.Marshal(snap)
	if err != nil {
		t.Fatal(err)
	}
	for _, secret := range []string{"secret", "password", "http://", "vless://"} {
		if strings.Contains(string(raw), secret) {
			t.Fatalf("snapshot leaked %q", secret)
		}
	}
}

func TestSettingsValidation(t *testing.T) {
	f := &fakePanel{groups: groupFixture("A | 美国-01")}
	m := newTestManager(t, f)
	bad := m.settings
	bad.RequestsPerMinute = 1000
	if _, err := m.saveSettings(bad); err == nil {
		t.Fatal("accepted out-of-range budget")
	}
	ok := m.settings
	ok.RequestsPerMinute = 15
	if _, err := m.saveSettings(ok); err != nil {
		t.Fatalf("valid settings rejected: %v", err)
	}
	if got := m.Snapshot().Settings.RequestsPerMinute; got != 15 {
		t.Fatalf("settings not read back: %d", got)
	}
}

func TestManagerDisabledWithoutConfiguration(t *testing.T) {
	t.Setenv("OPENBOX_BASE_URL", "")
	m, err := NewFromEnv()
	if err != nil || m != nil {
		t.Fatalf("unset configuration must disable the integration: %v %v", m, err)
	}
	u, _ := url.Parse("http://127.0.0.1:1")
	if _, err := newOpenBoxClient(u.String(), "x"); err != nil {
		t.Fatal(err)
	}
}

func TestDiscoveryDeadlineDoesNotDrift(t *testing.T) {
	m := newTestManager(t, &fakePanel{groups: groupFixture("A | 美国-01")})
	now := time.Now().UTC()
	if !m.dueLocked(now) {
		t.Fatal("first tick must reconcile")
	}
	for i := 1; i <= 50; i++ {
		if m.dueLocked(now.Add(time.Duration(i) * time.Second)) {
			t.Fatalf("idle tick %ds must not reconcile", i)
		}
	}
	if !m.dueLocked(now.Add(61 * time.Second)) {
		t.Fatal("deadline must fire after the interval")
	}
	m.RequestReconcile()
	if !m.dueLocked(now.Add(62 * time.Second)) {
		t.Fatal("manual request must reconcile immediately")
	}
}

func TestPolicyToggleSurvivesReconcile(t *testing.T) {
	f := &fakePanel{groups: groupFixture("A | 美国-01")}
	m := newTestManager(t, f)
	m.reconcile(context.Background())
	snap := m.Snapshot()
	if len(snap.Policies) != 1 || !snap.Policies[0].Enabled {
		t.Fatalf("expected one enabled policy: %+v", snap.Policies)
	}
	id := snap.Policies[0].ID
	if _, err := m.setPolicyEnabled(id, false); err != nil {
		t.Fatal(err)
	}
	m.reconcile(context.Background())
	snap = m.Snapshot()
	if snap.Policies[0].Enabled {
		t.Fatal("reconcile must not overwrite an operator's policy pause")
	}
	if _, err := m.setPolicyEnabled(id, true); err != nil {
		t.Fatal(err)
	}
	m.reconcile(context.Background())
	if !m.Snapshot().Policies[0].Enabled {
		t.Fatal("policy resume must also persist")
	}
}

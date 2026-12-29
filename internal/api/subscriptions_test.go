package api

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"strings"
	"testing"

	"github.com/Uddoo/mihomo-smart-selector/internal/config"
	"github.com/Uddoo/mihomo-smart-selector/internal/governance"
)

func TestSubscriptionsOverviewServesFeedDocument(t *testing.T) {
	d := t.TempDir()
	t.Setenv("STEWARD_FEED_DIR", d)
	doc := `{"at":1,"window":{"days":7},"subscriptions":[{"id":"a","name":"一元","state":"dead"}]}`
	if err := os.WriteFile(d+"/subscriptions.json", []byte(doc), 0600); err != nil {
		t.Fatal(err)
	}
	s := &Server{exposed: true, config: config.HTTPConfig{APIToken: "admin"}}
	call := func(token string) *httptest.ResponseRecorder {
		r := httptest.NewRequest("GET", "/api/v1/subscriptions/overview", nil)
		r.RemoteAddr = "127.0.0.1:1234"
		if token != "" {
			r.Header.Set("Authorization", "Bearer "+token)
		}
		w := httptest.NewRecorder()
		s.Handler().ServeHTTP(w, r)
		return w
	}
	if w := call(""); w.Code != 401 {
		t.Fatalf("anonymous: %d", w.Code)
	}
	if w := call("wrong"); w.Code != 401 {
		t.Fatalf("wrong token: %d", w.Code)
	}
	w := call("admin")
	if w.Code != 200 || !strings.Contains(w.Body.String(), `"name":"一元"`) {
		t.Fatalf("overview: %d %s", w.Code, w.Body.String())
	}
	if w := call("admin"); strings.Contains(w.Body.String(), "Authorization") {
		t.Fatal("leaked header")
	}
}

func TestSubscriptionsOverviewUnavailableWithoutDocument(t *testing.T) {
	d := t.TempDir()
	t.Setenv("STEWARD_FEED_DIR", d)
	s := &Server{exposed: true, config: config.HTTPConfig{APIToken: "admin"}}
	r := httptest.NewRequest("GET", "/api/v1/subscriptions/overview", nil)
	r.RemoteAddr = "127.0.0.1:1234"
	r.Header.Set("Authorization", "Bearer admin")
	w := httptest.NewRecorder()
	s.Handler().ServeHTTP(w, r)
	if w.Code != 503 {
		t.Fatalf("expected 503 got %d", w.Code)
	}
}

func TestSubscriptionOverviewFiltersOnlyOlderMissingOpenBoxRows(t *testing.T) {
	raw := []byte(`{"at":100,"window":{"days":7},"subscriptions":[
		{"id":"gone","kind":"openbox","refresh":{"at":10}},
		{"id":"same","kind":"public"},
		{"id":"kept","kind":"openbox","traffic":{"used":9007199254740993}},
		{"id":"new","kind":"openbox","refresh":{"at":30}}
	]}`)
	got := string(filterSubscriptionOverview(raw, map[string]string{"kept": "example"}, 20))
	if strings.Contains(got, "gone") || !strings.Contains(got, `"window":{"days":7}`) || !strings.Contains(got, "9007199254740993") || !strings.Contains(got, `"same"`) || !strings.Contains(got, `"new"`) {
		t.Fatalf("unexpected overview %s", got)
	}
}

func TestSubscriptionMissingResponse(t *testing.T) {
	panel := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.Method + " " + r.URL.Path {
		case "POST /api/auth/login":
			http.SetCookie(w, &http.Cookie{Name: "ob", Value: "test"})
			_, _ = w.Write([]byte(`{"authenticated":true}`))
		case "GET /api/openbox/subscriptions":
			_, _ = w.Write([]byte(`{"subscriptions":[]}`))
		case "POST /api/openbox/subscriptions/gone/refresh":
			http.Error(w, "panel detail", http.StatusNotFound)
		default:
			t.Errorf("unexpected %s %s", r.Method, r.URL.Path)
			w.WriteHeader(http.StatusBadRequest)
		}
	}))
	defer panel.Close()
	dir := t.TempDir()
	if err := os.WriteFile(dir+"/pw", []byte("test"), 0600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("OPENBOX_BASE_URL", panel.URL)
	t.Setenv("OPENBOX_PASSWORD_FILE", dir+"/pw")
	t.Setenv("GOVERNANCE_DATA_DIR", dir)
	t.Setenv("STEWARD_FEED_DIR", dir)
	m, err := governance.NewFromEnv()
	if err != nil {
		t.Fatal(err)
	}
	defer m.Close()
	s := &Server{exposed: true, config: config.HTTPConfig{APIToken: "admin"}, governance: m}
	for _, action := range []string{"refresh", "delete"} {
		r := httptest.NewRequest("POST", "/api/v1/subscriptions/openbox/gone/"+action, strings.NewReader(`{"confirm":"example"}`))
		r.RemoteAddr = "127.0.0.1:1234"
		r.Header.Set("Authorization", "Bearer admin")
		r.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		s.Handler().ServeHTTP(w, r)
		var body map[string]string
		if w.Code != 404 || json.Unmarshal(w.Body.Bytes(), &body) != nil || body["id"] != "gone" || body["code"] != "subscription_not_found" || body["error"] == "" || strings.Contains(w.Body.String(), "panel detail") {
			t.Fatalf("%s: %d %s", action, w.Code, w.Body.String())
		}
	}
}

func TestSubscriptionActionsRequireGovernance(t *testing.T) {
	s := &Server{exposed: true, config: config.HTTPConfig{APIToken: "admin"}}
	r := httptest.NewRequest("POST", "/api/v1/subscriptions/openbox/abc/delete", strings.NewReader(`{"confirm":"一元"}`))
	r.RemoteAddr = "127.0.0.1:1234"
	r.Header.Set("Authorization", "Bearer admin")
	r.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	s.Handler().ServeHTTP(w, r)
	if w.Code != 503 {
		t.Fatalf("expected 503 got %d", w.Code)
	}
}

package api

import (
	"github.com/Uddoo/mihomo-smart-selector/internal/config"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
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

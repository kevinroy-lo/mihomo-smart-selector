package api

import (
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"github.com/Uddoo/mihomo-smart-selector/internal/config"
	"net/http/httptest"
	"os"
	"strings"
	"testing"
)

func TestSubscriptionSourceLifecycle(t *testing.T) {
	d := t.TempDir()
	t.Setenv("STEWARD_FEED_DIR", d)
	os.Mkdir(d+"/managed", 0700)
	os.WriteFile(d+"/managed/sources.json", []byte(`{"sources":[{"name":"first","id":"123","url":"https://example.org/private","enabled":true}],"required":["ALL"]}`), 0600)
	s := &Server{exposed: true, config: config.HTTPConfig{APIToken: "admin"}}
	var state struct {
		Revision string
		Sources  []inputSource
	}
	call := func(body string, code int) {
		verb := "GET"
		if body != "" {
			verb = "POST"
		}
		r := httptest.NewRequest(verb, "/api/v1/subscriptions/sources", strings.NewReader(body))
		r.RemoteAddr = "127.0.0.1:1234"
		if code != 401 {
			r.Header.Set("Authorization", "Bearer admin")
		}
		r.Header.Set("Content-Type", "application/json")
		w := httptest.NewRecorder()
		s.Handler().ServeHTTP(w, r)
		if w.Code != code || strings.Contains(w.Body.String(), "private") {
			t.Fatalf("expected %d got %d", code, w.Code)
		}
		if code == 200 {
			if json.Unmarshal(w.Body.Bytes(), &state) != nil {
				t.Fatal("bad response")
			}
		}
	}
	call("", 401)
	call("", 200)
	post := func(data string, code int) { call(`{"revision":"`+state.Revision+`",`+data+`}`, code) }
	post(`"action":"remove","id":"123"`, 422)
	post(`"action":"add","name":"second","url":"https://example.org/private"`, 422)
	post(`"action":"add","name":"second","url":"https://example.net/private","enabled":false`, 200)
	if len(state.Sources) != 2 || state.Sources[1].Enabled {
		t.Fatal("add")
	}
	id := state.Sources[1].ID
	post(`"action":"edit","id":"`+id+`","enabled":true`, 200)
	post(`"action":"refresh","id":"`+id+`"`, 200)
	call(`{"action":"remove","id":"123","revision":"old"}`, 409)
	post(`"action":"remove","id":"`+id+`"`, 200)
	if len(state.Sources) != 1 {
		t.Fatal("remove")
	}
}

func TestSubscriptionSourcesExposeDisabledOpenBoxSubscriptionsReadOnly(t *testing.T) {
	d := t.TempDir()
	t.Setenv("STEWARD_FEED_DIR", d)
	os.Mkdir(d+"/managed", 0700)
	raw := []byte(`{"sources":[{"name":"feed","id":"openbox-live","url":"https://example.org/private","enabled":true}],"required":["ALL"]}`)
	os.WriteFile(d+"/managed/sources.json", raw, 0600)
	revision := fmt.Sprintf("%x", sha256.Sum256(raw))
	os.WriteFile(d+"/summary.json", []byte(`{"revision":"`+revision+`","rows":{"openbox-live":{"at":100,"candidates":4,"healthy":1,"subscriptions":[{"id":"disabled-1","name":"停用来源","host":"example.net","enabled":false,"candidates":4,"healthy":0},{"id":"live-1","name":"启用来源","host":"live.example.net","enabled":true,"candidates":2,"healthy":2}]}}}`), 0600)
	s := &Server{exposed: true, config: config.HTTPConfig{APIToken: "admin"}}
	r := httptest.NewRequest("GET", "/api/v1/subscriptions/sources", nil)
	r.RemoteAddr = "127.0.0.1:1234"
	r.Header.Set("Authorization", "Bearer admin")
	w := httptest.NewRecorder()
	s.Handler().ServeHTTP(w, r)
	if w.Code != 200 {
		t.Fatalf("expected 200 got %d", w.Code)
	}
	var response struct {
		Sources []map[string]any `json:"sources"`
	}
	if json.Unmarshal(w.Body.Bytes(), &response) != nil {
		t.Fatal("bad response")
	}
	var found bool
	for _, source := range response.Sources {
		if source["id"] != "openbox:disabled-1" {
			continue
		}
		found = true
		if source["readonly"] != true || source["enabled"] != false || source["name"] != "停用来源" {
			t.Fatalf("unexpected readonly source: %#v", source)
		}
		stats, ok := source["stats"].(map[string]any)
		if !ok || stats["Healthy"] != float64(0) || stats["Candidates"] != float64(4) {
			t.Fatalf("unexpected readonly stats: %#v", source["stats"])
		}
	}
	if !found {
		t.Fatalf("disabled Open-Box source missing: %#v", response.Sources)
	}
}

package api

import (
	"encoding/json"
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

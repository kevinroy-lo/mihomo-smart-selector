package feed

import (
	"encoding/json"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestSubscriptionAccess(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("STEWARD_FEED_DIR", dir)
	a, b := strings.Repeat("a", 40), strings.Repeat("b", 40)
	save := func(k, v string) {
		if err := os.WriteFile(filepath.Join(dir, k), []byte(v), 0600); err != nil {
			t.Fatal(err)
		}
	}
	save("openbox.key", a)
	save("sr.key", b)
	now := time.Now().Unix()
	snap := Publication{At: now, Expires: now + 60, Counts: map[string]int{"ALL": 1}, Total: 1, Openbox: "proxies:\n  - {}", SR: "YWJj"}
	write := func() { data, _ := json.Marshal(snap); save("current.json", string(data)) }
	write()
	get := func(p string, code int, admin bool) string {
		r := httptest.NewRequest("GET", p, nil)
		r.RemoteAddr = "127.0.0.1:1000"
		if admin {
			r.Header.Set("Authorization", "Bearer admin")
		}
		w := httptest.NewRecorder()
		ServeHTTP(w, r)
		if w.Code != code {
			t.Fatalf("wanted %d got %d", code, w.Code)
		}
		return w.Body.String()
	}
	x := "/sub/v1/openbox/"
	y := "/sub/v1/sr/"
	if get(x+a, 200, false) != snap.Openbox || get(y+b, 200, false) != snap.SR {
		t.Fatal("wrong feed")
	}
	get(x+b, 404, false)
	get(y+a, 404, false)
	get(x, 404, false)
	if strings.Contains(get("/api/v1/subscriptions", 200, true), snap.SR) {
		t.Fatal("payload leak")
	}
	snap.Expires = now - 1
	write()
	get(y+b, 503, false)
	save("current.json", "{")
	get(x+a, 503, false)
}

func TestFresh(t *testing.T) {
	now := int64(1800000000)
	cases := map[string]struct {
		at, expires int64
		want        bool
	}{
		"valid":       {now - 60, now + 600, true},
		"expired":     {now - 1200, now - 1, false},
		"future":      {now + 1, now + 600, false},
		"missing":     {0, 0, false},
		"too_long":    {now - 1, now + 1201, false},
		"zero_window": {now, now, false},
	}
	for name, tc := range cases {
		t.Run(name, func(t *testing.T) {
			if got := Fresh(tc.at, tc.expires, now); got != tc.want {
				t.Fatalf("Fresh(%d, %d, %d) = %v, want %v", tc.at, tc.expires, now, got, tc.want)
			}
		})
	}
}

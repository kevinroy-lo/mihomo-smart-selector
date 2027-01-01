package mihomo

import (
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"sync/atomic"
	"testing"
)

func testPanel(t *testing.T, handler http.HandlerFunc) (*httptest.Server, string) {
	t.Helper()
	srv := httptest.NewServer(handler)
	t.Cleanup(srv.Close)
	dir := t.TempDir()
	file := filepath.Join(dir, "password")
	if err := os.WriteFile(file, []byte("test-secret\n"), 0600); err != nil {
		t.Fatal(err)
	}
	u, _ := url.Parse(srv.URL)
	controller := *u
	controller.Path = "/api/controller"
	t.Setenv("OPENBOX_BASE_URL", srv.URL)
	t.Setenv("OPENBOX_PASSWORD_FILE", file)
	if _, err := panelTransport(http.DefaultTransport, &controller); err != nil {
		t.Fatal(err)
	}
	return srv, file
}

func TestPanelTransportCookieAndScopedWrites(t *testing.T) {
	var logins, writes, delays atomic.Int32
	srv, _ := testPanel(t, func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/api/auth/login":
			logins.Add(1)
			if r.Header.Get("Content-Type") != "application/json" {
				t.Error("login must be JSON")
			}
			if want := "http://" + r.Host; r.Header.Get("Origin") != want || r.Header.Get("Referer") != want+"/" {
				t.Error("login must carry same-origin headers")
			}
			http.SetCookie(w, &http.Cookie{Name: "ob", Value: "1", Path: "/"})
			_, _ = io.WriteString(w, `{"authenticated":true}`)
		case "/api/controller/proxies":
			if c, err := r.Cookie("ob"); err != nil || c.Value != "1" {
				w.WriteHeader(http.StatusUnauthorized)
				return
			}
			if r.Header.Get("Authorization") != "" {
				t.Error("panel secret must not be sent to the panel")
			}
			_, _ = io.WriteString(w, `{"proxies":{}}`)
		case "/api/controller/proxies/x/delay":
			delays.Add(1)
			_, _ = io.WriteString(w, `{"delay":1}`)
		default:
			writes.Add(1)
		}
	})
	controller, _ := url.Parse(srv.URL + "/api/controller")
	rt, err := panelTransport(http.DefaultTransport, controller)
	if err != nil {
		t.Fatal(err)
	}
	client := &http.Client{Transport: rt}
	req, _ := http.NewRequest(http.MethodGet, srv.URL+"/api/controller/proxies", nil)
	res, err := client.Do(req)
	if err != nil || res.StatusCode != 200 {
		t.Fatalf("GET failed: %v %v", err, res)
	}
	res.Body.Close()
	if logins.Load() != 1 {
		t.Fatalf("expected one login, got %d", logins.Load())
	}

	// A write outside the explicit handover gate must never reach the panel.
	req, _ = http.NewRequest(http.MethodPut, srv.URL+"/api/controller/proxies", nil)
	if _, err := client.Do(req); err == nil {
		t.Fatal("controller write was not refused")
	}
	// Unbudgeted panel probes are refused so that the governance budget is the only source.
	req, _ = http.NewRequest(http.MethodGet, srv.URL+"/api/controller/proxies/x/delay", nil)
	if _, err := client.Do(req); err == nil || delays.Load() != 0 {
		t.Fatal("unbudgeted delay was not refused")
	}
	// Paths outside /api/controller/ are never given the cookie.
	req, _ = http.NewRequest(http.MethodGet, srv.URL+"/api/openbox/groups", nil)
	if _, err := client.Do(req); err == nil {
		t.Fatal("non-controller path accepted")
	}
}

func TestPanelTransportRefreshesExpiredSessionOnce(t *testing.T) {
	var logins, gets atomic.Int32
	srv, _ := testPanel(t, func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/api/auth/login":
			logins.Add(1)
			http.SetCookie(w, &http.Cookie{Name: "ob", Value: "1", Path: "/"})
			_, _ = io.WriteString(w, `{"authenticated":true}`)
		case "/api/controller/proxies":
			gets.Add(1)
			if gets.Load() == 2 {
				w.WriteHeader(http.StatusUnauthorized)
				return
			}
			_, _ = io.WriteString(w, `{"proxies":{}}`)
		}
	})
	controller, _ := url.Parse(srv.URL + "/api/controller")
	rt, err := panelTransport(http.DefaultTransport, controller)
	if err != nil {
		t.Fatal(err)
	}
	client := &http.Client{Transport: rt}
	for range 2 {
		req, _ := http.NewRequest(http.MethodGet, srv.URL+"/api/controller/proxies", nil)
		res, err := client.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		res.Body.Close()
	}
	if logins.Load() != 2 {
		t.Fatalf("expected a single re-login, got %d", logins.Load())
	}
}

func TestPanelTransportRejectsCredentialFileWithoutOrigin(t *testing.T) {
	dir := t.TempDir()
	file := filepath.Join(dir, "password")
	if err := os.WriteFile(file, []byte("x\n"), 0600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("OPENBOX_BASE_URL", "")
	u, _ := url.Parse("http://example.test/api/controller")
	if _, err := panelTransport(http.DefaultTransport, u); err != nil {
		t.Fatalf("unset origin must leave the extension disabled, got %v", err)
	}
	t.Setenv("OPENBOX_BASE_URL", "http://example.test")
	t.Setenv("OPENBOX_PASSWORD_FILE", file)
	u2, _ := url.Parse("http://other.test/api/controller")
	if _, err := panelTransport(http.DefaultTransport, u2); err == nil {
		t.Fatal("controller on a different origin was accepted")
	}
}

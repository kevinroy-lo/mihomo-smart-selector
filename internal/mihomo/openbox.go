package mihomo

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"strings"
	"sync"
)

// openBoxTransport reuses the panel's documented cookie authentication without
// exposing its controller port or passing the panel password to the browser.
// The optional integration is explicitly restricted to one configured origin.
type openBoxTransport struct {
	base         http.RoundTripper
	origin       *url.URL
	passwordFile string
	mu           sync.Mutex
	cookies      []*http.Cookie
}

func panelTransport(base http.RoundTripper, controller *url.URL) (http.RoundTripper, error) {
	file := os.Getenv("OPENBOX_PASSWORD_FILE")
	if file == "" || !strings.HasSuffix(strings.TrimRight(controller.Path, "/"), "/api/controller") {
		return base, nil
	}
	u, err := url.Parse(os.Getenv("OPENBOX_BASE_URL"))
	if err != nil || u.Host == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" || (u.Scheme != "http" && u.Scheme != "https") {
		return nil, errors.New("invalid Open-Box origin")
	}
	if controller.Host != u.Host || controller.Scheme != u.Scheme {
		return nil, errors.New("Open-Box origin and controller must match")
	}
	if _, err := os.Stat(file); err != nil {
		return nil, errors.New("Open-Box password file is unavailable")
	}
	return &openBoxTransport{base: base, origin: u, passwordFile: file}, nil
}

func (t *openBoxTransport) login(ctx context.Context) error {
	data, err := os.ReadFile(t.passwordFile)
	if err != nil {
		return errors.New("read Open-Box credential file failed")
	}
	password := strings.TrimSpace(string(data))
	if password == "" {
		return errors.New("Open-Box credential file is empty")
	}
	payload, _ := json.Marshal(map[string]string{"password": password})
	u := *t.origin
	u.Path = "/api/auth/login"
	u.RawPath = ""
	u.RawQuery = ""
	u.Fragment = ""
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, u.String(), bytes.NewReader(payload))
	if err != nil {
		return errors.New("build Open-Box login request failed")
	}
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Origin", t.origin.Scheme+"://"+t.origin.Host)
	req.Header.Set("Referer", t.origin.Scheme+"://"+t.origin.Host+"/")
	resp, err := t.base.RoundTrip(req)
	if err != nil {
		return errors.New("Open-Box authentication connection failed")
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("Open-Box authentication returned HTTP %d", resp.StatusCode)
	}
	var result struct {
		Authenticated bool `json:"authenticated"`
	}
	if json.NewDecoder(io.LimitReader(resp.Body, 8192)).Decode(&result) != nil || !result.Authenticated || len(resp.Cookies()) == 0 {
		return errors.New("Open-Box authentication was not confirmed")
	}
	t.cookies = resp.Cookies()
	return nil
}

func (t *openBoxTransport) RoundTrip(req *http.Request) (*http.Response, error) {
	if req.URL.Host != t.origin.Host || req.URL.Scheme != t.origin.Scheme || !strings.HasPrefix(req.URL.Path, "/api/controller/") {
		return nil, errors.New("request outside configured Open-Box controller refused")
	}
	// Existing MSS switching UI remains useful after explicit handover; by default
	// the integration is read-only. Candidate probes use the governed backend.
	if req.Method != http.MethodGet && os.Getenv("OPENBOX_ALLOW_CONTROLLER_WRITE") != "true" {
		return nil, errors.New("Open-Box routing is managed by its native groups; controller writes are disabled")
	}
	if strings.Contains(req.URL.Path, "/delay") || strings.Contains(req.URL.Path, "/healthcheck") {
		if os.Getenv("OPENBOX_ALLOW_UNBUDGETED_PROBES") != "true" {
			return nil, errors.New("use 节点治理 for budgeted candidate verification")
		}
	}
	t.mu.Lock()
	if len(t.cookies) == 0 {
		if err := t.login(req.Context()); err != nil {
			t.mu.Unlock()
			return nil, err
		}
	}
	cookies := append([]*http.Cookie(nil), t.cookies...)
	t.mu.Unlock()
	run := func(cs []*http.Cookie) (*http.Response, error) {
		clone := req.Clone(req.Context())
		clone.Header = req.Header.Clone()
		clone.Header.Del("Authorization")
		clone.Header.Del("Cookie")
		for _, c := range cs {
			clone.AddCookie(c)
		}
		return t.base.RoundTrip(clone)
	}
	resp, err := run(cookies)
	if err != nil || resp.StatusCode != http.StatusUnauthorized {
		return resp, err
	}
	resp.Body.Close()
	t.mu.Lock()
	t.cookies = nil
	err = t.login(req.Context())
	cookies = append([]*http.Cookie(nil), t.cookies...)
	t.mu.Unlock()
	if err != nil {
		return nil, err
	}
	return run(cookies)
}

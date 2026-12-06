package api

import (
	"net/http"
	"net/http/httptest"
	"net/netip"
	"testing"

	"github.com/Uddoo/mihomo-smart-selector/internal/config"
)

func TestAuthorizeAcceptsPrivateReverseProxyWithValidToken(t *testing.T) {
	s := &Server{
		config:  config.HTTPConfig{APIToken: "test-token"},
		exposed: true,
		allowed: []netip.Prefix{netip.MustParsePrefix("192.168.1.0/24")},
	}
	handler := s.authorize(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusOK)
	}))
	cases := []struct {
		name   string
		remote string
		token  string
		want   int
	}{
		{"allowed CIDR without token", "192.168.1.9:5000", "", http.StatusUnauthorized},
		{"allowed CIDR with token", "192.168.1.9:5000", "test-token", http.StatusOK},
		{"private proxy with token", "172.23.0.1:40000", "test-token", http.StatusOK},
		{"tailnet IPv6 with token", "[fd7a:115c:a1e0::1]:40000", "test-token", http.StatusOK},
		{"private proxy without token", "172.23.0.1:40000", "", http.StatusUnauthorized},
		{"public source with token", "203.0.113.7:5000", "test-token", http.StatusForbidden},
		{"public source without token", "203.0.113.7:5000", "", http.StatusForbidden},
	}
	for _, tc := range cases {
		req := httptest.NewRequest(http.MethodGet, "/api/v1/governance", nil)
		req.RemoteAddr = tc.remote
		if tc.token != "" {
			req.Header.Set("Authorization", "Bearer "+tc.token)
		}
		rec := httptest.NewRecorder()
		handler.ServeHTTP(rec, req)
		if rec.Code != tc.want {
			t.Errorf("%s: got %d want %d", tc.name, rec.Code, tc.want)
		}
	}
}

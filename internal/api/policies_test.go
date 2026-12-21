package api

import (
	"bytes"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/Uddoo/mihomo-smart-selector/internal/config"
)

func TestPolicyAPIUsesRevisionAndKeepsPoolPublic(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("STEWARD_FEED_DIR", dir)
	if err := os.MkdirAll(filepath.Join(dir, "managed"), 0o700); err != nil {
		t.Fatal(err)
	}
	server := &Server{config: config.HTTPConfig{APIToken: "policy-token"}, exposed: true}
	handler := server.Handler()
	request := func(method, path string, body []byte, token bool) *httptest.ResponseRecorder {
		req := httptest.NewRequest(method, path, bytes.NewReader(body))
		req.RemoteAddr = "127.0.0.1:9010"
		req.Header.Set("Content-Type", "application/json")
		if token {
			req.Header.Set("Authorization", "Bearer policy-token")
		}
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, req)
		return response
	}

	if got := request(http.MethodGet, "/api/v1/policies", nil, false).Code; got != http.StatusUnauthorized {
		t.Fatalf("unauthorized policies status = %d", got)
	}
	response := request(http.MethodGet, "/api/v1/policies", nil, true)
	if response.Code != http.StatusOK {
		t.Fatalf("read policies status = %d: %s", response.Code, response.Body.String())
	}
	var board struct {
		Revision string        `json:"revision"`
		Policies []probePolicy `json:"policies"`
	}
	if err := json.Unmarshal(response.Body.Bytes(), &board); err != nil {
		t.Fatal(err)
	}
	if board.Revision == "" || len(board.Policies) == 0 || board.Policies[0].ID != "ALL" {
		t.Fatalf("default policy board = %+v", board)
	}

	bad := append([]probePolicy(nil), board.Policies...)
	bad[0].Enabled = false
	payload, _ := json.Marshal(map[string]any{"revision": board.Revision, "policies": bad})
	response = request(http.MethodPut, "/api/v1/policies", payload, true)
	if response.Code != http.StatusUnprocessableEntity {
		t.Fatalf("invalid ALL status = %d: %s", response.Code, response.Body.String())
	}
	payload, _ = json.Marshal(map[string]any{"revision": "stale", "policies": board.Policies})
	response = request(http.MethodPut, "/api/v1/policies", payload, true)
	if response.Code != http.StatusConflict {
		t.Fatalf("stale policy status = %d", response.Code)
	}

	poolNow := time.Now().Unix()
	pool := fmt.Sprintf(`{"at":%d,"total":1,"nodes":[{"id":"abcdef0123456789","name":"HK-01","source":"feed","region":"HK","protocol":"vless","score":42.5,"delay_ms":42,"success_rate":0.9,"policies":["ALL"],"last_probe":%d}]}`, poolNow, poolNow)
	if err := os.WriteFile(filepath.Join(dir, "pool.json"), []byte(pool), 0o600); err != nil {
		t.Fatal(err)
	}
	response = request(http.MethodGet, "/api/v1/pool", nil, true)
	if response.Code != http.StatusOK || strings.Contains(response.Body.String(), "password") || strings.Contains(response.Body.String(), "uuid") {
		t.Fatalf("pool response = %d %s", response.Code, response.Body.String())
	}
	manifestNow := time.Now().Unix()
	manifest := fmt.Sprintf(`{"revision":"r1","at":%d,"expires":%d,"counts":{"ALL":1},"total":1,"cooling":0,"selection":[{"name":"HK-01","health":"verified","policies":["ALL"],"verified_policies":["ALL"],"candidate_policies":[],"score":40,"base":{"attempts":5,"successes":5,"success_rate":1}}],"sources":{},"source_revision":"s1"}`, manifestNow, manifestNow+600)
	if err := os.WriteFile(filepath.Join(dir, "publication.json"), []byte(manifest), 0o600); err != nil {
		t.Fatal(err)
	}
	if got := request(http.MethodGet, "/api/v1/publication", nil, false).Code; got != http.StatusUnauthorized {
		t.Fatalf("unauthorized publication status = %d", got)
	}
	response = request(http.MethodGet, "/api/v1/publication", nil, true)
	if response.Code != http.StatusOK || !strings.Contains(response.Body.String(), `"verified_policies"`) || strings.Contains(response.Body.String(), `"password"`) {
		t.Fatalf("publication manifest response = %d %s", response.Code, response.Body.String())
	}
	if err := os.WriteFile(filepath.Join(dir, "pool.json"), []byte(fmt.Sprintf(`{"at":%d,"total":0,"nodes":[]}`, manifestNow-1800)), 0o600); err != nil {
		t.Fatal(err)
	}
	if got := request(http.MethodGet, "/api/v1/pool", nil, true).Code; got != http.StatusServiceUnavailable {
		t.Fatalf("expired pool status = %d", got)
	}
	if err := os.WriteFile(filepath.Join(dir, "publication.json"), []byte(fmt.Sprintf(`{"revision":"old","at":%d,"expires":%d,"counts":{"ALL":1},"total":1}`, manifestNow-1800, manifestNow-1200)), 0o600); err != nil {
		t.Fatal(err)
	}
	if got := request(http.MethodGet, "/api/v1/publication", nil, true).Code; got != http.StatusServiceUnavailable {
		t.Fatalf("expired publication status = %d", got)
	}

	runBody := []byte(`{"policy_id":"ALL"}`)
	response = request(http.MethodPost, "/api/v1/policies/run", runBody, true)
	if response.Code != http.StatusAccepted {
		t.Fatalf("run status = %d: %s", response.Code, response.Body.String())
	}
	if _, err := os.Stat(filepath.Join(dir, "managed", "run-request.json")); err != nil {
		t.Fatalf("run request was not persisted: %v", err)
	}
}

func TestCustomProbeTargetValidation(t *testing.T) {
	valid := customProbeTarget{Name: "健康检查", URL: "https://example.com/health"}
	if err := validateCustomProbeTarget(&valid); err != nil {
		t.Fatalf("valid custom target rejected: %v", err)
	}
	if valid.ExpectedStatus != http.StatusOK || valid.TimeoutMS != 3500 {
		t.Fatalf("custom target defaults = %+v", valid)
	}
	invalid := []customProbeTarget{
		{Name: "HTTP", URL: "http://example.com/health", ExpectedStatus: 200, TimeoutMS: 1000},
		{Name: "Private", URL: "https://127.0.0.1/health", ExpectedStatus: 200, TimeoutMS: 1000},
		{Name: "Port", URL: "https://example.com:8443/health", ExpectedStatus: 200, TimeoutMS: 1000},
		{Name: "Credentials", URL: "https://user@example.com/health", ExpectedStatus: 200, TimeoutMS: 1000},
		{Name: "Fragment", URL: "https://example.com/health#fragment", ExpectedStatus: 200, TimeoutMS: 1000},
		{Name: "Status", URL: "https://example.com/health", ExpectedStatus: 600, TimeoutMS: 1000},
		{Name: "Timeout", URL: "https://example.com/health", ExpectedStatus: 200, TimeoutMS: 499},
	}
	for _, target := range invalid {
		if err := validateCustomProbeTarget(&target); err == nil {
			t.Errorf("invalid custom target accepted: %+v", target)
		}
	}
}

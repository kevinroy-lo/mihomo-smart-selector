package governance

import (
	"encoding/json"
	"io"
	"net/http"
	"strings"
)

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeError(w http.ResponseWriter, status int, message string) {
	writeJSON(w, status, map[string]string{"error": message})
}

func decode(w http.ResponseWriter, r *http.Request, v any) bool {
	dec := json.NewDecoder(io.LimitReader(r.Body, 64<<10))
	dec.DisallowUnknownFields()
	if err := dec.Decode(v); err != nil {
		writeError(w, http.StatusBadRequest, "请求体格式无效")
		return false
	}
	return true
}

// ServeHTTP is mounted by the MSS router under /api/v1/governance and inherits
// its bearer-token and CIDR authorization.
func (m *Manager) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	path := strings.TrimSuffix(strings.TrimPrefix(r.URL.Path, "/api/v1/governance"), "/")
	switch path {
	case "":
		if r.Method != http.MethodGet {
			writeError(w, http.StatusMethodNotAllowed, "仅支持 GET")
			return
		}
		writeJSON(w, http.StatusOK, m.Snapshot())
	case "/filter":
		if r.Method != http.MethodGet {
			writeError(w, http.StatusMethodNotAllowed, "仅支持 GET")
			return
		}
		writeJSON(w, http.StatusOK, m.MobileFilter())
	case "/settings":
		if r.Method != http.MethodPut {
			writeError(w, http.StatusMethodNotAllowed, "仅支持 PUT")
			return
		}
		var body struct {
			Enabled                     *bool               `json:"enabled"`
			DiscoverySeconds            *int                `json:"discovery_seconds"`
			RequestsPerMinute           *int                `json:"requests_per_minute"`
			MaxInflight                 *int                `json:"max_inflight"`
			CandidateLimit              *int                `json:"candidate_limit"`
			ProbeTimeoutMS              *int                `json:"probe_timeout_ms"`
			ServiceProbeIntervalSeconds *int                `json:"service_probe_interval_seconds"`
			ServiceProbes               []ServiceProbe      `json:"service_probes"`
			RequiredServices            map[string][]string `json:"required_services"`
		}
		if !decode(w, r, &body) {
			return
		}
		m.mu.Lock()
		next := m.settings
		m.mu.Unlock()
		if body.Enabled != nil {
			next.Enabled = *body.Enabled
		}
		if body.DiscoverySeconds != nil {
			next.DiscoverySeconds = *body.DiscoverySeconds
		}
		if body.RequestsPerMinute != nil {
			next.RequestsPerMinute = *body.RequestsPerMinute
		}
		if body.MaxInflight != nil {
			next.MaxInflight = *body.MaxInflight
		}
		if body.CandidateLimit != nil {
			next.CandidateLimit = *body.CandidateLimit
		}
		if body.ProbeTimeoutMS != nil {
			next.ProbeTimeoutMS = *body.ProbeTimeoutMS
		}
		if body.ServiceProbeIntervalSeconds != nil {
			next.ServiceProbeIntervalSeconds = *body.ServiceProbeIntervalSeconds
		}
		if body.ServiceProbes != nil {
			next.ServiceProbes = append([]ServiceProbe(nil), body.ServiceProbes...)
		}
		if body.RequiredServices != nil {
			next.RequiredServices = body.RequiredServices
		}
		applied, err := m.saveSettings(next)
		if err != nil {
			writeError(w, http.StatusBadRequest, err.Error())
			return
		}
		if applied.Enabled {
			m.RequestReconcile()
		}
		writeJSON(w, http.StatusOK, applied)
	case "/reconcile":
		if r.Method != http.MethodPost {
			writeError(w, http.StatusMethodNotAllowed, "仅支持 POST")
			return
		}
		m.RequestReconcile()
		writeJSON(w, http.StatusAccepted, map[string]bool{"accepted": true})
	case "/probe":
		if r.Method != http.MethodPost {
			writeError(w, http.StatusMethodNotAllowed, "仅支持 POST")
			return
		}
		var body struct {
			NodeID string `json:"node_id"`
		}
		if !decode(w, r, &body) {
			return
		}
		if err := m.RequestProbe(strings.TrimSpace(body.NodeID)); err != nil {
			writeError(w, http.StatusConflict, err.Error())
			return
		}
		writeJSON(w, http.StatusAccepted, map[string]bool{"accepted": true})
	case "/apply":
		if r.Method != http.MethodPost {
			writeError(w, http.StatusMethodNotAllowed, "仅支持 POST")
			return
		}
		var body ApplyRequest
		if !decode(w, r, &body) {
			return
		}
		result, err := m.Apply(r.Context(), body)
		if err != nil {
			status := http.StatusConflict
			if !writesEnabled() {
				status = http.StatusForbidden
			}
			writeError(w, status, err.Error())
			return
		}
		writeJSON(w, http.StatusOK, result)
	case "/policies":
		if r.Method != http.MethodPut {
			writeError(w, http.StatusMethodNotAllowed, "仅支持 PUT")
			return
		}
		var body struct {
			Policies []struct {
				ID      string `json:"id"`
				Enabled bool   `json:"enabled"`
			} `json:"policies"`
		}
		if !decode(w, r, &body) {
			return
		}
		if len(body.Policies) > 64 {
			writeError(w, http.StatusBadRequest, "一次最多更新 64 条策略")
			return
		}
		var result []Policy
		for _, p := range body.Policies {
			next, err := m.setPolicyEnabled(p.ID, p.Enabled)
			if err != nil {
				writeError(w, http.StatusBadRequest, err.Error())
				return
			}
			result = next
		}
		if result == nil {
			result = m.Snapshot().Policies
		}
		writeJSON(w, http.StatusOK, result)
	default:
		writeError(w, http.StatusNotFound, "接口不存在")
	}
}

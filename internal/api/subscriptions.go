package api

import (
	"encoding/json"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
)

// subscriptionsAction handles the new panel routes for the redesigned
// 「订阅」 page:
//
//	GET  /api/v1/subscriptions/overview            -> Feed subscriptions.json
//	POST /api/v1/subscriptions/openbox/{id}/refresh
//	POST /api/v1/subscriptions/openbox/{id}/delete   {"confirm":"<订阅名>"}
func (s *Server) subscriptionsAction(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "private, no-store")
	if s.config.APIToken == "" || r.Header.Get("Authorization") != "Bearer "+s.config.APIToken {
		http.Error(w, "unauthorized", http.StatusUnauthorized)
		return
	}
	path := r.URL.Path
	if path == "/api/v1/subscriptions/overview" {
		if r.Method != http.MethodGet {
			http.Error(w, "method", http.StatusMethodNotAllowed)
			return
		}
		root := os.Getenv("STEWARD_FEED_DIR")
		if root == "" {
			http.NotFound(w, r)
			return
		}
		raw, err := os.ReadFile(filepath.Join(root, "subscriptions.json"))
		if err != nil {
			http.Error(w, "subscriptions unavailable", http.StatusServiceUnavailable)
			return
		}
		w.Header().Set("Content-Type", "application/json; charset=utf-8")
		_, _ = w.Write(raw)
		return
	}
	rest := strings.TrimPrefix(path, "/api/v1/subscriptions/openbox/")
	parts := strings.Split(rest, "/")
	if len(parts) != 2 || parts[0] == "" || (parts[1] != "refresh" && parts[1] != "delete") {
		http.NotFound(w, r)
		return
	}
	if r.Method != http.MethodPost {
		http.Error(w, "method", http.StatusMethodNotAllowed)
		return
	}
	if s.governance == nil {
		http.Error(w, "节点治理未配置", http.StatusServiceUnavailable)
		return
	}
	id, action := parts[0], parts[1]
	switch action {
	case "refresh":
		if err := s.governance.RefreshSubscription(r.Context(), id); err != nil {
			writeError(w, http.StatusBadGateway, err.Error())
			return
		}
		writeJSON(w, http.StatusOK, map[string]any{"id": id, "refreshed": true})
	case "delete":
		var body struct {
			Confirm string `json:"confirm"`
		}
		dec := json.NewDecoder(io.LimitReader(r.Body, 4096))
		dec.DisallowUnknownFields()
		if err := dec.Decode(&body); err != nil {
			writeError(w, http.StatusBadRequest, "需要 {\"confirm\":\"订阅名\"}")
			return
		}
		result, err := s.governance.DeleteSubscription(r.Context(), id, body.Confirm)
		if err != nil {
			status := http.StatusConflict
			if err.Error() == "该订阅受保护，不能从面板删除" {
				status = http.StatusForbidden
			}
			writeError(w, status, err.Error())
			return
		}
		writeJSON(w, http.StatusOK, result)
	}
}

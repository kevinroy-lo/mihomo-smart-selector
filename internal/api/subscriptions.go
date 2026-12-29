package api

import (
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"

	"github.com/Uddoo/mihomo-smart-selector/internal/governance"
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
		if s.governance != nil {
			if inventory, at := s.governance.SubscriptionInventory(); inventory != nil {
				raw = filterSubscriptionOverview(raw, inventory, at.Unix())
			}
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
			writeSubscriptionError(w, id, http.StatusBadGateway, err)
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
			if result.Deleted {
				writeJSON(w, http.StatusBadGateway, map[string]any{"id": id, "deleted": true, "error": err.Error()})
				return
			}
			writeSubscriptionError(w, id, http.StatusConflict, err)
			return
		}
		writeJSON(w, http.StatusOK, result)
	}
}

func writeSubscriptionError(w http.ResponseWriter, id string, status int, err error) {
	if errors.Is(err, governance.ErrSubscriptionNotFound) {
		writeJSON(w, http.StatusNotFound, map[string]string{"id": id, "code": "subscription_not_found", "error": err.Error()})
		return
	}
	if errors.Is(err, governance.ErrSubscriptionProtected) {
		status = http.StatusForbidden
	}
	writeError(w, status, err.Error())
}

// Filter only Open-Box rows older than the reconciled panel inventory. The
// overview timestamp is regenerated every tick, so compare source refresh.at.
func filterSubscriptionOverview(raw []byte, inventory map[string]string, at int64) []byte {
	var doc map[string]json.RawMessage
	var rows []json.RawMessage
	if json.Unmarshal(raw, &doc) != nil || json.Unmarshal(doc["subscriptions"], &rows) != nil {
		return raw
	}
	kept := rows[:0]
	for _, item := range rows {
		var row struct {
			ID      string `json:"id"`
			Kind    string `json:"kind"`
			Refresh struct {
				At int64 `json:"at"`
			} `json:"refresh"`
		}
		if json.Unmarshal(item, &row) == nil && row.Kind == "openbox" && row.ID != "" && row.Refresh.At <= at {
			if _, present := inventory[row.ID]; !present {
				continue
			}
		}
		kept = append(kept, item)
	}
	if len(kept) == len(rows) {
		return raw
	}
	doc["subscriptions"], _ = json.Marshal(kept)
	filtered, _ := json.Marshal(doc)
	return filtered
}

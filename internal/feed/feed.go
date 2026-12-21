package feed

import (
	"crypto/subtle"
	"encoding/json"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"
)

type Publication struct {
	At      int64          `json:"at"`
	Expires int64          `json:"expires"`
	Counts  map[string]int `json:"counts"`
	Total   int            `json:"total"`
	Cooling int            `json:"cooling"`
	Openbox string         `json:"openbox,omitempty"`
	SR      string         `json:"sr,omitempty"`
}

// Fresh reports whether a publication-derived metadata document is still
// within the evidence window used by the feed publisher.
func Fresh(at, expires, now int64) bool {
	return at > 0 && at <= now && expires > now && expires > at && expires-at <= 1200
}

func ServeHTTP(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "private, no-store")
	dir := os.Getenv("STEWARD_FEED_DIR")
	if dir == "" || r.Method != "GET" || r.URL.RawQuery != "" {
		http.NotFound(w, r)
		return
	}
	admin := r.URL.Path == "/api/v1/subscriptions"
	kind := ""
	if !admin {
		parts := strings.Split(r.URL.Path, "/")
		if len(parts) != 5 || (parts[3] != "openbox" && parts[3] != "sr") {
			http.NotFound(w, r)
			return
		}
		kind = parts[3]
		a, _ := os.ReadFile(filepath.Join(dir, "openbox.key"))
		b, _ := os.ReadFile(filepath.Join(dir, "sr.key"))
		x, y := strings.TrimSpace(string(a)), strings.TrimSpace(string(b))
		key := x
		if kind == "sr" {
			key = y
		}
		if len(x) < 32 || len(y) < 32 || x == y || subtle.ConstantTimeCompare([]byte(key), []byte(parts[4])) != 1 {
			http.NotFound(w, r)
			return
		}
	}
	raw, err := os.ReadFile(filepath.Join(dir, "current.json"))
	var snap Publication
	now := time.Now().Unix()
	if err != nil || json.Unmarshal(raw, &snap) != nil || snap.At > now || snap.Expires <= now || snap.Expires-snap.At > 1200 || snap.Total < 1 || snap.Counts["ALL"] < 1 || !strings.HasPrefix(snap.Openbox, "proxies:\n  - ") || snap.SR == "" {
		http.Error(w, "feed unavailable", 503)
		return
	}
	if admin {
		snap.Openbox = ""
		snap.SR = ""
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(snap)
		return
	}
	if kind == "sr" {
		w.Header().Set("Content-Type", "text/plain; charset=utf-8")
		w.Write([]byte(snap.SR))
		return
	}
	w.Header().Set("Content-Type", "application/yaml")
	w.Write([]byte(snap.Openbox))
}

// ServeMeta exposes the explainable selection manifest to the authenticated API
// layer without ever returning proxy credentials.
func ServeMeta(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "private, no-store")
	dir := os.Getenv("STEWARD_FEED_DIR")
	if dir == "" || r.Method != http.MethodGet || r.URL.RawQuery != "" {
		http.NotFound(w, r)
		return
	}
	raw, err := os.ReadFile(filepath.Join(dir, "publication.json"))
	if err != nil {
		http.Error(w, "publication unavailable", http.StatusServiceUnavailable)
		return
	}
	var freshness struct {
		At      int64          `json:"at"`
		Expires int64          `json:"expires"`
		Counts  map[string]int `json:"counts"`
		Total   int            `json:"total"`
	}
	if json.Unmarshal(raw, &freshness) != nil || !Fresh(freshness.At, freshness.Expires, time.Now().Unix()) || freshness.Total < 1 || freshness.Counts["ALL"] < 1 {
		http.Error(w, "publication unavailable", http.StatusServiceUnavailable)
		return
	}
	var meta map[string]any
	if json.Unmarshal(raw, &meta) != nil {
		http.Error(w, "publication unavailable", http.StatusServiceUnavailable)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(meta)
}

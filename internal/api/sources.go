package api

import (
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync"
	"unicode/utf8"
)

var sourceLock sync.Mutex
var sourceDomain = regexp.MustCompile(`^([a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+[a-zA-Z]{2,63}$`)

type inputSource struct {
	ID      string `json:"id"`
	Name    string `json:"name"`
	URL     string `json:"url"`
	Kind    string `json:"kind,omitempty"`
	Enabled bool   `json:"enabled"`
	Refresh int64  `json:"refresh,omitempty"`
}
type inputList struct {
	Sources  []inputSource `json:"sources"`
	Required []string      `json:"required"`
}
type sourceAction struct {
	Revision, Action, ID, Name, URL string
	Enabled                         *bool
}
type sourceStats struct{ At, Next, Until, Errors, Candidates, Healthy, Refresh int64 }
type sourceSubscription struct {
	ID         string `json:"id"`
	Name       string `json:"name"`
	Host       string `json:"host"`
	Enabled    bool   `json:"enabled"`
	NodeCount  int64  `json:"nodeCount"`
	Candidates int64  `json:"candidates"`
	Healthy    int64  `json:"healthy"`
	Tested     int64  `json:"tested"`
	Failed     int64  `json:"failed"`
}
type sourceRow struct {
	sourceStats
	Subscriptions []sourceSubscription `json:"subscriptions"`
}

func validSource(raw string) bool {
	u, err := url.ParseRequestURI(raw)
	if err != nil || len(raw) > 4096 || !strings.HasPrefix(raw, "https://") || u.User != nil || strings.ContainsAny(raw, "#\\ \r\n\t") || u.Port() != "" && u.Port() != "443" || !sourceDomain.MatchString(u.Hostname()) || net.ParseIP(u.Hostname()) != nil || strings.HasPrefix(u.Path, "/sub/v1/") {
		return false
	}
	for _, c := range raw {
		if c < 33 || c > 126 {
			return false
		}
	}
	return true
}
func saveInputs(path string, c inputList) error {
	f, err := os.CreateTemp(filepath.Dir(path), ".inputs-*")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	err = json.NewEncoder(f).Encode(c)
	if err == nil {
		// Subscription URLs may contain private tokens; only the service UID needs access.
		err = f.Chmod(0600)
	}
	if err == nil {
		err = f.Sync()
	}
	closeErr := f.Close()
	if err != nil {
		return err
	}
	if closeErr != nil {
		return closeErr
	}
	return os.Rename(f.Name(), path)
}
func changeInput(c *inputList, a sourceAction) string {
	i := -1
	for j, x := range c.Sources {
		if x.ID == a.ID {
			i = j
		}
	}
	if a.Action != "add" && i < 0 {
		return "订阅源已变更，请刷新"
	}
	switch a.Action {
	case "remove":
		c.Sources = append(c.Sources[:i], c.Sources[i+1:]...)
	case "refresh":
		if !c.Sources[i].Enabled {
			return "请先启用订阅源"
		}
		c.Sources[i].Refresh++
	case "add", "edit":
		var x inputSource
		if a.Action == "add" {
			if len(c.Sources) >= 32 {
				return "最多保存 32 个源"
			}
			var id [16]byte
			if _, err := rand.Read(id[:]); err != nil {
				return "请稍后重试"
			}
			x.ID = hex.EncodeToString(id[:])
			x.Enabled = true
		} else {
			x = c.Sources[i]
		}
		if a.Enabled != nil {
			x.Enabled = *a.Enabled
		}
		if a.Name != "" {
			x.Name = strings.TrimSpace(a.Name)
		}
		if x.Name == "" || utf8.RuneCountInString(x.Name) > 48 || strings.ContainsAny(x.Name, "\n\r\t") || strings.Contains(x.Name, "://") {
			return "请填写 1 至 48 字的名称，不要填地址"
		}
		if a.URL != "" {
			x.URL = strings.TrimSpace(a.URL)
		}
		if !validSource(x.URL) {
			return "请使用公网 HTTPS 域名的 Clash 订阅，端口 443，无跳转或片段"
		}
		for j, y := range c.Sources {
			if i != j && y.URL == x.URL {
				return "此订阅地址已存在"
			}
		}
		if i < 0 {
			c.Sources = append(c.Sources, x)
		} else {
			c.Sources[i] = x
		}
	default:
		return "未知操作"
	}
	for _, x := range c.Sources {
		if x.Enabled {
			return ""
		}
	}
	return "请先启用其他源，至少保留一个启用的订阅"
}
func (s *Server) manageSources(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "private, no-store")
	if s.config.APIToken == "" || subtle.ConstantTimeCompare([]byte(r.Header.Get("Authorization")), []byte("Bearer "+s.config.APIToken)) != 1 {
		http.Error(w, "unauthorized", 401)
		return
	}
	root := os.Getenv("STEWARD_FEED_DIR")
	if root == "" || r.URL.RawQuery != "" {
		http.NotFound(w, r)
		return
	}
	if r.Method != "GET" && r.Method != "POST" {
		http.Error(w, "method", 405)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	if r.URL.Path == "/api/v1/subscriptions/links" {
		if r.Method != "GET" {
			http.Error(w, "method", 405)
			return
		}
		links := map[string]string{}
		for _, kind := range []string{"openbox", "sr"} {
			b, e := os.ReadFile(filepath.Join(root, kind+".key"))
			k := strings.TrimSpace(string(b))
			if e != nil || len(k) < 32 || strings.ContainsAny(k, "/?#") {
				http.Error(w, "unavailable", 503)
				return
			}
			links[kind] = "/sub/v1/" + kind + "/" + k
		}
		json.NewEncoder(w).Encode(links)
		return
	}
	var a sourceAction
	if r.Method == "POST" {
		dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 16384))
		dec.DisallowUnknownFields()
		if r.Header.Get("Content-Type") != "application/json" || dec.Decode(&a) != nil || dec.Decode(new(any)) != io.EOF {
			http.Error(w, "invalid", 400)
			return
		}
	}
	sourceLock.Lock()
	defer sourceLock.Unlock()
	path := filepath.Join(root, "managed", "sources.json")
	raw, err := os.ReadFile(path)
	var c inputList
	if err != nil || json.Unmarshal(raw, &c) != nil || c.Sources == nil {
		http.Error(w, "unavailable", 503)
		return
	}
	if r.Method == "POST" {
		if a.Revision != fmt.Sprintf("%x", sha256.Sum256(raw)) {
			http.Error(w, "conflict", 409)
			return
		}
		if msg := changeInput(&c, a); msg != "" {
			w.WriteHeader(422)
			json.NewEncoder(w).Encode(map[string]string{"message": msg})
			return
		}
		if saveInputs(path, c) != nil {
			http.Error(w, "write failed", 503)
			return
		}
		raw, err = os.ReadFile(path)
		if err != nil {
			http.Error(w, "read failed", 503)
			return
		}
	}
	var stat struct {
		Revision string
		Rows     map[string]sourceRow
	}
	b, _ := os.ReadFile(filepath.Join(root, "summary.json"))
	json.Unmarshal(b, &stat)
	rev := fmt.Sprintf("%x", sha256.Sum256(raw))
	rows := []map[string]any{}
	readonly := []map[string]any{}
	for _, x := range c.Sources {
		u, err := url.Parse(x.URL)
		if err != nil {
			http.Error(w, "invalid source", 503)
			return
		}
		row := map[string]any{"id": x.ID, "name": x.Name, "host": u.Hostname(), "kind": x.Kind, "enabled": x.Enabled}
		if v, ok := stat.Rows[x.ID]; ok && stat.Revision == rev && x.Enabled {
			row["stats"] = v.sourceStats
			// Open-Box subscriptions disabled in Open-Box are still read by
			// Steward; list them read-only so the panel can flag the ones with
			// no usable node instead of hiding them.
			for _, sub := range v.Subscriptions {
				if sub.Enabled || sub.ID == "" {
					continue
				}
				readonly = append(readonly, map[string]any{
					"id": "openbox:" + sub.ID, "name": sub.Name, "host": sub.Host,
					"kind": "openbox-sub", "enabled": false, "readonly": true,
					"stats": map[string]any{"At": v.At, "Next": v.Next, "Until": v.Until, "Errors": 0,
						"Candidates": sub.Candidates, "Healthy": sub.Healthy, "Tested": sub.Tested,
						"Failed": sub.Failed, "Refresh": 0},
				})
			}
		}
		rows = append(rows, row)
	}
	rows = append(rows, readonly...)
	json.NewEncoder(w).Encode(map[string]any{"revision": rev, "sources": rows, "pending": rev != stat.Revision})
}

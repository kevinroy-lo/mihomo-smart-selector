package api

import (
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
	"syscall"
	"time"

	"github.com/Uddoo/mihomo-smart-selector/internal/feed"
)

type customProbeTarget struct {
	Name           string `json:"name"`
	URL            string `json:"url"`
	ExpectedStatus int    `json:"expected_status"`
	TimeoutMS      int    `json:"timeout_ms"`
}

type probePolicy struct {
	ID            string              `json:"id"`
	Name          string              `json:"name"`
	Region        string              `json:"region,omitempty"`
	Services      []string            `json:"services"`
	CustomTargets []customProbeTarget `json:"custom_targets"`
	Keep          int                 `json:"keep"`
	PerSource     int                 `json:"per_source"`
	BatchSize     int                 `json:"batch_size"`
	Enabled       bool                `json:"enabled"`
}

type policyDocument struct {
	Revision string        `json:"revision"`
	Policies []probePolicy `json:"policies"`
}

var policyIDPattern = regexp.MustCompile(`^[A-Z][A-Z0-9_-]{0,15}$`)
var subscriptionIDPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`)
var policyServices = map[string]bool{"youtube": true, "spotify": true, "chatgpt": true, "gemini": true, "claude": true}
var policyRegions = map[string]bool{"US": true, "HK": true, "JP": true, "SG": true, "TW": true, "KR": true, "UK": true, "DE": true, "CN": true}

const (
	maxCustomProbeTargets = 8
	minProbeTimeoutMS     = 500
	maxProbeTimeoutMS     = 15000
	maxProbeURLLength     = 2048
)

func defaultPolicies() []probePolicy {
	return []probePolicy{
		{ID: "ALL", Name: "全局高可用", Services: []string{}, CustomTargets: []customProbeTarget{}, Keep: 30, PerSource: 15, BatchSize: 12, Enabled: true},
		{ID: "AI", Name: "AI 通用", Services: []string{"chatgpt", "gemini", "claude"}, CustomTargets: []customProbeTarget{}, Keep: 15, PerSource: 8, BatchSize: 12, Enabled: true},
		{ID: "YOUTUBE", Name: "YouTube", Services: []string{"youtube"}, CustomTargets: []customProbeTarget{}, Keep: 10, PerSource: 5, BatchSize: 12, Enabled: true},
		{ID: "SPOTIFY", Name: "Spotify", Services: []string{"spotify"}, CustomTargets: []customProbeTarget{}, Keep: 15, PerSource: 8, BatchSize: 12, Enabled: true},
		{ID: "US", Name: "美国", Region: "US", Services: []string{}, CustomTargets: []customProbeTarget{}, Keep: 15, PerSource: 8, BatchSize: 12, Enabled: true},
		{ID: "HK", Name: "香港", Region: "HK", Services: []string{}, CustomTargets: []customProbeTarget{}, Keep: 15, PerSource: 8, BatchSize: 12, Enabled: true},
		{ID: "JP", Name: "日本", Region: "JP", Services: []string{}, CustomTargets: []customProbeTarget{}, Keep: 15, PerSource: 8, BatchSize: 12, Enabled: true},
		{ID: "SG", Name: "新加坡", Region: "SG", Services: []string{}, CustomTargets: []customProbeTarget{}, Keep: 15, PerSource: 8, BatchSize: 12, Enabled: true},
		{ID: "TW", Name: "台湾", Region: "TW", Services: []string{}, CustomTargets: []customProbeTarget{}, Keep: 15, PerSource: 8, BatchSize: 12, Enabled: true},
	}
}

func policiesPath() string {
	return filepath.Join(os.Getenv("STEWARD_FEED_DIR"), "managed", "policies.json")
}
func batchPath() string { return filepath.Join(os.Getenv("STEWARD_FEED_DIR"), "managed", "batch.json") }
func runPath() string {
	return filepath.Join(os.Getenv("STEWARD_FEED_DIR"), "managed", "run-request.json")
}

const staleBatchAfter = 30 * time.Minute

func acquireRunLock() (*os.File, error) {
	path := filepath.Join(filepath.Dir(runPath()), "run.lock")
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		return nil, err
	}
	file, err := os.OpenFile(path, os.O_CREATE|os.O_RDWR, 0600)
	if err != nil {
		return nil, err
	}
	if err := syscall.Flock(int(file.Fd()), syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		_ = file.Close()
		return nil, err
	}
	return file, nil
}
func releaseRunLock(file *os.File) {
	if file == nil {
		return
	}
	_ = syscall.Flock(int(file.Fd()), syscall.LOCK_UN)
	_ = file.Close()
}
func poolPath() string { return filepath.Join(os.Getenv("STEWARD_FEED_DIR"), "pool.json") }

func writeAtomicJSON(path string, value any, mode os.FileMode) error {
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		return err
	}
	f, err := os.CreateTemp(filepath.Dir(path), ".steward-*")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	if err := f.Chmod(mode); err != nil {
		f.Close()
		return err
	}
	encErr := json.NewEncoder(f).Encode(value)
	if encErr == nil {
		encErr = f.Sync()
	}
	closeErr := f.Close()
	if encErr != nil {
		return encErr
	}
	if closeErr != nil {
		return closeErr
	}
	return os.Rename(f.Name(), path)
}

func policyDigest(raw []byte) string {
	sum := sha256.Sum256(raw)
	return hex.EncodeToString(sum[:])
}

func loadPolicyDocument() (policyDocument, []byte, error) {
	path := policiesPath()
	raw, err := os.ReadFile(path)
	if os.IsNotExist(err) {
		if err := writeAtomicJSON(path, map[string]any{"policies": defaultPolicies()}, 0644); err != nil {
			return policyDocument{}, nil, err
		}
		raw, err = os.ReadFile(path)
	}
	if err != nil {
		return policyDocument{}, nil, err
	}
	if len(raw) > 65536 {
		return policyDocument{}, nil, fmt.Errorf("policy document too large")
	}
	var stored struct {
		Policies []probePolicy `json:"policies"`
	}
	decoder := json.NewDecoder(strings.NewReader(string(raw)))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&stored); err != nil {
		return policyDocument{}, nil, err
	}
	if err := decoder.Decode(&struct{}{}); err != io.EOF {
		return policyDocument{}, nil, fmt.Errorf("invalid trailing policy data")
	}
	if err := validatePolicies(stored.Policies); err != nil {
		return policyDocument{}, nil, err
	}
	document := policyDocument{Policies: stored.Policies}
	document.Revision = policyDigest(raw)
	return document, raw, nil
}

func validateCustomProbeTarget(target *customProbeTarget) error {
	target.Name = strings.TrimSpace(target.Name)
	target.URL = strings.TrimSpace(target.URL)
	if target.Name == "" || len([]rune(target.Name)) > 48 || strings.ContainsAny(target.Name, "\r\n	") {
		return fmt.Errorf("自定义目标名称需为 1..48 个字符")
	}
	if target.URL == "" || len(target.URL) > maxProbeURLLength {
		return fmt.Errorf("自定义目标 URL 无效")
	}
	parsed, err := url.Parse(target.URL)
	if err != nil || parsed.Scheme != "https" || parsed.Host == "" || parsed.User != nil || parsed.Fragment != "" {
		return fmt.Errorf("自定义目标只支持公网 HTTPS URL")
	}
	if parsed.Port() != "" && parsed.Port() != "443" {
		return fmt.Errorf("自定义目标端口必须为 443")
	}
	host := strings.ToLower(parsed.Hostname())
	if host == "" || host == "localhost" || strings.HasSuffix(host, ".local") || strings.HasSuffix(host, ".lan") || strings.HasSuffix(host, ".internal") || strings.HasSuffix(host, ".home.arpa") {
		return fmt.Errorf("自定义目标必须使用公网主机名")
	}
	if ip := net.ParseIP(host); ip != nil && (!ip.IsGlobalUnicast() || ip.IsPrivate() || ip.IsLoopback() || ip.IsLinkLocalUnicast() || ip.IsUnspecified() || ip.IsMulticast()) {
		return fmt.Errorf("自定义目标不能指向内网地址")
	}
	if target.ExpectedStatus == 0 {
		target.ExpectedStatus = http.StatusOK
	}
	if target.ExpectedStatus < 100 || target.ExpectedStatus > 599 {
		return fmt.Errorf("自定义目标期望状态码需为 100..599")
	}
	if target.TimeoutMS == 0 {
		target.TimeoutMS = 3500
	}
	if target.TimeoutMS < minProbeTimeoutMS || target.TimeoutMS > maxProbeTimeoutMS {
		return fmt.Errorf("自定义目标超时需为 %d..%d 毫秒", minProbeTimeoutMS, maxProbeTimeoutMS)
	}
	return nil
}

func validatePolicies(policies []probePolicy) error {
	if len(policies) < 1 || len(policies) > 16 {
		return fmt.Errorf("策略数量必须在 1..16")
	}
	seen := map[string]bool{}
	hasAll := false
	for i := range policies {
		p := &policies[i]
		p.ID = strings.ToUpper(strings.TrimSpace(p.ID))
		p.Name = strings.TrimSpace(p.Name)
		p.Region = strings.ToUpper(strings.TrimSpace(p.Region))
		if !policyIDPattern.MatchString(p.ID) || seen[p.ID] {
			return fmt.Errorf("策略标识无效或重复")
		}
		seen[p.ID] = true
		if p.ID == "ALL" {
			if !p.Enabled {
				return fmt.Errorf("ALL 策略不能停用")
			}
			hasAll = true
		}
		if p.Name == "" || len([]rune(p.Name)) > 32 {
			return fmt.Errorf("策略名称需为 1..32 个字符")
		}
		if p.Region != "" && !policyRegions[p.Region] {
			return fmt.Errorf("不支持的地区：%s", p.Region)
		}
		if p.Keep < 1 || p.Keep > 128 {
			return fmt.Errorf("每个策略保留节点数需为 1..128")
		}
		if p.PerSource < 1 || p.PerSource > 128 {
			return fmt.Errorf("单一来源节点上限需为 1..128")
		}
		if p.BatchSize < 1 || p.BatchSize > 100 {
			return fmt.Errorf("每批测试数需为 1..100")
		}
		unique := map[string]bool{}
		cleanServices := make([]string, 0, len(p.Services))
		for _, service := range p.Services {
			service = strings.ToLower(strings.TrimSpace(service))
			if !policyServices[service] || unique[service] {
				return fmt.Errorf("策略 %s 的测试服务无效或重复", p.ID)
			}
			unique[service] = true
			cleanServices = append(cleanServices, service)
		}
		p.Services = cleanServices
		if p.Services == nil {
			p.Services = []string{}
		}
		if len(p.CustomTargets) > maxCustomProbeTargets {
			return fmt.Errorf("策略 %s 最多配置 %d 个自定义测试目标", p.ID, maxCustomProbeTargets)
		}
		seenTargets := map[string]bool{}
		seenTargetNames := map[string]bool{}
		cleanTargets := make([]customProbeTarget, 0, len(p.CustomTargets))
		for i := range p.CustomTargets {
			target := p.CustomTargets[i]
			if err := validateCustomProbeTarget(&target); err != nil {
				return fmt.Errorf("策略 %s 的第 %d 个自定义目标无效：%w", p.ID, i+1, err)
			}
			nameKey := strings.ToLower(target.Name)
			targetKey := target.URL + "\x00" + fmt.Sprint(target.ExpectedStatus) + "\x00" + fmt.Sprint(target.TimeoutMS)
			if seenTargets[targetKey] || seenTargetNames[nameKey] {
				return fmt.Errorf("策略 %s 的自定义测试目标重复", p.ID)
			}
			seenTargets[targetKey] = true
			seenTargetNames[nameKey] = true
			cleanTargets = append(cleanTargets, target)
		}
		p.CustomTargets = cleanTargets
	}
	if !hasAll {
		return fmt.Errorf("必须保留 ALL 全局高可用策略")
	}
	return nil
}

func (s *Server) managePolicies(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "private, no-store")
	if s.config.APIToken == "" || subtleToken(r, s.config.APIToken) != 1 {
		http.Error(w, "unauthorized", http.StatusUnauthorized)
		return
	}
	if os.Getenv("STEWARD_FEED_DIR") == "" || r.URL.RawQuery != "" {
		http.NotFound(w, r)
		return
	}
	if r.URL.Path == "/api/v1/policies/run" {
		if r.Method != http.MethodPost {
			http.Error(w, "method", 405)
			return
		}
		var payload struct {
			PolicyID string `json:"policy_id"`
		}
		if !decodeJSON(w, r, &payload) {
			return
		}
		payload.PolicyID = strings.ToUpper(strings.TrimSpace(payload.PolicyID))
		if !policyIDPattern.MatchString(payload.PolicyID) {
			http.Error(w, "策略标识无效", http.StatusUnprocessableEntity)
			return
		}
		lock, err := acquireRunLock()
		if err != nil {
			if err == syscall.EWOULDBLOCK || err == syscall.EAGAIN {
				http.Error(w, "已有批次正在执行或提交", http.StatusConflict)
			} else {
				http.Error(w, "无法锁定测速批次", http.StatusServiceUnavailable)
			}
			return
		}
		defer releaseRunLock(lock)
		document, _, err := loadPolicyDocument()
		if err != nil {
			http.Error(w, "unavailable", 503)
			return
		}
		var selected *probePolicy
		for i := range document.Policies {
			if document.Policies[i].ID == payload.PolicyID {
				selected = &document.Policies[i]
				break
			}
		}
		if selected == nil || !selected.Enabled {
			http.Error(w, "策略不存在或已停用", 422)
			return
		}
		if raw, err := os.ReadFile(batchPath()); err == nil {
			var status struct {
				Status    string `json:"status"`
				StartedAt int64  `json:"started_at"`
			}
			if err := json.Unmarshal(raw, &status); err != nil {
				http.Error(w, "无法读取测速状态", http.StatusServiceUnavailable)
				return
			}
			if status.Status == "running" && (status.StartedAt <= 0 || time.Since(time.Unix(status.StartedAt, 0)) < staleBatchAfter) {
				http.Error(w, "已有批次正在执行", 409)
				return
			}
		} else if !os.IsNotExist(err) {
			http.Error(w, "无法读取测速状态", http.StatusServiceUnavailable)
			return
		}
		if _, err := os.Stat(runPath()); err == nil {
			http.Error(w, "已有测速批次等待执行", http.StatusConflict)
			return
		} else if !os.IsNotExist(err) {
			http.Error(w, "无法读取测速队列", http.StatusServiceUnavailable)
			return
		}
		request := map[string]any{"policy_id": selected.ID, "requested_at": time.Now().UTC()}
		if err := writeAtomicJSON(runPath(), request, 0644); err != nil {
			http.Error(w, "无法提交测速批次", 503)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusAccepted)
		_ = json.NewEncoder(w).Encode(map[string]any{"queued": true, "policy_id": selected.ID})
		return
	}
	if r.URL.Path != "/api/v1/policies" {
		http.NotFound(w, r)
		return
	}
	sourceLock.Lock()
	defer sourceLock.Unlock()
	switch r.Method {
	case http.MethodGet:
		document, _, err := loadPolicyDocument()
		if err != nil {
			http.Error(w, "无法读取策略", 503)
			return
		}
		var batch any
		if raw, err := os.ReadFile(batchPath()); err == nil {
			_ = json.Unmarshal(raw, &batch)
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{"revision": document.Revision, "policies": document.Policies, "batch": batch, "probe_status": readPolicyProbeStatus()})
	case http.MethodPut:
		var payload struct {
			Revision string        `json:"revision"`
			Policies []probePolicy `json:"policies"`
		}
		dec := json.NewDecoder(http.MaxBytesReader(w, r.Body, 65536))
		dec.DisallowUnknownFields()
		if r.Header.Get("Content-Type") != "application/json" {
			http.Error(w, "invalid", 400)
			return
		}
		if err := dec.Decode(&payload); err != nil {
			http.Error(w, "invalid", 400)
			return
		}
		if err := dec.Decode(&struct{}{}); err != io.EOF {
			http.Error(w, "invalid trailing policy data", 400)
			return
		}
		document, _, err := loadPolicyDocument()
		if err != nil {
			http.Error(w, "unavailable", 503)
			return
		}
		if payload.Revision != document.Revision {
			http.Error(w, "conflict", 409)
			return
		}
		if err := validatePolicies(payload.Policies); err != nil {
			w.WriteHeader(422)
			_ = json.NewEncoder(w).Encode(map[string]string{"message": err.Error()})
			return
		}
		if err := writeAtomicJSON(policiesPath(), map[string]any{"policies": payload.Policies}, 0644); err != nil {
			http.Error(w, "write failed", 503)
			return
		}
		saved, _, err := loadPolicyDocument()
		if err != nil {
			http.Error(w, "read failed", 503)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(map[string]any{"revision": saved.Revision, "policies": saved.Policies})
	default:
		http.Error(w, "method", 405)
	}
}

type publicPoolNode struct {
	ID                  string   `json:"id"`
	Name                string   `json:"name"`
	SubscriptionIDs     []string `json:"subscription_ids,omitempty"`
	Source              string   `json:"source"`
	SourceClass         string   `json:"source_class"`
	Region              string   `json:"region"`
	Protocol            string   `json:"protocol"`
	Score               *float64 `json:"score"`
	DelayMS             int      `json:"delay_ms"`
	SuccessRate         *float64 `json:"success_rate"`
	Policies            []string `json:"policies"`
	LastProbe           int64    `json:"last_probe"`
	Health              string   `json:"health"`
	VerifiedPolicies    []string `json:"verified_policies"`
	CandidatePolicies   []string `json:"candidate_policies"`
	Attempts            int      `json:"attempts"`
	Successes           int      `json:"successes"`
	ConsecutiveFailures int      `json:"consecutive_failures"`
	Role                string   `json:"role,omitempty"`
}

type publicPool struct {
	At            int64            `json:"at"`
	Total         int              `json:"total"`
	Nodes         []publicPoolNode `json:"nodes"`
	StandbyTotal  int              `json:"standby_total"`
	Standby       []publicPoolNode `json:"standby"`
	StandbyLimits map[string]int   `json:"standby_limits"`
}

func readPublicPool() (publicPool, error) {
	raw, err := os.ReadFile(poolPath())
	if err != nil {
		return publicPool{}, err
	}
	if len(raw) > 2<<20 {
		return publicPool{}, fmt.Errorf("pool document too large")
	}
	var pool publicPool
	decoder := json.NewDecoder(strings.NewReader(string(raw)))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&pool); err != nil {
		return publicPool{}, err
	}
	if err := decoder.Decode(&struct{}{}); err != io.EOF {
		return publicPool{}, fmt.Errorf("invalid trailing pool data")
	}
	if pool.Total < 0 || pool.Total != len(pool.Nodes) || len(pool.Nodes) > 2048 {
		return publicPool{}, fmt.Errorf("invalid pool shape")
	}
	seen := map[string]bool{}
	for _, node := range pool.Nodes {
		if !regexp.MustCompile(`^[a-f0-9]{16,64}$`).MatchString(node.ID) || seen[node.ID] {
			return publicPool{}, fmt.Errorf("invalid pool node id")
		}
		seen[node.ID] = true
		if node.Name == "" || len([]rune(node.Name)) > 160 || strings.ContainsAny(node.Name, "\r\n	") {
			return publicPool{}, fmt.Errorf("invalid pool node name")
		}
		if node.Health == "" {
			node.Health = "candidate"
		}
		if node.Health != "verified" && node.Health != "candidate" {
			return publicPool{}, fmt.Errorf("invalid pool health")
		}
		if len(node.VerifiedPolicies) > 16 || len(node.CandidatePolicies) > 16 || node.Attempts < 0 || node.Successes < 0 || node.Successes > node.Attempts || node.ConsecutiveFailures < 0 {
			return publicPool{}, fmt.Errorf("invalid pool health evidence")
		}
		if len(node.SubscriptionIDs) > 16 {
			return publicPool{}, fmt.Errorf("invalid pool subscription ids")
		}
		for _, id := range node.SubscriptionIDs {
			if !subscriptionIDPattern.MatchString(id) {
				return publicPool{}, fmt.Errorf("invalid pool subscription id")
			}
		}
		if node.Source == "" || len([]rune(node.Source)) > 128 || strings.ContainsAny(node.Source, "\r\n	") {
			return publicPool{}, fmt.Errorf("invalid pool source")
		}
		if len([]rune(node.Region)) > 32 || strings.ContainsAny(node.Region, "\r\n	") || node.Protocol == "" || len([]rune(node.Protocol)) > 32 || strings.ContainsAny(node.Protocol, "\r\n	") {
			return publicPool{}, fmt.Errorf("invalid pool metadata")
		}
		if node.Score != nil && *node.Score < 0 || node.DelayMS < 0 || node.DelayMS > 120000 {
			return publicPool{}, fmt.Errorf("invalid pool metrics")
		}
		if node.SuccessRate != nil && (*node.SuccessRate < 0 || *node.SuccessRate > 1) || node.LastProbe < 0 {
			return publicPool{}, fmt.Errorf("invalid pool evidence")
		}
		if len(node.Policies) < 1 || len(node.Policies) > 16 {
			return publicPool{}, fmt.Errorf("invalid pool policies")
		}
		policySeen := map[string]bool{}
		for _, policy := range node.Policies {
			if !policyIDPattern.MatchString(policy) || policySeen[policy] {
				return publicPool{}, fmt.Errorf("invalid pool policy")
			}
			policySeen[policy] = true
		}
	}
	return pool, nil
}

func (s *Server) listPool(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "private, no-store")
	if s.config.APIToken == "" || subtleToken(r, s.config.APIToken) != 1 {
		writeError(w, http.StatusUnauthorized, "unauthorized")
		return
	}
	if r.Method != http.MethodGet || os.Getenv("STEWARD_FEED_DIR") == "" {
		writeError(w, http.StatusMethodNotAllowed, "method not allowed")
		return
	}
	pool, err := readPublicPool()
	if err != nil {
		writeError(w, http.StatusServiceUnavailable, "unavailable")
		return
	}
	if !feed.Fresh(pool.At, pool.At+1200, time.Now().Unix()) {
		writeError(w, http.StatusServiceUnavailable, "unavailable")
		return
	}
	writeJSON(w, http.StatusOK, pool)
}
func subtleToken(r *http.Request, token string) int {
	if subtle.ConstantTimeCompare([]byte(r.Header.Get("Authorization")), []byte("Bearer "+token)) == 1 {
		return 1
	}
	return 0
}

package governance

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"strings"
	"time"
)

type ApplyRequest struct {
	Confirm  bool              `json:"confirm"`
	Bindings map[string]string `json:"bindings,omitempty"`
}

type ApplyResult struct {
	ProfileBackup string            `json:"profile_backup,omitempty"`
	Groups        []string          `json:"groups"`
	Bound         map[string]string `json:"bound,omitempty"`
	Backup        string            `json:"backup"`
	Verified      bool              `json:"verified"`
}

func writesEnabled() bool { return strings.EqualFold(os.Getenv("GOVERNANCE_APPLY"), "true") }

func stewardID(policyID string) string {
	var b strings.Builder
	for _, r := range policyID {
		if r == '-' || r == '_' || (r >= '0' && r <= '9') || (r >= 'a' && r <= 'z') || (r >= 'A' && r <= 'Z') {
			b.WriteRune(r)
		}
	}
	id := b.String()
	if id == "" {
		id = "group"
	}
	return "steward-" + id
}

// Apply creates or updates only steward-* static pools from fresh healthy
// recommendations, optionally rebinding named routing policies to them. The
// previous groups and profile are snapshotted first; every other group and
// policy field is preserved verbatim.
func (m *Manager) Apply(ctx context.Context, req ApplyRequest) (ApplyResult, error) {
	return m.apply(ctx, req, false)
}
func (m *Manager) apply(ctx context.Context, req ApplyRequest, automatic bool) (ApplyResult, error) {
	m.applyMu.Lock()
	defer m.applyMu.Unlock()
	if !writesEnabled() {
		return ApplyResult{}, errString("生产写入未启用（GOVERNANCE_APPLY!=true）")
	}
	if !req.Confirm {
		return ApplyResult{}, errString("需要 confirm=true 才会写入 Open-Box")
	}
	m.mu.Lock()
	policies := append([]Policy(nil), m.state.Policies...)
	ready := m.settings.Enabled && m.connected && m.updatedAt != nil && time.Since(*m.updatedAt) < freshWindow
	m.mu.Unlock()
	if automatic && !ready {
		return ApplyResult{}, errString("目录未就绪或治理已暂停，保留现场")
	}
	allow := map[string]bool{}
	for _, name := range strings.Split(os.Getenv("GOVERNANCE_SOURCES"), ",") {
		if name = strings.TrimSpace(name); name != "" {
			allow[name] = true
		}
	}
	now := time.Now().UTC()

	groupsRaw, err := m.client.getRaw(ctx, "/api/openbox/groups")
	if err != nil {
		return ApplyResult{}, fmt.Errorf("读取分组失败: %w", err)
	}
	groups, _ := groupsRaw["groups"].([]any)
	if len(groups) == 0 {
		return ApplyResult{}, errString("面板分组为空，拒绝写入")
	}
	var template map[string]any
	for _, item := range groups {
		g, ok := item.(map[string]any)
		if !ok || !strings.EqualFold(fmt.Sprint(g["type"]), "urltest") {
			continue
		}
		template = g
		break
	}
	if template == nil {
		return ApplyResult{}, errString("找不到可克隆的 url-test 模板，拒绝写入")
	}

	original, err := json.Marshal(groups)
	if err != nil {
		return ApplyResult{}, err
	}
	var before []any
	if err = json.Unmarshal(original, &before); err != nil {
		return ApplyResult{}, err
	}
	backup := ""

	byID := map[string]map[string]any{}
	byName := map[string]map[string]any{}
	for _, item := range groups {
		if g, ok := item.(map[string]any); ok {
			byID[fmt.Sprint(g["id"])] = g
			byName[fmt.Sprint(g["name"])] = g
		}
	}
	existing := map[string]bool{}
	for _, item := range groups {
		if g, ok := item.(map[string]any); ok {
			existing[fmt.Sprint(g["name"])] = true
		}
	}
	// New pools need a solid cross-source base; an existing pool is refreshed
	// with whatever is healthy so it never freezes at stale members.
	var desired []Policy
	for _, p := range policies {
		if len(allow) > 0 && !allow[p.SourceGroup] {
			continue
		}
		if hierarchyEnabled() && (p.Name == "所有-自动" || retiredPool("Steward-"+p.Name)) {
			continue
		}
		minHealthy, minProviders := 4, 2
		if existing["Steward-"+p.Name] {
			minHealthy, minProviders = 1, 1
		}
		if p.Enabled && p.HealthyMembers >= minHealthy && p.ProviderCount >= minProviders && len(p.Members) > 0 {
			desired = append(desired, p)
		}
	}
	if len(desired) == 0 {
		return ApplyResult{}, errString("没有满足条件的推荐策略（新建需≥4 个新鲜候选且≥2 个来源；已有池需≥1）")
	}
	if len(desired) > 8 {
		desired = desired[:8]
	}
	px, err := m.client.proxies(ctx)
	if err != nil || len(px) == 0 {
		return ApplyResult{}, errString("控制器不可读或为空，保留现场")
	}
	m.mu.Lock()
	missingShare := strings.TrimSpace(os.Getenv("GOVERNANCE_SHARE_TOKEN")) != "" && len(m.shareNames) == 0
	m.mu.Unlock()
	if missingShare {
		return ApplyResult{}, errString("手机分享目录不可读，保留现场")
	}
	var names []string
	for _, p := range desired {
		id := stewardID(p.ID)
		name := "Steward-" + p.Name
		base := template
		if existing, ok := byID[id]; ok {
			base = existing
		} else if existing, ok := byName[name]; ok {
			base = existing
			if existingID := fmt.Sprint(existing["id"]); existingID != "" && existingID != "<nil>" {
				id = existingID
			}
		}
		g := map[string]any{}
		for k, v := range base {
			g[k] = v
		}
		g["id"], g["name"] = id, name
		g["type"], g["mode"] = "urltest", "static"
		current := groupMembers(g["members"])
		members := m.refillMembers(p, current, px, now)
		if len(members) == 0 {
			return ApplyResult{}, fmt.Errorf("%s 没有新鲜可用候选，保留现场", name)
		}
		if automatic && existing[name] {
			if !strings.EqualFold(fmt.Sprint(base["type"]), "urltest") {
				return ApplyResult{}, errString("受管池类型已由人工调整，保留现场")
			}
			if base["enabled"] == false {
				return ApplyResult{}, errString("受管池已暂停，保留现场")
			}
			members = stableMembers(current, members)
		}
		g["members"] = toAny(members)
		g["keywords"] = []any{}
		g["subscriptionIds"] = []any{}
		g["interval"], g["tolerance"] = poolInterval(p), 50
		g["testUrl"] = "http://www.gstatic.com/generate_204"
		g["enabled"] = true
		if _, ok := byID[id]; ok {
			for k, v := range g {
				base[k] = v
			}
		} else {
			groups = append(groups, g)
		}
		byID[id] = base
		names = append(names, name)
	}
	groups = preserveHierarchy(before, reconcileHierarchy(groups))
	stewardNames := []string{}
	for _, item := range groups {
		if g, ok := item.(map[string]any); ok {
			if n := fmt.Sprint(g["name"]); strings.HasPrefix(n, "Steward-") {
				stewardNames = append(stewardNames, n)
			}
		}
	}
	if len(req.Bindings) > 0 {
		if _, err := m.planBindings(ctx, req.Bindings, stewardNames, nil); err != nil {
			return ApplyResult{}, err
		}
	}
	changed := !groupsEqual(before, groups) || m.pendingApply("/api/openbox/groups")
	if changed {
		backup, err = m.applySnapshot("groups", map[string]any{"groups": before})
		if err != nil {
			return ApplyResult{}, err
		}
		if err = m.writeManaged(ctx, "/api/openbox/groups", map[string]any{"groups": groups}); err != nil {
			return ApplyResult{}, fmt.Errorf("写分组失败: %w", err)
		}
		raw, e := m.client.getRaw(ctx, "/api/openbox/groups")
		if e != nil {
			return ApplyResult{}, fmt.Errorf("分组回读失败: %w", e)
		}
		got, ok := raw["groups"].([]any)
		if !ok || !groupsEqual(groups, got) {
			return ApplyResult{}, errString("分组回读内容不一致，保留重试")
		}
		if err = m.setApplyPending("/api/openbox/groups", false); err != nil {
			return ApplyResult{}, err
		}
	}
	result := ApplyResult{Groups: names, Backup: backup}
	if len(req.Bindings) > 0 {
		bound, err := m.planBindings(ctx, req.Bindings, stewardNames, &result)
		if err != nil {
			return result, err
		}
		result.Bound = bound
		m.mu.Lock()
		if m.state.Bindings == nil {
			m.state.Bindings = map[string]string{}
		}
		for policy, target := range bound {
			m.state.Bindings[policy] = target
		}
		_ = m.saveLocked()
		m.mu.Unlock()
	}
	result.Verified = true
	m.mu.Lock()
	m.appendEventLocked(now, "apply", "info", fmt.Sprintf("%s（核对 %d 个受管组、%d 项绑定）", result.writeSummary(), len(names), len(result.Bound)), "", "")
	_ = m.saveLocked()
	m.mu.Unlock()
	return result, nil
}

func (r ApplyResult) writeSummary() string {
	switch {
	case r.Backup != "" && r.ProfileBackup != "":
		return "已写入分组和策略"
	case r.Backup != "":
		return "仅写入分组"
	case r.ProfileBackup != "":
		return "仅写入策略"
	default:
		return "核对一致，未写入面板"
	}
}

func (m *Manager) planBindings(ctx context.Context, bindings map[string]string, validGroups []string, result *ApplyResult) (map[string]string, error) {
	allowed := map[string]bool{}
	for _, name := range validGroups {
		allowed[name] = true
	}
	raw, err := m.client.getRaw(ctx, "/api/openbox/profile")
	if err != nil {
		return nil, fmt.Errorf("读取 profile 失败: %w", err)
	}
	profile, ok := raw["profile"].(map[string]any)
	if !ok {
		return nil, errString("profile 结构异常，拒绝绑定")
	}
	routing, ok := profile["routing"].(map[string]any)
	if !ok {
		return nil, errString("routing 结构异常，拒绝绑定")
	}
	policies, ok := routing["policies"].([]any)
	if !ok {
		return nil, errString("policies 结构异常，拒绝绑定")
	}
	applied := map[string]string{}
	changed := false
	original, _ := json.Marshal(profile)
	for i, item := range policies {
		p, ok := item.(map[string]any)
		if !ok {
			continue
		}
		name := fmt.Sprint(p["name"])
		target, wanted := bindings[name]
		if !wanted {
			continue
		}
		if !allowed[target] {
			return applied, fmt.Errorf("绑定目标 %s 不是本次写入的 Steward 组", target)
		}
		if fmt.Sprint(p["default"]) != target {
			changed = true
		}
		p["default"] = target
		policies[i] = p
		applied[name] = target
	}
	if len(applied) != len(bindings) {
		return applied, errString("部分绑定未命中现有策略，拒绝写入")
	}
	if result == nil {
		return applied, nil
	}
	if !changed && !m.pendingApply("/api/openbox/profile") {
		return applied, nil
	}
	var before map[string]any
	_ = json.Unmarshal(original, &before)
	backup, err := m.applySnapshot("profile", map[string]any{"profile": before})
	if err != nil {
		return applied, err
	}
	routing["policies"] = policies
	profile["routing"] = routing
	if err := m.writeManaged(ctx, "/api/openbox/profile", profile); err != nil {
		return applied, fmt.Errorf("写 profile 失败: %w", err)
	}
	readback, err := m.client.getRaw(ctx, "/api/openbox/profile")
	if err != nil {
		return applied, fmt.Errorf("profile 回读失败: %w", err)
	}
	rb, _ := readback["profile"].(map[string]any)
	rr, _ := rb["routing"].(map[string]any)
	rp, _ := rr["policies"].([]any)
	got := map[string]string{}
	for _, item := range rp {
		if p, ok := item.(map[string]any); ok {
			got[fmt.Sprint(p["name"])] = fmt.Sprint(p["default"])
		}
	}
	for name, target := range applied {
		if got[name] != target {
			return applied, fmt.Errorf("绑定回读不一致：%s=%s，期望 %s", name, got[name], target)
		}
	}
	if err := m.setApplyPending("/api/openbox/profile", false); err != nil {
		return applied, err
	}
	result.ProfileBackup = backup
	return applied, nil
}

func toAny(list []string) []any {
	out := make([]any, 0, len(list))
	for _, v := range list {
		out = append(out, v)
	}
	return out
}

// poolInterval keeps a comfortable pool on a slower health check and a shaky
// one on a faster one: failover latency matters most exactly when members are
// failing. The floor stays at 60s so the kernel never becomes a probe storm.
func poolInterval(p Policy) string {
	if len(p.Members) == 0 {
		return "120s"
	}
	ratio := float64(p.HealthyMembers) / float64(len(p.Members))
	switch {
	case ratio < 0.5:
		return "60s"
	case ratio < 0.8 || len(p.Members) < 4:
		return "90s"
	default:
		return "120s"
	}
}

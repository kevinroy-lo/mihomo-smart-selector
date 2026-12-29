package governance

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"maps"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// ProtectedSubscriptions may never be deleted from the panel: the Steward
// output subscription is the feed Open-Box consumes, and the public source
// feeds the Steward candidate pool from SubsCheckPro.
var ProtectedSubscriptions = map[string]bool{
	"NodeSteward高可用":  true,
	"SubsCheckPro精选":  true,
	"SubsCheckPro 公益": true,
}

// ErrSubscriptionProtected is returned when a delete targets a protected row.
var ErrSubscriptionProtected = errors.New("该订阅受保护，不能从面板删除")

// ErrSubscriptionNotFound means a valid Open-Box inventory lacks the ID.
var ErrSubscriptionNotFound = errors.New("Open-Box 中已不存在这条订阅")

// SubscriptionDeleteResult is the readback after a delete, used by the panel
// to show what changed.
type SubscriptionDeleteResult struct {
	ID      string `json:"id"`
	Name    string `json:"name"`
	Deleted bool   `json:"deleted"`
}

func (c *openBoxClient) doJSON(ctx context.Context, method, path string, body any) ([]byte, error) {
	var reader io.Reader
	if body != nil {
		data, err := json.Marshal(body)
		if err != nil {
			return nil, err
		}
		reader = strings.NewReader(string(data))
	}
	for attempt := 0; attempt < 2; attempt++ {
		c.mu.Lock()
		cookies := append([]*http.Cookie(nil), c.cookies...)
		c.mu.Unlock()
		if len(cookies) == 0 {
			if err := c.login(ctx); err != nil {
				return nil, err
			}
			c.mu.Lock()
			cookies = append([]*http.Cookie(nil), c.cookies...)
			c.mu.Unlock()
		}
		u := *c.base
		if decoded, err := url.PathUnescape(path); err == nil {
			u.Path, u.RawPath = decoded, path
		} else {
			u.Path, u.RawPath = path, ""
		}
		req, err := http.NewRequestWithContext(ctx, method, u.String(), reader)
		if err != nil {
			return nil, err
		}
		if body != nil {
			req.Header.Set("Content-Type", "application/json")
		}
		for _, ck := range cookies {
			req.AddCookie(ck)
		}
		resp, err := c.http.Do(req)
		if err != nil {
			return nil, err
		}
		if resp.StatusCode == http.StatusUnauthorized && attempt == 0 {
			resp.Body.Close()
			c.mu.Lock()
			c.cookies = nil
			c.mu.Unlock()
			if body != nil {
				data, _ := json.Marshal(body)
				reader = strings.NewReader(string(data))
			}
			continue
		}
		defer resp.Body.Close()
		payload, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
		if resp.StatusCode < 200 || resp.StatusCode >= 300 {
			return nil, &panelHTTPError{Path: path, Status: resp.StatusCode, Detail: strings.TrimSpace(string(payload))}
		}
		return payload, nil
	}
	return nil, errors.New("面板鉴权失效且续期后仍被拒绝")
}

// RefreshSubscription asks Open-Box to re-fetch one subscription's content.
func (m *Manager) RefreshSubscription(ctx context.Context, id string) error {
	if m == nil || m.client == nil {
		return errors.New("节点治理未配置")
	}
	id = strings.TrimSpace(id)
	if id == "" {
		return errors.New("缺少订阅 ID")
	}
	_, err := m.client.doJSON(ctx, http.MethodPost, "/api/openbox/subscriptions/"+url.PathEscape(id)+"/refresh", map[string]any{})
	if err != nil {
		return m.subscriptionActionError(ctx, id, err)
	}
	if err := requestFeedSubscriptionRefresh(id); err != nil {
		return fmt.Errorf("订阅已刷新，但未通知 Feed: %w", err)
	}
	return nil
}

// A missing or malformed list is not proof of deletion. An explicit [] is.
func (m *Manager) lookupSubscription(ctx context.Context, id string) (*panelSub, error) {
	subs, err := m.client.subscriptions(ctx)
	if err != nil {
		return nil, err
	}
	if subs == nil {
		return nil, errors.New("Open-Box 未返回订阅清单")
	}
	for i := range subs {
		if strings.TrimSpace(subs[i].ID) == "" {
			return nil, errors.New("Open-Box 订阅清单缺少 ID")
		}
		if subs[i].ID == id {
			return &subs[i], nil
		}
	}
	return nil, nil
}

func (m *Manager) subscriptionActionError(ctx context.Context, id string, err error) error {
	var panelErr *panelHTTPError
	if errors.As(err, &panelErr) && panelErr.Status == http.StatusNotFound {
		// A 404 may refer to the upstream URL rather than the subscription.
		if sub, lookupErr := m.lookupSubscription(ctx, id); lookupErr == nil && sub == nil {
			return m.subscriptionMissing(id)
		}
	}
	return err
}

// SubscriptionInventory returns a copy of the last healthy reconciliation.
// An unavailable or suspect inventory must never hide rows from Feed.
func (m *Manager) SubscriptionInventory() (map[string]string, time.Time) {
	m.mu.Lock()
	defer m.mu.Unlock()
	if !m.settings.Enabled || !m.connected || m.updatedAt == nil || len(m.subNames) == 0 || time.Since(*m.updatedAt) > freshWindow {
		return nil, time.Time{}
	}
	if _, invalid := m.subNames[""]; invalid {
		return nil, time.Time{}
	}
	return maps.Clone(m.subNames), *m.updatedAt
}

func (m *Manager) subscriptionRemoved(id string) error {
	m.mu.Lock()
	delete(m.subNames, id)
	m.mu.Unlock()
	m.RequestReconcile()
	return requestFeedSubscriptionRefresh(id)
}

func (m *Manager) subscriptionMissing(id string) error {
	if err := m.subscriptionRemoved(id); err != nil {
		return fmt.Errorf("%w，未通知 Feed: %v", ErrSubscriptionNotFound, err)
	}
	return ErrSubscriptionNotFound
}

// requestFeedSubscriptionRefresh bridges an Open-Box catalog change to
// the publisher. The Feed process owns its catalog cache, so refreshing only
// Open-Box is otherwise invisible until the normal hourly refresh window.
func requestFeedSubscriptionRefresh(id string) error {
	root := strings.TrimSpace(os.Getenv("STEWARD_FEED_DIR"))
	if root == "" {
		return errors.New("Feed 目录未配置")
	}
	dir := filepath.Join(root, "managed")
	if err := os.MkdirAll(dir, 0700); err != nil {
		return fmt.Errorf("创建 Feed 刷新目录失败: %w", err)
	}
	path := filepath.Join(dir, "openbox-refresh-request.json")
	request := map[string]any{"subscription_ids": []string{id}, "at": time.Now().UTC().Format(time.RFC3339)}
	data, err := json.Marshal(request)
	if err != nil {
		return err
	}
	tmp, err := os.CreateTemp(dir, ".openbox-refresh-request-*")
	if err != nil {
		return fmt.Errorf("创建 Feed 刷新请求失败: %w", err)
	}
	tmpName := tmp.Name()
	defer os.Remove(tmpName)
	if err := tmp.Chmod(0600); err != nil {
		tmp.Close()
		return err
	}
	if _, err := tmp.Write(append(data, '\n')); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Sync(); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	if err := os.Rename(tmpName, path); err != nil {
		return fmt.Errorf("发布 Feed 刷新请求失败: %w", err)
	}
	return nil
}

// DeleteSubscription removes one subscription from Open-Box after the caller
// proves intent by echoing the exact subscription name.
func (m *Manager) DeleteSubscription(ctx context.Context, id, confirmName string) (SubscriptionDeleteResult, error) {
	if m == nil || m.client == nil {
		return SubscriptionDeleteResult{}, errors.New("节点治理未配置")
	}
	id = strings.TrimSpace(id)
	confirmName = strings.TrimSpace(confirmName)
	if id == "" || confirmName == "" {
		return SubscriptionDeleteResult{}, errors.New("需要订阅 ID 和确认名称")
	}
	target, err := m.lookupSubscription(ctx, id)
	if err != nil {
		return SubscriptionDeleteResult{}, err
	}
	if target == nil {
		return SubscriptionDeleteResult{}, m.subscriptionMissing(id)
	}
	if ProtectedSubscriptions[target.Name] {
		return SubscriptionDeleteResult{}, ErrSubscriptionProtected
	}
	if confirmName != target.Name {
		return SubscriptionDeleteResult{}, errors.New("确认名称与订阅名不一致")
	}
	if _, err := m.client.doJSON(ctx, http.MethodDelete, "/api/openbox/subscriptions/"+url.PathEscape(id), nil); err != nil {
		return SubscriptionDeleteResult{}, m.subscriptionActionError(ctx, id, err)
	}
	result := SubscriptionDeleteResult{ID: id, Name: target.Name}
	after, err := m.lookupSubscription(ctx, id)
	if err != nil {
		return result, fmt.Errorf("删除请求已发送，回读 Open-Box 失败，无法确认删除结果: %w", err)
	}
	if after != nil {
		return result, errors.New("Open-Box 仍报告该订阅，删除未生效")
	}
	result.Deleted = true
	m.audit(map[string]any{"at": time.Now().UTC().Format(time.RFC3339), "action": "subscription_delete",
		"id": id, "name": target.Name})
	if err := m.subscriptionRemoved(id); err != nil {
		return result, fmt.Errorf("订阅已删除，但未通知 Feed: %w", err)
	}
	return result, nil
}

func (m *Manager) audit(entry map[string]any) {
	dir := os.Getenv("GOVERNANCE_DATA_DIR")
	if dir == "" {
		return
	}
	path := filepath.Join(dir, "audit.jsonl")
	f, err := os.OpenFile(path, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0600)
	if err != nil {
		return
	}
	defer f.Close()
	line, err := json.Marshal(entry)
	if err == nil {
		_, _ = f.Write(append(line, '\n'))
	}
}

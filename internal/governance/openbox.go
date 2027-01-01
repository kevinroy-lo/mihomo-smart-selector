package governance

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"strings"
	"sync"
	"time"
)

// openBoxClient is the only caller of the panel. It uses the panel's documented
// cookie login, keeps the cookie in memory only, and never shells out.
// panelHTTPError carries the status code so callers can tell "this node timed
// out" (504/408) from "the panel had a problem" (400/5xx/transport).
type panelHTTPError struct {
	Path   string
	Status int
	Detail string
}

func (e *panelHTTPError) Error() string {
	if e.Detail != "" {
		return fmt.Sprintf("面板接口 %s 返回 HTTP %d：%s", e.Path, e.Status, e.Detail)
	}
	return fmt.Sprintf("面板接口 %s 返回 HTTP %d", e.Path, e.Status)
}

// nodeTimeoutError means the panel answered but the node produced no delay:
// that is a node-level failure, not an inconclusive probe.
type nodeTimeoutError struct{}

func (e *nodeTimeoutError) Error() string { return "探测返回非正延迟" }

type openBoxClient struct {
	base     *url.URL
	password string
	http     *http.Client
	mu       sync.Mutex
	cookies  []*http.Cookie
}

func newOpenBoxClient(base, password string) (*openBoxClient, error) {
	u, err := url.Parse(base)
	if err != nil || u.Host == "" || u.User != nil || u.RawQuery != "" || u.Fragment != "" || (u.Scheme != "http" && u.Scheme != "https") {
		return nil, errors.New("Open-Box 地址必须是无凭据的完整 HTTP(S) 地址")
	}
	return &openBoxClient{
		base:     u,
		password: password,
		http: &http.Client{
			// Open-Box 面板 apply 会重生成整份配置并重载内核；节点上千时
			// PUT /api/openbox/groups 实测可达 40s+，15s 会让每次写分组都超时。
			Timeout:   180 * time.Second,
			Transport: &http.Transport{Proxy: nil, DialContext: netDialer.DialContext, MaxIdleConnsPerHost: 4},
		},
	}, nil
}

func (c *openBoxClient) login(ctx context.Context) error {
	body := strings.NewReader(fmt.Sprintf(`{"password":%s}`, mustJSON(c.password)))
	u := *c.base
	u.Path = "/api/auth/login"
	u.RawPath = ""
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, u.String(), body)
	if err != nil {
		return err
	}
	req.Header.Set("Content-Type", "application/json")
	// Open-Box rejects cross-origin writes without same-origin headers.
	req.Header.Set("Origin", c.base.Scheme+"://"+c.base.Host)
	req.Header.Set("Referer", c.base.Scheme+"://"+c.base.Host+"/")
	resp, err := c.http.Do(req)
	if err != nil {
		return fmt.Errorf("面板连接失败: %w", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return fmt.Errorf("面板鉴权返回 HTTP %d", resp.StatusCode)
	}
	var payload struct {
		Authenticated bool `json:"authenticated"`
	}
	if err := json.NewDecoder(io.LimitReader(resp.Body, 8192)).Decode(&payload); err != nil || !payload.Authenticated {
		return errors.New("面板未确认鉴权成功")
	}
	c.mu.Lock()
	c.cookies = resp.Cookies()
	c.mu.Unlock()
	return nil
}

func (c *openBoxClient) get(ctx context.Context, path string, query url.Values, out any) error {
	for attempt := 0; attempt < 2; attempt++ {
		c.mu.Lock()
		haveCookie := len(c.cookies) > 0
		cookies := append([]*http.Cookie(nil), c.cookies...)
		c.mu.Unlock()
		if !haveCookie {
			if err := c.login(ctx); err != nil {
				return err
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
		u.RawQuery = query.Encode()
		req, err := http.NewRequestWithContext(ctx, http.MethodGet, u.String(), nil)
		if err != nil {
			return err
		}
		for _, ck := range cookies {
			req.AddCookie(ck)
		}
		resp, err := c.http.Do(req)
		if err != nil {
			return err
		}
		if resp.StatusCode == http.StatusUnauthorized && attempt == 0 {
			resp.Body.Close()
			c.mu.Lock()
			c.cookies = nil
			c.mu.Unlock()
			continue
		}
		defer resp.Body.Close()
		if resp.StatusCode != http.StatusOK {
			detail, _ := io.ReadAll(io.LimitReader(resp.Body, 512))
			return &panelHTTPError{Path: path, Status: resp.StatusCode, Detail: strings.TrimSpace(string(detail))}
		}
		return json.NewDecoder(io.LimitReader(resp.Body, 32<<20)).Decode(out)
	}
	return errors.New("面板鉴权失效且续期后仍被拒绝")
}

type panelGroup struct {
	ID              string   `json:"id"`
	Name            string   `json:"name"`
	Type            string   `json:"type"`
	Mode            string   `json:"mode"`
	Interval        string   `json:"interval"`
	Members         []string `json:"members"`
	TestURL         string   `json:"testUrl"`
	Keywords        []string `json:"keywords"`
	SubscriptionIDs []string `json:"subscriptionIds"`
	Enabled         *bool    `json:"enabled"`
}

type panelNode struct {
	Name           string `json:"name"`
	Region         string `json:"region"`
	Subscription   string `json:"subscription"`
	SubscriptionID string `json:"subscriptionId"`
}

type groupResponse struct {
	Groups          []panelGroup `json:"groups"`
	AvailableNodes  []panelNode  `json:"availableNodes"`
	AvailableGroups []string     `json:"availableGroups"`
	Subscriptions   []SubRecord  `json:"subscriptions"`
}

type panelSub struct {
	ID        string `json:"id"`
	Name      string `json:"name"`
	Enabled   *bool  `json:"enabled"`
	NodeCount int    `json:"nodeCount"`
	LastError string `json:"lastError"`
	UpdatedAt int64  `json:"updatedAt"`
}

type latencySample struct {
	Time  string `json:"time"`
	Delay int    `json:"delay"`
	URL   string `json:"url"`
}

type probeStats struct {
	Background int `json:"background"`
	Critical   int `json:"critical"`
	Running    int `json:"running"`
	Limit      int `json:"limit"`
}

type nodeInfo struct {
	Addresses map[string][]string `json:"addresses"`
	Port      int                 `json:"port"`
	Protocol  []string            `json:"protocol"`
}

func (c *openBoxClient) getRaw(ctx context.Context, path string) (map[string]any, error) {
	var out map[string]any
	err := c.get(ctx, path, nil, &out)
	return out, err
}

func (c *openBoxClient) put(ctx context.Context, path string, body any) error {
	data, err := json.Marshal(body)
	if err != nil {
		return err
	}
	for attempt := 0; attempt < 2; attempt++ {
		c.mu.Lock()
		cookies := append([]*http.Cookie(nil), c.cookies...)
		c.mu.Unlock()
		if len(cookies) == 0 {
			if err := c.login(ctx); err != nil {
				return err
			}
			c.mu.Lock()
			cookies = append([]*http.Cookie(nil), c.cookies...)
			c.mu.Unlock()
		}
		u := *c.base
		u.Path = path
		u.RawPath = ""
		req, err := http.NewRequestWithContext(ctx, http.MethodPut, u.String(), bytes.NewReader(data))
		if err != nil {
			return err
		}
		req.Header.Set("Content-Type", "application/json")
		for _, ck := range cookies {
			req.AddCookie(ck)
		}
		resp, err := c.http.Do(req)
		if err != nil {
			return err
		}
		if resp.StatusCode == http.StatusUnauthorized && attempt == 0 {
			resp.Body.Close()
			c.mu.Lock()
			c.cookies = nil
			c.mu.Unlock()
			continue
		}
		defer resp.Body.Close()
		if resp.StatusCode < 200 || resp.StatusCode >= 300 {
			detail, _ := io.ReadAll(io.LimitReader(resp.Body, 400))
			return fmt.Errorf("面板写入 %s 返回 HTTP %d %s", path, resp.StatusCode, strings.TrimSpace(string(detail)))
		}
		payload, err := io.ReadAll(io.LimitReader(resp.Body, (1<<20)+1))
		if err != nil || len(payload) > 1<<20 {
			return errors.New("面板写入响应不可读")
		}
		managed := path == "/api/openbox/groups" || path == "/api/openbox/profile"
		if len(bytes.TrimSpace(payload)) == 0 {
			if managed {
				return errors.New("面板未确认应用成功")
			}
			return nil
		}
		var reply struct {
			OK      *bool           `json:"ok"`
			Success *bool           `json:"success"`
			Error   json.RawMessage `json:"error"`
			Applied *struct {
				OK *bool `json:"ok"`
			} `json:"applied"`
		}
		if json.Unmarshal(payload, &reply) != nil {
			return errors.New("面板写入响应不是有效 JSON")
		}
		if (reply.OK != nil && !*reply.OK) || (reply.Success != nil && !*reply.Success) || (reply.Applied != nil && (reply.Applied.OK == nil || !*reply.Applied.OK)) {
			return errors.New("面板报告应用失败")
		}
		if e := string(bytes.TrimSpace(reply.Error)); e != "" && e != "null" && e != `""` && e != "false" {
			return errors.New("面板写入返回业务错误")
		}
		if managed && (reply.Applied == nil || reply.Applied.OK == nil || !*reply.Applied.OK) {
			return errors.New("面板未确认应用成功")
		}
		return nil
	}
	return errors.New("面板鉴权失效且续期后仍被拒绝")
}

func (c *openBoxClient) groups(ctx context.Context) (groupResponse, error) {
	var out groupResponse
	err := c.get(ctx, "/api/openbox/groups", nil, &out)
	return out, err
}

func (c *openBoxClient) subscriptions(ctx context.Context) ([]panelSub, error) {
	var out struct {
		Subscriptions []panelSub `json:"subscriptions"`
	}
	if err := c.get(ctx, "/api/openbox/subscriptions", nil, &out); err != nil {
		return nil, err
	}
	return out.Subscriptions, nil
}

// setSubscriptionEnabled toggles a source in Open-Box. Used only by the
// auto-quarantine pass; the URL and node list stay intact so it is reversible.
func (c *openBoxClient) setSubscriptionEnabled(ctx context.Context, id string, enabled bool) error {
	return c.put(ctx, "/api/openbox/subscriptions/"+url.PathEscape(id), map[string]any{"enabled": enabled})
}

func (c *openBoxClient) latencyHistory(ctx context.Context) (map[string][]latencySample, error) {
	var out struct {
		History map[string][]latencySample `json:"history"`
	}
	if err := c.get(ctx, "/api/openbox/latency-history", nil, &out); err != nil {
		return nil, err
	}
	return out.History, nil
}

func (c *openBoxClient) probeQueue(ctx context.Context) (probeStats, error) {
	var out probeStats
	err := c.get(ctx, "/api/controller/openbox/probes", nil, &out)
	return out, err
}

type controllerProxy struct {
	Now     string          `json:"now"`
	Type    string          `json:"type"`
	Alive   *bool           `json:"alive"`
	Hidden  *bool           `json:"hidden"`
	History []latencySample `json:"history"`
}

func (c *openBoxClient) proxies(ctx context.Context) (map[string]controllerProxy, error) {
	var out struct {
		Proxies map[string]controllerProxy `json:"proxies"`
	}
	err := c.get(ctx, "/api/controller/proxies", nil, &out)
	return out.Proxies, err
}

// proxiedConnections counts live connections whose chain leaves the machine,
// i.e. the LAN actually using the proxy right now.
func (c *openBoxClient) proxiedConnections(ctx context.Context) (int, error) {
	var out struct {
		Connections []struct {
			Chains []string `json:"chains"`
		} `json:"connections"`
	}
	if err := c.get(ctx, "/api/controller/connections", nil, &out); err != nil {
		return 0, err
	}
	n := 0
	for _, conn := range out.Connections {
		for _, chain := range conn.Chains {
			if chain != "" && chain != "DIRECT" && chain != "REJECT" {
				n++
				break
			}
		}
	}
	return n, nil
}

func (c *openBoxClient) selectGroup(ctx context.Context, group, member string) error {
	return c.put(ctx, "/api/controller/proxies/"+url.PathEscape(group), map[string]string{"name": member})
}

func (c *openBoxClient) nodeInfo(ctx context.Context, name string) (nodeInfo, error) {
	var out nodeInfo
	err := c.get(ctx, "/api/openbox/node-info/"+url.PathEscape(name), nil, &out)
	return out, err
}

// delay performs one bounded probe through the controller. Background priority
// keeps interactive panel requests ahead of governance work.
func (c *openBoxClient) delay(ctx context.Context, name, probeURL string, timeoutMS int) (int, error) {
	return c.delayExpected(ctx, name, probeURL, timeoutMS, 0)
}

func (c *openBoxClient) delayExpected(ctx context.Context, name, probeURL string, timeoutMS, expectedStatus int) (int, error) {
	var out struct {
		Delay int `json:"delay"`
	}
	query := url.Values{}
	query.Set("url", probeURL)
	query.Set("timeout", fmt.Sprint(timeoutMS))
	query.Set("priority", "background")
	if expectedStatus > 0 {
		query.Set("expected", fmt.Sprint(expectedStatus))
	}
	err := c.get(ctx, "/api/controller/proxies/"+url.PathEscape(name)+"/delay", query, &out)
	if err != nil {
		return 0, err
	}
	if out.Delay <= 0 {
		return 0, &nodeTimeoutError{}
	}
	return out.Delay, nil
}

func readPassword(file string) (string, error) {
	data, err := os.ReadFile(file)
	if err != nil {
		return "", errors.New("读取面板凭据文件失败")
	}
	pw := strings.TrimSpace(string(data))
	if pw == "" || strings.ContainsAny(pw, "\r\n") {
		return "", errors.New("面板凭据文件必须只包含一行非空密码")
	}
	return pw, nil
}

func mustJSON(s string) string {
	b, _ := json.Marshal(s)
	return string(b)
}

package governance

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func checkSubscriptionMarker(t *testing.T, want bool) {
	t.Helper()
	data, err := os.ReadFile(filepath.Join(os.Getenv("STEWARD_FEED_DIR"), "managed", "openbox-refresh-request.json"))
	if !want {
		if !os.IsNotExist(err) {
			t.Fatalf("unexpected marker %s, err=%v", data, err)
		}
		return
	}
	var request struct {
		IDs []string  `json:"subscription_ids"`
		At  time.Time `json:"at"`
	}
	if err != nil || json.Unmarshal(data, &request) != nil || len(request.IDs) != 1 || request.IDs[0] != "s1" || request.At.IsZero() {
		t.Fatalf("invalid marker %s, err=%v", data, err)
	}
}

func TestDeleteSubscriptionConfirmsBeforeNotifyingFeed(t *testing.T) {
	const present = `{"subscriptions":[{"id":"s1","name":"example"}]}`
	for _, tc := range []struct {
		name, after string
		deleted     bool
		feedFailure bool
	}{
		{"confirmed", `{"subscriptions":[]}`, true, false},
		{"still present", present, false, false},
		{"readback unavailable", "", false, false},
		{"missing list", `{}`, false, false},
		{"invalid row", `{"subscriptions":[{}]}`, false, false},
		{"notification failed", `{"subscriptions":[]}`, true, true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			t.Setenv("STEWARD_FEED_DIR", t.TempDir())
			if tc.feedFailure {
				t.Setenv("STEWARD_FEED_DIR", "")
			}
			m := newTestManager(t, &fakePanel{})
			m.connected, m.updatedAt = true, ptr(time.Now())
			m.subNames = map[string]string{"s1": "example", "s2": "other"}
			deleted := false
			m.client.cookies = []*http.Cookie{{Name: "ob", Value: "1"}}
			m.client.http.Transport = panelTransport{http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				switch r.Method + " " + r.URL.Path {
				case "GET /api/openbox/subscriptions":
					if !deleted {
						_, _ = w.Write([]byte(present))
					} else if tc.after == "" {
						w.WriteHeader(http.StatusServiceUnavailable)
					} else {
						_, _ = w.Write([]byte(tc.after))
					}
				case "DELETE /api/openbox/subscriptions/s1":
					deleted = true
					w.WriteHeader(http.StatusNoContent)
				default:
					t.Fatalf("unexpected %s %s", r.Method, r.URL.Path)
				}
			})}
			result, err := m.DeleteSubscription(context.Background(), "s1", "example")
			if !deleted || result.Deleted != tc.deleted || (err == nil) != (tc.deleted && !tc.feedFailure) {
				t.Fatalf("result=%+v err=%v", result, err)
			}
			if tc.feedFailure {
				if !strings.Contains(err.Error(), "已删除") {
					t.Fatal(err)
				}
			} else {
				checkSubscriptionMarker(t, tc.deleted)
			}
			inventory, _ := m.SubscriptionInventory()
			if (inventory["s1"] == "") != tc.deleted || inventory["s2"] != "other" || m.reconcileReq != tc.deleted {
				t.Fatalf("inventory=%v reconcile=%v", inventory, m.reconcileReq)
			}
			_, statErr := os.Stat(filepath.Join(m.stateDir, "audit.jsonl"))
			if (statErr == nil) != tc.deleted {
				t.Fatalf("audit: %v", statErr)
			}
		})
	}
}

func TestRefreshSubscriptionChecksOpenBoxNotFound(t *testing.T) {
	for _, tc := range []struct {
		name    string
		status  int
		list    string
		missing bool
	}{
		{"success", 200, "", false},
		{"deleted externally", 404, `{"subscriptions":[]}`, true},
		{"upstream URL missing", 404, `{"subscriptions":[{"id":"s1"}]}`, false},
		{"invalid inventory", 404, `{}`, false},
		{"panel error", 500, "", false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			t.Setenv("STEWARD_FEED_DIR", t.TempDir())
			m := newTestManager(t, &fakePanel{})
			m.client.cookies = []*http.Cookie{{Name: "ob", Value: "1"}}
			m.client.http.Transport = panelTransport{http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				switch {
				case r.Method == "POST" && r.URL.Path == "/api/openbox/subscriptions/s1/refresh":
					w.WriteHeader(tc.status)
				case tc.list != "" && r.Method == "GET" && r.URL.Path == "/api/openbox/subscriptions":
					_, _ = w.Write([]byte(tc.list))
				default:
					t.Fatalf("unexpected %s %s", r.Method, r.URL.Path)
				}
			})}
			err := m.RefreshSubscription(context.Background(), "s1")
			if errors.Is(err, ErrSubscriptionNotFound) != tc.missing || (err == nil) != (tc.status == 200) {
				t.Fatalf("err=%v", err)
			}
			checkSubscriptionMarker(t, tc.status == 200 || tc.missing)
		})
	}
}

func TestSubscriptionInventoryRequiresHealthyReconciliation(t *testing.T) {
	m := newTestManager(t, &fakePanel{subs: []panelSub{{ID: "s1", Name: "example"}}})
	if got, _ := m.SubscriptionInventory(); got != nil {
		t.Fatal("expected no inventory on startup")
	}
	m.reconcile(context.Background())
	got, at := m.SubscriptionInventory()
	if got["s1"] != "example" || at.IsZero() {
		t.Fatalf("inventory=%v at=%v", got, at)
	}
	delete(got, "s1")
	if m.subNames["s1"] == "" {
		t.Fatal("inventory aliases shared state")
	}
	m.fail("offline")
	if got, _ := m.SubscriptionInventory(); got != nil {
		t.Fatal("offline inventory must not suppress rows")
	}
}

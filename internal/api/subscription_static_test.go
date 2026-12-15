package api

import (
	"io/fs"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestSubscriptionPage(t *testing.T) {
	files, err := fs.Sub(embeddedStatic, "static")
	if err != nil {
		t.Fatal(err)
	}
	h, err := newStaticHandler(files)
	if err != nil {
		t.Fatal(err)
	}
	s := &Server{static: h}
	for path, marker := range map[string]string{
		"/":                          "Node Steward · 节点管家",
		"/subscriptions/manage.html": "/#/subscriptions",
		"/subscriptions/status.html": "status.js",
		"/subscriptions/status.js":   "/api/v1/subscriptions",
	} {
		w := httptest.NewRecorder()
		s.Handler().ServeHTTP(w, httptest.NewRequest("GET", path, nil))
		if w.Code != 200 || !strings.Contains(w.Body.String(), marker) {
			t.Errorf("%s status=%d missing %s", path, w.Code, marker)
		}
	}
}

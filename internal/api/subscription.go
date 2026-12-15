package api

import (
	"github.com/Uddoo/mihomo-smart-selector/internal/feed"
	"net/http"
)

func (s *Server) subscription(w http.ResponseWriter, r *http.Request) {
	feed.ServeHTTP(w, r)
}

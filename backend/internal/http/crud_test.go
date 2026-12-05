package http

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"uzspace/backend/internal/config"
)

func TestParsePage(t *testing.T) {
	cases := []struct {
		query      string
		limit, off int
		ok         bool
	}{
		{"", 50, 0, true},
		{"limit=10&offset=20", 10, 20, true},
		{"limit=200", 200, 0, true},
		{"limit=0", 0, 0, false},
		{"limit=201", 0, 0, false},
		{"limit=abc", 0, 0, false},
		{"offset=-1", 0, 0, false},
	}
	for _, c := range cases {
		w := httptest.NewRecorder()
		r := httptest.NewRequest("GET", "/api/aois?"+c.query, nil)
		pg, ok := parsePage(w, r)
		if ok != c.ok {
			t.Fatalf("%q: ok=%v want %v", c.query, ok, c.ok)
		}
		if ok && (pg.Limit != c.limit || pg.Offset != c.off) {
			t.Fatalf("%q: got %+v", c.query, pg)
		}
		if !ok && w.Code != http.StatusBadRequest {
			t.Fatalf("%q: status %d", c.query, w.Code)
		}
	}
}

func TestAuth(t *testing.T) {
	ok := http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(http.StatusNoContent) })
	s := &Server{cfg: config.Config{APIToken: "s3cret"}}
	h := s.auth(ok)
	cases := []struct {
		path, header string
		want         int
	}{
		{"/api/health", "", http.StatusNoContent},
		{"/api/aois", "", http.StatusUnauthorized},
		{"/api/aois", "Bearer wrong", http.StatusUnauthorized},
		{"/api/aois", "Basic s3cret", http.StatusUnauthorized},
		{"/api/aois", "Bearer s3cret", http.StatusNoContent},
	}
	for _, c := range cases {
		w := httptest.NewRecorder()
		r := httptest.NewRequest("GET", c.path, nil)
		if c.header != "" {
			r.Header.Set("Authorization", c.header)
		}
		h.ServeHTTP(w, r)
		if w.Code != c.want {
			t.Errorf("%s %q: status %d want %d", c.path, c.header, w.Code, c.want)
		}
	}
	// no token configured: everything is open
	open := (&Server{}).auth(ok)
	w := httptest.NewRecorder()
	open.ServeHTTP(w, httptest.NewRequest("GET", "/api/aois", nil))
	if w.Code != http.StatusNoContent {
		t.Errorf("open API: status %d", w.Code)
	}
}

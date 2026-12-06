// Package http contains routing, handlers, validation and middleware.
package http

import (
	"context"
	"encoding/json"
	"log/slog"
	"net/http"
	"time"

	"uzspace/backend/internal/config"
	"uzspace/backend/internal/queue"
	"uzspace/backend/internal/store"
)

type Server struct {
	cfg   config.Config
	store *store.Store
	queue *queue.Queue
}

func New(cfg config.Config, s *store.Store, q *queue.Queue) *Server {
	return &Server{cfg: cfg, store: s, queue: q}
}

// Handler builds the routing table wrapped in common middleware.
func (s *Server) Handler() http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /api/health", s.health)
	mux.HandleFunc("GET /api/metrics", s.metrics)
	mux.HandleFunc("POST /api/aois", s.createAOI)
	mux.HandleFunc("GET /api/aois", s.listAOIs)
	mux.HandleFunc("GET /api/aois/{id}", s.getAOI)
	mux.HandleFunc("PATCH /api/aois/{id}", s.renameAOI)
	mux.HandleFunc("DELETE /api/aois/{id}", s.deleteAOI)
	mux.HandleFunc("GET /api/aois/{id}/analyses/latest", s.latestAnalysis)
	mux.HandleFunc("GET /api/aois/{id}/timeseries", s.getTimeseries)
	mux.HandleFunc("POST /api/analyses", s.createAnalysis)
	mux.HandleFunc("GET /api/analyses", s.listAnalyses)
	mux.HandleFunc("POST /api/analyses/{id}/cancel", s.cancelAnalysis)
	mux.HandleFunc("GET /api/analyses/{id}", s.getAnalysis)
	mux.HandleFunc("GET /api/analyses/{id}/result", s.getAnalysisResult)
	mux.HandleFunc("POST /api/monitors", s.createMonitor)
	mux.HandleFunc("GET /api/monitors", s.listMonitors)
	mux.HandleFunc("GET /api/monitors/{id}", s.getMonitor)
	mux.HandleFunc("PATCH /api/monitors/{id}", s.updateMonitor)
	mux.HandleFunc("DELETE /api/monitors/{id}", s.deleteMonitor)
	mux.HandleFunc("GET /api/districts", s.listDistricts)
	mux.HandleFunc("GET /api/districts/{name}/result", s.getDistrictResult)
	mux.HandleFunc("GET /api/districts/{name}/loss", s.getDistrictLoss)
	mux.HandleFunc("GET /api/territory", s.territory)
	mux.HandleFunc("GET /api/dates", s.dates)
	mux.HandleFunc("GET /api/plots", s.plots)
	mux.HandleFunc("GET /api/aois/{id}/ndvi-analysis", s.ndviAnalysis)
	mux.HandleFunc("GET /api/ndvi-tasks/{id}", s.getNDVITask)
	mux.HandleFunc("GET /api/alerts", s.listAlerts)
	mux.HandleFunc("POST /api/alerts/read-all", s.markAllAlertsRead)
	mux.HandleFunc("PATCH /api/alerts/{id}", s.markAlertRead)
	return chain(mux, recoverer, logger, s.auth)
}

// health pings PostgreSQL and Redis; 503 if either is down.
func (s *Server) health(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), s.cfg.HealthTimeout)
	defer cancel()

	status := map[string]string{"postgres": "ok", "redis": "ok"}
	code := http.StatusOK
	if err := s.store.Ping(ctx); err != nil {
		status["postgres"] = "down"
		code = http.StatusServiceUnavailable
		slog.Warn("health: postgres", "err", err)
	}
	if err := s.queue.Ping(ctx); err != nil {
		status["redis"] = "down"
		code = http.StatusServiceUnavailable
		slog.Warn("health: redis", "err", err)
	}
	writeJSON(w, code, status)
}

const (
	resultCacheTTL   = time.Hour
	districtCacheTTL = 10 * time.Minute
)

// writeRaw sends an already encoded JSON body.
func writeRaw(w http.ResponseWriter, code int, body []byte) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_, _ = w.Write(body)
}

func writeJSON(w http.ResponseWriter, code int, v any) {
	// Encode first: a value JSON cannot represent (NaN, Inf) must become a 500, not a 200 with an empty body.
	body, err := json.Marshal(v)
	if err != nil {
		slog.Error("encode json", "err", err)
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusInternalServerError)
		_, _ = w.Write([]byte(`{"error":{"code":"internal","message":"internal error"}}` + "\n"))
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_, _ = w.Write(append(body, '\n'))
}

// writeError sends the unified error format {"error":{"code","message"}}.
func writeError(w http.ResponseWriter, httpCode int, code, message string) {
	writeJSON(w, httpCode, map[string]any{"error": map[string]string{"code": code, "message": message}})
}

type middleware func(http.Handler) http.Handler

func chain(h http.Handler, mws ...middleware) http.Handler {
	for i := len(mws) - 1; i >= 0; i-- {
		h = mws[i](h)
	}
	return h
}

func recoverer(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		defer func() {
			if rec := recover(); rec != nil {
				slog.Error("panic", "err", rec, "path", r.URL.Path)
				writeError(w, http.StatusInternalServerError, "internal", "internal error")
			}
		}()
		next.ServeHTTP(w, r)
	})
}

type statusWriter struct {
	http.ResponseWriter
	code int
}

func (w *statusWriter) WriteHeader(c int) { w.code = c; w.ResponseWriter.WriteHeader(c) }

func logger(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		sw := &statusWriter{ResponseWriter: w, code: http.StatusOK}
		next.ServeHTTP(sw, r)
		slog.Info("request", "method", r.Method, "path", r.URL.Path, "status", sw.code, "ms", time.Since(start).Milliseconds())
	})
}

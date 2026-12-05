package http

import (
	"crypto/subtle"
	"errors"
	"log/slog"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"

	"github.com/google/uuid"

	"uzspace/backend/internal/store"
)

const (
	defaultLimit = 50
	maxLimit     = 200
)

// parsePage reads ?limit=&offset= (limit 1..200, default 50).
func parsePage(w http.ResponseWriter, r *http.Request) (store.Page, bool) {
	pg := store.Page{Limit: defaultLimit}
	q := r.URL.Query()
	if v := q.Get("limit"); v != "" {
		n, err := strconv.Atoi(v)
		if err != nil || n < 1 || n > maxLimit {
			writeError(w, http.StatusBadRequest, "invalid_page", "limit must be between 1 and "+strconv.Itoa(maxLimit))
			return pg, false
		}
		pg.Limit = n
	}
	if v := q.Get("offset"); v != "" {
		n, err := strconv.Atoi(v)
		if err != nil || n < 0 {
			writeError(w, http.StatusBadRequest, "invalid_page", "offset must be a non-negative integer")
			return pg, false
		}
		pg.Offset = n
	}
	return pg, true
}

// writeList sends an array body and the total number of matching rows in X-Total-Count.
func writeList(w http.ResponseWriter, v any, total int) {
	w.Header().Set("X-Total-Count", strconv.Itoa(total))
	writeJSON(w, http.StatusOK, v)
}

// auth enforces the static bearer token (API_TOKEN) on /api except the health check.
func (s *Server) auth(next http.Handler) http.Handler {
	if s.cfg.APIToken == "" {
		return next
	}
	want := []byte(s.cfg.APIToken)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/api/health" || r.Method == http.MethodOptions {
			next.ServeHTTP(w, r)
			return
		}
		got, ok := strings.CutPrefix(r.Header.Get("Authorization"), "Bearer ")
		if !ok || subtle.ConstantTimeCompare([]byte(got), want) != 1 {
			w.Header().Set("WWW-Authenticate", `Bearer realm="uzspace"`)
			writeError(w, http.StatusUnauthorized, "unauthorized", "missing or invalid bearer token")
			return
		}
		next.ServeHTTP(w, r)
	})
}

// ---- AOIs ----

func (s *Server) getAOI(w http.ResponseWriter, r *http.Request) {
	id, ok := parseID(w, r)
	if !ok {
		return
	}
	a, err := s.store.GetAOI(r.Context(), id)
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "aoi_not_found", "area of interest not found")
		return
	}
	if err != nil {
		s.internal(w, "get aoi", err)
		return
	}
	writeJSON(w, http.StatusOK, a)
}

func (s *Server) renameAOI(w http.ResponseWriter, r *http.Request) {
	id, ok := parseID(w, r)
	if !ok {
		return
	}
	var req struct {
		Name string `json:"name"`
	}
	if err := decodeBody(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid_json", "request body is not valid JSON")
		return
	}
	name := strings.TrimSpace(req.Name)
	if name == "" {
		writeError(w, http.StatusBadRequest, "invalid_name", "name is required")
		return
	}
	if err := s.store.RenameAOI(r.Context(), id, name); err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeError(w, http.StatusNotFound, "aoi_not_found", "area of interest not found")
			return
		}
		s.internal(w, "rename aoi", err)
		return
	}
	a, err := s.store.GetAOI(r.Context(), id)
	if err != nil {
		s.internal(w, "get aoi", err)
		return
	}
	writeJSON(w, http.StatusOK, a)
}

func (s *Server) deleteAOI(w http.ResponseWriter, r *http.Request) {
	id, ok := parseID(w, r)
	if !ok {
		return
	}
	jobs, err := s.store.DeleteAOI(r.Context(), id)
	switch {
	case errors.Is(err, store.ErrNotFound):
		writeError(w, http.StatusNotFound, "aoi_not_found", "area of interest not found")
		return
	case errors.Is(err, store.ErrBusy):
		writeError(w, http.StatusConflict, "aoi_busy", "area has queued or running analyses: cancel them first")
		return
	case err != nil:
		s.internal(w, "delete aoi", err)
		return
	}
	for _, j := range jobs { // best effort: stale map layers are harmless
		dir := filepath.Join(s.cfg.ResultsDir, j.String())
		if err := os.RemoveAll(dir); err != nil {
			slog.Warn("remove layers", "dir", dir, "err", err)
		}
	}
	w.WriteHeader(http.StatusNoContent)
}

func (s *Server) latestAnalysis(w http.ResponseWriter, r *http.Request) {
	id, ok := parseID(w, r)
	if !ok {
		return
	}
	jobID, err := s.store.LatestDoneJob(r.Context(), id)
	if errors.Is(err, store.ErrNotFound) {
		exists, e := s.store.AOIExists(r.Context(), id)
		if e != nil {
			s.internal(w, "aoi exists", e)
			return
		}
		if !exists {
			writeError(w, http.StatusNotFound, "aoi_not_found", "area of interest not found")
		} else {
			writeError(w, http.StatusNotFound, "no_analysis", "area has no finished analysis yet")
		}
		return
	}
	if err != nil {
		s.internal(w, "latest done job", err)
		return
	}
	body, err := s.resultBody(r.Context(), jobID)
	if err != nil {
		s.internal(w, "build result", err)
		return
	}
	writeRaw(w, http.StatusOK, body)
}

// ---- Analyses ----

func (s *Server) listAnalyses(w http.ResponseWriter, r *http.Request) {
	pg, ok := parsePage(w, r)
	if !ok {
		return
	}
	var f store.JobFilter
	q := r.URL.Query()
	if v := q.Get("aoi_id"); v != "" {
		id, err := uuid.Parse(v)
		if err != nil {
			writeError(w, http.StatusBadRequest, "invalid_filter", "aoi_id must be a UUID")
			return
		}
		f.AOIID = &id
	}
	if v := q.Get("status"); v != "" {
		switch v {
		case "queued", "running", "done", "failed", "cancelled":
			f.Status = v
		default:
			writeError(w, http.StatusBadRequest, "invalid_filter", "status must be queued, running, done, failed or cancelled")
			return
		}
	}
	jobs, total, err := s.store.ListJobs(r.Context(), f, pg)
	if err != nil {
		s.internal(w, "list jobs", err)
		return
	}
	writeList(w, jobs, total)
}

func (s *Server) cancelAnalysis(w http.ResponseWriter, r *http.Request) {
	id, ok := parseID(w, r)
	if !ok {
		return
	}
	status, err := s.store.CancelJob(r.Context(), id)
	switch {
	case errors.Is(err, store.ErrNotFound):
		writeError(w, http.StatusNotFound, "job_not_found", "analysis not found")
	case errors.Is(err, store.ErrFinished):
		writeError(w, http.StatusConflict, "already_finished", "analysis is already "+status)
	case err != nil:
		s.internal(w, "cancel job", err)
	default:
		// queued -> cancelled at once; running -> still "running" until the worker stops at its next step
		writeJSON(w, http.StatusAccepted, map[string]any{"job_id": id, "status": status, "cancel_requested": true})
	}
}

// ---- Monitors ----

type patchMonitorReq struct {
	Active           *bool    `json:"active"`
	IntervalDays     *int     `json:"interval_days"`
	AlertThresholdHa *float64 `json:"alert_threshold_ha"`
}

func (s *Server) getMonitor(w http.ResponseWriter, r *http.Request) {
	id, ok := parseID(w, r)
	if !ok {
		return
	}
	m, err := s.store.GetMonitor(r.Context(), id)
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "monitor_not_found", "monitor not found")
		return
	}
	if err != nil {
		s.internal(w, "get monitor", err)
		return
	}
	writeJSON(w, http.StatusOK, m)
}

func (s *Server) updateMonitor(w http.ResponseWriter, r *http.Request) {
	id, ok := parseID(w, r)
	if !ok {
		return
	}
	var req patchMonitorReq
	if err := decodeBody(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid_json", "request body is not valid JSON")
		return
	}
	if req.Active == nil && req.IntervalDays == nil && req.AlertThresholdHa == nil {
		writeError(w, http.StatusBadRequest, "empty_patch", "provide active, interval_days or alert_threshold_ha")
		return
	}
	if req.IntervalDays != nil && (*req.IntervalDays < 1 || *req.IntervalDays > 365) {
		writeError(w, http.StatusBadRequest, "invalid_interval", "interval_days must be between 1 and 365")
		return
	}
	if req.AlertThresholdHa != nil && *req.AlertThresholdHa < 0 {
		writeError(w, http.StatusBadRequest, "invalid_threshold", "alert_threshold_ha must be >= 0")
		return
	}
	err := s.store.UpdateMonitor(r.Context(), id, store.MonitorPatch{
		Active: req.Active, IntervalDays: req.IntervalDays, AlertThresholdHa: req.AlertThresholdHa})
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "monitor_not_found", "monitor not found")
		return
	}
	if err != nil {
		s.internal(w, "update monitor", err)
		return
	}
	m, err := s.store.GetMonitor(r.Context(), id)
	if err != nil {
		s.internal(w, "get monitor", err)
		return
	}
	writeJSON(w, http.StatusOK, m)
}

func (s *Server) deleteMonitor(w http.ResponseWriter, r *http.Request) {
	id, ok := parseID(w, r)
	if !ok {
		return
	}
	if err := s.store.DeleteMonitor(r.Context(), id); err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeError(w, http.StatusNotFound, "monitor_not_found", "monitor not found")
			return
		}
		s.internal(w, "delete monitor", err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

// ---- Alerts ----

func (s *Server) markAllAlertsRead(w http.ResponseWriter, r *http.Request) {
	n, err := s.store.MarkAllAlertsRead(r.Context())
	if err != nil {
		s.internal(w, "mark all alerts read", err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"updated": n})
}

package http

import (
	"errors"
	"net/http"
	"strconv"

	"github.com/google/uuid"

	"uzspace/backend/internal/store"
)

type createMonitorReq struct {
	AOIID            string   `json:"aoi_id"`
	IntervalDays     int      `json:"interval_days"`
	AlertThresholdHa *float64 `json:"alert_threshold_ha"`
}

func (s *Server) createMonitor(w http.ResponseWriter, r *http.Request) {
	var req createMonitorReq
	if err := decodeBody(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid_json", "request body is not valid JSON")
		return
	}
	aoiID, err := uuid.Parse(req.AOIID)
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_aoi_id", "aoi_id must be a UUID")
		return
	}
	if req.IntervalDays < 1 || req.IntervalDays > 365 {
		writeError(w, http.StatusBadRequest, "invalid_interval", "interval_days must be between 1 and 365")
		return
	}
	if req.AlertThresholdHa == nil || *req.AlertThresholdHa < 0 {
		writeError(w, http.StatusBadRequest, "invalid_threshold", "alert_threshold_ha is required and must be >= 0")
		return
	}
	ok, err := s.store.AOIExists(r.Context(), aoiID)
	if err != nil {
		s.internal(w, "aoi exists", err)
		return
	}
	if !ok {
		writeError(w, http.StatusNotFound, "aoi_not_found", "area of interest not found")
		return
	}
	id, err := s.store.CreateMonitor(r.Context(), aoiID, req.IntervalDays, *req.AlertThresholdHa)
	if err != nil {
		s.internal(w, "create monitor", err)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]any{"id": id})
}

func (s *Server) listMonitors(w http.ResponseWriter, r *http.Request) {
	pg, ok := parsePage(w, r)
	if !ok {
		return
	}
	ms, total, err := s.store.ListMonitors(r.Context(), pg)
	if err != nil {
		s.internal(w, "list monitors", err)
		return
	}
	writeList(w, ms, total)
}

func (s *Server) listAlerts(w http.ResponseWriter, r *http.Request) {
	var isRead *bool
	if v := r.URL.Query().Get("is_read"); v != "" {
		b, err := strconv.ParseBool(v)
		if err != nil {
			writeError(w, http.StatusBadRequest, "invalid_filter", "is_read must be true or false")
			return
		}
		isRead = &b
	}
	pg, ok := parsePage(w, r)
	if !ok {
		return
	}
	alerts, total, err := s.store.ListAlerts(r.Context(), isRead, pg)
	if err != nil {
		s.internal(w, "list alerts", err)
		return
	}
	writeList(w, alerts, total)
}

func (s *Server) markAlertRead(w http.ResponseWriter, r *http.Request) {
	id, err := strconv.ParseInt(r.PathValue("id"), 10, 64)
	if err != nil || id < 1 {
		writeError(w, http.StatusBadRequest, "invalid_id", "id must be a positive integer")
		return
	}
	if err := s.store.MarkAlertRead(r.Context(), id); err != nil {
		if errors.Is(err, store.ErrNotFound) {
			writeError(w, http.StatusNotFound, "alert_not_found", "alert not found")
			return
		}
		s.internal(w, "mark alert read", err)
		return
	}
	w.WriteHeader(http.StatusNoContent)
}

package http

import (
	"context"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http"
	"strings"

	"github.com/google/uuid"

	"uzspace/backend/internal/store"
)

func decodeBody(r *http.Request, v any) error {
	r.Body = http.MaxBytesReader(nil, r.Body, 5<<20)
	dec := json.NewDecoder(r.Body)
	return dec.Decode(v)
}

func parseID(w http.ResponseWriter, r *http.Request) (uuid.UUID, bool) {
	id, err := uuid.Parse(r.PathValue("id"))
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_id", "id must be a UUID")
		return uuid.Nil, false
	}
	return id, true
}

// ---- AOIs ----

type createAOIReq struct {
	Name     string          `json:"name"`
	Geometry json.RawMessage `json:"geometry"`
}

func (s *Server) createAOI(w http.ResponseWriter, r *http.Request) {
	var req createAOIReq
	if err := decodeBody(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid_json", "request body is not valid JSON")
		return
	}
	if strings.TrimSpace(req.Name) == "" {
		writeError(w, http.StatusBadRequest, "invalid_name", "name is required")
		return
	}
	pc, err := s.store.CheckPolygon(r.Context(), string(req.Geometry))
	if err != nil {
		s.internal(w, "check polygon", err)
		return
	}
	switch {
	case !pc.IsPolygon:
		writeError(w, http.StatusBadRequest, "invalid_polygon", "geometry must be a GeoJSON Polygon")
		return
	case !pc.Valid:
		writeError(w, http.StatusBadRequest, "invalid_polygon", "polygon is self-intersecting or malformed")
		return
	case pc.AreaKm2 > s.cfg.MaxAreaKm2:
		writeError(w, http.StatusBadRequest, "area_too_large", "area exceeds the allowed limit")
		return
	}
	id, err := s.store.CreateAOI(r.Context(), req.Name, string(req.Geometry))
	if err != nil {
		s.internal(w, "create aoi", err)
		return
	}
	writeJSON(w, http.StatusCreated, map[string]any{"id": id})
}

func (s *Server) listAOIs(w http.ResponseWriter, r *http.Request) {
	pg, ok := parsePage(w, r)
	if !ok {
		return
	}
	aois, total, err := s.store.ListAOIs(r.Context(), pg)
	if err != nil {
		s.internal(w, "list aois", err)
		return
	}
	writeList(w, aois, total)
}

// ---- Analyses ----

type createAnalysisReq struct {
	AOIID        string `json:"aoi_id"`
	PeriodBefore string `json:"period_before"`
	PeriodAfter  string `json:"period_after"`
	Source       string `json:"source"`
}

func (s *Server) createAnalysis(w http.ResponseWriter, r *http.Request) {
	var req createAnalysisReq
	if err := decodeBody(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid_json", "request body is not valid JSON")
		return
	}
	if req.Source == "" {
		req.Source = "copernicus"
	}
	aoiID, err := uuid.Parse(req.AOIID)
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_aoi_id", "aoi_id must be a UUID")
		return
	}
	before, err := parsePeriod(req.PeriodBefore)
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_period", "period_before: "+err.Error())
		return
	}
	after, err := parsePeriod(req.PeriodAfter)
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_period", "period_after: "+err.Error())
		return
	}
	if err := validatePeriods(before, after); err != nil {
		writeError(w, http.StatusBadRequest, "invalid_period", err.Error())
		return
	}
	if !validSource(req.Source) {
		writeError(w, http.StatusBadRequest, "invalid_source", "source must be copernicus or local")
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

	// Cache: an identical finished analysis is returned immediately.
	if doneID, found, err := s.store.FindDoneJob(r.Context(), aoiID, before, after, req.Source, s.cfg.ModelVersion); err != nil {
		s.internal(w, "find done job", err)
		return
	} else if found {
		body, err := s.resultBody(r.Context(), doneID)
		if err != nil {
			s.internal(w, "build cached result", err)
			return
		}
		writeRaw(w, http.StatusOK, body)
		return
	}

	jobID, err := s.store.CreateJob(r.Context(), aoiID, before, after, req.Source, nil)
	if err != nil {
		s.internal(w, "create job", err)
		return
	}
	if err := s.queue.PushAnalysis(r.Context(), jobID.String()); err != nil {
		_ = s.store.FailJob(context.WithoutCancel(r.Context()), jobID, "could not enqueue job")
		s.internal(w, "enqueue", err)
		return
	}
	writeJSON(w, http.StatusAccepted, map[string]any{"job_id": jobID})
}

func (s *Server) getAnalysis(w http.ResponseWriter, r *http.Request) {
	id, ok := parseID(w, r)
	if !ok {
		return
	}
	job, err := s.store.GetJob(r.Context(), id)
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "job_not_found", "analysis not found")
		return
	}
	if err != nil {
		s.internal(w, "get job", err)
		return
	}
	writeJSON(w, http.StatusOK, job)
}

func (s *Server) getAnalysisResult(w http.ResponseWriter, r *http.Request) {
	id, ok := parseID(w, r)
	if !ok {
		return
	}
	job, err := s.store.GetJob(r.Context(), id)
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "job_not_found", "analysis not found")
		return
	}
	if err != nil {
		s.internal(w, "get job", err)
		return
	}
	if job.Status != "done" {
		writeError(w, http.StatusConflict, "not_ready", "analysis is "+job.Status+", result is not available")
		return
	}
	body, err := s.resultBody(r.Context(), id)
	if err != nil {
		s.internal(w, "build result", err)
		return
	}
	writeRaw(w, http.StatusOK, body)
}

// resultBody returns the JSON of a finished analysis, through the Redis response cache.
// A finished result never changes, so the entry only needs a TTL to bound memory.
func (s *Server) resultBody(ctx context.Context, id uuid.UUID) ([]byte, error) {
	key := "result:" + id.String()
	if b, ok := s.queue.CacheGet(ctx, key); ok {
		return b, nil
	}
	res, err := s.buildResult(ctx, id)
	if err != nil {
		return nil, err
	}
	b, err := json.Marshal(res)
	if err != nil {
		return nil, err
	}
	b = append(b, '\n')
	s.queue.CacheSet(ctx, key, b, resultCacheTTL)
	return b, nil
}

func (s *Server) buildResult(ctx context.Context, id uuid.UUID) (map[string]any, error) {
	r, err := s.store.GetResult(ctx, id)
	if err != nil {
		return nil, err
	}
	var layers map[string]any
	if err := json.Unmarshal(r.Layers, &layers); err != nil || layers == nil {
		layers = map[string]any{}
	}
	// The pipeline reports the bounds of the warped PNGs; the AOI bbox is only a fallback.
	if _, ok := layers["bounds"]; !ok {
		layers["bounds"] = r.Bounds
	}

	model := map[string]any{"version": nil}
	if r.ModelVersion != nil {
		model["version"] = *r.ModelVersion
	}
	out := map[string]any{
		"job_id":        r.JobID,
		"aoi_id":        r.AOIID,
		"period_before": formatPeriod(r.PeriodBefore),
		"period_after":  formatPeriod(r.PeriodAfter),
		"stats": map[string]any{
			"forest_area_ha": r.ForestAreaHa,
			"loss_area_ha":   r.LossAreaHa,
			"loss_percent":   r.LossPercent,
		},
		"polygons": r.Polygons,
		"layers":   layers,
		"model":    model,
	}
	if len(r.Warnings) > 0 && string(r.Warnings) != "[]" {
		out["warnings"] = r.Warnings
	}
	return out, nil
}

func (s *Server) getTimeseries(w http.ResponseWriter, r *http.Request) {
	id, ok := parseID(w, r)
	if !ok {
		return
	}
	exists, err := s.store.AOIExists(r.Context(), id)
	if err != nil {
		s.internal(w, "aoi exists", err)
		return
	}
	if !exists {
		writeError(w, http.StatusNotFound, "aoi_not_found", "area of interest not found")
		return
	}
	points, err := s.store.Timeseries(r.Context(), id)
	if err != nil {
		s.internal(w, "timeseries", err)
		return
	}
	writeJSON(w, http.StatusOK, points)
}

func (s *Server) internal(w http.ResponseWriter, what string, err error) {
	slog.Error(what, "err", err)
	writeError(w, http.StatusInternalServerError, "internal", "internal error")
}

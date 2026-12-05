package http

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"time"

	"github.com/google/uuid"

	"uzspace/backend/internal/store"
)

var imagerySource = map[string]any{
	"name":         "Copernicus Sentinel-2 L2A",
	"type":         "optical multispectral satellite imagery (surface reflectance)",
	"provider":     "ESA Copernicus, via the Copernicus Data Space Ecosystem (openEO)",
	"resolution_m": 10,
	"revisit_days": 5,
	"coverage":     "Central Asia (the platform accepts areas with the centre at 30-50 N, 50-90 E, up to 100 km2)",
	"limitations": []string{
		"Clouds, cloud shadow and snow are masked with the Scene Classification Layer; a date with less than 30% clear area is not offered.",
		"The 5-day revisit gives a few clear dates per month at best; winter scenes are mostly snow-covered.",
		"NDVI is a greenness index: it reflects vegetation vigour, not crop species, and saturates over dense canopy.",
		"Maps are stored at up to 640 px on the longest side, so zones are accurate to about one map pixel, not to the 10 m Sentinel pixel.",
	},
}

func (s *Server) optionalAOI(w http.ResponseWriter, r *http.Request) (*uuid.UUID, bool) {
	v := r.URL.Query().Get("aoi_id")
	if v == "" {
		return nil, true
	}
	id, err := uuid.Parse(v)
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_aoi_id", "aoi_id must be a UUID")
		return nil, false
	}
	return &id, true
}

// territory describes the monitored area: frame for the map and the imagery source.
func (s *Server) territory(w http.ResponseWriter, r *http.Request) {
	aoi, ok := s.optionalAOI(w, r)
	if !ok {
		return
	}
	t, err := s.store.GetTerritory(r.Context(), aoi)
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "aoi_not_found", "area of interest not found")
		return
	}
	if err != nil {
		s.internal(w, "territory", err)
		return
	}
	scenes, err := s.store.ListScenes(r.Context(), t.ID)
	if err != nil {
		s.internal(w, "list scenes", err)
		return
	}
	sc := map[string]any{"count": len(scenes), "first": nil, "last": nil}
	if len(scenes) > 0 {
		sc["first"], sc["last"] = scenes[0].Date.Format(ymd), scenes[len(scenes)-1].Date.Format(ymd)
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"id": t.ID, "name": t.Name, "area_km2": t.AreaKm2,
		"bbox":     []float64{t.West, t.South, t.East, t.North},
		"boundary": t.Geometry, "source": imagerySource, "scenes": sc,
	})
}

type sceneJSON struct {
	Date string `json:"date"`
	store.Scene
}

// dates lists the observation dates of an area with images and the allowed comparison pairs.
func (s *Server) dates(w http.ResponseWriter, r *http.Request) {
	aoi, ok := s.optionalAOI(w, r)
	if !ok {
		return
	}
	t, err := s.store.GetTerritory(r.Context(), aoi)
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "aoi_not_found", "area of interest not found")
		return
	}
	if err != nil {
		s.internal(w, "territory", err)
		return
	}
	scenes, err := s.store.ListScenes(r.Context(), t.ID)
	if err != nil {
		s.internal(w, "list scenes", err)
		return
	}
	items := make([]sceneJSON, 0, len(scenes))
	var bounds json.RawMessage
	for _, sc := range scenes {
		items = append(items, sceneJSON{Date: sc.Date.Format(ymd), Scene: sc})
		bounds = sc.Bounds
	}
	pairs := allowedPairs(scenes)
	if pairs == nil {
		pairs = []datePair{}
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"aoi_id": t.ID, "bounds": bounds, "scenes": items,
		"rules":       map[string]any{"min_gap_days": minPairGapDays, "max_cloud_pct": maxPairCloud},
		"pairs":       pairs,
		"recommended": recommend(scenes, pairs),
	})
}

// ndviAnalysis returns the NDVI change between two scene dates of an area (zones, images, series).
// 200 with the result, 202 while the worker computes it, 422 PAIR_UNAVAILABLE for dates without a scene.
func (s *Server) ndviAnalysis(w http.ResponseWriter, r *http.Request) {
	id, ok := parseID(w, r)
	if !ok {
		return
	}
	from, err1 := time.Parse(ymd, r.URL.Query().Get("from"))
	to, err2 := time.Parse(ymd, r.URL.Query().Get("to"))
	if err1 != nil || err2 != nil {
		writeError(w, http.StatusBadRequest, "invalid_date", "from and to are required, format YYYY-MM-DD")
		return
	}
	if !from.Before(to) {
		writeError(w, http.StatusBadRequest, "invalid_date", "from must be earlier than to")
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
	scenes, err := s.store.ListScenes(r.Context(), id)
	if err != nil {
		s.internal(w, "list scenes", err)
		return
	}
	have := map[string]float64{}
	for _, sc := range scenes {
		have[sc.Date.Format(ymd)] = sc.CloudPct
	}
	bad := func(d time.Time) bool {
		c, present := have[d.Format(ymd)]
		return !present || c > maxPairCloud
	}
	if bad(from) || bad(to) || int(to.Sub(from).Hours()/24) < minPairGapDays {
		pairs := nearestPairs(allowedPairs(scenes), from, to, 5)
		writeJSON(w, http.StatusUnprocessableEntity, map[string]any{"error": map[string]any{
			"code": "PAIR_UNAVAILABLE",
			"message": "no usable pair for these dates: both must be dates with a clear scene (cloud <= " +
				"60%) at least 30 days apart; see available_pairs",
			"available_pairs": append([]datePair{}, pairs...),
		}})
		return
	}
	s.ndviProduct(w, r, id, "analysis", &from, &to)
}

// plots returns land-cover plots of an area with NDVI dynamics, trend and priority.
func (s *Server) plots(w http.ResponseWriter, r *http.Request) {
	aoi, ok := s.optionalAOI(w, r)
	if !ok {
		return
	}
	t, err := s.store.GetTerritory(r.Context(), aoi)
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "aoi_not_found", "area of interest not found")
		return
	}
	if err != nil {
		s.internal(w, "territory", err)
		return
	}
	n, err := s.store.ListScenes(r.Context(), t.ID)
	if err != nil {
		s.internal(w, "list scenes", err)
		return
	}
	if len(n) < 3 {
		writeError(w, http.StatusConflict, "no_scenes", "the area has fewer than 3 observation dates; run an analysis first")
		return
	}
	s.ndviProduct(w, r, t.ID, "plots", nil, nil)
}

func (s *Server) getNDVITask(w http.ResponseWriter, r *http.Request) {
	id, ok := parseID(w, r)
	if !ok {
		return
	}
	t, err := s.store.GetNDVITask(r.Context(), id)
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "task_not_found", "task not found")
		return
	}
	if err != nil {
		s.internal(w, "get ndvi task", err)
		return
	}
	s.writeTask(w, t)
}

// ndviProduct serves a finished product, or starts / reports the worker task that makes it.
func (s *Server) ndviProduct(w http.ResponseWriter, r *http.Request, aoi uuid.UUID, kind string, d0, d1 *time.Time) {
	ctx := r.Context()
	t, err := s.store.FindNDVITask(ctx, aoi, kind, d0, d1)
	if errors.Is(err, store.ErrNotFound) {
		id, err := s.store.CreateNDVITask(ctx, aoi, kind, d0, d1)
		if err != nil {
			s.internal(w, "create ndvi task", err)
			return
		}
		if err := s.queue.PushNDVI(ctx, id.String()); err != nil {
			_ = s.store.FailNDVITask(context.WithoutCancel(ctx), id, "could not enqueue task")
			s.internal(w, "enqueue ndvi task", err)
			return
		}
		writeJSON(w, http.StatusAccepted, map[string]any{"task_id": id, "status": "queued"})
		return
	}
	if err != nil {
		s.internal(w, "find ndvi task", err)
		return
	}
	s.writeTask(w, t)
}

func (s *Server) writeTask(w http.ResponseWriter, t store.NDVITask) {
	switch t.Status {
	case "done":
		var doc map[string]any
		if err := json.Unmarshal(t.Result, &doc); err != nil || doc == nil {
			doc = map[string]any{}
		}
		doc["task_id"], doc["aoi_id"], doc["status"] = t.ID, t.AOIID, "done"
		doc["source"] = imagerySource
		writeJSON(w, http.StatusOK, doc)
	case "failed":
		msg := "task failed"
		if t.Error != nil {
			msg = *t.Error
		}
		writeJSON(w, http.StatusOK, map[string]any{"task_id": t.ID, "aoi_id": t.AOIID, "status": "failed", "error": msg})
	default:
		writeJSON(w, http.StatusAccepted, map[string]any{"task_id": t.ID, "status": t.Status})
	}
}

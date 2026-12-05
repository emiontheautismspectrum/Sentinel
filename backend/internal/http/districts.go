package http

import (
	"encoding/json"
	"errors"
	"net/http"
	"strconv"
	"strings"

	"uzspace/backend/internal/store"
)

// listDistricts serves the pre-computed Challenge 4 districts (computed offline, read-only here).
func (s *Server) listDistricts(w http.ResponseWriter, r *http.Request) {
	const key = "districts:list"
	if b, ok := s.queue.CacheGet(r.Context(), key); ok {
		writeRaw(w, http.StatusOK, b)
		return
	}
	ds, err := s.store.ListDistricts(r.Context())
	if err != nil {
		s.internal(w, "list districts", err)
		return
	}
	b, err := json.Marshal(ds)
	if err != nil {
		s.internal(w, "encode districts", err)
		return
	}
	b = append(b, '\n')
	s.queue.CacheSet(r.Context(), key, b, districtCacheTTL)
	writeRaw(w, http.StatusOK, b)
}

// getDistrictResult returns result.json (schema 1.1) of a district unchanged.
func (s *Server) getDistrictResult(w http.ResponseWriter, r *http.Request) {
	name := r.PathValue("name")
	if !store.ValidDistrictName(name) {
		writeError(w, http.StatusNotFound, "district_not_found", "district not found")
		return
	}
	key := "districts:result:" + name
	if b, ok := s.queue.CacheGet(r.Context(), key); ok {
		writeRaw(w, http.StatusOK, b)
		return
	}
	doc, err := s.store.GetDistrict(r.Context(), name)
	if errors.Is(err, store.ErrNotFound) {
		writeError(w, http.StatusNotFound, "district_not_found", "district not found")
		return
	}
	if err != nil {
		s.internal(w, "get district", err)
		return
	}
	s.queue.CacheSet(r.Context(), key, doc, districtCacheTTL)
	writeRaw(w, http.StatusOK, doc)
}

// getDistrictLoss serves the loss polygons of a district from PostGIS with filters:
// year (2019-2025; "undated" for polygons seen only in the long pair), cause, min_area_ha, bbox (w,s,e,n), limit.
func (s *Server) getDistrictLoss(w http.ResponseWriter, r *http.Request) {
	name := r.PathValue("name")
	if !store.ValidDistrictName(name) {
		writeError(w, http.StatusNotFound, "district_not_found", "district not found")
		return
	}
	ok, err := s.store.DistrictExists(r.Context(), name)
	if err != nil {
		s.internal(w, "district exists", err)
		return
	}
	if !ok {
		writeError(w, http.StatusNotFound, "district_not_found", "district not found")
		return
	}
	q := r.URL.Query()
	f := store.LossFilter{Limit: 5000}
	if v := q.Get("year"); v != "" {
		y, err := strconv.Atoi(v)
		if err != nil || y < 2000 || y > 2100 {
			writeError(w, http.StatusBadRequest, "invalid_filter", "year must be a four-digit year")
			return
		}
		f.Year = &y
	}
	switch c := q.Get("cause"); c {
	case "", "fire", "logging", "degradation":
		f.Cause = c
	default:
		writeError(w, http.StatusBadRequest, "invalid_filter", "cause must be fire, logging or degradation")
		return
	}
	if v := q.Get("min_area_ha"); v != "" {
		m, err := strconv.ParseFloat(v, 64)
		if err != nil || m < 0 {
			writeError(w, http.StatusBadRequest, "invalid_filter", "min_area_ha must be a number >= 0")
			return
		}
		f.MinHa = m
	}
	if v := q.Get("bbox"); v != "" {
		parts := strings.Split(v, ",")
		var bb [4]float64
		okBox := len(parts) == 4
		for i := 0; okBox && i < 4; i++ {
			x, err := strconv.ParseFloat(strings.TrimSpace(parts[i]), 64)
			okBox = err == nil
			bb[i] = x
		}
		if !okBox || bb[0] >= bb[2] || bb[1] >= bb[3] {
			writeError(w, http.StatusBadRequest, "invalid_filter", "bbox must be west,south,east,north")
			return
		}
		f.BBox = &bb
	}
	if v := q.Get("limit"); v != "" {
		n, err := strconv.Atoi(v)
		if err != nil || n < 1 || n > 20000 {
			writeError(w, http.StatusBadRequest, "invalid_filter", "limit must be between 1 and 20000")
			return
		}
		f.Limit = n
	}
	fc, total, err := s.store.DistrictLoss(r.Context(), name, f)
	if err != nil {
		s.internal(w, "district loss", err)
		return
	}
	w.Header().Set("X-Total-Count", strconv.Itoa(total))
	writeRaw(w, http.StatusOK, append(fc, '\n'))
}

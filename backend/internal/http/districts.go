package http

import (
	"encoding/json"
	"errors"
	"net/http"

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

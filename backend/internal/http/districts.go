package http

import (
	"errors"
	"net/http"

	"uzspace/backend/internal/store"
)

// listDistricts serves the pre-computed Challenge 4 districts (computed offline, read-only here).
func (s *Server) listDistricts(w http.ResponseWriter, r *http.Request) {
	ds, err := s.store.ListDistricts(r.Context())
	if err != nil {
		s.internal(w, "list districts", err)
		return
	}
	writeList(w, ds, len(ds))
}

// getDistrictResult returns result.json (schema 1.1) of a district unchanged.
func (s *Server) getDistrictResult(w http.ResponseWriter, r *http.Request) {
	name := r.PathValue("name")
	if !store.ValidDistrictName(name) {
		writeError(w, http.StatusNotFound, "district_not_found", "district not found")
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
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(doc)
}

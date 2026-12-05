package store

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"os"
	"path/filepath"
	"regexp"
)

var districtName = regexp.MustCompile(`^[a-z0-9][a-z0-9_-]{0,63}$`)

// ValidDistrictName reports whether s can be a district folder/identifier.
func ValidDistrictName(s string) bool { return districtName.MatchString(s) }

type districtDoc struct {
	SchemaVersion string `json:"schema_version"`
	PeriodBefore  string `json:"period_before"`
	PeriodAfter   string `json:"period_after"`
	Stats         *struct {
		LossAreaHa *float64 `json:"loss_area_ha"`
	} `json:"stats"`
	Polygons *json.RawMessage  `json:"polygons"`
	Layers   *json.RawMessage  `json:"layers"`
	Periods  []json.RawMessage `json:"periods"`
	Area     *struct {
		Name    string   `json:"name"`
		AreaKm2 *float64 `json:"area_km2"`
	} `json:"area"`
}

func checkDistrictDoc(name string, b []byte) (districtDoc, error) {
	var d districtDoc
	if err := json.Unmarshal(b, &d); err != nil {
		return d, fmt.Errorf("not valid JSON: %w", err)
	}
	switch {
	case d.SchemaVersion != "1.1":
		return d, fmt.Errorf("schema_version %q, want 1.1", d.SchemaVersion)
	case d.Stats == nil || d.Polygons == nil || d.Layers == nil || d.Area == nil:
		return d, errors.New("missing stats, polygons, layers or area")
	case d.Area.Name != name:
		return d, fmt.Errorf("area.name %q differs from folder name %q", d.Area.Name, name)
	}
	return d, nil
}

// ImportDistricts loads root/<name>/result.json for every district folder (Challenge 4 results
// computed offline by `python -m pipeline.challenge`) into district_result. Invalid documents
// are skipped with a warning so one bad folder cannot stop the API. Returns the number loaded.
func (s *Store) ImportDistricts(ctx context.Context, root string) (int, error) {
	entries, err := os.ReadDir(root)
	if errors.Is(err, os.ErrNotExist) {
		return 0, nil
	}
	if err != nil {
		return 0, err
	}
	n := 0
	for _, e := range entries {
		if !e.IsDir() || !ValidDistrictName(e.Name()) {
			continue
		}
		path := filepath.Join(root, e.Name(), "result.json")
		b, err := os.ReadFile(path)
		if err != nil {
			continue // folder without a finished result
		}
		d, err := checkDistrictDoc(e.Name(), b)
		if err != nil {
			slog.Warn("district result skipped", "district", e.Name(), "err", err)
			continue
		}
		var km2 *float64
		if d.Area != nil {
			km2 = d.Area.AreaKm2
		}
		if _, err := s.pool.Exec(ctx, `
			INSERT INTO district_result (name, document, area_km2, period_before, period_after)
			VALUES ($1, $2::jsonb, $3, $4, $5)
			ON CONFLICT (name) DO UPDATE SET document = EXCLUDED.document, area_km2 = EXCLUDED.area_km2,
			  period_before = EXCLUDED.period_before, period_after = EXCLUDED.period_after, loaded_at = now()`,
			e.Name(), string(b), km2, d.PeriodBefore, d.PeriodAfter); err != nil {
			return n, fmt.Errorf("district %s: %w", e.Name(), err)
		}
		n++
	}
	return n, nil
}

// DistrictSummary is one row of GET /districts.
type DistrictSummary struct {
	Name         string          `json:"name"`
	AreaKm2      *float64        `json:"area_km2"`
	PeriodBefore string          `json:"period_before"`
	PeriodAfter  string          `json:"period_after"`
	Stats        json.RawMessage `json:"stats"`
	ByCause      json.RawMessage `json:"by_cause"`
	Periods      int             `json:"periods"`
}

func (s *Store) ListDistricts(ctx context.Context) ([]DistrictSummary, error) {
	rows, err := s.pool.Query(ctx, `
		SELECT name, area_km2, period_before, period_after, document->'stats',
		       COALESCE(document->'summary'->'by_cause', '[]'::jsonb),
		       COALESCE(jsonb_array_length(document->'periods'), 0)
		FROM district_result ORDER BY name`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []DistrictSummary{}
	for rows.Next() {
		var d DistrictSummary
		if err := rows.Scan(&d.Name, &d.AreaKm2, &d.PeriodBefore, &d.PeriodAfter, &d.Stats, &d.ByCause, &d.Periods); err != nil {
			return nil, err
		}
		out = append(out, d)
	}
	return out, rows.Err()
}

// GetDistrict returns the stored result.json of a district as is.
func (s *Store) GetDistrict(ctx context.Context, name string) (json.RawMessage, error) {
	var doc json.RawMessage
	err := s.pool.QueryRow(ctx, `SELECT document FROM district_result WHERE name=$1`, name).Scan(&doc)
	return doc, notFound(err)
}

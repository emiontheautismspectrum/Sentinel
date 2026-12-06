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
	invalid := 0 // folders whose result.json exists but could not be used
	loadedNames := []string{}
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
		loaded, err := s.importLoss(ctx, root, e.Name())
		if err != nil {
			return n, fmt.Errorf("district %s loss polygons: %w", e.Name(), err)
		}
		slog.Info("district loaded", "district", e.Name(), "loss_polygons", loaded)
		loadedNames = append(loadedNames, e.Name())
		n++
	}
	// The folder is the source of truth: a district whose result is gone from it disappears from the API too.
	// But never prune from an empty/unreadable mount or while any folder failed validation: that would wipe
	// good data (and cascade to its polygons) because of a bad deploy.
	if len(loadedNames) == 0 || invalid > 0 {
		if n == 0 || invalid > 0 {
			slog.Warn("district prune skipped", "loaded", len(loadedNames), "invalid", invalid)
		}
		return n, nil
	}
	if _, err := s.pool.Exec(ctx, `DELETE FROM district_result WHERE name <> ALL($1::text[])`, loadedNames); err != nil {
		return n, err
	}
	return n, nil
}

type lossCollection struct {
	Features []struct {
		Geometry   json.RawMessage `json:"geometry"`
		Properties map[string]any  `json:"properties"`
	} `json:"features"`
}

// importLoss replaces the loss polygons of a district with loss_<name>.geojson (PostGIS rows).
// A missing file is fine (the result.json alone is enough for the map); returns the row count.
func (s *Store) importLoss(ctx context.Context, root, name string) (int, error) {
	b, err := os.ReadFile(filepath.Join(root, name, "loss_"+name+".geojson"))
	if errors.Is(err, os.ErrNotExist) {
		return 0, nil
	}
	if err != nil {
		return 0, err
	}
	var fc lossCollection
	if err := json.Unmarshal(b, &fc); err != nil {
		return 0, fmt.Errorf("loss geojson: %w", err)
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return 0, err
	}
	defer tx.Rollback(ctx) //nolint:errcheck
	if _, err := tx.Exec(ctx, `DELETE FROM district_loss WHERE district=$1`, name); err != nil {
		return 0, err
	}
	for _, f := range fc.Features {
		props, _ := json.Marshal(f.Properties)
		year, _ := f.Properties["year"].(float64) // JSON numbers; null/absent -> 0 -> stored as NULL below
		area, _ := f.Properties["area_ha"].(float64)
		cause, _ := f.Properties["presumed_cause"].(string)
		conf, _ := f.Properties["cause_confidence"].(string)
		var cons *bool
		if v, ok := f.Properties["construction_signal"].(bool); ok {
			cons = &v
		}
		var y *int
		if year != 0 {
			yy := int(year)
			y = &yy
		}
		if _, err := tx.Exec(ctx, `
			INSERT INTO district_loss (district, geom, year, area_ha, presumed_cause, cause_confidence, construction_signal, properties)
			VALUES ($1, ST_SetSRID(ST_GeomFromGeoJSON($2::text), 4326), $3, $4, NULLIF($5,''), NULLIF($6,''), $7, $8::jsonb)`,
			name, string(f.Geometry), y, area, cause, conf, cons, string(props)); err != nil {
			return 0, err
		}
	}
	return len(fc.Features), tx.Commit(ctx)
}

// LossFilter narrows GET /districts/{name}/loss.
type LossFilter struct {
	Year  *int
	Cause string
	MinHa float64
	BBox  *[4]float64 // west, south, east, north
	Limit int
}

// DistrictLoss returns loss polygons as a GeoJSON FeatureCollection and the number of matching rows.
func (s *Store) DistrictLoss(ctx context.Context, name string, f LossFilter) (json.RawMessage, int, error) {
	var bbox []float64
	if f.BBox != nil {
		bbox = f.BBox[:]
	}
	const where = `district = $1 AND ($2::int IS NULL OR year = $2) AND ($3 = '' OR presumed_cause = $3)
		AND area_ha >= $4 AND ($5::float8[] IS NULL OR geom && ST_MakeEnvelope($5[1], $5[2], $5[3], $5[4], 4326))`
	var total int
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM district_loss WHERE `+where, name, f.Year, f.Cause, f.MinHa, bbox).Scan(&total); err != nil {
		return nil, 0, err
	}
	var fc json.RawMessage
	err := s.pool.QueryRow(ctx, `
		SELECT jsonb_build_object('type', 'FeatureCollection', 'features', COALESCE(jsonb_agg(
		  jsonb_build_object('type', 'Feature', 'geometry', ST_AsGeoJSON(geom)::jsonb, 'properties', properties)
		  ORDER BY area_ha DESC), '[]'::jsonb))
		FROM (SELECT geom, properties, area_ha FROM district_loss WHERE `+where+` ORDER BY area_ha DESC LIMIT $6) t`,
		name, f.Year, f.Cause, f.MinHa, bbox, f.Limit).Scan(&fc)
	return fc, total, err
}

// DistrictExists reports whether a district result is loaded.
func (s *Store) DistrictExists(ctx context.Context, name string) (bool, error) {
	var ok bool
	err := s.pool.QueryRow(ctx, `SELECT EXISTS (SELECT 1 FROM district_result WHERE name=$1)`, name).Scan(&ok)
	return ok, err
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

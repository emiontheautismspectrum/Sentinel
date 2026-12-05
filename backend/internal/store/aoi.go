package store

import (
	"context"
	"encoding/json"
	"errors"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
)

var ErrNotFound = errors.New("not found")

// PolygonCheck describes a GeoJSON polygon as seen by PostGIS.
type PolygonCheck struct {
	IsPolygon bool
	Valid     bool
	AreaKm2   float64
}

// CheckPolygon parses GeoJSON in PostGIS and reports type, validity and geodesic area.
// Unparseable GeoJSON yields IsPolygon=false.
func (s *Store) CheckPolygon(ctx context.Context, geojson string) (PolygonCheck, error) {
	var pc PolygonCheck
	err := s.pool.QueryRow(ctx, `
		SELECT ST_GeometryType(g) = 'ST_Polygon', ST_IsValid(g), ST_Area(g::geography) / 1e6
		FROM (SELECT ST_SetSRID(ST_GeomFromGeoJSON($1::text), 4326) AS g) t`, geojson).
		Scan(&pc.IsPolygon, &pc.Valid, &pc.AreaKm2)
	if err != nil {
		// ST_GeomFromGeoJSON raises on malformed input: treat as "not a polygon".
		return PolygonCheck{}, nil
	}
	return pc, nil
}

func (s *Store) CreateAOI(ctx context.Context, name, geojson string) (uuid.UUID, error) {
	id := uuid.New()
	_, err := s.pool.Exec(ctx, `
		INSERT INTO aoi (id, name, geom) VALUES ($1, $2, ST_SetSRID(ST_GeomFromGeoJSON($3::text), 4326))`,
		id, name, geojson)
	return id, err
}

type AOI struct {
	ID        uuid.UUID       `json:"id"`
	Name      string          `json:"name"`
	Geometry  json.RawMessage `json:"geometry"`
	CreatedAt time.Time       `json:"created_at"`
}

func (s *Store) ListAOIs(ctx context.Context) ([]AOI, error) {
	rows, err := s.pool.Query(ctx, `
		SELECT id, name, ST_AsGeoJSON(geom)::jsonb, created_at FROM aoi ORDER BY created_at DESC`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []AOI{}
	for rows.Next() {
		var a AOI
		if err := rows.Scan(&a.ID, &a.Name, &a.Geometry, &a.CreatedAt); err != nil {
			return nil, err
		}
		out = append(out, a)
	}
	return out, rows.Err()
}

func (s *Store) AOIExists(ctx context.Context, id uuid.UUID) (bool, error) {
	var ok bool
	err := s.pool.QueryRow(ctx, `SELECT EXISTS (SELECT 1 FROM aoi WHERE id=$1)`, id).Scan(&ok)
	return ok, err
}

func notFound(err error) error {
	if errors.Is(err, pgx.ErrNoRows) {
		return ErrNotFound
	}
	return err
}

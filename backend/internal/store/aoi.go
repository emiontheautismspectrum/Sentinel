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

// Page is a limit/offset window for list queries.
type Page struct{ Limit, Offset int }

func (s *Store) ListAOIs(ctx context.Context, pg Page) ([]AOI, int, error) {
	var total int
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM aoi`).Scan(&total); err != nil {
		return nil, 0, err
	}
	rows, err := s.pool.Query(ctx, `
		SELECT id, name, ST_AsGeoJSON(geom)::jsonb, created_at FROM aoi
		ORDER BY created_at DESC, id LIMIT $1 OFFSET $2`, pg.Limit, pg.Offset)
	if err != nil {
		return nil, 0, err
	}
	defer rows.Close()
	out := []AOI{}
	for rows.Next() {
		var a AOI
		if err := rows.Scan(&a.ID, &a.Name, &a.Geometry, &a.CreatedAt); err != nil {
			return nil, 0, err
		}
		out = append(out, a)
	}
	return out, total, rows.Err()
}

func (s *Store) GetAOI(ctx context.Context, id uuid.UUID) (AOI, error) {
	var a AOI
	err := s.pool.QueryRow(ctx, `
		SELECT id, name, ST_AsGeoJSON(geom)::jsonb, created_at FROM aoi WHERE id=$1`, id).
		Scan(&a.ID, &a.Name, &a.Geometry, &a.CreatedAt)
	return a, notFound(err)
}

func (s *Store) RenameAOI(ctx context.Context, id uuid.UUID, name string) error {
	tag, err := s.pool.Exec(ctx, `UPDATE aoi SET name=$2 WHERE id=$1`, id, name)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return ErrNotFound
	}
	return nil
}

// ErrBusy means the AOI still has queued or running analyses.
var ErrBusy = errors.New("area has active analyses")

// DeleteAOI removes an area with its monitors, analyses, results and series (ON DELETE CASCADE).
// Refused while an analysis of the area is queued or running: cancel it first.
// Returns the ids of the deleted jobs so the caller can remove their layer files.
func (s *Store) DeleteAOI(ctx context.Context, id uuid.UUID) ([]uuid.UUID, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx) //nolint:errcheck
	var exists bool
	if err := tx.QueryRow(ctx, `SELECT EXISTS (SELECT 1 FROM aoi WHERE id=$1 FOR UPDATE)`, id).Scan(&exists); err != nil {
		return nil, err
	}
	if !exists {
		return nil, ErrNotFound
	}
	var busy bool
	if err := tx.QueryRow(ctx, `
		SELECT EXISTS (SELECT 1 FROM analysis_job WHERE aoi_id=$1 AND status IN ('queued','running'))`, id).Scan(&busy); err != nil {
		return nil, err
	}
	if busy {
		return nil, ErrBusy
	}
	rows, err := tx.Query(ctx, `SELECT id FROM analysis_job WHERE aoi_id=$1`, id)
	if err != nil {
		return nil, err
	}
	var jobs []uuid.UUID
	for rows.Next() {
		var j uuid.UUID
		if err := rows.Scan(&j); err != nil {
			rows.Close()
			return nil, err
		}
		jobs = append(jobs, j)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return nil, err
	}
	if _, err := tx.Exec(ctx, `DELETE FROM aoi WHERE id=$1`, id); err != nil {
		return nil, err
	}
	return jobs, tx.Commit(ctx)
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

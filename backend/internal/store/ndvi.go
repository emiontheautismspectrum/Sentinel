package store

import (
	"context"
	"encoding/json"
	"time"

	"github.com/google/uuid"
)

// Scene is one usable Sentinel-2 observation date of an area (written by the worker).
type Scene struct {
	Date     time.Time       `json:"-"`
	CloudPct float64         `json:"cloud_pct"`
	NDVIMean *float64        `json:"ndvi_mean"`
	Preview  string          `json:"preview"`
	NDVIMap  string          `json:"ndvi_map"`
	Bounds   json.RawMessage `json:"-"`
}

func (s *Store) ListScenes(ctx context.Context, aoi uuid.UUID) ([]Scene, error) {
	rows, err := s.pool.Query(ctx, `
		SELECT date, cloud_pct, ndvi_mean, preview, ndvi_map, bounds FROM scene WHERE aoi_id=$1 ORDER BY date`, aoi)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Scene{}
	for rows.Next() {
		var sc Scene
		if err := rows.Scan(&sc.Date, &sc.CloudPct, &sc.NDVIMean, &sc.Preview, &sc.NDVIMap, &sc.Bounds); err != nil {
			return nil, err
		}
		out = append(out, sc)
	}
	return out, rows.Err()
}

// Territory is an area with its bounding box, for the map frame.
type Territory struct {
	AOI
	West, South, East, North float64
	AreaKm2                  float64
}

// GetTerritory returns the area (aoi given) or the most recently created one (aoi nil).
func (s *Store) GetTerritory(ctx context.Context, aoi *uuid.UUID) (Territory, error) {
	var t Territory
	err := s.pool.QueryRow(ctx, `
		SELECT id, name, ST_AsGeoJSON(geom)::jsonb, created_at,
		       ST_XMin(geom), ST_YMin(geom), ST_XMax(geom), ST_YMax(geom), ST_Area(geom::geography) / 1e6
		FROM aoi WHERE $1::uuid IS NULL OR id = $1 ORDER BY created_at DESC, id LIMIT 1`, aoi).
		Scan(&t.ID, &t.Name, &t.Geometry, &t.CreatedAt, &t.West, &t.South, &t.East, &t.North, &t.AreaKm2)
	return t, notFound(err)
}

// NDVITask is a queued/finished NDVI product (analysis between two dates, or plots).
type NDVITask struct {
	ID         uuid.UUID
	AOIID      uuid.UUID
	Kind       string
	Status     string
	Error      *string
	Result     json.RawMessage
	CreatedAt  time.Time
	FinishedAt *time.Time
}

func scanTask(r rowScanner) (NDVITask, error) {
	var t NDVITask
	err := r.Scan(&t.ID, &t.AOIID, &t.Kind, &t.Status, &t.Error, &t.Result, &t.CreatedAt, &t.FinishedAt)
	return t, err
}

const taskCols = `id, aoi_id, kind, status, error, result, created_at, finished_at`

func (s *Store) GetNDVITask(ctx context.Context, id uuid.UUID) (NDVITask, error) {
	t, err := scanTask(s.pool.QueryRow(ctx, `SELECT `+taskCols+` FROM ndvi_task WHERE id=$1`, id))
	return t, notFound(err)
}

// FindNDVITask returns the newest task for the same product: a finished one, else one in progress,
// else a failure of the last minute (so a failing task is not restarted on every poll).
// d0/d1 are nil for plots.
func (s *Store) FindNDVITask(ctx context.Context, aoi uuid.UUID, kind string, d0, d1 *time.Time) (NDVITask, error) {
	t, err := scanTask(s.pool.QueryRow(ctx, `
		SELECT `+taskCols+` FROM ndvi_task
		WHERE aoi_id=$1 AND kind=$2 AND date_before IS NOT DISTINCT FROM $3 AND date_after IS NOT DISTINCT FROM $4
		  AND (status IN ('done','queued','running') OR (status='failed' AND finished_at > now() - interval '1 minute'))
		ORDER BY CASE status WHEN 'done' THEN 0 WHEN 'failed' THEN 2 ELSE 1 END, created_at DESC LIMIT 1`,
		aoi, kind, d0, d1))
	return t, notFound(err)
}

func (s *Store) CreateNDVITask(ctx context.Context, aoi uuid.UUID, kind string, d0, d1 *time.Time) (uuid.UUID, error) {
	id := uuid.New()
	_, err := s.pool.Exec(ctx, `
		INSERT INTO ndvi_task (id, aoi_id, kind, date_before, date_after, status) VALUES ($1,$2,$3,$4,$5,'queued')`,
		id, aoi, kind, d0, d1)
	return id, err
}

func (s *Store) FailNDVITask(ctx context.Context, id uuid.UUID, msg string) error {
	_, err := s.pool.Exec(ctx, `UPDATE ndvi_task SET status='failed', error=$2, finished_at=now() WHERE id=$1`, id, msg)
	return err
}

// FailStuckNDVITasks fails tasks running longer than limit (the worker died).
func (s *Store) FailStuckNDVITasks(ctx context.Context, limit time.Duration) (int64, error) {
	tag, err := s.pool.Exec(ctx, `
		UPDATE ndvi_task SET status='failed', error='timeout', finished_at=now()
		WHERE status='running' AND started_at < now() - make_interval(secs => $1)`, limit.Seconds())
	return tag.RowsAffected(), err
}

// StaleQueuedNDVITasks lists tasks queued longer than minAge (their Redis message was lost).
func (s *Store) StaleQueuedNDVITasks(ctx context.Context, minAge time.Duration) ([]uuid.UUID, error) {
	rows, err := s.pool.Query(ctx, `
		SELECT id FROM ndvi_task WHERE status='queued' AND created_at < now() - make_interval(secs => $1)`, minAge.Seconds())
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var ids []uuid.UUID
	for rows.Next() {
		var id uuid.UUID
		if err := rows.Scan(&id); err != nil {
			return nil, err
		}
		ids = append(ids, id)
	}
	return ids, rows.Err()
}

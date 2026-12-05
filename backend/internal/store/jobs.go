package store

import (
	"context"
	"encoding/json"
	"time"

	"github.com/google/uuid"
)

type Period struct {
	From time.Time
	To   time.Time // inclusive
}

type Job struct {
	ID           uuid.UUID  `json:"-"`
	AOIID        uuid.UUID  `json:"-"`
	Status       string     `json:"status"`
	Error        *string    `json:"error,omitempty"`
	CreatedAt    time.Time  `json:"created_at"`
	FinishedAt   *time.Time `json:"finished_at,omitempty"`
	PeriodBefore Period     `json:"-"`
	PeriodAfter  Period     `json:"-"`
	ModelVersion *string    `json:"-"`
}

const jobCols = `id, aoi_id, status, error, created_at, finished_at,
	lower(period_before), upper(period_before) - 1, lower(period_after), upper(period_after) - 1, model_version`

type rowScanner interface{ Scan(dest ...any) error }

func scanJob(r rowScanner) (Job, error) {
	var j Job
	err := r.Scan(&j.ID, &j.AOIID, &j.Status, &j.Error, &j.CreatedAt, &j.FinishedAt,
		&j.PeriodBefore.From, &j.PeriodBefore.To, &j.PeriodAfter.From, &j.PeriodAfter.To, &j.ModelVersion)
	return j, err
}

func (s *Store) CreateJob(ctx context.Context, aoi uuid.UUID, before, after Period, source string, monitorID *uuid.UUID) (uuid.UUID, error) {
	id := uuid.New()
	_, err := s.pool.Exec(ctx, `
		INSERT INTO analysis_job (id, aoi_id, period_before, period_after, source, status, monitor_id)
		VALUES ($1, $2, daterange($3, $4, '[]'), daterange($5, $6, '[]'), $7, 'queued', $8)`,
		id, aoi, before.From, before.To, after.From, after.To, source, monitorID)
	return id, err
}

func (s *Store) GetJob(ctx context.Context, id uuid.UUID) (Job, error) {
	j, err := scanJob(s.pool.QueryRow(ctx, `SELECT `+jobCols+` FROM analysis_job WHERE id=$1`, id))
	return j, notFound(err)
}

// FindDoneJob returns a finished job for the same AOI, periods, source and model (cache lookup).
func (s *Store) FindDoneJob(ctx context.Context, aoi uuid.UUID, before, after Period, source, modelVersion string) (uuid.UUID, bool, error) {
	var id uuid.UUID
	err := s.pool.QueryRow(ctx, `
		SELECT id FROM analysis_job
		WHERE aoi_id=$1 AND period_before = daterange($2, $3, '[]') AND period_after = daterange($4, $5, '[]')
		  AND source=$6 AND model_version=$7 AND status='done'
		ORDER BY finished_at DESC NULLS LAST LIMIT 1`,
		aoi, before.From, before.To, after.From, after.To, source, modelVersion).Scan(&id)
	if err != nil {
		if notFound(err) == ErrNotFound {
			return uuid.Nil, false, nil
		}
		return uuid.Nil, false, err
	}
	return id, true, nil
}

// FailJob marks a job failed (used when it could not be enqueued).
func (s *Store) FailJob(ctx context.Context, id uuid.UUID, msg string) error {
	_, err := s.pool.Exec(ctx, `
		UPDATE analysis_job SET status='failed', error=$2, finished_at=now() WHERE id=$1`, id, msg)
	return err
}

type Result struct {
	JobID        uuid.UUID
	AOIID        uuid.UUID
	PeriodBefore Period
	PeriodAfter  Period
	ForestAreaHa *float64
	LossAreaHa   *float64
	LossPercent  *float64
	Polygons     json.RawMessage
	Layers       json.RawMessage
	Bounds       json.RawMessage // AOI bbox; fallback when the worker stored none in layers
	Warnings     json.RawMessage
	ModelVersion *string
}

// GetResult assembles stats, polygons (ST_AsGeoJSON) and layers for a finished job in one query.
func (s *Store) GetResult(ctx context.Context, id uuid.UUID) (Result, error) {
	r := Result{JobID: id}
	err := s.pool.QueryRow(ctx, `
		SELECT j.aoi_id,
		       lower(j.period_before), upper(j.period_before) - 1, lower(j.period_after), upper(j.period_after) - 1,
		       r.forest_area_ha, r.loss_area_ha, r.loss_percent, j.model_version,
		       COALESCE(r.layers, '{}'::jsonb), r.warnings,
		       jsonb_build_array(
		         jsonb_build_array(ST_YMin(a.geom), ST_XMin(a.geom)),
		         jsonb_build_array(ST_YMax(a.geom), ST_XMax(a.geom))),
		       (SELECT jsonb_build_object('type', 'FeatureCollection', 'features', COALESCE(jsonb_agg(
		           jsonb_build_object('type', 'Feature', 'geometry', ST_AsGeoJSON(p.geom)::jsonb,
		             'properties', jsonb_build_object('area_ha', p.area_ha, 'cause', p.cause,
		                                              'became', p.became, 'confidence', p.confidence))), '[]'::jsonb))
		        FROM loss_polygon p WHERE p.job_id = j.id)
		FROM analysis_job j
		JOIN analysis_result r ON r.job_id = j.id
		JOIN aoi a ON a.id = j.aoi_id
		WHERE j.id = $1 AND j.status = 'done'`, id).
		Scan(&r.AOIID, &r.PeriodBefore.From, &r.PeriodBefore.To, &r.PeriodAfter.From, &r.PeriodAfter.To,
			&r.ForestAreaHa, &r.LossAreaHa, &r.LossPercent, &r.ModelVersion,
			&r.Layers, &r.Warnings, &r.Bounds, &r.Polygons)
	return r, notFound(err)
}

type NDVIPoint struct {
	Date time.Time `json:"-"`
	NDVI float64   `json:"ndvi"`
}

func (s *Store) Timeseries(ctx context.Context, aoi uuid.UUID) ([]map[string]any, error) {
	rows, err := s.pool.Query(ctx, `SELECT date, ndvi FROM ndvi_timeseries WHERE aoi_id=$1 ORDER BY date`, aoi)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []map[string]any{}
	for rows.Next() {
		var d time.Time
		var v float64
		if err := rows.Scan(&d, &v); err != nil {
			return nil, err
		}
		out = append(out, map[string]any{"date": d.Format("2006-01-02"), "ndvi": v})
	}
	return out, rows.Err()
}

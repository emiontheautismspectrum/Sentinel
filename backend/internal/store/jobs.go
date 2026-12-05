package store

import (
	"context"
	"encoding/json"
	"errors"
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
	Stage        *string    `json:"stage"`
	Progress     int        `json:"progress"`
	Error        *string    `json:"error,omitempty"`
	CreatedAt    time.Time  `json:"created_at"`
	FinishedAt   *time.Time `json:"finished_at,omitempty"`
	PeriodBefore Period     `json:"-"`
	PeriodAfter  Period     `json:"-"`
	ModelVersion *string    `json:"-"`
}

const jobCols = `id, aoi_id, status, stage, progress, error, created_at, finished_at,
	lower(period_before), upper(period_before) - 1, lower(period_after), upper(period_after) - 1, model_version`

type rowScanner interface{ Scan(dest ...any) error }

func scanJob(r rowScanner) (Job, error) {
	var j Job
	err := r.Scan(&j.ID, &j.AOIID, &j.Status, &j.Stage, &j.Progress, &j.Error, &j.CreatedAt, &j.FinishedAt,
		&j.PeriodBefore.From, &j.PeriodBefore.To, &j.PeriodAfter.From, &j.PeriodAfter.To, &j.ModelVersion)
	if j.Status == "done" {
		j.Progress = 100 // rows loaded from the demo seed never went through the worker
	}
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
		                                              'cause_confidence', p.cause_confidence,
		                                              'cause_evidence', p.cause_evidence,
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

// JobSummary is one row of the analysis history.
type JobSummary struct {
	JobID        uuid.UUID  `json:"job_id"`
	AOIID        uuid.UUID  `json:"aoi_id"`
	Status       string     `json:"status"`
	Stage        *string    `json:"stage"`
	Progress     int        `json:"progress"`
	Error        *string    `json:"error,omitempty"`
	Source       string     `json:"source"`
	PeriodBefore string     `json:"period_before"`
	PeriodAfter  string     `json:"period_after"`
	LossAreaHa   *float64   `json:"loss_area_ha"`
	ModelVersion *string    `json:"model_version"`
	MonitorID    *uuid.UUID `json:"monitor_id"`
	CreatedAt    time.Time  `json:"created_at"`
	FinishedAt   *time.Time `json:"finished_at"`
}

// JobFilter narrows the analysis history; zero values mean "any".
type JobFilter struct {
	AOIID    *uuid.UUID
	Status   string
	DoneOnly bool
}

const summaryCols = `j.id, j.aoi_id, j.status, j.stage, j.progress, j.error, j.source,
	to_char(lower(j.period_before), 'YYYY-MM-DD') || '/' || to_char(upper(j.period_before) - 1, 'YYYY-MM-DD'),
	to_char(lower(j.period_after),  'YYYY-MM-DD') || '/' || to_char(upper(j.period_after)  - 1, 'YYYY-MM-DD'),
	r.loss_area_ha, j.model_version, j.monitor_id, j.created_at, j.finished_at`

func scanSummary(r rowScanner) (JobSummary, error) {
	var j JobSummary
	err := r.Scan(&j.JobID, &j.AOIID, &j.Status, &j.Stage, &j.Progress, &j.Error, &j.Source,
		&j.PeriodBefore, &j.PeriodAfter, &j.LossAreaHa, &j.ModelVersion, &j.MonitorID, &j.CreatedAt, &j.FinishedAt)
	if j.Status == "done" {
		j.Progress = 100
	}
	return j, err
}

// ListJobs returns analyses newest first with the total count for the filter.
func (s *Store) ListJobs(ctx context.Context, f JobFilter, pg Page) ([]JobSummary, int, error) {
	const where = `WHERE ($1::uuid IS NULL OR j.aoi_id = $1) AND ($2 = '' OR j.status = $2)`
	var total int
	if err := s.pool.QueryRow(ctx, `SELECT count(*) FROM analysis_job j `+where, f.AOIID, f.Status).Scan(&total); err != nil {
		return nil, 0, err
	}
	rows, err := s.pool.Query(ctx, `SELECT `+summaryCols+` FROM analysis_job j
		LEFT JOIN analysis_result r ON r.job_id = j.id `+where+`
		ORDER BY j.created_at DESC, j.id LIMIT $3 OFFSET $4`, f.AOIID, f.Status, pg.Limit, pg.Offset)
	if err != nil {
		return nil, 0, err
	}
	defer rows.Close()
	out := []JobSummary{}
	for rows.Next() {
		j, err := scanSummary(rows)
		if err != nil {
			return nil, 0, err
		}
		out = append(out, j)
	}
	return out, total, rows.Err()
}

// LatestDoneJob is the id of the most recently finished successful analysis of an area.
func (s *Store) LatestDoneJob(ctx context.Context, aoi uuid.UUID) (uuid.UUID, error) {
	var id uuid.UUID
	err := s.pool.QueryRow(ctx, `
		SELECT id FROM analysis_job WHERE aoi_id=$1 AND status='done'
		ORDER BY finished_at DESC NULLS LAST, created_at DESC LIMIT 1`, aoi).Scan(&id)
	return id, notFound(err)
}

// CancelJob cancels a queued job at once and flags a running one; the worker stops at the next
// pipeline step. Returns the resulting status. Jobs that already finished give ErrFinished.
var ErrFinished = errors.New("analysis already finished")

func (s *Store) CancelJob(ctx context.Context, id uuid.UUID) (string, error) {
	var status string
	err := s.pool.QueryRow(ctx, `
		UPDATE analysis_job SET
		  status = CASE WHEN status = 'queued' THEN 'cancelled' ELSE status END,
		  error  = CASE WHEN status = 'queued' THEN 'cancelled' ELSE error END,
		  finished_at = CASE WHEN status = 'queued' THEN now() ELSE finished_at END,
		  cancel_requested = true
		WHERE id = $1 AND status IN ('queued','running')
		RETURNING status`, id).Scan(&status)
	if err == nil {
		return status, nil
	}
	if notFound(err) != ErrNotFound {
		return "", err
	}
	var cur string
	if err := s.pool.QueryRow(ctx, `SELECT status FROM analysis_job WHERE id=$1`, id).Scan(&cur); err != nil {
		return "", notFound(err)
	}
	return cur, ErrFinished
}

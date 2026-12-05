package store

import (
	"context"
	"time"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
)

type Monitor struct {
	ID               uuid.UUID  `json:"id"`
	AOIID            uuid.UUID  `json:"aoi_id"`
	IntervalDays     int        `json:"interval_days"`
	AlertThresholdHa float64    `json:"alert_threshold_ha"`
	Active           bool       `json:"active"`
	LastRunAt        *time.Time `json:"last_run_at"`
	LastJob          *LastJob   `json:"last_job"`
}

// LastJob is the most recent analysis started by a monitor.
type LastJob struct {
	JobID      uuid.UUID  `json:"job_id"`
	Status     string     `json:"status"`
	LossAreaHa *float64   `json:"loss_area_ha"`
	FinishedAt *time.Time `json:"finished_at"`
}

func (s *Store) CreateMonitor(ctx context.Context, aoi uuid.UUID, intervalDays int, thresholdHa float64) (uuid.UUID, error) {
	id := uuid.New()
	_, err := s.pool.Exec(ctx, `
		INSERT INTO monitor (id, aoi_id, interval_days, alert_threshold_ha) VALUES ($1, $2, $3, $4)`,
		id, aoi, intervalDays, thresholdHa)
	return id, err
}

// ListMonitors returns monitors with the result of their latest job.
func (s *Store) ListMonitors(ctx context.Context) ([]Monitor, error) {
	rows, err := s.pool.Query(ctx, `
		SELECT m.id, m.aoi_id, m.interval_days, m.alert_threshold_ha, m.active, m.last_run_at,
		       j.id, j.status, r.loss_area_ha, j.finished_at
		FROM monitor m
		LEFT JOIN LATERAL (
		    SELECT id, status, finished_at FROM analysis_job
		    WHERE monitor_id = m.id ORDER BY created_at DESC LIMIT 1) j ON true
		LEFT JOIN analysis_result r ON r.job_id = j.id
		ORDER BY m.last_run_at DESC NULLS LAST, m.id`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Monitor{}
	for rows.Next() {
		var m Monitor
		var jobID *uuid.UUID
		var status *string
		var loss *float64
		var fin *time.Time
		if err := rows.Scan(&m.ID, &m.AOIID, &m.IntervalDays, &m.AlertThresholdHa, &m.Active, &m.LastRunAt,
			&jobID, &status, &loss, &fin); err != nil {
			return nil, err
		}
		if jobID != nil {
			m.LastJob = &LastJob{JobID: *jobID, Status: *status, LossAreaHa: loss, FinishedAt: fin}
		}
		out = append(out, m)
	}
	return out, rows.Err()
}

// ScheduleDue creates an analysis job for every active monitor whose interval has passed
// and that has no queued/running job. periods maps the monitor's interval to (before, after).
// FOR UPDATE SKIP LOCKED keeps two API replicas from scheduling the same monitor twice.
// The caller pushes the returned job ids to the queue after the commit.
func (s *Store) ScheduleDue(ctx context.Context, periods func(intervalDays int) (before, after Period)) ([]uuid.UUID, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback(ctx) //nolint:errcheck

	rows, err := tx.Query(ctx, `
		SELECT m.id, m.aoi_id, m.interval_days FROM monitor m
		WHERE m.active
		  AND (m.last_run_at IS NULL OR m.last_run_at + make_interval(days => m.interval_days) <= now())
		  AND NOT EXISTS (SELECT 1 FROM analysis_job j
		                  WHERE j.monitor_id = m.id AND j.status IN ('queued', 'running'))
		FOR UPDATE OF m SKIP LOCKED`)
	if err != nil {
		return nil, err
	}
	type due struct {
		id, aoi  uuid.UUID
		interval int
	}
	var dues []due
	for rows.Next() {
		var d due
		if err := rows.Scan(&d.id, &d.aoi, &d.interval); err != nil {
			rows.Close()
			return nil, err
		}
		dues = append(dues, d)
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return nil, err
	}

	var ids []uuid.UUID
	for _, d := range dues {
		before, after := periods(d.interval)
		jobID := uuid.New()
		if _, err := tx.Exec(ctx, `
			INSERT INTO analysis_job (id, aoi_id, period_before, period_after, source, status, monitor_id)
			VALUES ($1, $2, daterange($3, $4, '[]'), daterange($5, $6, '[]'), 'copernicus', 'queued', $7)`,
			jobID, d.aoi, before.From, before.To, after.From, after.To, d.id); err != nil {
			return nil, err
		}
		if _, err := tx.Exec(ctx, `UPDATE monitor SET last_run_at = now() WHERE id = $1`, d.id); err != nil {
			return nil, err
		}
		ids = append(ids, jobID)
	}
	return ids, tx.Commit(ctx)
}

// FailStuckJobs marks jobs that have been running longer than the limit as failed (the worker died).
func (s *Store) FailStuckJobs(ctx context.Context, limit time.Duration) (int64, error) {
	tag, err := s.pool.Exec(ctx, `
		UPDATE analysis_job SET status = 'failed', error = 'timeout', finished_at = now()
		WHERE status = 'running' AND started_at < now() - make_interval(secs => $1)`, limit.Seconds())
	return tag.RowsAffected(), err
}

// StaleQueuedJobs lists jobs queued for longer than minAge: their Redis message was lost
// (Redis restart, failed push). Re-pushing is safe, the worker claims a job atomically.
func (s *Store) StaleQueuedJobs(ctx context.Context, minAge time.Duration) ([]uuid.UUID, error) {
	rows, err := s.pool.Query(ctx, `
		SELECT id FROM analysis_job
		WHERE status = 'queued' AND created_at < now() - make_interval(secs => $1)
		ORDER BY created_at`, minAge.Seconds())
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

// CreateAlerts adds an alert for every finished monitor job whose loss exceeds the monitor's
// threshold and that has none yet. Returns the number of new alerts.
func (s *Store) CreateAlerts(ctx context.Context) (int64, error) {
	tag, err := s.pool.Exec(ctx, `
		INSERT INTO alert (monitor_id, job_id, loss_area_ha)
		SELECT j.monitor_id, j.id, r.loss_area_ha
		FROM analysis_job j
		JOIN analysis_result r ON r.job_id = j.id
		JOIN monitor m ON m.id = j.monitor_id
		WHERE j.status = 'done' AND r.loss_area_ha > m.alert_threshold_ha
		ON CONFLICT (job_id) DO NOTHING`)
	return tag.RowsAffected(), err
}

type Alert struct {
	ID         int64     `json:"id"`
	MonitorID  uuid.UUID `json:"monitor_id"`
	JobID      uuid.UUID `json:"job_id"`
	LossAreaHa *float64  `json:"loss_area_ha"`
	IsRead     bool      `json:"is_read"`
	CreatedAt  time.Time `json:"created_at"`
}

// ListAlerts returns alerts, newest first; isRead filters when non-nil.
func (s *Store) ListAlerts(ctx context.Context, isRead *bool) ([]Alert, error) {
	rows, err := s.pool.Query(ctx, `
		SELECT id, monitor_id, job_id, loss_area_ha, is_read, created_at FROM alert
		WHERE $1::boolean IS NULL OR is_read = $1 ORDER BY created_at DESC, id DESC`, isRead)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Alert{}
	for rows.Next() {
		var a Alert
		if err := rows.Scan(&a.ID, &a.MonitorID, &a.JobID, &a.LossAreaHa, &a.IsRead, &a.CreatedAt); err != nil {
			return nil, err
		}
		out = append(out, a)
	}
	return out, rows.Err()
}

func (s *Store) MarkAlertRead(ctx context.Context, id int64) error {
	tag, err := s.pool.Exec(ctx, `UPDATE alert SET is_read = true WHERE id = $1`, id)
	if err != nil {
		return err
	}
	if tag.RowsAffected() == 0 {
		return ErrNotFound
	}
	return nil
}

var _ = pgx.ErrNoRows

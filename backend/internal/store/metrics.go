package store

import "context"

// Metrics is a snapshot of operational numbers for the Prometheus endpoint.
type Metrics struct {
	JobsByStatus         map[string]int64
	OldestQueuedSeconds  float64 // 0 when nothing is queued
	OldestRunningSeconds float64 // 0 when nothing is running
	LastDoneSeconds      float64 // seconds since the last finished analysis; -1 if none yet
	Districts            int64
	AOIs                 int64
	UnreadAlerts         int64
}

// Metrics reads the snapshot with a few cheap aggregate queries.
func (s *Store) Metrics(ctx context.Context) (Metrics, error) {
	m := Metrics{JobsByStatus: map[string]int64{"queued": 0, "running": 0, "done": 0, "failed": 0, "cancelled": 0}}
	rows, err := s.pool.Query(ctx, `SELECT status, count(*) FROM analysis_job GROUP BY status`)
	if err != nil {
		return m, err
	}
	for rows.Next() {
		var st string
		var n int64
		if err := rows.Scan(&st, &n); err != nil {
			rows.Close()
			return m, err
		}
		m.JobsByStatus[st] = n
	}
	rows.Close()
	if err := rows.Err(); err != nil {
		return m, err
	}
	err = s.pool.QueryRow(ctx, `
		SELECT
		  COALESCE(EXTRACT(EPOCH FROM now() - (SELECT min(created_at) FROM analysis_job WHERE status='queued')), 0),
		  COALESCE(EXTRACT(EPOCH FROM now() - (SELECT min(started_at) FROM analysis_job WHERE status='running')), 0),
		  COALESCE(EXTRACT(EPOCH FROM now() - (SELECT max(finished_at) FROM analysis_job WHERE status='done')), -1),
		  (SELECT count(*) FROM district_result),
		  (SELECT count(*) FROM aoi),
		  (SELECT count(*) FROM alert WHERE NOT is_read)`).
		Scan(&m.OldestQueuedSeconds, &m.OldestRunningSeconds, &m.LastDoneSeconds, &m.Districts, &m.AOIs, &m.UnreadAlerts)
	return m, err
}

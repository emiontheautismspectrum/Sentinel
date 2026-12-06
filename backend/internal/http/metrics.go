package http

import (
	"fmt"
	"net/http"
	"sort"
	"strings"
)

// metrics serves Prometheus text format. Nginx does not expose it publicly; Prometheus scrapes the API directly
// (with the bearer token when API_TOKEN is set).
func (s *Server) metrics(w http.ResponseWriter, r *http.Request) {
	m, err := s.store.Metrics(r.Context())
	if err != nil {
		writeError(w, http.StatusServiceUnavailable, "metrics_unavailable", "cannot read metrics")
		return
	}
	var b strings.Builder
	b.WriteString("# HELP uzspace_jobs Analysis jobs by status.\n# TYPE uzspace_jobs gauge\n")
	statuses := make([]string, 0, len(m.JobsByStatus))
	for st := range m.JobsByStatus {
		statuses = append(statuses, st)
	}
	sort.Strings(statuses)
	for _, st := range statuses {
		fmt.Fprintf(&b, "uzspace_jobs{status=%q} %d\n", st, m.JobsByStatus[st])
	}
	gauge := func(name, help string, v float64) {
		fmt.Fprintf(&b, "# HELP %s %s\n# TYPE %s gauge\n%s %g\n", name, help, name, name, v)
	}
	gauge("uzspace_oldest_queued_seconds", "Age of the oldest queued job (0 if none).", m.OldestQueuedSeconds)
	gauge("uzspace_oldest_running_seconds", "Age of the longest running job (0 if none).", m.OldestRunningSeconds)
	gauge("uzspace_last_done_seconds", "Seconds since the last finished analysis (-1 if none).", m.LastDoneSeconds)
	gauge("uzspace_districts", "Imported Challenge 4 districts.", float64(m.Districts))
	gauge("uzspace_aois", "Areas of interest.", float64(m.AOIs))
	gauge("uzspace_unread_alerts", "Unread alerts.", float64(m.UnreadAlerts))
	w.Header().Set("Content-Type", "text/plain; version=0.0.4")
	_, _ = w.Write([]byte(b.String()))
}

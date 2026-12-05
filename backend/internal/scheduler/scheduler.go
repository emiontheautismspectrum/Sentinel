// Package scheduler runs the periodic work of the API: monitoring, the stuck-job watchdog,
// re-queueing of lost queue messages and alert creation.
package scheduler

import (
	"context"
	"log/slog"
	"time"

	"github.com/google/uuid"

	"uzspace/backend/internal/queue"
	"uzspace/backend/internal/store"
)

const (
	minWindowDays  = 30              // Sentinel-2 needs weeks for a clean composite
	staleQueuedAge = 2 * time.Minute // queued this long without being picked up -> push again
	repushEvery    = 10 * time.Minute
)

type Scheduler struct {
	store      *store.Store
	queue      *queue.Queue
	tick       time.Duration
	jobTimeout time.Duration
	now        func() time.Time
	repushed   map[uuid.UUID]time.Time
}

func New(s *store.Store, q *queue.Queue, tick, jobTimeout time.Duration) *Scheduler {
	return &Scheduler{store: s, queue: q, tick: tick, jobTimeout: jobTimeout,
		now: time.Now, repushed: map[uuid.UUID]time.Time{}}
}

// Periods returns the "before"/"after" periods of a monitor run: the last max(interval, 30) days
// against the same days one year earlier, so both periods fall in the same season.
func Periods(now time.Time, intervalDays int) (before, after store.Period) {
	window := intervalDays
	if window < minWindowDays {
		window = minWindowDays
	}
	today := time.Date(now.Year(), now.Month(), now.Day(), 0, 0, 0, 0, time.UTC)
	after = store.Period{From: today.AddDate(0, 0, -(window - 1)), To: today}
	before = store.Period{From: after.From.AddDate(-1, 0, 0), To: after.To.AddDate(-1, 0, 0)}
	return before, after
}

// Run blocks until ctx is cancelled.
func (s *Scheduler) Run(ctx context.Context) {
	slog.Info("scheduler started", "tick", s.tick, "job_timeout", s.jobTimeout)
	t := time.NewTicker(s.tick)
	defer t.Stop()
	s.Once(ctx)
	for {
		select {
		case <-ctx.Done():
			return
		case <-t.C:
			s.Once(ctx)
		}
	}
}

// Once performs one pass of all periodic tasks; errors are logged, never fatal.
func (s *Scheduler) Once(ctx context.Context) {
	if n, err := s.store.FailStuckJobs(ctx, s.jobTimeout); err != nil {
		slog.Error("watchdog", "err", err)
	} else if n > 0 {
		slog.Warn("watchdog: jobs marked failed (timeout)", "count", n)
	}

	if ids, err := s.store.ScheduleDue(ctx, func(days int) (store.Period, store.Period) { return Periods(s.now(), days) }); err != nil {
		slog.Error("schedule monitors", "err", err)
	} else {
		for _, id := range ids {
			s.push(ctx, id, "monitor job")
		}
	}

	s.requeueStale(ctx)
	s.maintainNDVITasks(ctx)

	if n, err := s.store.CreateAlerts(ctx); err != nil {
		slog.Error("create alerts", "err", err)
	} else if n > 0 {
		slog.Info("alerts created", "count", n)
	}
}

func (s *Scheduler) push(ctx context.Context, id uuid.UUID, what string) {
	if err := s.queue.PushAnalysis(ctx, id.String()); err != nil {
		slog.Error("enqueue", "what", what, "job", id, "err", err)
		return
	}
	s.repushed[id] = s.now()
	slog.Info("enqueued", "what", what, "job", id)
}

func (s *Scheduler) requeueStale(ctx context.Context) {
	ids, err := s.store.StaleQueuedJobs(ctx, staleQueuedAge)
	if err != nil {
		slog.Error("stale queued jobs", "err", err)
		return
	}
	seen := map[uuid.UUID]bool{}
	for _, id := range ids {
		seen[id] = true
		if last, ok := s.repushed[id]; ok && s.now().Sub(last) < repushEvery {
			continue
		}
		s.push(ctx, id, "stale queued job")
	}
	for id := range s.repushed { // forget jobs that are no longer queued
		if !seen[id] && s.now().Sub(s.repushed[id]) > repushEvery {
			delete(s.repushed, id)
		}
	}
}

// maintainNDVITasks fails stuck NDVI tasks and pushes lost ones again (they are short, 15 min is generous).
func (s *Scheduler) maintainNDVITasks(ctx context.Context) {
	if n, err := s.store.FailStuckNDVITasks(ctx, 15*time.Minute); err != nil {
		slog.Error("ndvi watchdog", "err", err)
	} else if n > 0 {
		slog.Warn("ndvi watchdog: tasks marked failed (timeout)", "count", n)
	}
	ids, err := s.store.StaleQueuedNDVITasks(ctx, staleQueuedAge)
	if err != nil {
		slog.Error("stale ndvi tasks", "err", err)
		return
	}
	for _, id := range ids {
		if last, ok := s.repushed[id]; ok && s.now().Sub(last) < repushEvery {
			continue
		}
		if err := s.queue.PushNDVI(ctx, id.String()); err != nil {
			slog.Error("enqueue ndvi task", "task", id, "err", err)
			continue
		}
		s.repushed[id] = s.now()
	}
}

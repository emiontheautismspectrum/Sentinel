package main

import (
	"context"
	"errors"
	"log/slog"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"syscall"
	"time"

	"uzspace/backend/internal/config"
	apihttp "uzspace/backend/internal/http"
	"uzspace/backend/internal/queue"
	"uzspace/backend/internal/scheduler"
	"uzspace/backend/internal/store"
	"uzspace/backend/migrations"
	"uzspace/backend/seed"
)

func main() {
	slog.SetDefault(slog.New(slog.NewTextHandler(os.Stdout, nil)))
	if err := run(); err != nil {
		slog.Error("fatal", "err", err)
		os.Exit(1)
	}
}

func run() error {
	cfg, err := config.Load()
	if err != nil {
		return err
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	st, err := connectStore(ctx, cfg.DatabaseURL)
	if err != nil {
		return err
	}
	defer st.Close()

	if err := st.Migrate(ctx, migrations.FS); err != nil {
		return err
	}

	if cfg.SeedDemo {
		loaded, err := st.SeedDemo(ctx, seed.SQL)
		if err != nil {
			return err
		}
		if loaded {
			if err := store.CopyLayers(seed.Layers(), seed.LayersRoot, cfg.ResultsDir); err != nil {
				return err
			}
			slog.Info("demo areas loaded")
		}
	}

	// Challenge 4 districts: bundled results first (kept if already present), then everything in the volume.
	districtsDir := filepath.Join(cfg.ResultsDir, "challenge4")
	if err := store.CopyLayers(seed.Districts(), seed.DistrictsRoot, districtsDir); err != nil {
		return err
	}
	if n, err := st.ImportDistricts(ctx, districtsDir); err != nil {
		return err
	} else if n > 0 {
		slog.Info("district results loaded", "count", n)
	}

	q := queue.New(cfg.RedisAddr)
	defer q.Close()

	go scheduler.New(st, q, cfg.SchedulerTick, cfg.JobTimeout).Run(ctx)

	srv := &http.Server{
		Addr:              ":" + cfg.Port,
		Handler:           apihttp.New(cfg, st, q).Handler(),
		ReadHeaderTimeout: 5 * time.Second,
	}

	errCh := make(chan error, 1)
	go func() {
		slog.Info("api started", "addr", srv.Addr)
		errCh <- srv.ListenAndServe()
	}()

	select {
	case err := <-errCh:
		if !errors.Is(err, http.ErrServerClosed) {
			return err
		}
	case <-ctx.Done():
		shCtx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		return srv.Shutdown(shCtx)
	}
	return nil
}

// connectStore retries so the API survives starting before PostgreSQL is ready.
func connectStore(ctx context.Context, url string) (*store.Store, error) {
	var lastErr error
	for i := 0; i < 30; i++ {
		st, err := store.New(ctx, url)
		if err == nil {
			return st, nil
		}
		lastErr = err
		slog.Warn("postgres not ready", "err", err)
		select {
		case <-ctx.Done():
			return nil, ctx.Err()
		case <-time.After(2 * time.Second):
		}
	}
	return nil, lastErr
}

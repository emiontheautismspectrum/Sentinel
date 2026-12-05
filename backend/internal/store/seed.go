package store

import (
	"context"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
)

// SeedDemo loads pre-computed demo areas and their results (a SQL data dump) when the database
// has no areas yet, so a fresh `docker compose up` shows real results without a 10-25 minute
// Copernicus run. Returns false if the database already has data.
func (s *Store) SeedDemo(ctx context.Context, sql string) (bool, error) {
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return false, err
	}
	defer tx.Rollback(ctx) //nolint:errcheck

	// Same advisory lock as migrations: two API replicas must not seed twice.
	if _, err := tx.Exec(ctx, `SELECT pg_advisory_xact_lock(727002)`); err != nil {
		return false, err
	}
	var n int
	if err := tx.QueryRow(ctx, `SELECT count(*) FROM aoi`).Scan(&n); err != nil {
		return false, err
	}
	if n > 0 {
		return false, nil
	}
	if _, err := tx.Exec(ctx, sql); err != nil {
		return false, fmt.Errorf("demo seed: %w", err)
	}
	if _, err := tx.Exec(ctx, `SELECT setval(pg_get_serial_sequence('loss_polygon', 'id'),
		(SELECT COALESCE(MAX(id), 0) + 1 FROM loss_polygon), false)`); err != nil {
		return false, err
	}
	return true, tx.Commit(ctx)
}

// CopyLayers copies the demo map layers (PNG files) from fsys/root into dest, keeping files
// that already exist.
func CopyLayers(fsys fs.FS, root, dest string) error {
	return fs.WalkDir(fsys, root, func(path string, d fs.DirEntry, err error) error {
		if err != nil || d.IsDir() || d.Name() == ".gitkeep" {
			return err
		}
		rel, err := filepath.Rel(root, path)
		if err != nil {
			return err
		}
		target := filepath.Join(dest, rel)
		if _, err := os.Stat(target); err == nil {
			return nil
		}
		if err := os.MkdirAll(filepath.Dir(target), 0o755); err != nil {
			return err
		}
		b, err := fs.ReadFile(fsys, path)
		if err != nil {
			return err
		}
		return os.WriteFile(target, b, 0o644)
	})
}

-- On-demand NDVI products computed by the worker from the saved scene maps:
--   analysis = change zones between two scene dates, plots = land-cover plots with NDVI dynamics.
CREATE TABLE ndvi_task (
  id          UUID PRIMARY KEY,
  aoi_id      UUID NOT NULL REFERENCES aoi(id) ON DELETE CASCADE,
  kind        TEXT NOT NULL CHECK (kind IN ('analysis', 'plots')),
  date_before DATE,
  date_after  DATE,
  status      TEXT NOT NULL CHECK (status IN ('queued','running','done','failed')),
  error       TEXT,
  result      JSONB,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  started_at  TIMESTAMPTZ,
  finished_at TIMESTAMPTZ
);
CREATE INDEX ndvi_task_lookup_idx ON ndvi_task (aoi_id, kind, date_before, date_after, created_at DESC);

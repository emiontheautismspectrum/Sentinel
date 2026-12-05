-- Pre-computed Challenge 4 district results (result.json, schema 1.1), served read-only.
CREATE TABLE district_result (
  name          TEXT PRIMARY KEY,
  document      JSONB NOT NULL,
  area_km2      DOUBLE PRECISION,
  period_before TEXT,
  period_after  TEXT,
  loaded_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

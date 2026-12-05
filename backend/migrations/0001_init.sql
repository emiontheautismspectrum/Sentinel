CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE aoi (
  id         UUID PRIMARY KEY,
  name       TEXT NOT NULL,
  geom       GEOMETRY(Polygon, 4326) NOT NULL,
  created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX aoi_geom_idx ON aoi USING GIST (geom);

CREATE TABLE monitor (
  id                  UUID PRIMARY KEY,
  aoi_id              UUID NOT NULL REFERENCES aoi(id),
  interval_days       INT NOT NULL CHECK (interval_days > 0),
  alert_threshold_ha  DOUBLE PRECISION NOT NULL CHECK (alert_threshold_ha >= 0),
  last_run_at         TIMESTAMPTZ,
  active              BOOLEAN DEFAULT true
);

CREATE TABLE analysis_job (
  id            UUID PRIMARY KEY,
  aoi_id        UUID NOT NULL REFERENCES aoi(id),
  period_before DATERANGE NOT NULL,
  period_after  DATERANGE NOT NULL,
  source        TEXT NOT NULL DEFAULT 'copernicus' CHECK (source IN ('copernicus','local')),
  status        TEXT NOT NULL CHECK (status IN ('queued','running','done','failed')),
  error         TEXT,
  model_version TEXT,
  monitor_id    UUID REFERENCES monitor(id),
  created_at    TIMESTAMPTZ DEFAULT now(),
  started_at    TIMESTAMPTZ,
  finished_at   TIMESTAMPTZ
);
CREATE INDEX analysis_job_status_idx ON analysis_job (status);
CREATE INDEX analysis_job_lookup_idx ON analysis_job (aoi_id, period_before, period_after);

CREATE TABLE analysis_result (
  job_id          UUID PRIMARY KEY REFERENCES analysis_job(id),
  forest_area_ha  DOUBLE PRECISION,
  loss_area_ha    DOUBLE PRECISION,
  loss_percent    DOUBLE PRECISION,
  layers          JSONB
);

CREATE TABLE loss_polygon (
  id          BIGSERIAL PRIMARY KEY,
  job_id      UUID NOT NULL REFERENCES analysis_job(id),
  geom        GEOMETRY(Polygon, 4326) NOT NULL,
  area_ha     DOUBLE PRECISION,
  cause       TEXT,
  became      TEXT,
  confidence  DOUBLE PRECISION
);
CREATE INDEX loss_polygon_geom_idx ON loss_polygon USING GIST (geom);
CREATE INDEX loss_polygon_job_idx ON loss_polygon (job_id);

CREATE TABLE alert (
  id           BIGSERIAL PRIMARY KEY,
  monitor_id   UUID NOT NULL REFERENCES monitor(id),
  job_id       UUID NOT NULL REFERENCES analysis_job(id),
  loss_area_ha DOUBLE PRECISION,
  is_read      BOOLEAN DEFAULT false,
  created_at   TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE ndvi_timeseries (
  aoi_id UUID NOT NULL REFERENCES aoi(id),
  date   DATE NOT NULL,
  ndvi   DOUBLE PRECISION NOT NULL,
  PRIMARY KEY (aoi_id, date)
);

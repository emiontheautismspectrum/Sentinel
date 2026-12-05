-- Loss polygons of Challenge 4 districts (loss_<name>.geojson), queryable by year, cause, size and bounding box.
CREATE TABLE district_loss (
  id                BIGSERIAL PRIMARY KEY,
  district          TEXT NOT NULL REFERENCES district_result(name) ON DELETE CASCADE,
  geom              GEOMETRY(Geometry, 4326) NOT NULL,
  year              INT,                 -- loss year; NULL = undated (only seen in the long 2018->2025 pair)
  area_ha           DOUBLE PRECISION,
  presumed_cause    TEXT,
  cause_confidence  TEXT,
  construction_signal BOOLEAN,           -- ML flag: clearing/construction evidence (cause stays logging)
  properties        JSONB NOT NULL       -- every property of the source feature, unchanged
);
CREATE INDEX district_loss_geom_idx ON district_loss USING GIST (geom);
CREATE INDEX district_loss_lookup_idx ON district_loss (district, year, presumed_cause);

-- Per-date Sentinel-2 observations of an area: cloud share, mean NDVI and the preview / NDVI map images.
CREATE TABLE scene (
  aoi_id     UUID NOT NULL REFERENCES aoi(id) ON DELETE CASCADE,
  date       DATE NOT NULL,
  cloud_pct  DOUBLE PRECISION NOT NULL,   -- share of the area without a clear observation, 0..100
  ndvi_mean  DOUBLE PRECISION,            -- mean NDVI over clear pixels; NULL when none
  preview    TEXT NOT NULL,               -- /layers/... RGB PNG (RGBA, 3857)
  ndvi_map   TEXT NOT NULL,               -- /layers/... 8-bit PNG: 0..254 = (NDVI+1)/2*254, 255 = no data
  bounds     JSONB NOT NULL,              -- [[south, west], [north, east]]
  PRIMARY KEY (aoi_id, date)
);

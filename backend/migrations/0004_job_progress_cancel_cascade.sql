-- Progress and cancellation of analysis jobs, 'cancelled' status, cascading deletes for AOI/monitor removal.
ALTER TABLE analysis_job
  ADD COLUMN stage            TEXT,
  ADD COLUMN progress         SMALLINT NOT NULL DEFAULT 0 CHECK (progress BETWEEN 0 AND 100),
  ADD COLUMN cancel_requested BOOLEAN  NOT NULL DEFAULT false;

ALTER TABLE analysis_job DROP CONSTRAINT analysis_job_status_check;
ALTER TABLE analysis_job ADD CONSTRAINT analysis_job_status_check
  CHECK (status IN ('queued','running','done','failed','cancelled'));

ALTER TABLE monitor         DROP CONSTRAINT monitor_aoi_id_fkey,
                            ADD  CONSTRAINT monitor_aoi_id_fkey FOREIGN KEY (aoi_id) REFERENCES aoi(id) ON DELETE CASCADE;
ALTER TABLE analysis_job    DROP CONSTRAINT analysis_job_aoi_id_fkey,
                            ADD  CONSTRAINT analysis_job_aoi_id_fkey FOREIGN KEY (aoi_id) REFERENCES aoi(id) ON DELETE CASCADE;
ALTER TABLE analysis_job    DROP CONSTRAINT analysis_job_monitor_id_fkey,
                            ADD  CONSTRAINT analysis_job_monitor_id_fkey FOREIGN KEY (monitor_id) REFERENCES monitor(id) ON DELETE SET NULL;
ALTER TABLE analysis_result DROP CONSTRAINT analysis_result_job_id_fkey,
                            ADD  CONSTRAINT analysis_result_job_id_fkey FOREIGN KEY (job_id) REFERENCES analysis_job(id) ON DELETE CASCADE;
ALTER TABLE loss_polygon    DROP CONSTRAINT loss_polygon_job_id_fkey,
                            ADD  CONSTRAINT loss_polygon_job_id_fkey FOREIGN KEY (job_id) REFERENCES analysis_job(id) ON DELETE CASCADE;
ALTER TABLE alert           DROP CONSTRAINT alert_monitor_id_fkey,
                            ADD  CONSTRAINT alert_monitor_id_fkey FOREIGN KEY (monitor_id) REFERENCES monitor(id) ON DELETE CASCADE;
ALTER TABLE alert           DROP CONSTRAINT alert_job_id_fkey,
                            ADD  CONSTRAINT alert_job_id_fkey FOREIGN KEY (job_id) REFERENCES analysis_job(id) ON DELETE CASCADE;
ALTER TABLE ndvi_timeseries DROP CONSTRAINT ndvi_timeseries_aoi_id_fkey,
                            ADD  CONSTRAINT ndvi_timeseries_aoi_id_fkey FOREIGN KEY (aoi_id) REFERENCES aoi(id) ON DELETE CASCADE;
CREATE INDEX analysis_job_aoi_created_idx ON analysis_job (aoi_id, created_at DESC);

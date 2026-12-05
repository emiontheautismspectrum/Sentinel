-- One alert per finished job: the scheduler may look at the same job on every tick.
CREATE UNIQUE INDEX alert_job_uniq ON alert (job_id);

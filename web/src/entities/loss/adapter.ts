import type { Polygon } from 'geojson';
import type { z } from 'zod';
import type { AlertDto, AnalysisResultDto, AoiDto, JobStatusDto, JobSummaryDto, MonitorDto } from './dto';
import type { Alert, Aoi, JobStatus, JobSummary, LossAnalysis, Monitor } from './model';

const range = (p: string) => { const [from, to] = p.split('/'); return { from, to }; };

export const toAoi = (d: z.infer<typeof AoiDto>): Aoi => ({ id: d.id, name: d.name, geometry: d.geometry as Polygon, createdAt: d.created_at });

export const toLossAnalysis = (d: z.infer<typeof AnalysisResultDto>): LossAnalysis => ({
  jobId: d.job_id, aoiId: d.aoi_id, before: range(d.period_before), after: range(d.period_after),
  stats: { forestHa: d.stats.forest_area_ha, lossHa: d.stats.loss_area_ha, lossPercent: d.stats.loss_percent },
  patches: d.polygons.features.map((f) => ({
    areaHa: f.properties.area_ha, cause: f.properties.cause ?? null, causeConfidence: f.properties.cause_confidence ?? null,
    causeEvidence: f.properties.cause_evidence ?? null, confidence: f.properties.confidence ?? null, geometry: f.geometry,
  })),
  layers: { beforeRgb: d.layers.before_rgb, afterRgb: d.layers.after_rgb, lossMask: d.layers.loss_mask, bounds: d.layers.bounds },
  modelVersion: d.model.version, warnings: d.warnings ?? [],
});

export const toMonitor = (d: z.infer<typeof MonitorDto>): Monitor => ({
  id: d.id, aoiId: d.aoi_id, intervalDays: d.interval_days, thresholdHa: d.alert_threshold_ha, active: d.active, lastRunAt: d.last_run_at ?? null,
  lastJob: d.last_job ? { jobId: d.last_job.job_id, status: d.last_job.status, lossHa: d.last_job.loss_area_ha ?? null, finishedAt: d.last_job.finished_at ?? null } : null,
});

export const toAlert = (d: z.infer<typeof AlertDto>): Alert => ({ id: d.id, monitorId: d.monitor_id, jobId: d.job_id, lossHa: d.loss_area_ha, isRead: d.is_read, createdAt: d.created_at });

export const toJobStatus = (d: z.infer<typeof JobStatusDto>): JobStatus => ({
  status: d.status, stage: d.stage ?? null, progress: d.progress, error: d.error ?? null, createdAt: d.created_at, finishedAt: d.finished_at ?? null,
});

export const toJobSummary = (d: z.infer<typeof JobSummaryDto>): JobSummary => ({
  jobId: d.job_id, aoiId: d.aoi_id, status: d.status, stage: d.stage ?? null, progress: d.progress ?? 0, error: d.error ?? null, source: d.source ?? null,
  before: d.period_before, after: d.period_after, lossHa: d.loss_area_ha ?? null, modelVersion: d.model_version ?? null, monitorId: d.monitor_id ?? null,
  createdAt: d.created_at, finishedAt: d.finished_at ?? null,
});

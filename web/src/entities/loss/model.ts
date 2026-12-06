import type { Polygon } from 'geojson';

export type JobState = 'queued' | 'running' | 'done' | 'failed' | 'cancelled';
export type LossCause = 'fire' | 'logging' | 'degradation' | null;

export interface Aoi { id: string; name: string; geometry: Polygon; createdAt: string }

export interface LossPatch {
  areaHa: number; cause: LossCause; causeConfidence: 'high' | 'medium' | 'low' | null; causeEvidence: string | null;
  confidence: number | null; geometry: Record<string, unknown>;
}

export interface LossAnalysis {
  jobId: string;
  aoiId: string;
  before: { from: string; to: string };
  after: { from: string; to: string };
  stats: { forestHa: number; lossHa: number; lossPercent: number };
  patches: LossPatch[];
  /** Растровые слои как есть (пути вида /layers/<id>/before_rgb.png); bounds = [[юг, запад], [север, восток]]. */
  layers: { beforeRgb: string; afterRgb: string; lossMask: string; bounds: [[number, number], [number, number]] };
  modelVersion: string;
  warnings: string[];
}

export interface Monitor {
  id: string; aoiId: string; intervalDays: number; thresholdHa: number; active: boolean; lastRunAt: string | null;
  lastJob: { jobId: string; status: JobState; lossHa: number | null; finishedAt: string | null } | null;
}

export interface Alert { id: number; monitorId: string; jobId: string; lossHa: number; isRead: boolean; createdAt: string }

/** Ответ POST /analyses: готовый (кэш) результат или номер задачи в очереди. */
export type StartedAnalysis = { kind: 'done'; result: LossAnalysis } | { kind: 'queued'; jobId: string };

export interface JobStatus { status: JobState; stage: string | null; progress: number; error: string | null; createdAt: string; finishedAt: string | null }
export interface JobSummary {
  jobId: string; aoiId: string; status: JobState; stage: string | null; progress: number; error: string | null; source: 'copernicus' | 'local' | null;
  before: string; after: string; lossHa: number | null; modelVersion: string | null; monitorId: string | null; createdAt: string; finishedAt: string | null;
}
/** Список с общим числом строк из заголовка X-Total-Count. */
export interface Page<T> { items: T[]; total: number }

export type Priority = 'high' | 'medium' | 'low';
export interface LivePlot {
  id: string; kind: string; areaHa: number; ndvi: number | null; ndviDate: string | null; trendPer30d: number | null;
  dynamics: { date: string; ndvi: number }[]; priority: Priority; rank: number; geometry: GeoJSON.Polygon | GeoJSON.MultiPolygon;
}
export interface LivePlots { plots: LivePlot[]; notes: string[] }

import { z } from 'zod';
import { backend, BackendError } from '@/shared/api/backend';
import {
  AlertDto, AnalysisResultDto, AoiDto, CancelDto, DatesApiDto, DistrictSummaryDto, HealthDto, IdDto, JobIdDto, JobStatusDto, JobSummaryDto,
  MonitorDto, NdviAnalysisDto, NdviPointsDto, PlotsApiDto, TaskAcceptedDto, TerritoryApiDto, UpdatedDto,
} from './dto';
import { toAlert, toAoi, toJobStatus, toJobSummary, toLossAnalysis, toMonitor } from './adapter';
import type { JobState, LivePlots, Page, StartedAnalysis } from './model';

export interface PageParams { limit?: number; offset?: number }
/** Failed worker tasks come back as HTTP 200 with only {status:'failed', error}: surface the message before strict parsing. */
const failedTask = (data: unknown) => {
  const d = data as { status?: unknown; error?: unknown } | null;
  if (d && d.status === 'failed') throw new BackendError(typeof d.error === 'string' ? d.error : 'Task failed', 'task_failed', 200);
};
const page = <T,>(items: T[], total: number | null): Page<T> => ({ items, total: total ?? items.length });

export const fetchHealth = async () => {
  // 503 тоже содержит тело Health: «часть сервисов недоступна» — это данные, а не сбой запроса.
  const r = await backend('GET', '/health', { 200: HealthDto, 503: HealthDto });
  return { ok: r.status === 200, postgres: r.data.postgres ?? 'down', redis: r.data.redis ?? 'down' };
};

/* ───── области интереса ───── */
export const fetchAois = async (p: PageParams = {}) => {
  const r = await backend('GET', '/aois', { 200: z.array(AoiDto) }, { query: { ...p } });
  return page(r.data.map(toAoi), r.total);
};
export const fetchAoi = async (id: string) => toAoi((await backend('GET', `/aois/${id}`, { 200: AoiDto })).data);
export const createAoi = async (input: { name: string; geometry: GeoJSON.Polygon }) => (await backend('POST', '/aois', { 201: IdDto }, { body: input })).data.id;
export const renameAoi = async (id: string, name: string) => toAoi((await backend('PATCH', `/aois/${id}`, { 200: AoiDto }, { body: { name } })).data);
/** 409 aoi_busy, пока по области идёт анализ: сначала отмените его. */
export const deleteAoi = async (id: string) => { await backend('DELETE', `/aois/${id}`, { 204: null }); };
export const fetchLatestAnalysis = async (aoiId: string) => toLossAnalysis((await backend('GET', `/aois/${aoiId}/analyses/latest`, { 200: AnalysisResultDto })).data);
export const fetchTimeseries = async (aoiId: string) => (await backend('GET', `/aois/${aoiId}/timeseries`, { 200: NdviPointsDto })).data;

/* ───── анализ потерь леса (долгая задача 10–25 минут) ───── */
export interface StartAnalysisInput { aoiId: string; periodBefore: string; periodAfter: string; source?: 'copernicus' | 'local' }
export async function startAnalysis(i: StartAnalysisInput): Promise<StartedAnalysis> {
  const r = await backend<unknown>('POST', '/analyses', { 200: z.unknown(), 202: z.unknown() }, {
    body: { aoi_id: i.aoiId, period_before: i.periodBefore, period_after: i.periodAfter, ...(i.source ? { source: i.source } : {}) },
  });
  return r.status === 200
    ? { kind: 'done', result: toLossAnalysis(AnalysisResultDto.parse(r.data)) }
    : { kind: 'queued', jobId: JobIdDto.parse(r.data).job_id };
}
export const fetchJob = async (id: string) => toJobStatus((await backend('GET', `/analyses/${id}`, { 200: JobStatusDto })).data);
export const fetchAnalysisResult = async (id: string) => toLossAnalysis((await backend('GET', `/analyses/${id}/result`, { 200: AnalysisResultDto })).data);
export const cancelAnalysis = async (id: string) => {
  const d = (await backend('POST', `/analyses/${id}/cancel`, { 202: CancelDto })).data;
  return { jobId: d.job_id, status: d.status, cancelRequested: d.cancel_requested ?? false };
};
export const fetchAnalyses = async (p: PageParams & { aoiId?: string; status?: JobState } = {}) => {
  const r = await backend('GET', '/analyses', { 200: z.array(JobSummaryDto) }, { query: { aoi_id: p.aoiId, status: p.status, limit: p.limit, offset: p.offset } });
  return page(r.data.map(toJobSummary), r.total);
};

/* ───── мониторинг и тревоги ───── */
export const fetchMonitors = async (p: PageParams = {}) => {
  const r = await backend('GET', '/monitors', { 200: z.array(MonitorDto) }, { query: { ...p } });
  return page(r.data.map(toMonitor), r.total);
};
export const fetchMonitor = async (id: string) => toMonitor((await backend('GET', `/monitors/${id}`, { 200: MonitorDto })).data);
export const createMonitor = async (i: { aoiId: string; intervalDays: number; thresholdHa: number }) =>
  (await backend('POST', '/monitors', { 201: IdDto }, { body: { aoi_id: i.aoiId, interval_days: i.intervalDays, alert_threshold_ha: i.thresholdHa } })).data.id;
export const updateMonitor = async (id: string, patch: { active?: boolean; intervalDays?: number; thresholdHa?: number }) =>
  toMonitor((await backend('PATCH', `/monitors/${id}`, { 200: MonitorDto }, { body: { active: patch.active, interval_days: patch.intervalDays, alert_threshold_ha: patch.thresholdHa } })).data);
export const deleteMonitor = async (id: string) => { await backend('DELETE', `/monitors/${id}`, { 204: null }); };

export const fetchAlerts = async (p: PageParams & { isRead?: boolean } = {}) => {
  const r = await backend('GET', '/alerts', { 200: z.array(AlertDto) }, { query: { is_read: p.isRead, limit: p.limit, offset: p.offset } });
  return page(r.data.map(toAlert), r.total);
};
export const markAlertRead = async (id: number) => { await backend('PATCH', `/alerts/${id}`, { 204: null }); };
export const markAllAlertsRead = async () => (await backend('POST', '/alerts/read-all', { 200: UpdatedDto })).data.updated;

/* ───── территория, даты, NDVI-сравнение ───── */
export const fetchTerritoryApi = async (aoiId?: string) => (await backend('GET', '/territory', { 200: TerritoryApiDto }, { query: { aoi_id: aoiId } })).data;
export const fetchDatesApi = async (aoiId?: string) => (await backend('GET', '/dates', { 200: DatesApiDto }, { query: { aoi_id: aoiId } })).data;

/** Короткая задача воркера: 202 с task_id, затем повторяем запрос, пока не придёт 200. */
export async function pollNdviAnalysis(aoiId: string, from: string, to: string, opts: { intervalMs?: number; timeoutMs?: number; signal?: AbortSignal } = {}) {
  const { intervalMs = 1500, timeoutMs = 180_000, signal } = opts;
  const started = Date.now();
  for (;;) {
    const r = await backend<unknown>('GET', `/aois/${aoiId}/ndvi-analysis`, { 200: z.unknown(), 202: z.unknown() }, { query: { from, to }, signal });
    if (r.status === 200) { failedTask(r.data); return NdviAnalysisDto.parse(r.data); }
    TaskAcceptedDto.parse(r.data);
    if (Date.now() - started > timeoutMs) throw new Error('timeout');
    await new Promise((res) => setTimeout(res, intervalMs));
  }
}
export const fetchNdviTask = async (id: string) => (await backend<unknown>('GET', `/ndvi-tasks/${id}`, { 200: z.unknown(), 202: TaskAcceptedDto })).status;

/* ───── районы (готовые результаты) ───── */
export const fetchDistricts = async () => (await backend('GET', '/districts', { 200: z.array(DistrictSummaryDto) })).data;
export const fetchDistrictResult = async (name: string) => (await backend('GET', `/districts/${name}/result`, { 200: z.record(z.string(), z.unknown()) })).data;

/** Участки области: задача воркера, как у ndvi-analysis (202, затем 200). 409 no_scenes, если у области меньше 3 дат съёмки. */
export async function pollPlots(aoiId?: string, opts: { intervalMs?: number; timeoutMs?: number; signal?: AbortSignal } = {}): Promise<LivePlots> {
  const { intervalMs = 1500, timeoutMs = 180_000, signal } = opts;
  const started = Date.now();
  for (;;) {
    const r = await backend<unknown>('GET', '/plots', { 200: z.unknown(), 202: z.unknown() }, { query: { aoi_id: aoiId }, signal });
    if (r.status === 200) {
      failedTask(r.data);
      const d = PlotsApiDto.parse(r.data);
      if (d.status === 'failed') throw new Error(d.error ?? 'Plots computation failed');
      const notes = d.plots.notes;
      return {
        notes: Array.isArray(notes) ? notes.map(String) : typeof notes === 'string' ? [notes] : [],
        plots: d.plots.features.map((f) => ({
          id: String(f.properties.id), kind: f.properties.kind, areaHa: f.properties.area_ha, ndvi: f.properties.ndvi ?? null, ndviDate: f.properties.ndvi_date ?? null,
          trendPer30d: f.properties.trend_per_30d ?? null, dynamics: f.properties.dynamics ?? [], priority: f.properties.priority, rank: f.properties.priority_rank,
          geometry: f.geometry as GeoJSON.Polygon | GeoJSON.MultiPolygon,
        })).sort((a, b) => a.rank - b.rank),
      };
    }
    TaskAcceptedDto.parse(r.data);
    if (Date.now() - started > timeoutMs) throw new Error('timeout');
    await new Promise((res) => setTimeout(res, intervalMs));
  }
}

export interface DistrictLossFilter { year?: number; cause?: 'fire' | 'logging' | 'degradation'; minAreaHa?: number; limit?: number }
export interface DistrictLoss { features: { geometry: GeoJSON.Geometry; properties: Record<string, unknown> }[]; total: number }
/** Loss polygons of a pre-computed district (GeoJSON, largest first); `total` counts all matches, not just the page. */
export async function fetchDistrictLoss(name: string, f: DistrictLossFilter = {}): Promise<DistrictLoss> {
  const r = await backend('GET', `/districts/${name}/loss`, { 200: z.object({ features: z.array(z.object({ geometry: z.record(z.string(), z.unknown()), properties: z.record(z.string(), z.unknown()).nullable() }).passthrough()) }).passthrough() },
    { query: { year: f.year, cause: f.cause, min_area_ha: f.minAreaHa, limit: f.limit } });
  return { features: r.data.features.map((x) => ({ geometry: x.geometry as unknown as GeoJSON.Geometry, properties: x.properties ?? {} })), total: r.total ?? r.data.features.length };
}

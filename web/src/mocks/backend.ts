import territory from './fixtures/territory.json';
import analysisFx from './fixtures/analysis-2025-06-10_2025-08-05.json';

/**
 * Симулятор UzSpace API (openapi.yaml) внутри страницы: когда настоящий бэкенд не отвечает, экраны мониторинга
 * работают на нём. Состояние живёт в памяти вкладки. Анализ проходит через очередь, этапы и проценты, как на сервере.
 */
export interface SimResponse { status: number; body?: unknown; headers?: Record<string, string> }

type Status = 'queued' | 'running' | 'done' | 'failed' | 'cancelled';
interface Aoi { id: string; name: string; geometry: unknown; created_at: string }
interface Job { id: string; aoi_id: string; period_before: string; period_after: string; source: string; created_at: number; monitor_id: string | null; cancelled_at?: number }
interface Monitor { id: string; aoi_id: string; interval_days: number; alert_threshold_ha: number; active: boolean; last_run_at: string | null; last_job_id: string | null }
interface Alert { id: number; monitor_id: string; job_id: string; loss_area_ha: number; is_read: boolean; created_at: string }

const uid = () => crypto.randomUUID();
const iso = (ms: number) => new Date(ms).toISOString();
const DAY = 86_400_000;
const STAGES: [number, string][] = [[0.15, 'Searching scenes'], [0.4, 'Downloading imagery (before)'], [0.65, 'Downloading imagery (after)'], [0.85, 'Classifying loss'], [1, 'Writing results']];
const RUN_MS = 9000;

const poly = (territory.boundary.features[0] as { geometry: unknown }).geometry;
const bbox = territory.bbox as number[];
const areaKm2 = (g: { coordinates: number[][][] }) => {
  const ring = g.coordinates[0]; let s = 0;
  for (let i = 0; i < ring.length - 1; i++) s += ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1];
  const lat = ring[0][1] * Math.PI / 180;
  return Math.abs(s / 2) * 111.32 * 111.32 * Math.cos(lat);
};

const now = Date.now();
const state = {
  aois: [{ id: 'a0000000-0000-4000-8000-000000000001', name: 'Forest block', geometry: poly, created_at: iso(now - 30 * DAY) }] as Aoi[],
  jobs: [] as Job[],
  monitors: [] as Monitor[],
  alerts: [] as Alert[],
  alertSeq: 2,
};
// Один завершённый анализ, один монитор и две тревоги: экраны не пустые с первого запуска
const seedJob: Job = { id: 'b0000000-0000-4000-8000-000000000001', aoi_id: state.aois[0].id, period_before: '2024-06-01/2024-08-31', period_after: '2025-06-01/2025-08-31', source: 'copernicus', created_at: now - 20 * DAY, monitor_id: 'c0000000-0000-4000-8000-000000000001' };
state.jobs.push(seedJob);
state.monitors.push({ id: 'c0000000-0000-4000-8000-000000000001', aoi_id: state.aois[0].id, interval_days: 30, alert_threshold_ha: 5, active: true, last_run_at: iso(now - 20 * DAY), last_job_id: seedJob.id });
state.alerts.push(
  { id: 1, monitor_id: 'c0000000-0000-4000-8000-000000000001', job_id: seedJob.id, loss_area_ha: 12.4, is_read: false, created_at: iso(now - 20 * DAY) },
  { id: 2, monitor_id: 'c0000000-0000-4000-8000-000000000001', job_id: seedJob.id, loss_area_ha: 6.1, is_read: true, created_at: iso(now - 50 * DAY) },
);

const err = (status: number, code: string, message: string): SimResponse => ({ status, body: { error: { code, message } } });
const list = <T,>(items: T[], q: URLSearchParams): SimResponse => {
  const limit = q.get('limit') ?? '50', offset = q.get('offset') ?? '0';
  if (!/^\d+$/.test(limit) || +limit < 1 || +limit > 200 || !/^\d+$/.test(offset)) return err(400, 'invalid_filter', 'limit must be 1-200, offset >= 0');
  return { status: 200, body: items.slice(+offset, +offset + +limit), headers: { 'X-Total-Count': String(items.length) } };
};

function jobView(j: Job): { status: Status; progress: number; stage: string | null } {
  const age = Date.now() - j.created_at, seeded = j.id === seedJob.id;
  let status: Status = seeded || age > RUN_MS + 1500 ? 'done' : age > 1500 ? 'running' : 'queued';
  if (j.cancelled_at) status = 'cancelled';
  const raw = Math.min(1, Math.max(0, (age - 1500) / RUN_MS));
  const progress = status === 'done' ? 100 : status === 'queued' ? 0 : status === 'cancelled' ? Math.round(Math.min(1, (j.cancelled_at! - j.created_at - 1500) / RUN_MS) * 90) : Math.round(raw * 95);
  const stage = status === 'running' ? (STAGES.find(([t]) => raw <= t) ?? STAGES[4])[1] : null;
  return { status, progress, stage };
}

/** Результат анализа строится из демо-зон: те же участки, но как «потери леса» с причинами. */
function resultOf(j: Job) {
  const causes = [['fire', 'high', 'dNBR 0.31>=0.27; FIRMS 2 within 1 km'], ['logging', 'medium', 'NDVI drop 0.34; road within 200 m'], ['degradation', 'low', 'no burn signal; diffuse shape'], ['logging', 'high', 'NDVI drop 0.41; compact patch']] as const;
  const zones = (analysisFx.zones as { geometry: unknown; ndvi_delta: number }[]);
  const shift = (i: number) => (i % 2 ? 1 : -1) * 0.012 * Math.ceil(i / 2);
  const features = Array.from({ length: 4 }, (_, i) => {
    const base = zones[i % zones.length].geometry as { coordinates: number[][][] };
    const geometry = { type: 'Polygon', coordinates: base.coordinates.map((r) => r.map(([x, y]) => [x + (i >= zones.length ? shift(i) : 0), y + (i >= zones.length ? shift(i + 1) : 0)])) };
    return { type: 'Feature', geometry, properties: { area_ha: [12.4, 7.9, 4.2, 3.1][i], cause: causes[i][0], cause_confidence: causes[i][1], cause_evidence: causes[i][2], became: null, confidence: [0.91, 0.78, 0.55, 0.84][i] } };
  });
  const loss = features.reduce((s, f) => s + f.properties.area_ha, 0);
  return {
    job_id: j.id, aoi_id: j.aoi_id, period_before: j.period_before, period_after: j.period_after,
    stats: { forest_area_ha: 5240, loss_area_ha: Math.round(loss * 10) / 10, loss_percent: Math.round((loss / 5240) * 1000) / 10 },
    polygons: { type: 'FeatureCollection', features },
    layers: { before_rgb: '/demo/ndvi-2025-06-10.webp', after_rgb: '/demo/ndvi-2025-08-05.webp', loss_mask: '/demo/change-2025-06-10_2025-08-05.png', bounds: [[bbox[1], bbox[0]], [bbox[3], bbox[2]]] },
    model: { version: 'rf_v1' },
    warnings: j.period_before.slice(5, 7) !== j.period_after.slice(5, 7) ? ['The periods fall in different seasons: part of the change is seasonal'] : undefined,
  };
}

const summary = (j: Job) => {
  const v = jobView(j), done = v.status === 'done';
  return {
    job_id: j.id, aoi_id: j.aoi_id, status: v.status, stage: v.stage, progress: v.progress, source: j.source, period_before: j.period_before, period_after: j.period_after,
    loss_area_ha: done ? resultOf(j).stats.loss_area_ha : null, model_version: done ? 'rf_v1' : null, monitor_id: j.monitor_id, created_at: iso(j.created_at),
    finished_at: done ? iso(j.created_at + RUN_MS + 1500) : null,
  };
};
const monitorView = (m: Monitor) => {
  const j = state.jobs.find((x) => x.id === m.last_job_id), v = j && jobView(j);
  return {
    id: m.id, aoi_id: m.aoi_id, interval_days: m.interval_days, alert_threshold_ha: m.alert_threshold_ha, active: m.active, last_run_at: m.last_run_at,
    last_job: j && v ? { job_id: j.id, status: v.status, loss_area_ha: v.status === 'done' ? resultOf(j).stats.loss_area_ha : null, finished_at: v.status === 'done' ? iso(j.created_at + RUN_MS + 1500) : null } : null,
  };
};

const PERIOD = /^\d{4}-\d{2}-\d{2}\/\d{4}-\d{2}-\d{2}$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function resolveBackend(method: string, rawPath: string, query: URLSearchParams, body: Record<string, unknown> | null): SimResponse {
  const path = rawPath.replace(/\/$/, '');
  const parts = path.split('/').filter(Boolean);
  if (path === '/health') return { status: 200, body: { postgres: 'ok', redis: 'ok' } };

  if (parts[0] === 'aois') {
    if (parts.length === 1) {
      if (method === 'GET') return list([...state.aois].reverse(), query);
      if (method === 'POST') {
        const name = String(body?.name ?? '').trim(), g = body?.geometry as { type?: string; coordinates?: number[][][] } | undefined;
        if (!name) return err(400, 'invalid_name', 'Name must not be empty');
        if (!g || g.type !== 'Polygon' || !g.coordinates?.[0] || g.coordinates[0].length < 4) return err(400, 'invalid_polygon', 'A polygon with at least 3 vertices is required');
        if (areaKm2(g as { coordinates: number[][][] }) > 100) return err(400, 'area_too_large', 'The area must not exceed 100 km²');
        const a = { id: uid(), name, geometry: g, created_at: iso(Date.now()) };
        state.aois.push(a);
        return { status: 201, body: { id: a.id } };
      }
    }
    const a = state.aois.find((x) => x.id === parts[1]);
    if (parts.length >= 2 && !UUID.test(parts[1])) return err(400, 'invalid_aoi_id', 'Invalid area id');
    if (parts.length === 2) {
      if (!a) return err(404, 'aoi_not_found', 'Area not found');
      if (method === 'GET') return { status: 200, body: a };
      if (method === 'PATCH') { const n = String(body?.name ?? '').trim(); if (!n) return err(400, 'invalid_name', 'Name must not be empty'); a.name = n; return { status: 200, body: a }; }
      if (method === 'DELETE') {
        if (state.jobs.some((j) => j.aoi_id === a.id && ['queued', 'running'].includes(jobView(j).status))) return err(409, 'aoi_busy', 'An analysis of this area is queued or running: cancel it first');
        state.aois = state.aois.filter((x) => x !== a); state.jobs = state.jobs.filter((j) => j.aoi_id !== a.id);
        const gone = state.monitors.filter((m) => m.aoi_id === a.id).map((m) => m.id);
        state.monitors = state.monitors.filter((m) => !gone.includes(m.id)); state.alerts = state.alerts.filter((x) => !gone.includes(x.monitor_id));
        return { status: 204 };
      }
    }
    if (parts[2] === 'analyses' && parts[3] === 'latest') {
      if (!a) return err(404, 'aoi_not_found', 'Area not found');
      const j = [...state.jobs].reverse().find((x) => x.aoi_id === a.id && jobView(x).status === 'done');
      return j ? { status: 200, body: resultOf(j) } : err(404, 'no_analysis', 'No finished analysis for this area yet');
    }
    if (parts[2] === 'timeseries') return a ? { status: 200, body: [] } : err(404, 'aoi_not_found', 'Area not found');
  }

  if (parts[0] === 'analyses') {
    if (parts.length === 1 && method === 'GET') {
      const st = query.get('status'), aoi = query.get('aoi_id');
      if (st && !['queued', 'running', 'done', 'failed', 'cancelled'].includes(st)) return err(400, 'invalid_filter', 'Unknown status');
      return list([...state.jobs].reverse().filter((j) => (!aoi || j.aoi_id === aoi) && (!st || jobView(j).status === st)).map(summary), query);
    }
    if (parts.length === 1 && method === 'POST') {
      const aoi = String(body?.aoi_id ?? ''), before = String(body?.period_before ?? ''), after = String(body?.period_after ?? ''), source = String(body?.source ?? 'copernicus');
      if (!UUID.test(aoi)) return err(400, 'invalid_aoi_id', 'Invalid area id');
      if (!PERIOD.test(before) || !PERIOD.test(after)) return err(400, 'invalid_period', 'Periods must look like YYYY-MM-DD/YYYY-MM-DD');
      if (before.split('/')[0] > before.split('/')[1] || after.split('/')[0] > after.split('/')[1] || before.split('/')[1] >= after.split('/')[0]) return err(400, 'invalid_period', 'The "before" period must end before the "after" period starts and each range must be ordered');
      if (!['copernicus', 'local'].includes(source)) return err(400, 'invalid_source', 'source must be copernicus or local');
      if (!state.aois.some((x) => x.id === aoi)) return err(404, 'aoi_not_found', 'Area not found');
      const same = state.jobs.find((j) => j.aoi_id === aoi && j.period_before === before && j.period_after === after && j.source === source && jobView(j).status === 'done');
      if (same) return { status: 200, body: resultOf(same) };
      const j: Job = { id: uid(), aoi_id: aoi, period_before: before, period_after: after, source, created_at: Date.now(), monitor_id: null };
      state.jobs.push(j);
      return { status: 202, body: { job_id: j.id } };
    }
    const j = state.jobs.find((x) => x.id === parts[1]);
    if (parts.length >= 2 && !UUID.test(parts[1])) return err(400, 'invalid_id', 'Invalid id');
    if (!j) return err(404, 'job_not_found', 'Analysis not found');
    const v = jobView(j);
    if (parts.length === 2 && method === 'GET') {
      return { status: 200, body: { status: v.status, stage: v.stage, progress: v.progress, created_at: iso(j.created_at), ...(v.status === 'done' ? { finished_at: iso(j.created_at + RUN_MS + 1500) } : {}), ...(v.status === 'cancelled' ? { error: 'cancelled by user' } : {}) } };
    }
    if (parts[2] === 'result') return v.status === 'done' ? { status: 200, body: resultOf(j) } : err(409, 'not_ready', 'The analysis is not finished yet');
    if (parts[2] === 'cancel' && method === 'POST') {
      if (v.status === 'done' || v.status === 'failed' || v.status === 'cancelled') return err(409, 'already_finished', 'The analysis is already finished');
      j.cancelled_at = Date.now();
      return { status: 202, body: { job_id: j.id, status: 'cancelled', cancel_requested: true } };
    }
  }

  if (parts[0] === 'monitors') {
    if (parts.length === 1 && method === 'GET') return list([...state.monitors].reverse().map(monitorView), query);
    if (parts.length === 1 && method === 'POST') {
      const aoi = String(body?.aoi_id ?? ''), days = Number(body?.interval_days), th = Number(body?.alert_threshold_ha);
      if (!Number.isInteger(days) || days < 1 || days > 365) return err(400, 'invalid_interval', 'interval_days must be 1-365');
      if (!Number.isFinite(th) || th < 0) return err(400, 'invalid_threshold', 'alert_threshold_ha must be >= 0');
      if (!state.aois.some((x) => x.id === aoi)) return err(404, 'aoi_not_found', 'Area not found');
      const m: Monitor = { id: uid(), aoi_id: aoi, interval_days: days, alert_threshold_ha: th, active: true, last_run_at: null, last_job_id: null };
      state.monitors.push(m);
      return { status: 201, body: { id: m.id } };
    }
    const m = state.monitors.find((x) => x.id === parts[1]);
    if (!m) return err(404, 'job_not_found', 'Monitor not found');
    if (method === 'GET') return { status: 200, body: monitorView(m) };
    if (method === 'PATCH') {
      if (body?.interval_days !== undefined) { const d = Number(body.interval_days); if (!Number.isInteger(d) || d < 1 || d > 365) return err(400, 'invalid_interval', 'interval_days must be 1-365'); m.interval_days = d; }
      if (body?.alert_threshold_ha !== undefined) { const t = Number(body.alert_threshold_ha); if (!Number.isFinite(t) || t < 0) return err(400, 'invalid_threshold', 'alert_threshold_ha must be >= 0'); m.alert_threshold_ha = t; }
      if (typeof body?.active === 'boolean') m.active = body.active;
      return { status: 200, body: monitorView(m) };
    }
    if (method === 'DELETE') { state.monitors = state.monitors.filter((x) => x !== m); state.alerts = state.alerts.filter((x) => x.monitor_id !== m.id); return { status: 204 }; }
  }

  if (parts[0] === 'alerts') {
    if (parts.length === 1 && method === 'GET') {
      const r = query.get('is_read');
      if (r !== null && r !== 'true' && r !== 'false') return err(400, 'invalid_filter', 'is_read must be true or false');
      return list([...state.alerts].reverse().filter((a) => r === null || a.is_read === (r === 'true')), query);
    }
    if (parts[1] === 'read-all' && method === 'POST') { const n = state.alerts.filter((a) => !a.is_read).length; state.alerts.forEach((a) => { a.is_read = true; }); return { status: 200, body: { updated: n } }; }
    if (parts.length === 2 && method === 'PATCH') {
      if (!/^\d+$/.test(parts[1])) return err(400, 'invalid_id', 'Invalid id');
      const a = state.alerts.find((x) => x.id === +parts[1]);
      if (!a) return err(404, 'alert_not_found', 'Alert not found');
      a.is_read = true; return { status: 204 };
    }
  }

  if (parts[0] === 'districts') return parts.length === 1 ? { status: 200, body: [] } : err(404, 'not_found', 'District not found');
  return err(404, 'not_found', `No route ${method} ${path}`);
}

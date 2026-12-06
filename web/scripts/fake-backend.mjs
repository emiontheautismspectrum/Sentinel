// Фиктивный UzSpace API по openapi.yaml для проверки связки фронта без настоящего бэкенда.
// Запуск: node scripts/fake-backend.mjs [порт]   затем   VITE_PROXY_TARGET=http://localhost:8080 npm run dev
// Данные берутся из демо-фикстур; /layers/* отдаёт файлы из public/demo. Анализ отвечает 202, затем 200.
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const fx = (n) => JSON.parse(fs.readFileSync(path.join(root, 'src/mocks/fixtures', n), 'utf8'));
const port = Number(process.argv[2] ?? 8080);
const AOI = '11111111-1111-4111-8111-111111111111';
const territory = fx('territory.json'), dates = fx('dates.json');
const source = { name: 'Sentinel-2 L2A (fake)', type: 'optical', provider: 'ESA Copernicus', resolution_m: 10, revisit_days: 5, coverage: 'Test area', limitations: ['Fake data for wiring checks'] };
const layer = (p) => p.replace('/demo/', '/layers/demo/');
const calls = new Map();

const send = (res, status, body, headers = {}) => { res.writeHead(status, { 'content-type': 'application/json', ...headers }); res.end(body === undefined ? '' : JSON.stringify(body)); };
const err = (res, status, code, message, extra = {}) => send(res, status, { error: { code, message, ...extra } });
const poly = territory.boundary.features[0].geometry;

http.createServer((req, res) => {
  const u = new URL(req.url, 'http://x');
  const p = u.pathname.replace(/^\/api/, '');
  if (u.pathname.startsWith('/layers/demo/')) {
    const f = path.join(root, 'public/demo', path.basename(u.pathname));
    if (!fs.existsSync(f)) return err(res, 404, 'not_found', 'no file');
    res.writeHead(200, { 'content-type': f.endsWith('.webp') ? 'image/webp' : 'image/png' });
    return fs.createReadStream(f).pipe(res);
  }
  if (p === '/health') return send(res, 200, { postgres: 'ok', redis: 'ok' });
  if (process.env.API_TOKEN && req.headers.authorization !== `Bearer ${process.env.API_TOKEN}`) return err(res, 401, 'unauthorized', 'Bearer token required');
  if (p === '/aois') return send(res, 200, [{ id: AOI, name: territory.name, geometry: poly, created_at: '2026-01-01T00:00:00Z' }], { 'X-Total-Count': '1' });
  if (p === '/territory') return send(res, 200, { id: AOI, name: territory.name, area_km2: 150, bbox: territory.bbox, boundary: poly, source, scenes: { count: dates.dates.length, first: dates.dates[0].date, last: dates.dates.at(-1).date } });
  if (p === '/dates') {
    const d = dates.dates.map((s) => ({ date: s.date, cloud_pct: 4, ndvi_mean: 0.5, preview: layer(s.image), ndvi_map: layer(s.data) }));
    return send(res, 200, { aoi_id: AOI, bounds: [[territory.bbox[1], territory.bbox[0]], [territory.bbox[3], territory.bbox[2]]], scenes: d, rules: { min_gap_days: 20, max_cloud_pct: 30 }, pairs: dates.pairs.map((x) => ({ before: x.from, after: x.to, days: 60 })), recommended: { before: dates.recommended.from, after: dates.recommended.to, days: 56 } });
  }
  const m = p.match(/^\/aois\/([^/]+)\/ndvi-analysis$/);
  if (m) {
    const from = u.searchParams.get('from'), to = u.searchParams.get('to'), key = `${from}_${to}`;
    let a; try { a = fx(`analysis-${key}.json`); } catch { return err(res, 422, 'PAIR_UNAVAILABLE', 'No usable pair', { available_pairs: dates.pairs.slice(0, 3).map((x) => ({ before: x.from, after: x.to, days: 30 })) }); }
    const n = (calls.get(key) ?? 0) + 1; calls.set(key, n);
    if (n < 3) return send(res, 202, { task_id: '22222222-2222-4222-8222-222222222222', status: n === 1 ? 'queued' : 'running' });
    calls.delete(key);
    return send(res, 200, {
      task_id: '22222222-2222-4222-8222-222222222222', aoi_id: AOI, status: 'done', date_before: from, date_after: to, bbox: a.bbox,
      ndvi: { before: a.summary.ndvi_before, after: a.summary.ndvi_after, mean_change: a.summary.ndvi_after - a.summary.ndvi_before },
      images: { before: layer(a.assets.before), after: layer(a.assets.after), change: layer(a.assets.change) },
      zones: { type: 'FeatureCollection', features: a.zones.map((z, i) => ({ type: 'Feature', geometry: z.geometry, properties: { id: i + 1, kind: 'decline', area_ha: 10, mean_dndvi: z.ndvi_delta } })) },
      series: { territory: a.series.map((s) => ({ date: s.date, ndvi: s.territory })), decline_zones: a.series.map((s) => ({ date: s.date, ndvi: s.zone })) },
      source,
    });
  }
  if (p === '/plots') {
    const n = (calls.get('plots') ?? 0) + 1; calls.set('plots', n);
    if (n < 2) return send(res, 202, { task_id: '33333333-3333-4333-8333-333333333333', status: 'queued' });
    calls.delete('plots');
    const kinds = ['grassland', 'cropland', 'shrubland', 'tree_cover'];
    const plots = fx('plots.json').plots;
    return send(res, 200, {
      task_id: '33333333-3333-4333-8333-333333333333', aoi_id: AOI, status: 'done', source,
      plots: { type: 'FeatureCollection', notes: ['A plot is a connected land-cover patch, not a cadastral parcel.'], features: plots.map((pl, i) => {
        const last = pl.history.at(-1).values, series = pl.history.at(-1).values.map((v, k) => ({ date: `2025-0${5 + Math.min(k, 4)}-15`, ndvi: v }));
        return { type: 'Feature', geometry: pl.geometry, properties: { id: pl.id, kind: kinds[i % kinds.length], area_ha: pl.area_ha, ndvi: last.at(-1), ndvi_date: '2025-09-20', trend_per_30d: Math.round((last.at(-1) - last[0]) * 100) / 100 / 4, dynamics: series, score: 1 - i * 0.1, priority: i < 2 ? 'high' : i < 5 ? 'medium' : 'low', priority_rank: i + 1 } };
      }) },
    });
  }
  return err(res, 404, 'not_found', `No route ${p}`);
}).listen(port, () => console.log(`fake UzSpace API on :${port}`));

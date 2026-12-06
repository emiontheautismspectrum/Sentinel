import { afterEach, describe, expect, it, vi } from 'vitest';
import { env } from '@/shared/config/env';
import { BackendError } from '@/shared/api/backend';
import { ApiError } from '@/shared/api/http';
import { toLiveAnalysisDto, toLiveDates, toLiveTerritory, toApiError } from './convert';
import { toAnalysis } from '@/entities/analysis/adapter';
import { fetchAois, pollNdviAnalysis } from '@/entities/loss/api';
import { probeBackend } from '@/shared/api/mode';

const poly = { type: 'Polygon', coordinates: [[[69.1, 41.2], [69.2, 41.2], [69.2, 41.3], [69.1, 41.2]]] };
const source = { name: 'Sentinel-2 L2A', type: 'optical', coverage: 'global', limitations: ['clouds'] };
const analysis = {
  task_id: 't1', aoi_id: 'a1', status: 'done', date_before: '2025-06-10', date_after: '2025-08-05', bbox: [69.1, 41.2, 69.3, 41.35],
  ndvi: { before: 0.5, after: 0.45, mean_change: -0.05 }, images: { before: '/layers/b.png', after: '/layers/a.png', change: '/layers/c.png' },
  zones: { type: 'FeatureCollection', features: [
    { type: 'Feature', geometry: poly, properties: { kind: 'growth', mean_dndvi: 0.2 } },
    { type: 'Feature', geometry: poly, properties: { kind: 'decline', mean_dndvi: -0.18, area_ha: 3 } },
    { type: 'Feature', geometry: poly, properties: { kind: 'decline', mean_dndvi: -0.3, area_ha: 5 } },
  ] },
  series: { territory: [{ date: '2025-06-10', ndvi: 0.5 }, { date: '2025-08-05', ndvi: 0.45 }], decline_zones: [{ date: '2025-06-10', ndvi: 0.4 }] },
  source,
};
const reply = (...r: [number, unknown, Record<string, string>?][]) => {
  const f = vi.fn();
  r.forEach(([status, body, headers]) => f.mockResolvedValueOnce(new Response(body === undefined ? null : JSON.stringify(body), { status, headers })));
  vi.stubGlobal('fetch', f);
  return f;
};
afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); env.apiToken = ''; });

describe('API → screen models', () => {
  it('builds a territory with a boundary collection', () => {
    const t = toLiveTerritory({ id: 'a1', name: 'Test', bbox: [1, 2, 3, 4], boundary: poly as never, source });
    expect(t).toMatchObject({ id: 'a1', isDemo: false, bbox: [1, 2, 3, 4] });
    expect(t.boundary.features[0].geometry.type).toBe('Polygon');
  });

  it('maps scenes to dates and pairs, and needs two scenes', () => {
    const d = toLiveDates({ aoi_id: 'a1', scenes: [{ date: '2025-08-05', preview: '/p2', ndvi_map: '/n2' }, { date: '2025-06-10', preview: '/p1', ndvi_map: '/n1' }], pairs: [{ before: '2025-06-10', after: '2025-08-05' }], recommended: { before: '2025-06-10', after: '2025-08-05' } });
    expect(d.dates.map((x) => x.date)).toEqual(['2025-06-10', '2025-08-05']);
    expect(d.dates[0]).toEqual({ date: '2025-06-10', image: '/p1', data: '/n1' });
    expect(d.recommended).toEqual({ from: '2025-06-10', to: '2025-08-05' });
    expect(() => toLiveDates({ aoi_id: 'a1', scenes: [{ date: '2025-06-10', preview: '/p', ndvi_map: '/n' }], pairs: [] })).toThrow(ApiError);
  });

  it('turns an NDVI analysis into the Analysis model: worst decline zone first, growth ignored', () => {
    const a = toAnalysis(toLiveAnalysisDto(analysis as never));
    expect(a.isDemo).toBe(false);
    expect(a.metrics.delta).toBe(-0.05);
    expect(a.zones.map((z) => z.delta)).toEqual([-0.3, -0.18]);
    expect(a.zones[0].label).toBe('Zone 1');
    expect(a.series).toEqual([{ date: '2025-06-10', territory: 0.5, zone: 0.4 }, { date: '2025-08-05', territory: 0.45, zone: 0.45 }]);
    expect(a.images.change).toBe('/layers/c.png');
  });

  it('keeps PAIR_UNAVAILABLE with the available pairs for the pair picker', () => {
    const e = toApiError(new BackendError('no pair', 'PAIR_UNAVAILABLE', 422, { available_pairs: [{ before: '2025-06-10', after: '2025-08-05' }] }));
    expect(e).toMatchObject({ code: 'PAIR_UNAVAILABLE', status: 422, details: { availablePairs: [{ from: '2025-06-10', to: '2025-08-05' }] } });
    expect(toApiError(new BackendError('x', 'network')).code).toBe('NETWORK');
  });
});

describe('client behaviour', () => {
  it('sends the bearer token everywhere except /health', async () => {
    env.apiToken = 'secret';
    const f = reply([200, []], [200, { postgres: 'ok', redis: 'ok' }]);
    await fetchAois();
    expect((f.mock.calls[0][1].headers as Record<string, string>).Authorization).toBe('Bearer secret');
    await probeBackend();
    expect((f.mock.calls[1][1]?.headers as Record<string, string> | undefined)?.Authorization).toBeUndefined();
  });

  it('reads the total from X-Total-Count', async () => {
    reply([200, [], { 'X-Total-Count': '137' }]);
    expect(await fetchAois({ limit: 50, offset: 100 })).toEqual({ items: [], total: 137 });
    expect(((fetch as ReturnType<typeof vi.fn>).mock.calls[0][0] as string)).toBe('/api/aois?limit=50&offset=100');
  });

  it('reports 401 as unauthorized', async () => {
    reply([401, { error: { code: 'unauthorized', message: 'no token' } }]);
    await expect(fetchAois()).rejects.toMatchObject({ code: 'unauthorized', status: 401 });
  });

  it('repeats the NDVI request on 202 until the result arrives', async () => {
    vi.useFakeTimers();
    const f = reply([202, { task_id: 't1', status: 'queued' }], [202, { task_id: 't1', status: 'running' }], [200, analysis]);
    const p = pollNdviAnalysis('a1', '2025-06-10', '2025-08-05', { intervalMs: 1000 });
    await vi.advanceTimersByTimeAsync(2100);
    expect((await p).task_id).toBe('t1');
    expect(f).toHaveBeenCalledTimes(3);
    expect(f.mock.calls[0][0]).toBe('/api/aois/a1/ndvi-analysis?from=2025-06-10&to=2025-08-05');
  });

  it('recognises the real API on /health and ignores an SPA fallback page', async () => {
    reply([200, { postgres: 'ok', redis: 'ok' }]);
    expect(await probeBackend()).toBe(true);
    vi.stubGlobal('fetch', vi.fn(async () => new Response('<!doctype html>', { status: 200, headers: { 'content-type': 'text/html' } })));
    expect(await probeBackend()).toBe(false);
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('down'); }));
    expect(await probeBackend()).toBe(false);
  });
});

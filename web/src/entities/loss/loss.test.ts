import { afterEach, describe, expect, it, vi } from 'vitest';
import { BackendError } from '@/shared/api/backend';
import { fetchAlerts, fetchHealth, markAlertRead, startAnalysis } from './api';

const result = {
  job_id: 'j1', aoi_id: 'a1', period_before: '2024-06-01/2024-08-31', period_after: '2025-06-01/2025-08-31',
  stats: { forest_area_ha: 100, loss_area_ha: 4.5, loss_percent: 4.5 },
  polygons: { type: 'FeatureCollection', features: [{ type: 'Feature', geometry: { type: 'Polygon', coordinates: [] }, properties: { area_ha: 2, cause: 'fire', became: null, confidence: 0.7 } }] },
  layers: { before_rgb: '/layers/x/before_rgb.png', after_rgb: '/layers/x/after_rgb.png', loss_mask: '/layers/x/loss_mask.png', bounds: [[1, 2], [3, 4]] },
  model: { version: 'rf_v1' },
};
const reply = (status: number, body?: unknown) => vi.stubGlobal('fetch', vi.fn(async () => new Response(body === undefined ? null : JSON.stringify(body), { status })));
afterEach(() => vi.unstubAllGlobals());

describe('UzSpace API client', () => {
  it('returns a cached analysis on 200 and a job id on 202', async () => {
    reply(200, result);
    const done = await startAnalysis({ aoiId: 'a1', periodBefore: result.period_before, periodAfter: result.period_after });
    expect(done.kind === 'done' && done.result.stats.lossHa).toBe(4.5);
    expect(done.kind === 'done' && done.result.patches[0].cause).toBe('fire');
    reply(202, { job_id: 'j2' });
    expect(await startAnalysis({ aoiId: 'a1', periodBefore: 'x', periodAfter: 'y' })).toEqual({ kind: 'queued', jobId: 'j2' });
  });

  it('sends the request body in the contract format', async () => {
    reply(202, { job_id: 'j' });
    await startAnalysis({ aoiId: 'a1', periodBefore: 'p1', periodAfter: 'p2', source: 'local' });
    const [url, init] = (fetch as ReturnType<typeof vi.fn>).mock.calls[0];
    expect(url).toBe('/api/analyses');
    expect(JSON.parse(init.body)).toEqual({ aoi_id: 'a1', period_before: 'p1', period_after: 'p2', source: 'local' });
  });

  it('turns the unified error format into BackendError', async () => {
    reply(400, { error: { code: 'invalid_period', message: 'bad period' } });
    await expect(startAnalysis({ aoiId: 'a', periodBefore: 'x', periodAfter: 'y' })).rejects.toMatchObject({ code: 'invalid_period', status: 400 });
  });

  it('treats 503 health as data and reports network failures', async () => {
    reply(503, { postgres: 'ok', redis: 'down' });
    expect(await fetchHealth()).toEqual({ ok: false, postgres: 'ok', redis: 'down' });
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('x'); }));
    await expect(fetchHealth()).rejects.toBeInstanceOf(BackendError);
  });

  it('passes the is_read filter and handles 204', async () => {
    reply(200, []);
    await fetchAlerts({ isRead: false });
    expect((fetch as ReturnType<typeof vi.fn>).mock.calls[0][0]).toBe('/api/alerts?is_read=false');
    reply(204);
    await expect(markAlertRead(5)).resolves.toBeUndefined();
  });
});

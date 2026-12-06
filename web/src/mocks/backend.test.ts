import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { resolveBackend } from './backend';

const call = (method: string, path: string, body: Record<string, unknown> | null = null, query = '') => resolveBackend(method, path, new URLSearchParams(query), body);
const square = (x: number, y: number, d: number) => ({ type: 'Polygon', coordinates: [[[x, y], [x + d, y], [x + d, y + d], [x, y + d], [x, y]]] });
const periods = { period_before: '2023-06-01/2023-08-31', period_after: '2024-06-01/2024-08-31' };

beforeEach(() => { vi.useFakeTimers(); vi.setSystemTime(new Date('2026-06-01T12:00:00Z')); });
afterEach(() => vi.useRealTimers());

describe('in-page API simulator (follows openapi.yaml)', () => {
  it('lists areas with X-Total-Count and validates paging', () => {
    const r = call('GET', '/aois');
    expect(r.status).toBe(200);
    expect(r.headers?.['X-Total-Count']).toBe('1');
    expect(call('GET', '/aois', null, 'limit=500').status).toBe(400);
  });

  it('creates, renames and deletes an area, rejecting invalid input with unified codes', () => {
    expect(call('POST', '/aois', { name: '', geometry: square(69, 41, 0.05) }).body).toMatchObject({ error: { code: 'invalid_name' } });
    expect(call('POST', '/aois', { name: 'x', geometry: { type: 'Polygon', coordinates: [[[0, 0], [1, 1]]] } }).body).toMatchObject({ error: { code: 'invalid_polygon' } });
    expect(call('POST', '/aois', { name: 'big', geometry: square(60, 40, 5) }).body).toMatchObject({ error: { code: 'area_too_large' } });
    const created = call('POST', '/aois', { name: 'Test', geometry: square(69, 41, 0.05) });
    expect(created.status).toBe(201);
    const id = (created.body as { id: string }).id;
    expect(call('PATCH', `/aois/${id}`, { name: 'Renamed' }).body).toMatchObject({ name: 'Renamed' });
    expect(call('DELETE', `/aois/${id}`).status).toBe(204);
    expect(call('GET', `/aois/${id}`).status).toBe(404);
    expect(call('GET', '/aois/not-a-uuid').body).toMatchObject({ error: { code: 'invalid_aoi_id' } });
  });

  it('runs an analysis through queued → running → done and caches the finished one', () => {
    const aoi = (call('GET', '/aois').body as { id: string }[])[0].id;
    const started = call('POST', '/analyses', { aoi_id: aoi, ...periods });
    expect(started.status).toBe(202);
    const job = (started.body as { job_id: string }).job_id;
    expect(call('GET', `/analyses/${job}`).body).toMatchObject({ status: 'queued', progress: 0 });
    expect(call('GET', `/analyses/${job}/result`).body).toMatchObject({ error: { code: 'not_ready' } });
    vi.advanceTimersByTime(6000);
    expect(call('GET', `/analyses/${job}`).body).toMatchObject({ status: 'running' });
    expect((call('GET', `/analyses/${job}`).body as { stage: string }).stage).toBeTruthy();
    vi.advanceTimersByTime(8000);
    expect(call('GET', `/analyses/${job}`).body).toMatchObject({ status: 'done', progress: 100 });
    const result = call('GET', `/analyses/${job}/result`);
    expect(result.status).toBe(200);
    expect((result.body as { polygons: { features: unknown[] } }).polygons.features.length).toBeGreaterThan(0);
    expect(call('POST', '/analyses', { aoi_id: aoi, ...periods }).status).toBe(200);
    expect(call('POST', `/analyses/${job}/cancel`).body).toMatchObject({ error: { code: 'already_finished' } });
  });

  it('validates periods and cancels a running analysis; busy areas cannot be deleted', () => {
    const create = call('POST', '/aois', { name: 'Busy', geometry: square(69, 41, 0.05) });
    const aoi = (create.body as { id: string }).id;
    expect(call('POST', '/analyses', { aoi_id: aoi, period_before: 'x', period_after: 'y' }).body).toMatchObject({ error: { code: 'invalid_period' } });
    expect(call('POST', '/analyses', { aoi_id: aoi, period_before: '2025-06-01/2025-08-31', period_after: '2024-06-01/2024-08-31' }).body).toMatchObject({ error: { code: 'invalid_period' } });
    expect(call('POST', '/analyses', { aoi_id: aoi, ...periods, source: 'x' }).body).toMatchObject({ error: { code: 'invalid_source' } });
    const job = ((call('POST', '/analyses', { aoi_id: aoi, ...periods }).body) as { job_id: string }).job_id;
    expect(call('DELETE', `/aois/${aoi}`).body).toMatchObject({ error: { code: 'aoi_busy' } });
    expect(call('POST', `/analyses/${job}/cancel`).status).toBe(202);
    expect(call('GET', `/analyses/${job}`).body).toMatchObject({ status: 'cancelled' });
    expect(call('DELETE', `/aois/${aoi}`).status).toBe(204);
  });

  it('filters the analysis history and returns the latest finished result of an area', () => {
    const aoi = (call('GET', '/aois').body as { id: string }[])[0].id;
    const done = call('GET', '/analyses', null, 'status=done');
    expect((done.body as { status: string }[]).every((j) => j.status === 'done')).toBe(true);
    expect(call('GET', '/analyses', null, 'status=bogus').body).toMatchObject({ error: { code: 'invalid_filter' } });
    expect(call('GET', `/aois/${aoi}/analyses/latest`).status).toBe(200);
  });

  it('manages monitors and alerts', () => {
    const aoi = (call('GET', '/aois').body as { id: string }[])[0].id;
    expect(call('POST', '/monitors', { aoi_id: aoi, interval_days: 0, alert_threshold_ha: 1 }).body).toMatchObject({ error: { code: 'invalid_interval' } });
    expect(call('POST', '/monitors', { aoi_id: aoi, interval_days: 7, alert_threshold_ha: -1 }).body).toMatchObject({ error: { code: 'invalid_threshold' } });
    const id = (call('POST', '/monitors', { aoi_id: aoi, interval_days: 7, alert_threshold_ha: 2 }).body as { id: string }).id;
    expect(call('PATCH', `/monitors/${id}`, { active: false }).body).toMatchObject({ active: false, interval_days: 7 });
    expect(call('DELETE', `/monitors/${id}`).status).toBe(204);
    const unread = call('GET', '/alerts', null, 'is_read=false');
    expect((unread.body as unknown[]).length).toBeGreaterThan(0);
    expect(call('POST', '/alerts/read-all').body).toMatchObject({ updated: (unread.body as unknown[]).length });
    expect((call('GET', '/alerts', null, 'is_read=false').body as unknown[]).length).toBe(0);
    expect(call('PATCH', '/alerts/9999').body).toMatchObject({ error: { code: 'alert_not_found' } });
  });

  it('answers /health and unknown routes in the unified error format', () => {
    expect(call('GET', '/health').body).toEqual({ postgres: 'ok', redis: 'ok' });
    expect(call('GET', '/nope').status).toBe(404);
  });
});

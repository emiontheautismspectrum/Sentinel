import { describe, expect, it } from 'vitest';
import { toAnalysis } from './adapter';
import type { AnalysisDtoT } from './dto';

const dto = (zones: AnalysisDtoT['zones']): AnalysisDtoT => ({
  id: 'x', is_demo: true, pair: { from: '2025-06-10', to: '2025-08-05' },
  summary: { ndvi_before: 0.52, ndvi_after: 0.6 }, series: [], zones,
  assets: { before: 'a', after: 'b', change: 'c' }, bbox: [0, 0, 1, 1],
  source: { name: 's', type: 't', coverage: 'c', limitations: [] },
});
const zone = { id: 'z', label: 'Участок 1', ndvi_delta: -0.15, geometry: { type: 'Polygon' as const, coordinates: [[[0, 0], [2, 0], [2, 4], [0, 4], [0, 0]]] as [number, number][][] } };

describe('toAnalysis', () => {
  it('computes delta as after minus before', () => expect(toAnalysis(dto([])).metrics.delta).toBe(0.08));
  it('derives zone centre and bbox from geometry', () => {
    const z = toAnalysis(dto([zone])).zones[0];
    expect(z.center).toEqual([1, 2]);
    expect(z.bbox).toEqual([0, 0, 2, 4]);
  });
  it('explains with zone', () => {
    const t = toAnalysis(dto([zone])).explanation;
    expect(t).toContain('rose from 0.52 to 0.60 (+0.08)');
    expect(t).toContain('fell by 0.15');
  });
  it('handles an empty zone list', () => expect(toAnalysis(dto([])).explanation).toContain('found no plots'));
});

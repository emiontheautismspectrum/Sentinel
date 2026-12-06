import type { Position } from 'geojson';
import type { Analysis, Zone } from './model';
import type { AnalysisDtoT } from './dto';
import { explain } from './explain';

const round2 = (n: number) => Math.round(n * 100) / 100;

function bboxOf(ring: Position[]): Zone['bbox'] {
  const xs = ring.map((p) => p[0]), ys = ring.map((p) => p[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

/** DTO бэкенда → доменная модель. UI не знает про snake_case и структуру JSON. */
export function toAnalysis(d: AnalysisDtoT): Analysis {
  const before = d.summary.ndvi_before, after = d.summary.ndvi_after;
  const metrics = { before, after, delta: round2(after - before) };
  const zones: Zone[] = d.zones.map((z) => {
    const bb = bboxOf(z.geometry.coordinates[0]);
    return {
      id: z.id, label: z.label, delta: z.ndvi_delta,
      center: [(bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2], bbox: bb,
      geometry: z.geometry as Zone['geometry'],
    };
  });
  return {
    id: d.id, isDemo: d.is_demo, from: d.pair.from, to: d.pair.to, metrics, zones, series: d.series,
    explanation: explain(metrics, zones), images: d.assets, bbox: d.bbox, source: d.source,
  };
}

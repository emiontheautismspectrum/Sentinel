import type { Feature, FeatureCollection, LineString, Polygon } from 'geojson';
import type { BBox } from '@/entities/territory/model';
import type { Zone } from '@/entities/analysis/model';

export const imageCoords = ([w, s, e, n]: BBox): [[number, number], [number, number], [number, number], [number, number]] => [[w, n], [e, n], [e, s], [w, s]];

/** Координатная сетка вокруг территории: даёт ощущение «настоящей» карты и масштаба даже без подложки. */
export function graticule([w, s, e, n]: BBox, step = 0.05, pad = 0.4): FeatureCollection<LineString> {
  const features: Feature<LineString>[] = [];
  const x0 = Math.floor((w - pad) / step) * step, x1 = e + pad, y0 = Math.floor((s - pad) / step) * step, y1 = n + pad;
  for (let x = x0; x <= x1; x += step) features.push({ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: [[x, y0], [x, y1]] } });
  for (let y = y0; y <= y1; y += step) features.push({ type: 'Feature', properties: {}, geometry: { type: 'LineString', coordinates: [[x0, y], [x1, y]] } });
  return { type: 'FeatureCollection', features };
}

export const zonesToGeoJson = (zones: Zone[]): FeatureCollection<Polygon> => ({
  type: 'FeatureCollection',
  features: zones.map((z) => ({ type: 'Feature', properties: { id: z.id, label: z.label, delta: z.delta }, geometry: z.geometry })),
});

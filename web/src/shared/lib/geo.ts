import type { Polygon, Position } from 'geojson';

const KM_PER_DEG = 111.32;

/** Площадь кольца в км² (локальная равнопромежуточная проекция: для областей до сотен км² ошибка мала). */
export function ringAreaKm2(ring: Position[]): number {
  if (ring.length < 3) return 0;
  const lat0 = (ring.reduce((s, p) => s + p[1], 0) / ring.length) * (Math.PI / 180);
  const k = Math.cos(lat0);
  let sum = 0;
  for (let i = 0; i < ring.length; i++) {
    const [x1, y1] = ring[i], [x2, y2] = ring[(i + 1) % ring.length];
    sum += x1 * y2 - x2 * y1;
  }
  return Math.abs(sum / 2) * KM_PER_DEG * KM_PER_DEG * k;
}

export const polygonAreaKm2 = (g: Polygon) => ringAreaKm2(g.coordinates[0].slice(0, -1));

export function boundsOf(g: Polygon): [number, number, number, number] {
  const xs = g.coordinates[0].map((p) => p[0]), ys = g.coordinates[0].map((p) => p[1]);
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)];
}

/** Контур полигона как путь SVG в рамке w×h с отступом: миниатюра области без карты. */
export function outlinePath(g: Polygon, w: number, h: number, pad = 6): string {
  const [x0, y0, x1, y1] = boundsOf(g);
  const k = Math.cos(((y0 + y1) / 2) * (Math.PI / 180));
  const sx = (w - pad * 2) / Math.max((x1 - x0) * k, 1e-9), sy = (h - pad * 2) / Math.max(y1 - y0, 1e-9), s = Math.min(sx, sy);
  const ox = (w - (x1 - x0) * k * s) / 2, oy = (h - (y1 - y0) * s) / 2;
  return g.coordinates[0].map(([x, y], i) => `${i ? 'L' : 'M'}${(ox + (x - x0) * k * s).toFixed(1)} ${(h - oy - (y - y0) * s).toFixed(1)}`).join(' ') + 'Z';
}

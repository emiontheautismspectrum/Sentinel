import type { Plot, PlotsDataset } from '../model';
import { CFG } from './config';
import { mean, std, clip } from './math';

export type Band = 'below' | 'normal' | 'above';

export interface Signature {
  enough: boolean;
  years: number[];
  norm: number[];
  low: number[];
  high: number[];
  sigma: number[];
}

export interface YearStatus {
  year: number;
  signature: Signature;
  observed: number[];
  summerObserved: number;
  summerNorm: number;
  /** Лето минус норма: отрицательное — ниже своей нормы. */
  anomaly: number;
  /** z по датам: (факт − норма) / полуширина коридора × σ-коэффициент. */
  z: number[];
  belowDates: number;
  status: Band;
  regionGap: number;
  regionStatus: Band;
  diverges: boolean;
}

const summerMean = (v: number[]) => mean(CFG.signature.summerIdx.map((i) => v[i]));
export const yearValues = (p: Plot, year: number) => p.history.find((h) => h.year === year)?.values ?? null;
export const summerOf = (p: Plot, year: number) => { const v = yearValues(p, year); return v ? summerMean(v) : null; };

/** Норма участка: по всем годам кроме выбранного, чтобы год не «подстраивал» собственную норму. */
export function computeSignature(plot: Plot, excludeYear: number): Signature {
  const rows = plot.history.filter((h) => h.year !== excludeYear);
  const n = plot.history[0]?.values.length ?? 0;
  const norm: number[] = [], sigma: number[] = [], low: number[] = [], high: number[] = [];
  for (let d = 0; d < n; d++) {
    const col = rows.map((r) => r.values[d]);
    const m = col.length ? mean(col) : NaN, s = std(col);
    const half = Math.max(CFG.signature.minBand, CFG.signature.sigmaK * s);
    norm.push(m); sigma.push(s); low.push(m - half); high.push(m + half);
  }
  return { enough: rows.length >= CFG.signature.minYears, years: rows.map((r) => r.year), norm, low, high, sigma };
}

const band = (v: number, lo: number, hi: number): Band => (v < lo ? 'below' : v > hi ? 'above' : 'normal');

/** Статус участка в году по собственной норме и по средней территории. Возвращает null, если года нет в истории. */
export function yearStatus(plot: Plot, year: number, all: Plot[]): YearStatus | null {
  const observed = yearValues(plot, year);
  if (!observed) return null;
  const signature = computeSignature(plot, year);
  const idx = CFG.signature.summerIdx;
  const summerObserved = summerMean(observed), summerNorm = summerMean(signature.norm);
  const anomaly = summerObserved - summerNorm;
  const z = observed.map((v, d) => { const half = Math.max(CFG.signature.minBand, CFG.signature.sigmaK * signature.sigma[d]); return (v - signature.norm[d]) / half * CFG.signature.sigmaK; });
  const belowDates = idx.filter((d) => observed[d] < signature.low[d]).length;
  const lowS = mean(idx.map((d) => signature.low[d])), highS = mean(idx.map((d) => signature.high[d]));
  const status: Band = signature.enough ? band(summerObserved, lowS, highS) : 'normal';
  const others = all.map((p) => summerOf(p, year)).filter((x): x is number => x !== null);
  const regionGap = summerObserved - mean(others);
  const regionStatus: Band = regionGap <= -CFG.signature.regionGap ? 'below' : regionGap >= CFG.signature.regionGap ? 'above' : 'normal';
  return { year, signature, observed, summerObserved, summerNorm, anomaly, z, belowDates, status, regionGap, regionStatus, diverges: signature.enough && status !== regionStatus };
}

export const statusesForYear = (ds: PlotsDataset, year: number) => ds.plots.map((p) => ({ plot: p, st: yearStatus(p, year, ds.plots) }));
export { clip };

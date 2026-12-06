import type { Plot, PlotsDataset } from '../model';
import { CFG } from './config';
import { mean, median } from './math';
import { summerOf } from './signature';

export type RecoveryVerdict = 'recovered' | 'partial' | 'failed' | 'too_early' | 'no_intervention' | 'nothing_to_restore';

export interface Recovery {
  verdict: RecoveryVerdict;
  interventionYear: number | null;
  years: { year: number; plot: number; control: number }[];
  before: number; after: number; controlBefore: number; controlAfter: number;
  /** Разность разностей: (после − до) участка минус (после − до) контроля. */
  effect: number;
  /** Доля исходного отставания от контроля, которую удалось закрыть. */
  ratio: number | null;
  gapBefore: number;
  beforeYears: number[]; afterYears: number[];
}

/** Эффект меры восстановления относительно контроля (участки без мер). */
export function assessRecovery(ds: PlotsDataset, plot: Plot): Recovery {
  const empty: Recovery = { verdict: 'no_intervention', interventionYear: null, years: [], before: NaN, after: NaN, controlBefore: NaN, controlAfter: NaN, effect: NaN, ratio: null, gapBefore: NaN, beforeYears: [], afterYears: [] };
  if (!plot.intervention) return empty;
  const [iy, im] = plot.intervention.date.split('-').map(Number);
  const firstAfter = im <= 5 ? iy : iy + 1; // мера до начала лета влияет на это лето
  const controls = ds.plots.filter((p) => !p.intervention);
  const years = ds.years.map((y) => ({ year: y, plot: summerOf(plot, y) ?? NaN, control: median(controls.map((c) => summerOf(c, y)).filter((v): v is number => v !== null)) }));
  const beforeYears = years.filter((r) => r.year < iy).slice(-CFG.recovery.beforeYears).map((r) => r.year);
  const afterYears = years.filter((r) => r.year >= firstAfter).map((r) => r.year);
  const base = { ...empty, interventionYear: iy, years, beforeYears, afterYears };
  if (!afterYears.length || !beforeYears.length) return { ...base, verdict: 'too_early' };
  const pick = (ys: number[], key: 'plot' | 'control') => mean(years.filter((r) => ys.includes(r.year)).map((r) => r[key]));
  const before = pick(beforeYears, 'plot'), after = pick(afterYears, 'plot'), cb = pick(beforeYears, 'control'), ca = pick(afterYears, 'control');
  const effect = after - before - (ca - cb), gapBefore = cb - before;
  const ratio = gapBefore > CFG.recovery.minGap ? Math.min(1.2, Math.max(0, effect / gapBefore)) : null;
  const R = CFG.recovery;
  let verdict: RecoveryVerdict;
  if (ratio === null) verdict = 'nothing_to_restore';
  else if (effect >= R.effectOk && ratio >= R.ratioOk) verdict = 'recovered';
  else if (effect >= R.effectPartial && ratio >= R.ratioPartial) verdict = 'partial';
  else verdict = 'failed';
  return { ...base, verdict, before, after, controlBefore: cb, controlAfter: ca, effect, ratio, gapBefore };
}

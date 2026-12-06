import type { Plot, PlotsDataset } from '../model';
import { CFG } from './config';
import { attribute, type Attribution, type Cause } from './attribution';
import { clip } from './math';
import { yearStatus, type YearStatus } from './signature';

export type Action = 'invest' | 'wait' | 'ok';

export interface Assessment {
  plot: Plot;
  status: YearStatus | null;
  attribution: Attribution | null;
  severity: number;
  persistence: number;
  recoverability: number;
  benefit: number;
  measureKind: string;
  measureLabel: string;
  cost: number;
  action: Action;
  benefitPerCost: number;
  /** Индекс приоритета 0–100: польза, нормированная по максимуму. */
  index: number;
}

/** Оценка всех участков в году и очередь вложений: «вложить» по пользе на единицу стоимости, затем «подождать», затем «норма». */
export function assessAll(ds: PlotsDataset, year: number): Assessment[] {
  const raw = ds.plots.map((plot): Assessment => {
    const status = yearStatus(plot, year, ds.plots);
    const attribution = status ? attribute(ds, plot, year) : null;
    const cause: Cause = attribution?.cause ?? 'none';
    const severity = status ? clip(Math.max(0, -status.anomaly) / CFG.priority.severityScale) : 0;
    const persistence = status ? status.belowDates / CFG.signature.summerIdx.length : 0;
    const recoverability = CFG.priority.recoverability[cause];
    const benefit = severity * (0.6 + 0.4 * persistence) * plot.areaHa * recoverability;
    const measureKind = CFG.priority.measureByCause[cause];
    const measure = ds.measures[measureKind] ?? { label: '—', costPerHa: 0 };
    const cost = plot.areaHa * measure.costPerHa;
    const action: Action = cause === 'none' ? 'ok' : cause === 'drought' ? 'wait' : benefit > 0 ? 'invest' : 'ok';
    return { plot, status, attribution, severity, persistence, recoverability, benefit, measureKind, measureLabel: measure.label, cost, action, benefitPerCost: cost > 0 ? benefit / cost : 0, index: 0 };
  });
  const max = Math.max(1e-9, ...raw.map((r) => r.benefit));
  raw.forEach((r) => { r.index = Math.round((100 * r.benefit) / max); });
  const order: Record<Action, number> = { invest: 0, wait: 1, ok: 2 };
  return raw.sort((a, b) => order[a.action] - order[b.action] || b.benefitPerCost - a.benefitPerCost || b.severity - a.severity);
}

export interface BudgetPlan { fundedIds: Set<string>; spent: number; remaining: number; areaHa: number; totalCost: number; nextId: string | null }

/**
 * Вложения идут строго по очереди, пока следующий участок помещается в бюджет.
 * Так при росте бюджета набор только растёт (монотонность), а порядок понятен без оптимизатора.
 */
export function planBudget(list: Assessment[], budget: number): BudgetPlan {
  const queue = list.filter((a) => a.action === 'invest');
  const funded = new Set<string>();
  let spent = 0, area = 0, nextId: string | null = null;
  for (const a of queue) {
    if (spent + a.cost > budget) { nextId = a.plot.id; break; }
    funded.add(a.plot.id); spent += a.cost; area += a.plot.areaHa;
  }
  return { fundedIds: funded, spent, remaining: budget - spent, areaHa: area, totalCost: queue.reduce((s, a) => s + a.cost, 0), nextId };
}

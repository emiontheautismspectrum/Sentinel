import { describe, expect, it } from 'vitest';
import raw from '@/mocks/fixtures/plots.json';
import { PlotsDto } from '../dto';
import { toPlots } from '../adapter';
import type { PlotsDataset } from '../model';
import { assessAll, assessRecovery, attribute, computeSignature, planBudget, yearStatus } from './index';

const ds: PlotsDataset = toPlots(PlotsDto.parse(raw));
const plot = (n: number) => ds.plots.find((p) => p.id === `plot-${n}`)!;

describe('данные', () => {
  it('проходят схему и инварианты', () => {
    expect(ds.isDemo).toBe(true);
    expect(ds.plots.length).toBe(10);
    for (const p of ds.plots) {
      expect(p.areaHa).toBeGreaterThan(0);
      expect(p.history.map((h) => h.year)).toEqual(ds.years);
      for (const h of p.history) { expect(h.values).toHaveLength(ds.dates.length); h.values.forEach((v) => { expect(v).toBeGreaterThan(-0.1); expect(v).toBeLessThan(1); }); }
    }
  });
});

describe('Terra Signature', () => {
  it('норма строится без выбранного года', () => {
    const s = computeSignature(plot(2), 2025);
    expect(s.years).not.toContain(2025);
    expect(s.enough).toBe(true);
  });
  it('коридор не уже минимума', () => {
    const s = computeSignature(plot(2), 2025);
    s.low.forEach((l, i) => expect(s.high[i] - l).toBeGreaterThanOrEqual(0.06 - 1e-9));
  });
  it('мало лет истории — статус не выводится', () => {
    const short = { ...plot(2), history: plot(2).history.slice(-3) };
    const st = yearStatus(short, 2025, [short])!;
    expect(st.signature.enough).toBe(false);
    expect(st.status).toBe('normal');
  });
  it('есть участки, где статус по своей норме и по средней территории расходятся', () => {
    const diverging = ds.plots.filter((p) => yearStatus(p, 2025, ds.plots)!.diverges);
    expect(diverging.length).toBeGreaterThan(0);
  });
  it('участок 1 в 2025 ниже своей нормы', () => expect(yearStatus(plot(1), 2025, ds.plots)!.status).toBe('below'));
});

describe('Forest Proof', () => {
  it('участок 1 в 2025: человек, высокая уверенность, не менее пяти доказательств', () => {
    const a = attribute(ds, plot(1), 2025)!;
    expect(a.cause).toBe('human');
    expect(a.confidence).toBe('high');
    expect(a.evidence.length).toBeGreaterThanOrEqual(5);
    expect(a.evidence.filter((e) => e.supports === 'human').length).toBeGreaterThanOrEqual(4);
  });
  it('2021 (засушливый год): у большинства участков причина — засуха', () => {
    const causes = ds.plots.map((p) => attribute(ds, p, 2021)!.cause);
    expect(causes.filter((c) => c === 'drought').length).toBeGreaterThanOrEqual(8);
  });
  it('нормальный год: значимого снижения нет', () => {
    for (const p of ds.plots) expect(attribute(ds, p, 2023)!.cause).toBe('none');
  });
  it('участок 4 в 2025: смешанная причина с низкой уверенностью', () => {
    const a = attribute(ds, plot(4), 2025)!;
    expect(a.cause).toBe('mixed');
    expect(a.confidence).toBe('low');
  });
  it('граница участка учитывается только для последнего сезона', () => {
    expect(attribute(ds, plot(1), 2025)!.evidence.some((e) => e.id === 'boundary')).toBe(true);
    expect(attribute(ds, plot(1), 2021)!.evidence.some((e) => e.id === 'boundary')).toBe(false);
  });
  it('неизвестный год — null', () => expect(attribute(ds, plot(1), 1999)).toBeNull());
});

describe('Forest Recovery', () => {
  it('три меры дают три разных вердикта', () => {
    expect(assessRecovery(ds, plot(5)).verdict).toBe('recovered');
    expect(assessRecovery(ds, plot(7)).verdict).toBe('partial');
    expect(assessRecovery(ds, plot(6)).verdict).toBe('failed');
  });
  it('участок без меры', () => expect(assessRecovery(ds, plot(2)).verdict).toBe('no_intervention'));
  it('слишком свежая мера — рано судить', () => {
    const fresh = { ...plot(6), intervention: { date: '2025-08-01', kind: 'fencing' } };
    expect(assessRecovery({ ...ds, plots: ds.plots.map((p) => (p.id === 'plot-6' ? fresh : p)) }, fresh).verdict).toBe('too_early');
  });
  it('эффект считается относительно контроля, а не по одному участку', () => {
    const r = assessRecovery(ds, plot(5));
    expect(r.effect).toBeCloseTo(r.after - r.before - (r.controlAfter - r.controlBefore), 10);
  });
});

describe('Space Priority', () => {
  it('2025: участок 1 первый в очереди, вкладываем в три участка', () => {
    const list = assessAll(ds, 2025);
    expect(list[0].plot.id).toBe('plot-1');
    expect(list[0].action).toBe('invest');
    expect(list.filter((a) => a.action === 'invest').map((a) => a.plot.id).sort()).toEqual(['plot-1', 'plot-4', 'plot-9']);
  });
  it('засуха: вкладывать не во что, участки получают «подождать»', () => {
    const list = assessAll(ds, 2021);
    expect(list.every((a) => a.action !== 'invest')).toBe(true);
    expect(list.filter((a) => a.action === 'wait').length).toBeGreaterThanOrEqual(8);
    expect(planBudget(list, 1e9).fundedIds.size).toBe(0);
  });
  it('при росте бюджета набор вложений только растёт', () => {
    const list = assessAll(ds, 2025);
    let prev = new Set<string>();
    for (const b of [0, 5000, 8316, 9000, 17000, 18000, 26000, 40000, 1e9]) {
      const f = planBudget(list, b).fundedIds;
      prev.forEach((id) => expect(f.has(id)).toBe(true));
      prev = f;
    }
    expect(prev.size).toBe(3);
  });
  it('бюджет не превышается', () => {
    const list = assessAll(ds, 2025);
    for (const b of [0, 8000, 9000, 20000]) { const p = planBudget(list, b); expect(p.spent).toBeLessThanOrEqual(b); expect(p.remaining).toBeCloseTo(b - p.spent, 6); }
  });
  it('индекс приоритета 0–100, максимум у лидера', () => {
    const list = assessAll(ds, 2025);
    expect(list[0].index).toBe(100);
    list.forEach((a) => { expect(a.index).toBeGreaterThanOrEqual(0); expect(a.index).toBeLessThanOrEqual(100); });
  });
  it('пустой набор участков не ломает расчёт', () => expect(assessAll({ ...ds, plots: [] }, 2025)).toEqual([]));
});

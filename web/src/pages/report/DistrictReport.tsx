import { useMemo, useState } from 'react';
import { Printer } from 'lucide-react';
import { z } from 'zod';
import { useDistrictLoss, useDistrictResult, useDistricts } from '@/entities/loss/hooks';
import { Button } from '@/shared/ui/Button';
import { Panel } from '@/shared/ui/Panel';
import { Skeleton } from '@/shared/ui/Skeleton';
import { useT } from '@/shared/i18n';
import { fmtHa, fmtRange } from '@/pages/monitoring/ui';
import { causeColor } from '@/pages/monitoring/AnalysisResult';
import { DistrictMap, ResultDoc, toPatch } from '@/pages/monitoring/DistrictsTab';

const Row = z.object({ presumed_cause: z.string(), year: z.union([z.string(), z.number()]), area_ha: z.number(), polygons: z.number() });
const Doc = ResultDoc.extend({ summary: z.object({ by_cause: z.array(Row), by_year: z.array(Row) }).optional() });
const causeKey: Record<string, string> = { fire: 'causeFire', logging: 'causeLogging', degradation: 'causeDegradation' };

/** Printable report for one pre-computed district: numbers come from result.json (summary) and /loss, nothing is recomputed. */
export function DistrictReport() {
  const { t } = useT();
  const list = useDistricts();
  const [pick, setPick] = useState<string | null>(null);
  const names = list.data?.map((d) => d.name) ?? [];
  const name = pick ?? (names.includes('bostanlyk') ? 'bostanlyk' : names[0] ?? null);
  const res = useDistrictResult(name);
  const doc = useMemo(() => { const r = res.data ? Doc.safeParse(res.data) : null; return r?.success ? r.data : null; }, [res.data]);
  const pair = doc?.periods.find((p) => p.kind === 'period') ?? doc?.periods[0] ?? null;
  const loss = useDistrictLoss(pair ? name : null, { limit: 500 });
  const patches = useMemo(() => (loss.data ? loss.data.features.map(toPatch) : []), [loss.data]);
  const top5 = useMemo(() => [...patches].sort((a, b) => b.areaHa - a.areaHa).slice(0, 5), [patches]);

  if (list.isPending || (name && res.isPending)) return <Skeleton className="h-64" />;
  if (!name || !doc || !pair) return <p role="alert" className="py-10 text-center text-fg-2">{t('monitoring.distNoDistricts')}</p>;
  const allYears = doc.summary?.by_year.find((r) => String(r.year) === 'all');
  const causes = (doc.summary?.by_cause ?? []).filter((r) => String(r.year) === 'all' && r.presumed_cause !== 'all');

  return (
    <div className="space-y-2">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-4xl font-medium tracking-tight capitalize">{name}</h1>
          <p className="mt-1 text-fg-2">{t('pages.distReportSub')} · {fmtRange(pair.period_before)} → {fmtRange(pair.period_after)}</p>
        </div>
        <div className="no-print flex items-center gap-2">
          <select aria-label={t('monitoring.distPick')} value={name} onChange={(e) => setPick(e.target.value)} className="h-9 rounded-md border border-line bg-bg px-2.5 text-sm capitalize">
            {names.map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
          <Button variant="outline" size="sm" onClick={() => window.print()}><Printer className="size-3.5" />{t('pages.print')}</Button>
        </div>
      </header>

      <dl className="grid grid-cols-2 gap-4 border-y border-line py-5 sm:grid-cols-4">
        {[
          [t('monitoring.forestArea'), `${fmtHa(pair.stats.forest_area_ha)} ha`],
          [t('pages.distPairLoss'), `${fmtHa(pair.stats.loss_area_ha)} ha`],
          [t('pages.distAllYearsLoss'), allYears ? `${fmtHa(allYears.area_ha)} ha` : '—'],
          [t('pages.distPatches'), allYears ? String(allYears.polygons) : '—'],
        ].map(([l, v]) => <div key={l}><dt className="text-xs text-fg-2">{l}</dt><dd className="text-3xl font-medium">{v}</dd></div>)}
      </dl>
      <p className="text-xs text-fg-3">{t('monitoring.distStatsNote')}</p>

      <Panel title={t('pages.distByCause')}>
        <table className="w-full text-sm">
          <thead><tr className="text-left text-xs text-fg-3"><th className="pb-2 font-normal">{t('monitoring.colCause')}</th><th className="pb-2 text-right font-normal">ha</th><th className="pb-2 text-right font-normal">{t('pages.distPatches')}</th></tr></thead>
          <tbody>{causes.map((r) => (
            <tr key={r.presumed_cause} className="border-t border-line">
              <td className="py-2"><span className="inline-flex items-center gap-2"><i aria-hidden className="size-2 rounded-full" style={{ background: causeColor(r.presumed_cause as 'fire') }} />{causeKey[r.presumed_cause] ? t(`monitoring.${causeKey[r.presumed_cause]}`) : r.presumed_cause}</span></td>
              <td className="py-2 text-right tabular-nums">{fmtHa(r.area_ha)}</td><td className="py-2 text-right tabular-nums">{r.polygons}</td>
            </tr>
          ))}</tbody>
        </table>
      </Panel>

      <Panel title={t('pages.distMap')}>
        <div className="relative h-[22rem] overflow-hidden rounded-lg border border-line">
          <DistrictMap key={`${name}:${pair.id}`} period={pair} patches={patches} layer="after" focus={null} selected={null} dataLoading={loss.isPending} />
        </div>
      </Panel>

      <Panel title={t('pages.distTop5')}>
        {top5.length === 0 ? <p className="text-fg-2">{t('monitoring.patchesEmpty')}</p> : (
          <table className="w-full text-sm">
            <thead><tr className="text-left text-xs text-fg-3"><th className="pb-2 font-normal">{t('monitoring.distId')}</th><th className="pb-2 font-normal">ha</th><th className="pb-2 font-normal">{t('monitoring.distYear')}</th><th className="pb-2 font-normal">{t('monitoring.colCause')}</th><th className="pb-2 font-normal">{t('monitoring.colConfidence')}</th><th className="pb-2 font-normal">{t('monitoring.colEvidence')}</th></tr></thead>
            <tbody>{top5.map((p, i) => (
              <tr key={i} className="border-t border-line align-top">
                <td className="py-2 tabular-nums text-fg-3">{p.id ?? '—'}</td><td className="py-2 tabular-nums">{fmtHa(p.areaHa)}</td><td className="py-2 tabular-nums">{p.year ?? t('monitoring.distUndated')}</td>
                <td className="py-2">{p.cause ? t(`monitoring.${causeKey[p.cause]}`) : '—'}</td><td className="py-2">{p.confidence ?? '—'}</td><td className="py-2 text-fg-2">{p.evidence ?? '—'}</td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </Panel>

      <Panel title={t('pages.distLimits')}>
        <ul className="list-disc space-y-1 pl-5 text-sm text-fg-2">
          {(doc.notes ?? []).map((n) => <li key={n}>{n}</li>)}
          <li>{t('monitoring.causeNote')}</li>
        </ul>
      </Panel>
    </div>
  );
}

import { lazy, Suspense } from 'react';
import { Link } from 'react-router';
import { AlertTriangle, Crosshair, Download, FileText, RefreshCw } from 'lucide-react';
import type { UseQueryResult } from '@tanstack/react-query';
import type { Analysis } from '@/entities/analysis/model';
import { ApiError } from '@/shared/api/http';
import { useCountUp } from '@/shared/hooks/useCountUp';
import { fmtDate, fmtDateShort, fmtDelta, fmtNdvi } from '@/shared/lib/format';
import { Button, ButtonLink } from '@/shared/ui/Button';
import { Panel } from '@/shared/ui/Panel';
import { Skeleton } from '@/shared/ui/Skeleton';
import { downloadAnalysisJson } from '@/features/export-report/download';
import { useT } from '@/shared/i18n';

const ResultChart = lazy(() => import('./ResultChart'));
const SeasonChart = lazy(() => import('./SeasonChart'));

/** Выделяет числа в тексте вывода, чтобы взгляд цеплялся за значения. */
function Highlight({ text }: { text: string }) {
  return <>{text.split(/([+−]?\d[.,]\d\d)/).map((p, i) => (i % 2 ? <b key={i} className="font-semibold text-fg-1">{p}</b> : p))}</>;
}

function Stat({ label, value, delta }: { label: string; value: number; delta?: boolean }) {
  const v = useCountUp(value, 700);
  return (
    <div>
      <dt className="text-xs text-fg-2">{label}</dt>
      <dd className={`text-2xl font-medium ${delta ? (value >= 0 ? 'text-leaf' : 'text-alert') : ''}`}>{delta ? fmtDelta(v) : fmtNdvi(v)}</dd>
    </div>
  );
}

interface Props {
  hasRun: boolean;
  query: UseQueryResult<Analysis, Error>;
  onFocusZone: () => void;
  onPickPair: (from: string, to: string) => void;
  onOpenFallback: () => void;
}

export function ResultPanel({ hasRun, query, onFocusZone, onPickPair, onOpenFallback }: Props) {
  const { t } = useT();
  if (!hasRun) {
    return (
      <div className="text-fg-2">
        <h2 className="text-[17px] font-medium text-fg-1">{t('workspace.emptyTitle')}</h2>
        <p className="mt-2 leading-relaxed">{t('workspace.emptyText')}</p>
        <ul aria-label={t('workspace.previewAria')} className="mt-5 space-y-3">
          {['previewAvg', 'previewPlots', 'previewChart'].map((k) => (
            <li key={k} className="rounded-lg border border-dashed border-line-2 p-3">
              <p className="text-xs text-fg-3">{t(`workspace.${k}`)}</p>
              <Skeleton className="mt-2 h-4 w-3/5" />
            </li>
          ))}
        </ul>
        <p className="mt-4 text-xs text-fg-3">{t('workspace.ndviHint')}</p>
      </div>
    );
  }
  if (query.isPending || (query.isFetching && !query.data)) {
    return (
      <div aria-busy="true" aria-live="polite">
        <p className="mb-4 text-sm text-fg-2">{t('workspace.loadingPrepared')}</p>
        <Skeleton className="h-5 w-4/5" /><Skeleton className="mt-2 h-5 w-full" /><Skeleton className="mt-2 h-5 w-3/5" />
        <div className="mt-6 grid grid-cols-3 gap-3"><Skeleton className="h-10" /><Skeleton className="h-10" /><Skeleton className="h-10" /></div>
      </div>
    );
  }
  if (query.isError) {
    const e = query.error as ApiError;
    const pairs = (e.details as { availablePairs?: { from: string; to: string }[] } | undefined)?.availablePairs;
    return (
      <div role="alert" className="border-l-2 border-alert pl-4">
        <p className="flex items-center gap-2 font-medium"><AlertTriangle className="size-4 text-alert" aria-hidden />{e.code === 'PAIR_UNAVAILABLE' ? t('workspace.pairUnavailable') : t('workspace.resultFailed')}</p>
        <p className="mt-1 text-sm text-fg-2">{e.message}</p>
        {e.code === 'PAIR_UNAVAILABLE' && pairs && pairs.length === 0 ? (
          <div className="mt-3 flex flex-col items-start gap-3"><p className="text-sm text-fg-2">{t('workspace.noPairs')}</p>
            <ButtonLink to="/monitoring?tab=districts" size="sm">{t('workspace.seeDistricts')}</ButtonLink>
          </div>
        ) : pairs ? (
          <div className="mt-3 flex flex-col gap-2"><p className="text-xs text-fg-3">{t('workspace.availablePairs')}</p>
            {pairs.map((p) => <Button key={p.from + p.to} variant="outline" size="sm" onClick={() => onPickPair(p.from, p.to)}>{fmtDateShort(p.from)} → {fmtDateShort(p.to)}</Button>)}
          </div>
        ) : (
          <div className="mt-4 flex flex-wrap gap-2">
            <Button size="sm" onClick={() => query.refetch()}><RefreshCw className="size-3.5" />{t('workspace.retry')}</Button>
            <Button size="sm" variant="outline" onClick={onOpenFallback}>{t('workspace.openFallback')}</Button>
          </div>
        )}
      </div>
    );
  }
  const a = query.data;
  const zone = a.zones[0];
  const items = [{ name: t('workspace.avgTerritory'), value: a.metrics.delta }, ...a.zones.map((z) => ({ name: z.label, value: z.delta }))];
  return (
    <div>
      <h2 className="text-[13px] font-medium text-fg-2">{t('workspace.conclusion')}</h2>
      <p className="mt-2 text-[17px] leading-relaxed text-fg-1/85" aria-live="polite"><Highlight text={a.explanation} /></p>
      <dl className="mt-4 grid grid-cols-3 gap-3 border-y border-line py-3">
        <Stat label={fmtDateShort(a.from)} value={a.metrics.before} />
        <Stat label={fmtDateShort(a.to)} value={a.metrics.after} />
        <Stat label={t('workspace.difference')} value={a.metrics.delta} delta />
      </dl>
      <p className="mt-2 text-xs text-fg-3">{t('workspace.diffNote', { from: fmtDate(a.from), to: fmtDate(a.to) })}</p>

      <div className="mt-6 border-l-2 border-alert pl-4">
        {zone ? (
          <>
            <h2 className="text-[13px] font-medium text-fg-2">{t('workspace.checkFirst', { zone: zone.label })}</h2>
            <div className="mt-1 flex items-baseline gap-3"><span className="text-4xl font-medium text-alert">{fmtDelta(zone.delta)}</span><span className="text-xs text-fg-2">{t('workspace.ndviChangeOnPlot')}</span></div>
            <Button className="mt-3 w-full" onClick={onFocusZone}><Crosshair className="size-4" />{t('workspace.showOnMap')}</Button>
            {/* В демонстрационных данных зона zone-N совпадает с участком plot-N; у бэкенда такого соответствия нет */}
            {a.isDemo && <Link to={`/plots?plot=${zone.id.replace('zone', 'plot')}&tab=cause`} className="mt-2 block text-sm text-fg-2 underline decoration-line-2 underline-offset-4 transition-colors duration-150 hover:text-fg-1">{t('workspace.whyDropped')}</Link>}
          </>
        ) : (
          <><h2 className="text-[13px] font-medium text-fg-2">{t('workspace.zonesTitle')}</h2><p className="mt-1 text-sm text-fg-2">{t('workspace.noZones')}</p></>
        )}
      </div>

      <Panel title={t('workspace.ndviChange')} className="mt-6">
        <Suspense fallback={<Skeleton className="h-[112px]" />}><ResultChart items={items} /></Suspense>
        <p className="mt-1 text-xs text-fg-3">{zone ? t('workspace.chartHintZone') : t('workspace.chartHintNone')}</p>
      </Panel>

      <Panel title={t('workspace.season')} className="mt-2">
        <Suspense fallback={<Skeleton className="h-[150px]" />}><SeasonChart analysis={a} /></Suspense>
        <div className="mt-1 flex gap-4 text-xs text-fg-2"><span className="flex items-center gap-1.5"><i className="h-0.5 w-4 bg-leaf" />{t('workspace.legendArea')}</span>{zone && <span className="flex items-center gap-1.5"><i className="h-0.5 w-4 bg-alert" />{zone.label}</span>}</div>
      </Panel>

      <div className="no-print mt-2 flex gap-2">
        <Button variant="outline" size="sm" className="flex-1" onClick={() => downloadAnalysisJson(a)}><Download className="size-3.5" />{t('workspace.downloadJson')}</Button>
        <ButtonLink to="/report" variant="outline" size="sm" className="flex-1"><FileText className="size-3.5" />{t('workspace.openReport')}</ButtonLink>
      </div>
    </div>
  );
}

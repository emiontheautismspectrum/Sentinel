import { usePageTitle } from '@/shared/hooks/usePageTitle';
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router';
import { hasPair } from '@/entities/territory/adapter';
import { AlertTriangle, Loader2 } from 'lucide-react';
import { useDates, useTerritory } from '@/entities/territory/hooks';
import { useAnalysis } from '@/entities/analysis/hooks';
import type { Zone } from '@/entities/analysis/model';
import { useWorkspace } from '@/features/workspace/store';
import { hasWebGL } from '@/shared/hooks/useWebGL';
import { fmtDateShort } from '@/shared/lib/format';
import { Button } from '@/shared/ui/Button';
import { ErrorBoundary } from '@/shared/ui/ErrorBoundary';
import { Skeleton } from '@/shared/ui/Skeleton';
import { Header } from '@/widgets/header/Header';
import { LayerPanel } from '@/widgets/layer-panel/LayerPanel';
import { ResultPanel } from '@/widgets/result-panel/ResultPanel';
import { SourceBar } from '@/widgets/source-bar/SourceBar';
import { StaticCompare } from '@/widgets/map-view/StaticCompare';
import { useT } from '@/shared/i18n';
import { useTier } from '@/shared/lib/device';

const NO_ZONES: Zone[] = [];
const Relief = lazy(() => import('@/scenes/Relief'));
const MapView = lazy(() => import('@/widgets/map-view/MapView').then((m) => ({ default: m.MapView })));

export default function WorkspacePage() {
  const { t: tt } = useT();
  usePageTitle(tt('workspace.pageTitle'));
  const territory = useTerritory();
  const dates = useDates();
  const s = useWorkspace();
  const tier = useTier();
  const [params, setParams] = useSearchParams();
  const [view, setView] = useState<'map' | '3d'>(params.get('view') === '3d' ? '3d' : 'map');
  const initialized = useRef(false);
  const analysis = useAnalysis(s.run);

  // Состояние сценария живёт в адресе (?from=&to=&run=1&view=3d): перезагрузка и ссылка возвращают тот же экран.
  useEffect(() => {
    if (!dates.data || initialized.current) return;
    initialized.current = true;
    const f = params.get('from'), t = params.get('to');
    if (f && t && hasPair(dates.data, f, t)) { s.setDates(f, t); if (params.get('run') === '1') s.runAnalysis(); }
    else if (!s.from) s.setDates(dates.data.recommended.from, dates.data.recommended.to);
  }, [dates.data]); // eslint-disable-line
  useEffect(() => {
    if (!initialized.current || !s.from || !s.to) return;
    const next = new URLSearchParams({ from: s.from, to: s.to });
    if (s.run) next.set('run', '1');
    if (view === '3d') next.set('view', '3d');
    if (next.toString() !== params.toString()) setParams(next, { replace: true });
  }, [dates.data, s.from, s.to, s.run, view]); // eslint-disable-line

  const imageOf = (d: string | null) => dates.data?.dates.find((x) => x.date === d)?.image ?? '';
  const result = analysis.data;
  const images = useMemo(
    () => (result ? result.images : { before: imageOf(s.from), after: imageOf(s.to), change: null }),
    [result, s.from, s.to, dates.data],
  );
  const labels = { before: fmtDateShort(result?.from ?? s.from ?? ''), after: fmtDateShort(result?.to ?? s.to ?? '') };
  const zones = result?.zones ?? NO_ZONES;
  const showChange = s.showChange && !!result;
  const zoneStat = useMemo(() => {
    const z = result?.zones[0], from = result?.series.find((x) => x.date === result.from), to = result?.series.find((x) => x.date === result.to);
    return z && from && to ? { label: z.label, before: from.zone, after: to.zone } : undefined;
  }, [result]);

  if (territory.isError || dates.isError) {
    const err = (territory.error ?? dates.error) as Error;
    return (
      <Shell demo>
        <div role="alert" className="m-auto max-w-md border-l-2 border-alert bg-bg-1 p-6 text-center">
          <AlertTriangle className="mx-auto mb-3 size-8 text-alert" aria-hidden />
          <h1 className="text-lg font-medium">{tt('workspace.loadFailed')}</h1>
          <p className="mt-2 text-sm text-fg-2">{err.message}</p>
          <Button className="mt-4" onClick={() => { territory.refetch(); dates.refetch(); }}>{tt('workspace.retry')}</Button>
        </div>
      </Shell>
    );
  }
  if (!territory.data || !dates.data || !s.from || !s.to) {
    return (
      <Shell demo>
        <div className="grid flex-1 gap-4 p-4 lg:grid-cols-[320px_1fr_380px]" aria-busy="true"><Skeleton className="h-96" /><Skeleton className="min-h-96" /><Skeleton className="h-96" /></div>
      </Shell>
    );
  }
  const t = territory.data, d = dates.data;
  const noWebGL = !hasWebGL();
  const can3d = !!result && !noWebGL && tier !== 'none';
  const show3d = can3d && view === '3d';
  const dataOf = (d: string) => d.length ? dates.data?.dates.find((x) => x.date === d)?.data ?? '' : '';
  const useStatic = s.fallbackCompare || noWebGL;
  const staticView = (reason?: string) => (
    <StaticCompare images={images.before && images.after ? { ...images, change: result?.images.change } : images} labels={labels} zones={zones} bbox={t.bbox} showChange={showChange} reason={reason} />
  );

  return (
    <Shell demo={t.isDemo}>
      <div className="grid min-h-0 flex-1 grid-cols-1 lg:grid-cols-[288px_minmax(0,1fr)_368px] lg:overflow-hidden">
        <aside className="no-print overflow-y-auto border-line bg-bg-1 p-5 lg:border-r">
          <LayerPanel
            territory={t} dates={d} from={s.from} to={s.to} onDates={s.setDates}
            onRun={s.runAnalysis} running={!!s.run && analysis.isFetching && !analysis.data}
            hasResult={!!result} showChange={s.showChange} zoneFocused={s.focusZone > 0}
            onShowChange={s.setShowChange}
          />
        </aside>

        <main id="main" className="flex min-h-0 flex-col">
          <h1 className="sr-only">{tt('workspace.h1')}</h1>
          <div className="relative h-[62vh] min-h-[420px] lg:h-auto lg:min-h-0 lg:flex-1">
            {show3d && result ? (
              <ErrorBoundary fallback={(reset) => <div className="grid size-full place-items-center gap-2 text-center text-sm text-fg-2"><p>{tt('workspace.threeDFailed')}</p><Button size="sm" variant="outline" onClick={() => { reset(); setView('map'); }}>{tt('workspace.backToMap')}</Button></div>}>
                <Suspense fallback={<div className="grid size-full place-items-center text-sm text-fg-2"><Loader2 className="size-5 animate-spin" aria-label={tt('workspace.loading3d')} /></div>}>
                  <Relief fromData={dataOf(result.from)} toData={dataOf(result.to)} labels={labels} bbox={t.bbox} ring={zones[0]?.geometry.coordinates[0] ?? null} zoneLabel={zones[0]?.label} />
                </Suspense>
              </ErrorBoundary>
            ) : useStatic ? staticView(noWebGL ? tt('workspace.reasonNoWebgl') : tt('workspace.reasonManual')) : (
              <ErrorBoundary fallback={(reset) => (
                <div className="relative size-full">
                  {staticView(tt('workspace.reasonMapFailed'))}
                  <Button size="sm" variant="outline" onClick={reset} className="absolute top-16 left-4 bg-bg-0/80">{tt('workspace.retryMap')}</Button>
                </div>
              )}>
                <Suspense fallback={<div className="grid size-full place-items-center text-fg-2"><Loader2 className="size-6 animate-spin" aria-label={tt('workspace.loadingMap')} /></div>}>
                  <MapView territory={t} images={images} labels={labels} compare={!!result} showChange={showChange} zones={zones} zoneStat={zoneStat} focusZone={s.focusZone} />
                </Suspense>
              </ErrorBoundary>
            )}
            {can3d && (
              <div role="group" aria-label={tt('workspace.viewGroup')} className="absolute top-14 left-4 z-20 flex gap-0.5 rounded-lg bg-bg-0/90 p-0.5 shadow-float">
                {([['map', tt('workspace.viewMap')], ['3d', tt('workspace.view3d')]] as const).map(([id, label]) => (
                  <button key={id} aria-pressed={view === id} onClick={() => setView(id)} className={`cursor-pointer rounded-md px-3 py-1.5 text-[13px] transition-colors duration-150 ${view === id ? 'bg-ink text-bg-0' : 'text-fg-2 hover:text-fg-1'}`}>{label}</button>
                ))}
              </div>
            )}
            {s.run && analysis.isFetching && !analysis.data && (
              <div role="status" className="pointer-events-none absolute inset-x-0 top-16 z-20 mx-auto flex w-fit items-center gap-2 rounded-lg bg-bg-0/90 px-4 py-2 text-sm text-fg-1 shadow-float">
                <Loader2 className="size-4 animate-spin text-straw" aria-hidden />{tt('workspace.loadingResult', { from: fmtDateShort(s.run.from), to: fmtDateShort(s.run.to) })}
              </div>
            )}
          </div>
          <SourceBar source={result?.source ?? t.source} from={result?.from ?? s.from} to={result?.to ?? s.to} />
        </main>

        <aside className="overflow-y-auto border-line bg-bg-1 p-5 lg:border-l">
          <ResultPanel
            hasRun={!!s.run} query={analysis}
            onFocusZone={() => { s.setShowChange(true); s.focusZoneNow(); }}
            onPickPair={(f, to) => s.setDates(f, to)}
            onOpenFallback={() => s.setFallbackCompare(true)}
          />
        </aside>
      </div>
    </Shell>
  );
}

function Shell({ demo, children }: { demo: boolean; children: React.ReactNode }) {
  return <div className="flex min-h-dvh flex-col lg:h-dvh"><Header demo={demo} />{children}</div>;
}

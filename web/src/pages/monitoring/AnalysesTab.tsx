import { useEffect, useMemo, useState } from 'react';
import { CalendarClock, Eye, Radar, X } from 'lucide-react';
import { useAnalyses, useAois, useCancelAnalysis, useJob, useStartAnalysis } from '@/entities/loss/hooks';
import type { JobSummary } from '@/entities/loss/model';
import { Button } from '@/shared/ui/Button';
import { useT } from '@/shared/i18n';
import { AnalysisResult } from './AnalysisResult';
import { Card, Empty, ErrorBox, ProgressBar, Spinner, StatusPill, fmtDay, fmtHa, fmtRange, useErrText } from './ui';

const field = 'h-10 w-full rounded-md border border-extra bg-bg px-3 text-sm text-text focus-visible:border-accent';
const isActive = (s: string) => s === 'queued' || s === 'running';

function defaultPeriods() {
  const now = new Date(), after = now.getMonth() >= 8 ? now.getFullYear() : now.getFullYear() - 1;
  return { bf: `${after - 1}-06-01`, bt: `${after - 1}-08-31`, af: `${after}-06-01`, at: `${after}-08-31` };
}

/** Живая карточка запущенного анализа: этап, процент, отмена. Опрашивает статус, пока задача не завершится. */
function RunningJob({ jobId, onOpen, onClear }: { jobId: string; onOpen: () => void; onClear: () => void }) {
  const { t } = useT();
  const errText = useErrText();
  const q = useJob(jobId, 2500);
  const cancel = useCancelAnalysis();
  const s = q.data;
  if (!s) return q.isError ? <ErrorBox error={q.error} onRetry={() => q.refetch()} /> : <Spinner label={t('common.loading')} />;
  return (
    <Card className="border-accent/50">
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <StatusPill status={s.status} />
        <span className="text-sm text-fg-2">{s.stage ?? ''}</span>
        <span className="ml-auto text-sm font-medium tabular-nums">{s.progress}%</span>
      </div>
      <ProgressBar value={s.progress} label={t('monitoring.stRunning')} />
      {s.error && <p className="mt-3 text-sm text-fg-2">{/Cannot reach the openEO|openEO backend/i.test(s.error) ? t('monitoring.copernicusDown') : s.error}</p>}
      {cancel.isError && <p role="alert" className="mt-3 text-sm text-alert">{errText(cancel.error)}</p>}
      <div className="mt-4 flex gap-2">
        {isActive(s.status) && <Button size="sm" variant="outline" loading={cancel.isPending} onClick={() => cancel.mutate(jobId)}><X className="size-3.5" />{cancel.isPending ? t('monitoring.cancelling') : t('monitoring.cancelAnalysis')}</Button>}
        {s.status === 'done' && <Button size="sm" onClick={onOpen}><Eye className="size-3.5" />{t('monitoring.openResult')}</Button>}
        {!isActive(s.status) && <Button size="sm" variant="ghost" onClick={onClear} aria-label={t('monitoring.cancel')}><X className="size-3.5" /></Button>}
      </div>
    </Card>
  );
}

function NewAnalysis({ presetAoi, onStarted, onCached }: { presetAoi: string | null; onStarted: (jobId: string) => void; onCached: (jobId: string) => void }) {
  const { t } = useT();
  const errText = useErrText();
  const aois = useAois({ limit: 200 });
  const start = useStartAnalysis();
  const [aoi, setAoi] = useState(presetAoi ?? '');
  const [p, setP] = useState(defaultPeriods);
  const [source, setSource] = useState<'copernicus' | 'local'>('copernicus');
  useEffect(() => { if (presetAoi) setAoi(presetAoi); }, [presetAoi]);
  const items = aois.data?.items ?? [];
  useEffect(() => { if (!aoi && items.length) setAoi(items[0].id); }, [items, aoi]);
  const set = (k: keyof typeof p) => (e: React.ChangeEvent<HTMLInputElement>) => setP((x) => ({ ...x, [k]: e.target.value }));
  const sameSeason = () => setP((x) => { const y = Number(x.bf.slice(0, 4)) + 1; return { ...x, af: `${y}${x.bf.slice(4)}`, at: `${y}${x.bt.slice(4)}` }; });
  const today = new Date().toISOString().slice(0, 10);
  const inRange = (d: string) => d >= '2015-01-01' && d <= today; // Sentinel-2 L2A era; catches typos like year 0008
  const ready = !!aoi && p.bf && p.bt && p.af && p.at && p.bf <= p.bt && p.af <= p.at && p.bt < p.af && [p.bf, p.bt, p.af, p.at].every(inRange);

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!ready) return;
    start.mutate({ aoiId: aoi, periodBefore: `${p.bf}/${p.bt}`, periodAfter: `${p.af}/${p.at}`, source }, { onSuccess: (r) => (r.kind === 'done' ? onCached(r.result.jobId) : onStarted(r.jobId)) });
  };
  if (aois.isSuccess && !items.length) return <Card><p className="text-sm text-fg-2">{t('monitoring.needArea')}</p></Card>;
  return (
    <Card>
      <form onSubmit={submit} className="grid gap-4 md:grid-cols-2 xl:grid-cols-[1.2fr_1fr_1fr_auto]">
        <label className="text-sm"><span className="text-fg-2">{t('monitoring.pickArea')}</span>
          <select value={aoi} onChange={(e) => setAoi(e.target.value)} name="aoi" className={`${field} mt-1.5 cursor-pointer`}>{items.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select>
          <span className="mt-3 block text-fg-2">{t('monitoring.source')}</span>
          <select value={source} onChange={(e) => setSource(e.target.value as typeof source)} name="source" className={`${field} mt-1.5 cursor-pointer`}>
            <option value="copernicus">{t('monitoring.srcCopernicus')}</option><option value="local">{t('monitoring.srcLocal')}</option></select>
        </label>
        <fieldset className="text-sm"><legend className="text-fg-2">{t('monitoring.periodBefore')}</legend>
          <div className="mt-1.5 grid grid-cols-2 gap-2"><input type="date" min="2015-01-01" max={today} aria-label={t('monitoring.from')} value={p.bf} onChange={set('bf')} className={field} /><input type="date" min="2015-01-01" max={today} aria-label={t('monitoring.to')} value={p.bt} onChange={set('bt')} className={field} /></div>
          <button type="button" onClick={sameSeason} className="mt-3 inline-flex cursor-pointer items-center gap-1.5 text-xs text-accent underline decoration-accent/40 underline-offset-4"><CalendarClock className="size-3.5" />{t('monitoring.presetYear')}</button>
        </fieldset>
        <fieldset className="text-sm"><legend className="text-fg-2">{t('monitoring.periodAfter')}</legend>
          <div className="mt-1.5 grid grid-cols-2 gap-2"><input type="date" min="2015-01-01" max={today} aria-label={t('monitoring.from')} value={p.af} onChange={set('af')} className={field} /><input type="date" min="2015-01-01" max={today} aria-label={t('monitoring.to')} value={p.at} onChange={set('at')} className={field} /></div>
        </fieldset>
        <div className="flex flex-col justify-end gap-2 md:col-span-2 xl:col-span-1">
          <Button type="submit" size="lg" disabled={!ready} loading={start.isPending}><Radar className="size-4" />{start.isPending ? t('monitoring.starting') : t('monitoring.start')}</Button>
        </div>
      </form>
      {start.isError && <p role="alert" className="mt-3 text-sm text-alert">{errText(start.error)}</p>}
      <p className="mt-3 text-xs text-fg-3">{t('monitoring.durationHint')}</p>
    </Card>
  );
}

function HistoryRow({ j, aoiName, onOpen }: { j: JobSummary; aoiName: string; onOpen: () => void }) {
  const { t } = useT();
  return (
    <li className="grid gap-x-5 gap-y-2 border-t border-line px-4 py-3.5 first:border-t-0 sm:grid-cols-[minmax(0,1.4fr)_minmax(0,1.6fr)_10rem_auto] sm:items-center">
      <div className="min-w-0"><div className="truncate font-medium">{aoiName}</div><div className="text-xs text-fg-3">{fmtDay(j.createdAt)}{j.monitorId && ` · ${t('monitoring.byMonitor')}`}</div></div>
      <div className="text-sm text-fg-2">{fmtRange(j.before)} <span aria-hidden>→</span> {fmtRange(j.after)}</div>
      <div className="flex flex-col gap-1.5">
        <div className="flex items-center gap-2"><StatusPill status={j.status} />{j.status === 'done' && j.lossHa !== null && <span className="text-xs text-fg-2">{t('monitoring.lossHa', { ha: fmtHa(j.lossHa) })}</span>}</div>
        {isActive(j.status) && <ProgressBar value={j.progress} label={t('monitoring.stRunning')} />}
      </div>
      <div className="sm:text-right">{j.status === 'done' ? <Button size="sm" variant="outline" onClick={onOpen}><Eye className="size-3.5" />{t('monitoring.openResult')}</Button> : <span className="text-xs text-fg-3">{j.stage ?? ''}</span>}</div>
    </li>
  );
}

export function AnalysesTab({ presetAoi }: { presetAoi: string | null }) {
  const { t } = useT();
  const [limit, setLimit] = useState(10);
  const [running, setRunning] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [cached, setCached] = useState(false);
  const aois = useAois({ limit: 200 });
  const names = useMemo(() => new Map((aois.data?.items ?? []).map((a) => [a.id, a.name])), [aois.data]);
  const [anyActive, setAnyActive] = useState(false);
  const history = useAnalyses({ limit }, anyActive);
  useEffect(() => { setAnyActive(!!history.data?.items.some((j) => isActive(j.status))); }, [history.data]);

  if (open) return <AnalysisResult jobId={open} onBack={() => setOpen(null)} />;
  return (
    <div className="space-y-6">
      <NewAnalysis presetAoi={presetAoi} onStarted={(id) => { setCached(false); setRunning(id); }} onCached={(id) => { setCached(true); setOpen(id); }} />
      {cached && <p className="text-sm text-fg-2">{t('monitoring.cachedNote')}</p>}
      {running && <RunningJob jobId={running} onOpen={() => { setOpen(running); setRunning(null); }} onClear={() => setRunning(null)} />}

      <section>
        <h2 className="text-base font-semibold">{t('monitoring.historyTitle')}</h2>
        <p className="mb-3 text-xs text-fg-3">{t('monitoring.historyNote')}</p>
        {history.isPending ? <Spinner label={t('common.loading')} /> : history.isError ? <ErrorBox error={history.error} onRetry={() => history.refetch()} /> : history.data.items.length === 0 ? (
          <Empty icon={<Radar className="size-6" />} title={t('monitoring.noAnalyses')} text={t('monitoring.noAnalysesText')} />
        ) : (
          <>
            <ul className="overflow-hidden rounded-lg border border-line bg-bg-2">{history.data.items.map((j) => <HistoryRow key={j.jobId} j={j} aoiName={names.get(j.aoiId) ?? '—'} onOpen={() => setOpen(j.jobId)} />)}</ul>
            <div className="mt-3 flex items-center justify-between text-sm text-fg-3">
              <span>{t('monitoring.showing', { shown: history.data.items.length, total: history.data.total })}</span>
              {history.data.total > history.data.items.length && <Button size="sm" variant="outline" onClick={() => setLimit((l) => l + 10)}>{t('monitoring.loadMore')}</Button>}
            </div>
          </>
        )}
      </section>
    </div>
  );
}

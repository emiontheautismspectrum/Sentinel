import { useMemo } from 'react';
import { Link, useSearchParams } from 'react-router';
import { AlertTriangle, Download } from 'lucide-react';
import { usePageTitle } from '@/shared/hooks/usePageTitle';
import { downloadPlanCsv } from '@/features/export-report/downloadPlan';
import { PriorityBreakdown } from '@/widgets/plot-detail/PriorityBreakdown';
import { usePlots } from '@/entities/plot/hooks';
import { assessAll, assessRecovery, planBudget } from '@/entities/plot/analytics';
import { useDates, useTerritory } from '@/entities/territory/hooks';
import { cn } from '@/shared/lib/cn';
import { Button } from '@/shared/ui/Button';
import { Skeleton } from '@/shared/ui/Skeleton';
import { Header } from '@/widgets/header/Header';
import { PlotMap, PlotMapLegend } from '@/widgets/plot-map/PlotMap';
import { PriorityQueue } from '@/widgets/priority-queue/PriorityQueue';
import { CauseView } from '@/widgets/plot-detail/CauseView';
import { HowItWorks } from '@/widgets/plot-detail/HowItWorks';
import { NormView } from '@/widgets/plot-detail/NormView';
import { RecoveryView } from '@/widgets/plot-detail/RecoveryView';
import { actionLabel, causeShort, fmtCost } from '@/widgets/plot-detail/labels';
import { useT } from '@/shared/i18n';

type Tab = 'norm' | 'cause' | 'recovery';
const TABS: { id: Tab; key: string }[] = [{ id: 'cause', key: 'plots.tabCause' }, { id: 'norm', key: 'plots.tabNorm' }, { id: 'recovery', key: 'plots.tabRecovery' }];

export default function PlotsPage() {
  const { t: tt } = useT();
  usePageTitle(tt('plots.pageTitle'));
  const q = usePlots(), terr = useTerritory(), dates = useDates();
  const [sp, setSp] = useSearchParams();
  const set = (patch: Record<string, string | null>) => setSp((prev) => { const n = new URLSearchParams(prev); for (const [k, v] of Object.entries(patch)) { if (v === null) n.delete(k); else n.set(k, v); } return n; }, { replace: true });

  const ds = q.data;
  const year = ds && ds.years.includes(Number(sp.get('year'))) ? Number(sp.get('year')) : ds ? Math.max(...ds.years) : 0;
  const list = useMemo(() => (ds ? assessAll(ds, year) : []), [ds, year]);
  const totalCost = useMemo(() => planBudget(list, Infinity).totalCost, [list]);
  const budgetParam = sp.get('budget');
  const budget = budgetParam !== null && Number.isFinite(Number(budgetParam)) ? Number(budgetParam) : Math.round((totalCost * 0.6) / 100) * 100;
  const plan = useMemo(() => planBudget(list, budget), [list, budget]);
  const selectedId = list.find((a) => a.plot.id === sp.get('plot'))?.plot.id ?? list[0]?.plot.id ?? '';
  const sel = list.find((a) => a.plot.id === selectedId);
  const tab: Tab = (TABS.find((x) => x.id === sp.get('tab'))?.id ?? 'cause');
  const lastDate = dates.data?.dates.at(-1)?.image ?? '';

  if (q.isError) return (
    <Shell>
      <div role="alert" className="mx-auto mt-16 max-w-md border-l-2 border-alert bg-bg-1 p-6 text-center">
        <AlertTriangle className="mx-auto mb-3 size-8 text-alert" aria-hidden />
        <h1 className="text-lg font-medium">{tt('plots.loadFailed')}</h1>
        <p className="mt-2 text-sm text-fg-2">{(q.error as Error).message}</p>
        <Button className="mt-4" onClick={() => q.refetch()}>{tt('workspace.retry')}</Button>
      </div>
    </Shell>
  );
  if (!ds || !terr.data || !sel) return <Shell><div className="grid gap-4 p-5 lg:grid-cols-[420px_1fr]" aria-busy="true"><Skeleton className="aspect-square" /><Skeleton className="min-h-96" /></div></Shell>;

  const maxBudget = Math.max(1000, Math.ceil((totalCost * 1.1) / 1000) * 1000);
  const recovery = assessRecovery(ds, sel.plot);
  const measure = sel.plot.intervention ? ds.measures[sel.plot.intervention.kind] : undefined;

  return (
    <Shell demo={ds.isDemo}>
      <main id="main" className="mx-auto w-full max-w-7xl flex-1 px-5 py-5 md:px-8">
        <div className="flex flex-wrap items-end gap-x-8 gap-y-4">
          <div>
            <h1 className="text-3xl font-medium tracking-tight">{tt('plots.h1')}</h1>
            <p className="mt-1 max-w-xl text-sm text-fg-2">{tt('plots.lead')}</p>
          </div>
          <label className="text-xs text-fg-2">{tt('plots.year')}
            <select name="year" autoComplete="off" value={year} onChange={(e) => set({ year: e.target.value })} className="mt-1 block h-10 cursor-pointer rounded-md border border-line-2 bg-bg-1 pr-1 pl-2.5 text-[13px] text-fg-1 hover:border-fg-3" aria-label={tt('plots.year')}>
              {[...ds.years].reverse().map((y) => <option key={y} value={y}>{y}{ds.weather.find((w) => w.year === y)?.precipIndex !== undefined && (ds.weather.find((w) => w.year === y)!.precipIndex <= -30) ? tt('plots.droughtSuffix') : ''}</option>)}
            </select>
          </label>
          <div className="min-w-60 flex-1 text-xs text-fg-2">
            <label htmlFor="budget">{tt('plots.budget')} <b className="text-sm text-fg-1">{fmtCost(budget)}</b> {tt('plots.budgetOf', { total: fmtCost(totalCost) })}</label>
            <input id="budget" name="budget" autoComplete="off" type="range" min={0} max={maxBudget} step={100} value={budget} onChange={(e) => set({ budget: e.target.value })} className="mt-2 h-1 w-full cursor-pointer accent-[var(--color-straw)]" />
            <p className="mt-1.5" aria-live="polite">{tt('plots.spentLine', { spent: fmtCost(plan.spent), remaining: fmtCost(plan.remaining), area: plan.areaHa, funded: plan.fundedIds.size, need: list.filter((a) => a.action === 'invest').length })}</p>
            <Button variant="outline" size="sm" className="mt-2" onClick={() => downloadPlanCsv(list, plan, year, budget)}><Download className="size-3.5" />{tt('plots.downloadCsv')}</Button>
          </div>
        </div>

        {list.every((a) => a.action !== 'invest') && (
          <p role="status" className="mt-5 border-l-2 border-accent pl-3 text-sm text-fg-2">{tt('plots.nothingToInvest', { year })}</p>
        )}

        <div className="mt-6 grid gap-8 lg:grid-cols-[minmax(340px,430px)_minmax(0,1fr)]">
          <div>
            <PlotMap image={lastDate} bbox={terr.data.bbox} items={list} fundedIds={plan.fundedIds} selectedId={selectedId} onSelect={(id) => set({ plot: id })} />
            <PlotMapLegend />
            <h2 className="mt-5 mb-2 text-[13px] font-medium text-fg-2">{tt('plots.queue')}</h2>
            <PriorityQueue items={list} fundedIds={plan.fundedIds} nextId={plan.nextId} selectedId={selectedId} onSelect={(id) => set({ plot: id })} />
          </div>

          <section aria-label={tt('plots.details', { name: sel.plot.name })}>
            <header className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
              <h2 className="text-2xl font-medium">{sel.plot.name}</h2>
              <p className="text-sm text-fg-2">{tt('plots.haUnit', { n: sel.plot.areaHa })} · {actionLabel[sel.action]}{sel.attribution ? ` · ${causeShort[sel.attribution.cause]}` : ''}{sel.action === 'invest' ? tt('plots.priorityLine', { n: sel.index }) : ''}</p>
            </header>
            {sel.action === 'invest' && <p className="mt-1 text-sm text-fg-2">{tt('plots.measure', { label: sel.measureLabel, cost: fmtCost(sel.cost) })}</p>}
            <Link to="/workspace?from=2025-06-10&to=2025-08-05&run=1" className="mt-1 inline-block text-sm text-fg-2 underline decoration-line-2 underline-offset-4 transition-colors duration-150 hover:text-fg-1">{tt('plots.compareLink')}</Link>
            <PriorityBreakdown a={sel} />
            <div role="group" aria-label={tt('plots.section')} className="mt-4 inline-flex gap-0.5 rounded-lg bg-bg-1 p-0.5">
              {TABS.map((x) => <button key={x.id} aria-pressed={tab === x.id} onClick={() => set({ tab: x.id })} className={cn('cursor-pointer rounded-md px-3.5 py-1.5 text-[13px] transition-colors duration-150', tab === x.id ? 'bg-ink text-bg-0' : 'text-fg-2 hover:text-fg-1')}>{tt(x.key)}</button>)}
            </div>
            <div className="mt-5">
              {tab === 'norm' && sel.status && <NormView st={sel.status} dates={ds.dates} name={sel.plot.name} plot={sel.plot} />}
              {tab === 'cause' && sel.attribution && <CauseView a={sel.attribution} year={year} weather={ds.weather} waterKm={sel.plot.waterKm} />}
              {tab === 'recovery' && <RecoveryView plot={sel.plot} r={recovery} measure={measure} />}
            </div>
            <HowItWorks />
          </section>
        </div>
      </main>
    </Shell>
  );
}

function Shell({ children, demo = true }: { children: React.ReactNode; demo?: boolean }) {
  return <div className="flex min-h-dvh flex-col"><Header demo={demo} />{children}</div>;
}

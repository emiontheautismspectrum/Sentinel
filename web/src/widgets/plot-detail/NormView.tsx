import { lazy, Suspense } from 'react';
import type { YearStatus } from '@/entities/plot/analytics';
import type { Plot } from '@/entities/plot/model';
import { fmtDelta, fmtNdvi } from '@/shared/lib/format';
import { Skeleton } from '@/shared/ui/Skeleton';
import { bandLabel, fmtDM } from './labels';
import { useT } from '@/shared/i18n';

const Charts = lazy(() => import('./PlotCharts').then((m) => ({ default: m.SignatureChart })));

export function NormView({ st, dates, name, plot }: { st: YearStatus; dates: string[]; name: string; plot: Plot }) {
  const { t } = useT();
  if (!st.signature.enough) return <p role="status" className="border-l-2 border-straw pl-3 text-sm text-fg-2">{t('plots.nvFew')}</p>;
  const tone = (b: string) => (b === 'below' ? 'text-alert' : b === 'above' ? 'text-leaf' : 'text-fg-1');
  return (
    <div>
      <p className="text-[17px] leading-relaxed text-fg-1/90">
        {t('plots.nvLead', { own: '\u0001', delta: fmtDelta(st.anomaly), norm: fmtNdvi(st.summerNorm), region: '\u0002' }).split(/(\u0001|\u0002)/).map((p, i) => p === '\u0001' ? <b key={i} className={tone(st.status)}>{bandLabel[st.status]}</b> : p === '\u0002' ? <b key={i} className={tone(st.regionStatus)}>{bandLabel[st.regionStatus]}</b> : p)}
      </p>
      {st.diverges && (
        <p className="mt-3 border-l-2 border-straw pl-3 text-sm text-fg-2">
          {t('plots.nvDiverge', { text: st.regionStatus === 'below' && st.status !== 'below' ? t('plots.nvDivWeak') : st.regionStatus === 'above' && st.status === 'below' ? t('plots.nvDivQuiet') : t('plots.nvDivOther') })}
        </p>
      )}
      <div className="mt-4"><Suspense fallback={<Skeleton className="h-[190px]" />}><Charts status={st} dates={dates} label={name} others={plot.history.filter((h) => h.year !== st.year).map((h) => h.values)} /></Suspense></div>
      <div className="mt-1 flex flex-wrap gap-x-5 gap-y-1 text-xs text-fg-2">
        <span className="flex items-center gap-1.5"><i className="h-0.5 w-4 bg-fg-1" />{t('plots.nvFact', { year: st.year })}</span>
        <span className="flex items-center gap-1.5"><i className="h-px w-4 bg-fg-3" />{t('plots.nvPast')}</span>
        <span className="flex items-center gap-1.5"><i className="h-0.5 w-4 border-t border-dashed border-fg-2" />{t('plots.nvNorm', { n: st.signature.years.length })}</span>
        <span className="flex items-center gap-1.5"><i className="h-2.5 w-4 rounded-sm bg-leaf/20" />{t('plots.nvCorridor')}</span>
      </div>
      <dl className="mt-4 grid grid-cols-3 gap-3 border-y border-line py-3 text-sm">
        <div><dt className="text-xs text-fg-2">{t('plots.nvSummer', { year: st.year })}</dt><dd className="text-xl font-medium">{fmtNdvi(st.summerObserved)}</dd></div>
        <div><dt className="text-xs text-fg-2">{t('plots.nvPlotNorm')}</dt><dd className="text-xl font-medium">{fmtNdvi(st.summerNorm)}</dd></div>
        <div><dt className="text-xs text-fg-2">{t('plots.nvGap')}</dt><dd className="text-xl font-medium">{fmtDelta(st.regionGap)}</dd></div>
      </dl>
      <p className="mt-2 text-xs text-fg-3">{t('plots.nvDates', { dates: dates.map(fmtDM).join(', ') })}</p>
    </div>
  );
}

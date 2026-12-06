import { useState } from 'react';
import { Pause, Play } from 'lucide-react';
import { useDates } from '@/entities/territory/hooks';
import { useAnalysis } from '@/entities/analysis/hooks';
import { fmtDateShort, fmtDelta, fmtNdvi } from '@/shared/lib/format';
import { useT } from '@/shared/i18n';
import { Skeleton } from '@/shared/ui/Skeleton';

/** Живое демо продукта: шторка «До / После» сама ездит по тем же данным, что и рабочий экран. */
export function LiveCompare() {
  const { t } = useT();
  const dates = useDates();
  const [paused, setPaused] = useState(false);
  const rec = dates.data?.recommended ?? null;
  const { data: a } = useAnalysis(rec);
  if (!dates.data || !rec) return <Skeleton className="aspect-square w-full" />;
  const img = (d: string) => dates.data.dates.find((x) => x.date === d)?.image ?? '';
  const zone = a?.zones[0];
  const [w, s, e, n] = a?.bbox ?? [0, 0, 1, 1];
  const pts = zone?.geometry.coordinates[0].map(([x, y]) => `${((x - w) / (e - w)) * 100},${((n - y) / (n - s)) * 100}`).join(' ');
  const cx = zone ? ((zone.center[0] - w) / (e - w)) * 100 : 0, cy = zone ? ((n - zone.center[1]) / (n - s)) * 100 : 0;

  return (
    <figure className="w-full" aria-label={t('landing.cmpAria')} style={{ ['--play' as string]: paused ? 'paused' : 'running' }}>
      <div className="relative aspect-square w-full overflow-hidden rounded-lg bg-bg-1 shadow-float">
        <img src={img(rec.from)} alt="" width={800} height={800} className="absolute inset-0 size-full object-fill" draggable={false} />
        <div className="swipe-clip absolute inset-0">
          <img src={img(rec.to)} alt="" width={800} height={800} className="absolute inset-0 size-full object-fill" draggable={false} />
          {a && <img src={a.images.change} alt="" width={800} height={800} className="absolute inset-0 size-full object-fill" draggable={false} />}
        </div>
        <div className="swipe-line absolute inset-y-0 w-px bg-ink" />
        {zone && pts && (
          <>
            <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="absolute inset-0 size-full overflow-visible" aria-hidden>
              <polygon points={pts} fill="color-mix(in srgb, var(--color-alert) 10%, transparent)" stroke="var(--color-alert)" strokeWidth="2" vectorEffect="non-scaling-stroke" />
            </svg>
            <div className="absolute -translate-x-1/2 -translate-y-full rounded-sm bg-bg-0/90 px-2.5 py-1.5 text-xs shadow-float" style={{ left: `${cx}%`, top: `${cy - 9}%` }}>
              <span className="block font-medium">{t('landing.cmpCheck', { zone: zone.label })}</span>
              <span className="font-medium text-alert">NDVI {fmtDelta(zone.delta)}</span>
            </div>
          </>
        )}
        <span className="absolute top-3 left-3 rounded-sm bg-bg-0/85 px-2 py-0.5 text-xs">{fmtDateShort(rec.from)}</span>
        <span className="absolute top-3 right-3 rounded-sm bg-bg-0/85 px-2 py-0.5 text-xs">{fmtDateShort(rec.to)}</span>
      </div>
      <figcaption className="mt-3 flex items-center gap-3 text-sm text-fg-2">
        <span aria-hidden className="ndvi-ramp h-1.5 w-16 shrink-0 rounded-full" />
        <button onClick={() => setPaused((p) => !p)} aria-pressed={paused} aria-label={paused ? t('landing.cmpPlay') : t('landing.cmpPause')} className="order-last ml-auto grid size-8 shrink-0 cursor-pointer place-items-center rounded-md text-fg-2 transition-colors duration-150 hover:bg-white/5 hover:text-fg-1">{paused ? <Play className="size-4" /> : <Pause className="size-4" />}</button>
        {a ? <span>{t('landing.cmpSummary', { before: fmtNdvi(a.metrics.before), after: fmtNdvi(a.metrics.after), drop: fmtNdvi(Math.abs(zone?.delta ?? 0)) })}</span> : <span>{t('landing.cmpLoading')}</span>}
      </figcaption>
    </figure>
  );
}

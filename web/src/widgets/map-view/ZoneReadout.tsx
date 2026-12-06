import { useEffect, useState } from 'react';
import { animate } from 'motion';
import { fmtDelta, fmtNdvi } from '@/shared/lib/format';
import { useT } from '@/shared/i18n';

const reduced = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

export interface ZoneStat { label: string; before: number; after: number }

/** Показывается в момент перехода к участку: NDVI на участке «до → после» пересчитывается на глазах. */
export function ZoneReadout({ stat, visible }: { stat: ZoneStat; visible: boolean }) {
  const { t } = useT();
  const [v, setV] = useState(stat.before);
  useEffect(() => {
    if (!visible) { setV(stat.before); return; }
    if (reduced()) { setV(stat.after); return; }
    const c = animate(stat.before, stat.after, { duration: 1.1, delay: 0.9, ease: [0.77, 0, 0.175, 1], onUpdate: setV });
    return () => c.stop();
  }, [visible, stat.before, stat.after]);
  const delta = v - stat.before;
  return (
    <div aria-live="polite" className={`pointer-events-none absolute bottom-16 left-1/2 z-10 -translate-x-1/2 rounded-lg bg-bg-0/90 px-5 py-3 text-center shadow-float transition-[opacity,transform] duration-300 ease-out ${visible ? 'translate-y-0 opacity-100' : 'translate-y-2 opacity-0'}`}>
      <div className="text-xs text-fg-2">{t('workspace.zoneStat', { label: stat.label })}</div>
      <div className="mt-0.5 flex items-baseline justify-center gap-3">
        <span className="text-xl text-fg-2">{fmtNdvi(stat.before)}</span>
        <span aria-hidden className="text-fg-3">→</span>
        <span className="text-3xl font-medium text-alert">{fmtNdvi(v)}</span>
        <span className="text-sm text-alert">{fmtDelta(delta)}</span>
      </div>
    </div>
  );
}

import { P } from '@/shared/lib/palette';
import type { BBox } from '@/entities/territory/model';
import type { Assessment } from '@/entities/plot/analytics';
import { cn } from '@/shared/lib/cn';
import { actionLabel } from '../plot-detail/labels';
import { useT } from '@/shared/i18n';

interface Props {
  image: string;
  bbox: BBox;
  items: Assessment[];
  fundedIds: Set<string>;
  selectedId: string;
  onSelect: (id: string) => void;
}

/** Карта участков поверх снимка. Цвет — решение: вложить (коралловый), подождать (голубой), норма (без заливки). */
export function PlotMap({ image, bbox, items, fundedIds, selectedId, onSelect }: Props) {
  const { t } = useT();
  const [w, s, e, n] = bbox;
  const pt = ([x, y]: number[]) => `${(((x - w) / (e - w)) * 100).toFixed(2)},${(((n - y) / (n - s)) * 100).toFixed(2)}`;
  return (
    <div className="relative aspect-square w-full overflow-hidden rounded-lg bg-bg-1 shadow-float">
      <img src={image} alt="" width={800} height={800} className="absolute inset-0 size-full object-fill opacity-90" draggable={false} />
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="absolute inset-0 size-full" role="group" aria-label={t('plots.mapAria')}>
        {items.map((a) => {
          const pts = a.plot.geometry.coordinates[0].map(pt).join(' ');
          const sel = a.plot.id === selectedId, funded = fundedIds.has(a.plot.id);
          const fill = a.action === 'invest' ? (funded ? 'rgb(229 103 92 / 0.38)' : 'rgb(229 103 92 / 0.1)') : a.action === 'wait' ? 'rgb(218 123 147 / 0.28)' : 'rgb(255 255 255 / 0.03)';
          const stroke = a.action === 'invest' ? P.alert : a.action === 'wait' ? P.accent : 'rgb(255 255 255 / 0.55)';
          const cx = a.plot.geometry.coordinates[0].reduce((t, p) => t + p[0], 0) / a.plot.geometry.coordinates[0].length, cy = a.plot.geometry.coordinates[0].reduce((t, p) => t + p[1], 0) / a.plot.geometry.coordinates[0].length;
          const [lx, ly] = pt([cx, cy]).split(',').map(Number);
          return (
            <g key={a.plot.id} role="button" tabIndex={0} aria-label={t('plots.mapPlotLabel', { name: a.plot.name, action: actionLabel[a.action], funded: funded ? t('plots.mapFunded') : '' })} aria-pressed={sel}
              onClick={() => onSelect(a.plot.id)} onKeyDown={(ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); onSelect(a.plot.id); } }}
              className="cursor-pointer outline-none [&:focus-visible_polygon]:stroke-white">
              <polygon points={pts} fill={fill} stroke={sel ? P.text : stroke} strokeWidth={sel ? 2.6 : 1.4} strokeDasharray={a.action === 'invest' && !funded ? '3 2' : undefined} vectorEffect="non-scaling-stroke" />
              <text x={lx} y={ly} textAnchor="middle" dominantBaseline="middle" fontSize="4.2" fontWeight="600" fill="var(--color-text)" stroke="rgb(0 0 0 / 0.65)" strokeWidth="0.7" paintOrder="stroke" pointerEvents="none">{a.plot.name.replace(/^\D+/, '')}</text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export function PlotMapLegend() {
  const { t } = useT();
  const row = (cls: string, text: string) => <span className="flex items-center gap-1.5"><i className={cn('inline-block h-3 w-5 rounded-sm border', cls)} />{text}</span>;
  return (
    <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-fg-2">
      {row('border-alert bg-alert/40', t('plots.legendFunded'))}
      {row('border-dashed border-alert bg-alert/10', t('plots.legendUnfunded'))}
      {row('border-accent bg-accent/30', t('plots.legendWait'))}
      {row('border-white/50', t('plots.legendOk'))}
    </div>
  );
}

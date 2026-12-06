import { Check } from 'lucide-react';
import type { Assessment } from '@/entities/plot/analytics';
import { cn } from '@/shared/lib/cn';
import { actionLabel, causeShort, fmtCost } from '../plot-detail/labels';
import { useT } from '@/shared/i18n';

const tone = { invest: 'border-alert/60 text-alert', wait: 'border-accent/60 text-accent-lt', ok: 'border-line-2 text-fg-2' } as const;

/** Очередь вложений: по порядку «вложить» → «подождать» → «норма». */
export function PriorityQueue({ items, fundedIds, nextId, selectedId, onSelect }: { items: Assessment[]; fundedIds: Set<string>; nextId: string | null; selectedId: string; onSelect: (id: string) => void }) {
  const { t } = useT();
  return (
    <ol aria-label={t('plots.queue')} className="divide-y divide-line border-y border-line">
      {items.map((a, i) => {
        const funded = fundedIds.has(a.plot.id), sel = a.plot.id === selectedId;
        return (
          <li key={a.plot.id}>
            <button onClick={() => onSelect(a.plot.id)} aria-pressed={sel}
              className={cn('grid w-full cursor-pointer grid-cols-[1.4rem_1fr_auto] items-center gap-x-3 px-2 py-2.5 text-left transition-colors duration-150 hover:bg-white/5', sel && 'bg-white/[0.07]')}>
              <span className="text-xs text-fg-3">{i + 1}</span>
              <span className="min-w-0">
                <span className="flex items-center gap-2 font-medium">{a.plot.name}
                  {funded && <Check aria-label={t('plots.funded')} className="size-3.5 text-leaf" />}
                  {a.plot.id === nextId && <span className="text-[11px] font-normal text-straw">{t('plots.nextShort')}</span>}
                </span>
                <span className="mt-1 flex items-center gap-2 text-xs text-fg-2">
                  <span className="h-1.5 w-20 overflow-hidden rounded-full bg-line"><i className="block h-full bg-alert" style={{ width: `${a.index}%` }} /></span>
                  {a.attribution ? causeShort[a.attribution.cause] : '—'} · {t('plots.haUnit', { n: a.plot.areaHa })}{a.action === 'invest' ? ` · ${fmtCost(a.cost)}` : ''}
                </span>
              </span>
              <span className={cn('rounded-sm border px-1.5 py-0.5 text-xs whitespace-nowrap', tone[a.action])}>{actionLabel[a.action]}</span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

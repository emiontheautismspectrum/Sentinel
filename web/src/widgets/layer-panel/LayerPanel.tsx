import { TriangleAlert } from 'lucide-react';
import type { AvailableDates, Territory } from '@/entities/territory/model';
import { hasPair } from '@/entities/territory/adapter';
import { cn } from '@/shared/lib/cn';
import { fmtDateShort } from '@/shared/lib/format';
import { Button, ButtonLink } from '@/shared/ui/Button';
import { Panel } from '@/shared/ui/Panel';
import { Switch } from '@/shared/ui/Switch';
import { useT } from '@/shared/i18n';

interface Props {
  territory: Territory;
  dates: AvailableDates;
  from: string;
  to: string;
  onDates: (from: string, to: string) => void;
  onRun: () => void;
  running: boolean;
  hasResult: boolean;
  showChange: boolean;
  onShowChange: (v: boolean) => void;
  zoneFocused: boolean;
}

const selectCls = 'mt-1 h-10 w-full cursor-pointer rounded-md border border-line-2 bg-bg-1 pl-2.5 pr-1 text-[13px] text-fg-1 transition-colors duration-150 hover:border-fg-3';

export function LayerPanel({ territory, dates, from, to, onDates, onRun, running, hasResult, showChange, onShowChange, zoneFocused }: Props) {
  const { t } = useT();
  const valid = hasPair(dates, from, to);
  const step = !hasResult ? 1 : !zoneFocused ? 2 : 3;
  return (
    <div>
      {/* Сценарий — действительно последовательность, поэтому нумерация здесь оправдана */}
      <ol aria-label={t('workspace.steps')} className="mb-5 grid grid-cols-3 gap-2 text-sm">
        {[t('workspace.stepDates'), t('workspace.stepCompare'), t('workspace.stepPlot')].map((l, i) => (
          <li key={l} aria-current={i + 1 === step ? 'step' : undefined} className={cn(i + 1 === step ? 'font-semibold text-straw' : i + 1 < step ? 'text-fg-1' : 'text-fg-3')}>
            <span className={cn('mb-2 block h-1 rounded-full transition-colors duration-200', i + 1 < step ? 'bg-leaf' : i + 1 === step ? 'bg-straw' : 'bg-line-2')} />{i + 1}. {l}
          </li>
        ))}
      </ol>

      <Panel title={t('workspace.territory')}>
        <p className="font-medium">{territory.name}</p>
        <p className="mt-0.5 text-xs text-fg-3">{t('workspace.boundaryHint')}</p>
      </Panel>

      <Panel title={t('workspace.imageryDates')}>
        <div className="grid grid-cols-2 gap-3">
          {([[t('workspace.before'), from, (v: string) => onDates(v, to), 'date-before'], [t('workspace.after'), to, (v: string) => onDates(from, v), 'date-after']] as const).map(([label, value, set, nm]) => (
            <label key={nm} className="block text-xs text-fg-2">{label}
              <select name={nm} autoComplete="off" className={selectCls} value={value} onChange={(e) => set(e.target.value)} aria-label={t('workspace.dateAria', { label })}>
                {dates.dates.map((d) => <option key={d.date} value={d.date}>{fmtDateShort(d.date)}</option>)}
              </select>
            </label>
          ))}
        </div>
        {!valid && (
          <div role="alert" className="mt-3 border-l-2 border-straw pl-3 text-xs">
            <p className="flex items-start gap-1.5 text-straw"><TriangleAlert className="mt-0.5 size-3.5 shrink-0" />{dates.pairs.length ? t('workspace.noPrepared') : t('workspace.noPairs')}</p>
            {dates.pairs.length === 0 && <ButtonLink to="/monitoring?tab=districts" size="sm" className="mt-2">{t('workspace.seeDistricts')}</ButtonLink>}
            <div className="mt-2 flex flex-wrap gap-1.5">
              {dates.pairs.map((p) => <button key={p.from + p.to} onClick={() => onDates(p.from, p.to)} className="cursor-pointer rounded-md border border-line-2 px-2 py-1 text-fg-1 transition-colors duration-150 hover:border-fg-2">{fmtDateShort(p.from)} → {fmtDateShort(p.to)}</button>)}
            </div>
          </div>
        )}
        <Button className="mt-4 w-full shadow-float ring-1 ring-accent/40" size="lg" disabled={!valid} loading={running} onClick={onRun}>
          {running ? t('workspace.running') : t('workspace.showChanges')}
        </Button>
      </Panel>

      <Panel title={t('workspace.layers')}>
        <label className="flex cursor-pointer items-center justify-between gap-3">
          <span><span className="block">{t('workspace.changeLayer')}</span><span className="text-xs text-fg-3">{hasResult ? t('workspace.changeLayerOn') : t('workspace.changeLayerOff')}</span></span>
          <Switch checked={showChange} onCheckedChange={onShowChange} disabled={!hasResult} aria-label={t('workspace.changeLayer')} />
        </label>
      </Panel>
    </div>
  );
}

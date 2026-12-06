import { useEffect, useMemo, useState } from 'react';
import { BellRing, Pause, Play, Plus, Trash2 } from 'lucide-react';
import { useAois, useCreateMonitor, useDeleteMonitor, useMonitors, useUpdateMonitor } from '@/entities/loss/hooks';
import type { Monitor } from '@/entities/loss/model';
import { Button } from '@/shared/ui/Button';
import { Switch } from '@/shared/ui/Switch';
import { useT } from '@/shared/i18n';
import { Card, Empty, ErrorBox, Spinner, StatusPill, fmtDay, fmtHa, useErrText } from './ui';

const field = 'h-10 w-full rounded-md border border-extra bg-bg px-3 text-sm text-text focus-visible:border-accent';

function NewMonitor({ presetAoi, onDone }: { presetAoi: string | null; onDone: () => void }) {
  const { t } = useT();
  const errText = useErrText();
  const aois = useAois({ limit: 200 });
  const create = useCreateMonitor();
  const items = aois.data?.items ?? [];
  const [aoi, setAoi] = useState(presetAoi ?? ''), [days, setDays] = useState('30'), [th, setTh] = useState('5');
  useEffect(() => { if (!aoi && items.length) setAoi(items[0].id); }, [items, aoi]);
  const valid = !!aoi && Number.isInteger(+days) && +days >= 1 && +days <= 365 && th !== '' && +th >= 0;
  return (
    <Card>
      <form onSubmit={(e) => { e.preventDefault(); if (valid) create.mutate({ aoiId: aoi, intervalDays: +days, thresholdHa: +th }, { onSuccess: onDone }); }} className="grid gap-4 md:grid-cols-[1.4fr_1fr_1fr_auto] md:items-end">
        <label className="text-sm"><span className="text-fg-2">{t('monitoring.pickArea')}</span>
          <select value={aoi} onChange={(e) => setAoi(e.target.value)} name="aoi" className={`${field} mt-1.5 cursor-pointer`}>{items.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
        <label className="text-sm"><span className="text-fg-2">{t('monitoring.interval')}</span><input type="number" min={1} max={365} step={1} value={days} onChange={(e) => setDays(e.target.value)} name="interval" className={`${field} mt-1.5`} /></label>
        <label className="text-sm"><span className="text-fg-2">{t('monitoring.threshold')}</span><input type="number" min={0} step="any" value={th} onChange={(e) => setTh(e.target.value)} name="threshold" className={`${field} mt-1.5`} /></label>
        <div className="flex gap-2"><Button type="submit" disabled={!valid} loading={create.isPending}><BellRing className="size-4" />{t('monitoring.createMonitor')}</Button><Button type="button" variant="outline" onClick={onDone}>{t('monitoring.cancel')}</Button></div>
      </form>
      {create.isError && <p role="alert" className="mt-3 text-sm text-alert">{errText(create.error)}</p>}
    </Card>
  );
}

function MonitorCard({ m, aoiName }: { m: Monitor; aoiName: string }) {
  const { t } = useT();
  const errText = useErrText();
  const update = useUpdateMonitor(), del = useDeleteMonitor();
  const [confirm, setConfirm] = useState(false);
  return (
    <Card className={m.active ? undefined : 'opacity-75'}>
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <h3 className="truncate text-base font-semibold">{aoiName}</h3>
          <p className="mt-0.5 text-sm text-fg-2">{t('monitoring.everyDays', { n: m.intervalDays })} · {t('monitoring.alertAbove', { ha: fmtHa(m.thresholdHa) })}</p>
        </div>
        <label className="flex shrink-0 cursor-pointer items-center gap-2 text-xs text-fg-2"><span>{m.active ? t('monitoring.monitorActive') : t('monitoring.monitorPaused')}</span>
          <Switch checked={m.active} onCheckedChange={(active) => update.mutate({ id: m.id, active })} aria-label={t('monitoring.monitorSwitchAria')} /></label>
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line pt-3 text-sm">
        <span className="text-fg-3">{m.lastRunAt ? t('monitoring.lastRun', { date: fmtDay(m.lastRunAt) }) : t('monitoring.neverRun')}</span>
        {m.lastJob && <StatusPill status={m.lastJob.status} />}
        {m.lastJob?.lossHa != null && <span className="text-fg-2">{t('monitoring.lastLoss', { ha: fmtHa(m.lastJob.lossHa) })}</span>}
      </div>
      {(update.isError || del.isError) && <p role="alert" className="mt-3 text-sm text-alert">{errText(update.error ?? del.error)}</p>}
      <div className="mt-3 flex flex-wrap gap-2">
        {confirm ? (
          <><p className="basis-full text-sm">{t('monitoring.deleteMonitorConfirm')}</p>
            <Button size="sm" variant="danger" loading={del.isPending} onClick={() => del.mutate(m.id)}>{t('monitoring.delete')}</Button>
            <Button size="sm" variant="outline" onClick={() => setConfirm(false)}>{t('monitoring.cancel')}</Button></>
        ) : (
          <><Button size="sm" variant="outline" onClick={() => update.mutate({ id: m.id, active: !m.active })}>{m.active ? <Pause className="size-3.5" /> : <Play className="size-3.5" />}{m.active ? t('monitoring.pause') : t('monitoring.resume')}</Button>
            <Button size="sm" variant="ghost" className="ml-auto" aria-label={t('monitoring.delete')} onClick={() => setConfirm(true)}><Trash2 className="size-3.5" /></Button></>
        )}
      </div>
    </Card>
  );
}

export function MonitorsTab({ presetAoi }: { presetAoi: string | null }) {
  const { t } = useT();
  const q = useMonitors({ limit: 200 });
  const aois = useAois({ limit: 200 });
  const names = useMemo(() => new Map((aois.data?.items ?? []).map((a) => [a.id, a.name])), [aois.data]);
  const [adding, setAdding] = useState(!!presetAoi);
  if (q.isPending) return <Spinner label={t('common.loading')} />;
  if (q.isError) return <ErrorBox error={q.error} onRetry={() => q.refetch()} />;
  const add = <Button onClick={() => setAdding(true)}><Plus className="size-4" />{t('monitoring.newMonitor')}</Button>;
  return (
    <div className="space-y-5">
      {adding ? <NewMonitor presetAoi={presetAoi} onDone={() => setAdding(false)} /> : q.data.items.length > 0 && <div className="flex justify-end">{add}</div>}
      {q.data.items.length === 0 && !adding ? <Empty icon={<BellRing className="size-6" />} title={t('monitoring.monitorsEmpty')} text={t('monitoring.monitorsEmptyText')} action={add} />
        : <div className="grid gap-4 md:grid-cols-2">{q.data.items.map((m) => <MonitorCard key={m.id} m={m} aoiName={names.get(m.aoiId) ?? '—'} />)}</div>}
    </div>
  );
}

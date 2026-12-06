import { useState } from 'react';
import { BellRing, Check, Map as MapIcon, Pencil, Plus, Radar, Trash2, X } from 'lucide-react';
import { useAois, useDeleteAoi, useRenameAoi } from '@/entities/loss/hooks';
import type { Aoi } from '@/entities/loss/model';
import { Button } from '@/shared/ui/Button';
import { outlinePath, polygonAreaKm2 } from '@/shared/lib/geo';
import { useT } from '@/shared/i18n';
import { AreaEditor } from './AreaEditor';
import { Card, Empty, ErrorBox, Spinner, fmtDay, useErrText } from './ui';

function AreaCard({ a, onAnalyse, onMonitor }: { a: Aoi; onAnalyse: () => void; onMonitor: () => void }) {
  const { t } = useT();
  const errText = useErrText();
  const rename = useRenameAoi(), del = useDeleteAoi();
  const [editing, setEditing] = useState(false), [name, setName] = useState(a.name), [confirm, setConfirm] = useState(false);
  const submit = () => { const n = name.trim(); if (n && n !== a.name) rename.mutate({ id: a.id, name: n }, { onSuccess: () => setEditing(false) }); else setEditing(false); };
  return (
    <Card className="flex flex-col gap-4">
      <div className="flex items-start gap-4">
        <svg viewBox="0 0 96 72" aria-hidden className="h-[72px] w-24 shrink-0 rounded-md bg-bg"><path d={outlinePath(a.geometry, 96, 72)} fill="color-mix(in srgb, var(--color-accent) 22%, transparent)" stroke="var(--color-accent)" strokeWidth="1.5" strokeLinejoin="round" /></svg>
        <div className="min-w-0 flex-1">
          {editing ? (
            <form onSubmit={(e) => { e.preventDefault(); submit(); }} className="flex items-center gap-1.5">
              <input autoFocus value={name} onChange={(e) => setName(e.target.value)} aria-label={t('monitoring.renameAria')} maxLength={80} name="rename" autoComplete="off"
                className="h-9 min-w-0 flex-1 rounded-md border border-accent bg-bg px-2.5 text-sm" />
              <Button type="submit" size="sm" loading={rename.isPending} aria-label={t('monitoring.save')}><Check className="size-4" /></Button>
              <Button type="button" size="sm" variant="outline" aria-label={t('monitoring.cancel')} onClick={() => { setEditing(false); setName(a.name); }}><X className="size-4" /></Button>
            </form>
          ) : (
            <div className="flex items-center gap-2">
              <h3 className="truncate text-base font-semibold">{a.name}</h3>
              <button type="button" aria-label={t('monitoring.rename')} onClick={() => setEditing(true)} className="cursor-pointer rounded p-1 text-fg-3 transition-colors duration-150 hover:text-accent"><Pencil className="size-3.5" /></button>
            </div>
          )}
          <p className="mt-1 text-sm text-fg-2">{t('monitoring.areaKm2', { km2: polygonAreaKm2(a.geometry).toFixed(1) })}</p>
          <p className="text-xs text-fg-3">{t('monitoring.areaCreated', { date: fmtDay(a.createdAt) })}</p>
        </div>
      </div>
      {(rename.isError || del.isError) && <p role="alert" className="text-sm text-alert">{errText(rename.error ?? del.error)}</p>}
      {confirm ? (
        <div className="rounded-md border border-alert/50 p-3 text-sm">
          <p>{t('monitoring.deleteAreaConfirm', { name: a.name })}</p>
          <div className="mt-3 flex gap-2">
            <Button size="sm" variant="danger" loading={del.isPending} onClick={() => del.mutate(a.id, { onSettled: () => setConfirm(false) })}>{t('monitoring.delete')}</Button>
            <Button size="sm" variant="outline" onClick={() => setConfirm(false)}>{t('monitoring.cancel')}</Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" onClick={onAnalyse}><Radar className="size-3.5" />{t('monitoring.analyse')}</Button>
          <Button size="sm" variant="outline" onClick={onMonitor}><BellRing className="size-3.5" />{t('monitoring.monitor')}</Button>
          <Button size="sm" variant="ghost" className="ml-auto" aria-label={t('monitoring.delete')} onClick={() => setConfirm(true)}><Trash2 className="size-3.5" /></Button>
        </div>
      )}
    </Card>
  );
}

export function AreasTab({ onAnalyse, onMonitor }: { onAnalyse: (id: string) => void; onMonitor: (id: string) => void }) {
  const { t } = useT();
  const q = useAois({ limit: 200 });
  const [drawing, setDrawing] = useState(false);
  if (q.isPending) return <Spinner label={t('common.loading')} />;
  if (q.isError) return <ErrorBox error={q.error} onRetry={() => q.refetch()} />;
  if (drawing) return <AreaEditor existing={q.data.items} onDone={() => setDrawing(false)} />;
  const items = q.data.items;
  const add = <Button onClick={() => setDrawing(true)}><Plus className="size-4" />{t('monitoring.newArea')}</Button>;
  if (!items.length) return <Empty icon={<MapIcon className="size-6" />} title={t('monitoring.areasEmptyTitle')} text={t('monitoring.areasEmptyText')} action={add} />;
  return (
    <div>
      <div className="mb-4 flex justify-end">{add}</div>
      <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">{items.map((a) => <AreaCard key={a.id} a={a} onAnalyse={() => onAnalyse(a.id)} onMonitor={() => onMonitor(a.id)} />)}</div>
    </div>
  );
}

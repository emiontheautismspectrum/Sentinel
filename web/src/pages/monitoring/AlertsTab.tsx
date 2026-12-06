import { useState } from 'react';
import { Bell, CheckCheck, Eye } from 'lucide-react';
import { useAlerts, useMarkAlertRead, useMarkAllAlertsRead, useMonitors, useAois } from '@/entities/loss/hooks';
import { Button } from '@/shared/ui/Button';
import { Switch } from '@/shared/ui/Switch';
import { cn } from '@/shared/lib/cn';
import { useT } from '@/shared/i18n';
import { Empty, ErrorBox, Spinner, fmtDay, fmtHa } from './ui';

export function AlertsTab({ onOpenResult }: { onOpenResult: (jobId: string) => void }) {
  const { t } = useT();
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [limit, setLimit] = useState(20);
  const q = useAlerts({ limit, isRead: unreadOnly ? false : undefined });
  const monitors = useMonitors({ limit: 200 }), aois = useAois({ limit: 200 });
  const mark = useMarkAlertRead(), markAll = useMarkAllAlertsRead();
  const areaOf = (monitorId: string) => {
    const aoiId = monitors.data?.items.find((m) => m.id === monitorId)?.aoiId;
    return aois.data?.items.find((a) => a.id === aoiId)?.name ?? '—';
  };
  if (q.isPending) return <Spinner label={t('common.loading')} />;
  if (q.isError) return <ErrorBox error={q.error} onRetry={() => q.refetch()} />;
  const unread = q.data.items.filter((a) => !a.isRead).length;
  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-4">
        <label className="flex cursor-pointer items-center gap-2 text-sm text-fg-2"><Switch checked={unreadOnly} onCheckedChange={setUnreadOnly} aria-label={t('monitoring.unreadOnly')} />{t('monitoring.unreadOnly')}</label>
        <Button size="sm" variant="outline" className="ml-auto" disabled={unread === 0} loading={markAll.isPending} onClick={() => markAll.mutate()}><CheckCheck className="size-3.5" />{t('monitoring.markAllRead')}</Button>
      </div>
      {q.data.items.length === 0 ? <Empty icon={<Bell className="size-6" />} title={unreadOnly ? t('monitoring.allRead') : t('monitoring.alertsEmpty')} text={unreadOnly ? undefined : t('monitoring.alertsEmptyText')} /> : (
        <>
          <ul className="overflow-hidden rounded-lg border border-line bg-bg-2">
            {q.data.items.map((a) => (
              <li key={a.id} className="flex flex-wrap items-center gap-x-5 gap-y-2 border-t border-line px-4 py-3.5 first:border-t-0">
                <span aria-label={a.isRead ? t('monitoring.readState') : t('monitoring.unreadCount', { n: 1 })} className={cn('size-2.5 shrink-0 rounded-full', a.isRead ? 'border border-extra' : 'bg-alert')} />
                <div className="min-w-0 flex-1"><div className={cn('font-medium', a.isRead && 'text-fg-2')}>{t('monitoring.alertLoss', { ha: fmtHa(a.lossHa) })}</div><div className="truncate text-xs text-fg-3">{areaOf(a.monitorId)} · {fmtDay(a.createdAt)}</div></div>
                <div className="flex gap-2">
                  <Button size="sm" variant="outline" onClick={() => onOpenResult(a.jobId)}><Eye className="size-3.5" />{t('monitoring.viewResult')}</Button>
                  {!a.isRead && <Button size="sm" variant="ghost" loading={mark.isPending && mark.variables === a.id} onClick={() => mark.mutate(a.id)}>{t('monitoring.markRead')}</Button>}
                </div>
              </li>
            ))}
          </ul>
          <div className="mt-3 flex items-center justify-between text-sm text-fg-3">
            <span>{t('monitoring.showing', { shown: q.data.items.length, total: q.data.total })}</span>
            {q.data.total > q.data.items.length && <Button size="sm" variant="outline" onClick={() => setLimit((l) => l + 20)}>{t('monitoring.loadMore')}</Button>}
          </div>
        </>
      )}
    </div>
  );
}

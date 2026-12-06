import type { ReactNode } from 'react';
import { AlertTriangle, Loader2 } from 'lucide-react';
import { cn } from '@/shared/lib/cn';
import { BackendError } from '@/shared/api/backend';
import { Button } from '@/shared/ui/Button';
import { fmtDateShort } from '@/shared/lib/format';
import { hasKey, intlLocale, useT } from '@/shared/i18n';
import type { JobState } from '@/entities/loss/model';

export const Card = ({ className, children }: { className?: string; children: ReactNode }) => (
  <div className={cn('rounded-lg border border-line bg-bg-2 p-5', className)}>{children}</div>
);

export function Stat({ label, value, unit, tone }: { label: string; value: ReactNode; unit?: string; tone?: 'alert' }) {
  return (
    <div>
      <div className="font-pixel text-[13px] font-bold tracking-[0.1em] text-fg-3 uppercase">{label}</div>
      <div className={cn('mt-1 text-3xl leading-none font-semibold tracking-[-0.02em] tabular-nums', tone === 'alert' && 'text-alert')}>
        {value}{unit && <span className="ml-1.5 text-sm font-medium text-fg-3">{unit}</span>}
      </div>
    </div>
  );
}

const pill: Record<JobState, string> = {
  queued: 'border-extra text-fg-2',
  running: 'border-accent text-accent',
  done: 'border-ok/60 text-ok',
  failed: 'border-alert/60 text-alert',
  cancelled: 'border-line-2 text-fg-3',
};
export function StatusPill({ status }: { status: JobState }) {
  const { t } = useT();
  const label = { queued: 'stQueued', running: 'stRunning', done: 'stDone', failed: 'stFailed', cancelled: 'stCancelled' }[status];
  return (
    <span className={cn('inline-flex items-center gap-1.5 rounded-sm border px-1.5 py-0.5 font-pixel text-[13px] font-bold tracking-[0.06em] uppercase whitespace-nowrap', pill[status])}>
      {status === 'running' && <span aria-hidden className="size-1.5 animate-pulse rounded-full bg-accent" />}
      {t(`monitoring.${label}`)}
    </span>
  );
}

export function ProgressBar({ value, label }: { value: number; label: string }) {
  return (
    <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={value} className="h-1.5 overflow-hidden rounded-full bg-bg">
      <div className="h-full rounded-full bg-accent transition-[width] duration-500 ease-out" style={{ width: `${value}%` }} />
    </div>
  );
}

export function Empty({ title, text, action, icon }: { title: string; text?: string; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="grid place-items-center rounded-lg border border-dashed border-line-2 px-6 py-14 text-center">
      <div className="max-w-sm">
        {icon && <div className="mx-auto mb-4 grid size-12 place-items-center rounded-full bg-bg-2 text-accent">{icon}</div>}
        <h2 className="text-base font-semibold">{title}</h2>
        {text && <p className="mt-1.5 text-sm text-fg-2">{text}</p>}
        {action && <div className="mt-5">{action}</div>}
      </div>
    </div>
  );
}

/** Текст ошибки: известные коды бэкенда переводятся, остальное показываем как пришло. */
export function useErrText() {
  const { t } = useT();
  return (e: unknown): string => {
    if (e instanceof BackendError) {
      if (e.code === 'network') return t('monitoring.errNetwork');
      if (e.code === 'unauthorized') return t('monitoring.errUnauthorized');
      const key = `monitoring.e_${e.code}`;
      return hasKey(key) ? t(key) : e.message;
    }
    return e instanceof Error ? e.message : String(e);
  };
}

export function ErrorBox({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useT();
  const text = useErrText();
  return (
    <div role="alert" className="flex items-start gap-3 rounded-lg border border-alert/50 bg-bg-2 p-4">
      <AlertTriangle aria-hidden className="mt-0.5 size-5 shrink-0 text-alert" />
      <div className="min-w-0 flex-1"><p className="font-medium">{t('monitoring.loadFailed')}</p><p className="mt-0.5 text-sm text-fg-2">{text(error)}</p></div>
      {onRetry && <Button size="sm" variant="outline" onClick={onRetry}>{t('monitoring.retry')}</Button>}
    </div>
  );
}

export const Spinner = ({ label }: { label: string }) => <div className="grid place-items-center py-16"><Loader2 aria-label={label} className="size-6 animate-spin text-accent" /></div>;

export const fmtHa = (v: number) => new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: 1 }).format(v);
export const fmtDay = (iso: string) => fmtDateShort(iso.slice(0, 10));
export const fmtRange = (r: string) => r.split('/').map(fmtDateShort).join(' – ');

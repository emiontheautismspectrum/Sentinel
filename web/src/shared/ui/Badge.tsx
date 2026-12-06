import type { ReactNode } from 'react';
import { cn } from '@/shared/lib/cn';

/** Метка статуса. «demo» — честная пометка тестовых данных, она всегда читается как текст. */
export function Badge({ tone = 'neutral', className, children }: { tone?: 'demo' | 'neutral' | 'alert'; className?: string; children: ReactNode }) {
  return (
    <span className={cn('inline-flex items-center gap-1.5 rounded-sm border px-1.5 py-0.5 font-pixel text-[13px] font-bold tracking-[0.06em] uppercase whitespace-nowrap',
      tone === 'demo' && 'border-sand/50 text-sand', tone === 'alert' && 'border-alert/60 text-alert', tone === 'neutral' && 'border-line-2 text-fg-2', className)}>
      {children}
    </span>
  );
}

import type { ReactNode } from 'react';
import { cn } from '@/shared/lib/cn';

/** Рамка в стиле экрана управления полётом: угловые скобки и подпись. */
export function HudFrame({ label, meta, children, className }: { label: string; meta?: string; children: ReactNode; className?: string }) {
  const c = 'absolute size-3 border-accent';
  return (
    <div className={cn('relative p-3.5 sm:p-4', className)}>
      <span aria-hidden className={cn(c, 'top-0 left-0 border-t border-l')} />
      <span aria-hidden className={cn(c, 'top-0 right-0 border-t border-r')} />
      <span aria-hidden className={cn(c, 'bottom-0 left-0 border-b border-l')} />
      <span aria-hidden className={cn(c, 'right-0 bottom-0 border-r border-b')} />
      <div className="mb-3 flex items-center justify-between gap-3 text-[11px] font-medium tracking-[0.14em] text-fg-2 uppercase">
        <span>{label}</span>
        {meta && <span className="text-fg-3">{meta}</span>}
      </div>
      {children}
    </div>
  );
}

/** Маркер раздела: столько точек, каким по счёту идёт раздел. Точки «выскакивают» по очереди, когда маркер попадает в окно. */
export function DotMarker({ n, play = false, className }: { n: number; play?: boolean; className?: string }) {
  return (
    <span aria-hidden data-dots={play ? undefined : ''} className={cn('dots', play && 'is-in', className)}>
      {Array.from({ length: n }, (_, i) => <i key={i} style={{ '--i': i } as React.CSSProperties} />)}
    </span>
  );
}

/** Подзаголовок секции: точки по номеру раздела и название точечным шрифтом. */
export function Eyebrow({ n, children, className }: { n: string; children: ReactNode; className?: string }) {
  return (
    <div className={cn('mb-5 flex items-center gap-3.5 font-pixel text-base font-extrabold tracking-[0.12em] text-accent uppercase', className)}>
      <DotMarker n={Math.max(1, parseInt(n, 10) || 1)} />
      <span>{children}</span>
    </div>
  );
}

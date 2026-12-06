import * as T from '@radix-ui/react-tooltip';
import type { ReactNode } from 'react';

export const TooltipProvider = ({ children }: { children: ReactNode }) => <T.Provider delayDuration={300} skipDelayDuration={400}>{children}</T.Provider>;

export function Tooltip({ label, children, side = 'bottom' }: { label: ReactNode; children: ReactNode; side?: 'top' | 'bottom' | 'left' | 'right' }) {
  return (
    <T.Root>
      <T.Trigger asChild>{children}</T.Trigger>
      <T.Portal>
        <T.Content side={side} sideOffset={6} className="z-50 max-w-60 rounded-md bg-ink px-2.5 py-1.5 text-xs font-medium text-bg-0 shadow-float">
          {label}
        </T.Content>
      </T.Portal>
    </T.Root>
  );
}

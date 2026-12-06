import { Check } from 'lucide-react';
import { useT } from '@/shared/i18n';
import { Button, ButtonLink } from '@/shared/ui/Button';
import { cn } from '@/shared/lib/cn';

/** Plan catalogue (USD per month). No payment is connected: the cards describe the tiers only. */
const plans = [
  { id: 'ground', tier: 'free', price: 0, features: ['g1'], featured: false },
  { id: 'horizon', tier: 'plus', price: 49, features: ['h1', 'h2', 'h3'], featured: true },
  { id: 'summit', tier: 'pro', price: 99, features: ['s1', 's2', 's3'], featured: false },
] as const;

export function PlanCards() {
  const { t } = useT();
  return (
    <ul className="grid gap-5 md:grid-cols-3">
      {plans.map((p) => (
        <li key={p.id} className={cn('flex flex-col rounded-lg border bg-bg-2 p-6 text-text', p.featured ? 'border-accent' : 'border-line')}>
          <p className="font-pixel text-[13px] tracking-[0.12em] text-fg-3 uppercase">{t(`billing.tier_${p.tier}`)}</p>
          <h3 className="mt-1 text-2xl font-semibold">{t(`billing.${p.id}`)}</h3>
          <p className="mt-4 flex items-baseline gap-1.5"><span className="text-4xl font-semibold tabular-nums">${p.price}</span><span className="text-sm text-fg-3">{t('billing.perMonth')}</span></p>
          <p className="mt-3 text-sm leading-relaxed text-fg-2">{t(`billing.${p.id}Lead`)}</p>
          <ul className="mt-5 flex-1 space-y-2.5 text-sm">
            {p.features.map((f) => (
              <li key={f} className="flex items-start gap-2.5"><Check aria-hidden className="mt-0.5 size-4 shrink-0 text-accent" />{t(`billing.${f}`)}</li>
            ))}
          </ul>
          {p.id === 'ground'
            ? <ButtonLink to="/monitoring?tab=districts" variant="outline" className="mt-6 w-full">{t('billing.startFree')}</ButtonLink>
            : <Button variant={p.featured ? 'solid' : 'outline'} className="mt-6 w-full" disabled>{t('billing.soon')}</Button>}
        </li>
      ))}
    </ul>
  );
}

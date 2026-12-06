import { useT } from '@/shared/i18n';
import { usePageTitle } from '@/shared/hooks/usePageTitle';
import { Header } from '@/widgets/header/Header';
import { PlanCards } from './PlanCards';

export default function BillingPage() {
  const { t } = useT();
  usePageTitle(t('billing.title'));
  return (
    <div className="min-h-dvh">
      <Header />
      <main id="main" className="mx-auto max-w-6xl px-5 py-10 pb-20 md:px-8">
        <h1 className="text-4xl font-medium tracking-tight">{t('billing.title')}</h1>
        <p className="mt-3 max-w-2xl text-lg leading-relaxed text-fg-2">{t('billing.lead')}</p>
        <div className="mt-10"><PlanCards /></div>
        <p className="mt-6 text-xs text-fg-3">{t('billing.note')}</p>
      </main>
    </div>
  );
}

import { useT } from '@/shared/i18n';
import { usePageTitle } from '@/shared/hooks/usePageTitle';
import { ButtonLink } from '@/shared/ui/Button';
import { Header } from '@/widgets/header/Header';

export default function NotFoundPage() {
  const { t } = useT();
  usePageTitle(t('common.notFoundTitle'));
  return (
    <div className="min-h-dvh"><Header demo={false} />
      <main id="main" className="mx-auto max-w-md p-16 text-center">
        <h1 className="text-4xl font-medium">{t('common.notFoundTitle')}</h1>
        <p className="mt-2 text-fg-2">{t('common.notFoundText')}</p>
        <ButtonLink to="/workspace" className="mt-6">{t('common.openWorkspace')}</ButtonLink>
      </main>
    </div>
  );
}

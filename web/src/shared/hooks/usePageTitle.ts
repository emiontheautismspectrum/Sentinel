import { useEffect } from 'react';
import { useT } from '@/shared/i18n';

/** Заголовок вкладки для каждой страницы: нужен для навигации, закладок и скринридеров. */
export function usePageTitle(title?: string) {
  const { t, locale } = useT();
  useEffect(() => {
    document.title = title ? t('common.pageTitle', { title }) : t('common.appTitle');
  }, [title, locale]); // eslint-disable-line react-hooks/exhaustive-deps
}

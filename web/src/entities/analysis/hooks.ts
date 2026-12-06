import { useQuery } from '@tanstack/react-query';
import { fetchAnalysis } from './api';
import { useLocale } from '@/shared/i18n';

/** pair === null — анализ ещё не запускали, запрос не выполняется. */
export const useAnalysis = (pair: { from: string; to: string } | null) => {
  const locale = useLocale((s) => s.locale);
  return useQuery({
    queryKey: ['analysis', pair?.from, pair?.to, locale],
    queryFn: () => fetchAnalysis(pair!.from, pair!.to),
    enabled: !!pair,
    staleTime: 5 * 60_000,
    retry: (count, err) => count < 1 && (err as { code?: string }).code !== 'PAIR_UNAVAILABLE',
  });
};

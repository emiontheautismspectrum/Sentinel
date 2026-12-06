import { useQuery } from '@tanstack/react-query';
import { fetchPlots } from './api';
import { useLocale } from '@/shared/i18n';

export const usePlots = () => {
  const locale = useLocale((s) => s.locale);
  return useQuery({ queryKey: ['plots', locale], queryFn: fetchPlots, staleTime: Infinity });
};

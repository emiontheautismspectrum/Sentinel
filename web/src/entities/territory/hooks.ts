import { useQuery } from '@tanstack/react-query';
import { fetchDates, fetchTerritory } from './api';
import { useLocale } from '@/shared/i18n';

export const useTerritory = () => {
  const locale = useLocale((s) => s.locale);
  return useQuery({ queryKey: ['territory', locale], queryFn: fetchTerritory, staleTime: Infinity });
};
export const useDates = () => useQuery({ queryKey: ['dates'], queryFn: fetchDates, staleTime: Infinity });

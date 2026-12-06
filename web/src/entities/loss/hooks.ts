import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import * as api from './api';
import type { JobState } from './model';

const K = ['backend'] as const;
const done = (s?: JobState) => s === 'done' || s === 'failed' || s === 'cancelled';

export const useHealth = () => useQuery({ queryKey: [...K, 'health'], queryFn: api.fetchHealth, refetchInterval: 30_000, retry: false });

/* области интереса */
export const useAois = (p: api.PageParams = {}) => useQuery({ queryKey: [...K, 'aois', p], queryFn: () => api.fetchAois(p) });
export const useAoi = (id: string | null) => useQuery({ queryKey: [...K, 'aoi', id], queryFn: () => api.fetchAoi(id!), enabled: !!id });
export const useLatestAnalysis = (aoiId: string | null) => useQuery({ queryKey: [...K, 'latest', aoiId], queryFn: () => api.fetchLatestAnalysis(aoiId!), enabled: !!aoiId, retry: false });
export const useTimeseries = (aoiId: string | null) => useQuery({ queryKey: [...K, 'ndvi', aoiId], queryFn: () => api.fetchTimeseries(aoiId!), enabled: !!aoiId });

function useInvalidating<V, R>(fn: (v: V) => Promise<R>, keys: string[]) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => Promise.all(keys.map((k) => qc.invalidateQueries({ queryKey: [...K, k] }))) });
}
export const useCreateAoi = () => useInvalidating(api.createAoi, ['aois']);
export const useRenameAoi = () => useInvalidating((v: { id: string; name: string }) => api.renameAoi(v.id, v.name), ['aois', 'aoi']);
export const useDeleteAoi = () => useInvalidating(api.deleteAoi, ['aois', 'aoi', 'monitors', 'analyses']);

/* анализ потерь леса */
export const useStartAnalysis = () => useInvalidating(api.startAnalysis, ['analyses']);
export const useCancelAnalysis = () => useInvalidating(api.cancelAnalysis, ['job', 'analyses']);
export const useAnalyses = (p: api.PageParams & { aoiId?: string; status?: JobState } = {}, poll = false) =>
  useQuery({ queryKey: [...K, 'analyses', p], queryFn: () => api.fetchAnalyses(p), refetchInterval: poll ? 8000 : false });

/** Реальный анализ идёт 10–25 минут: опрашиваем статус задачи (с этапом и процентом), пока она не завершится. */
export const useJob = (jobId: string | null, intervalMs = 5000) =>
  useQuery({
    queryKey: [...K, 'job', jobId],
    queryFn: () => api.fetchJob(jobId!),
    enabled: !!jobId,
    refetchInterval: (q) => (done(q.state.data?.status) ? false : intervalMs),
  });
export const useAnalysisResult = (jobId: string | null, ready: boolean) =>
  useQuery({ queryKey: [...K, 'result', jobId], queryFn: () => api.fetchAnalysisResult(jobId!), enabled: !!jobId && ready, staleTime: Infinity });

/* мониторинг и тревоги */
export const useMonitors = (p: api.PageParams = {}) => useQuery({ queryKey: [...K, 'monitors', p], queryFn: () => api.fetchMonitors(p) });
export const useCreateMonitor = () => useInvalidating(api.createMonitor, ['monitors']);
export const useUpdateMonitor = () => useInvalidating((v: { id: string; active?: boolean; intervalDays?: number; thresholdHa?: number }) => api.updateMonitor(v.id, v), ['monitors']);
export const useDeleteMonitor = () => useInvalidating(api.deleteMonitor, ['monitors', 'alerts']);
export const useAlerts = (p: api.PageParams & { isRead?: boolean } = {}) => useQuery({ queryKey: [...K, 'alerts', p], queryFn: () => api.fetchAlerts(p), retry: false, staleTime: 15_000 });
export const useMarkAlertRead = () => useInvalidating(api.markAlertRead, ['alerts']);
export const useMarkAllAlertsRead = () => useInvalidating(api.markAllAlertsRead, ['alerts']);

/* районы */
export const useDistricts = () => useQuery({ queryKey: [...K, 'districts'], queryFn: api.fetchDistricts });
export const useDistrictResult = (name: string | null) => useQuery({ queryKey: [...K, 'district', name], queryFn: () => api.fetchDistrictResult(name!), enabled: !!name });

export const useDistrictLoss = (name: string | null, f: api.DistrictLossFilter) =>
  useQuery({ queryKey: [...K, 'district-loss', name, f], queryFn: () => api.fetchDistrictLoss(name!, f), enabled: !!name, staleTime: 5 * 60_000 });

/** Участки по приоритету (идёт долго при первом запросе: воркер считает снимки). */
export const usePlots = (aoiId?: string) => useQuery({ queryKey: [...K, 'plots', aoiId ?? 'last'], queryFn: ({ signal }) => api.pollPlots(aoiId, { signal }), staleTime: 5 * 60_000, retry: false });

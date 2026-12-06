import { ApiError } from '@/shared/api/http';
import { fetchDatesApi, fetchTerritoryApi, pollNdviAnalysis } from '@/entities/loss/api';
import { toApiError, toLiveAnalysisDto, toLiveDates, toLiveTerritory } from './convert';
import { toAnalysis } from '@/entities/analysis/adapter';

/** Область, с которой работает экран: последняя созданная (так выбирает сам бэкенд, если aoi_id не указан). */
let aoiId: string | null = null;
const wrap = async <T,>(fn: () => Promise<T>): Promise<T> => { try { return await fn(); } catch (e) { throw toApiError(e); } };

export const liveTerritory = () => wrap(async () => {
  const d = await fetchTerritoryApi();
  aoiId = d.id;
  return toLiveTerritory(d);
});

export const liveDates = () => wrap(async () => toLiveDates(await fetchDatesApi(aoiId ?? undefined)));

export const liveAnalysis = (from: string, to: string) => wrap(async () => {
  if (!aoiId) aoiId = (await fetchTerritoryApi()).id;
  const d = await pollNdviAnalysis(aoiId, from, to);
  if (d.status === 'failed') throw new ApiError(d.error ?? 'Analysis failed', 'ANALYSIS_FAILED', 200);
  return toAnalysis(toLiveAnalysisDto(d));
});

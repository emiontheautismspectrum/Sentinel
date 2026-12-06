import type { Polygon } from 'geojson';
import type { z } from 'zod';
import type { DatesApiDto, ImagerySourceDto, NdviAnalysisDto, TerritoryApiDto } from '@/entities/loss/dto';
import type { AvailableDates, BBox, DataSource, Territory } from '@/entities/territory/model';
import type { AnalysisDtoT } from '@/entities/analysis/dto';
import { ApiError } from '@/shared/api/http';
import { BackendError } from '@/shared/api/backend';
import { t } from '@/shared/i18n';

/** Ответы UzSpace API → модели, на которых построены экраны. Экраны не знают, откуда пришли данные. */

const toSource = (s: z.infer<typeof ImagerySourceDto>): DataSource => ({ name: s.name, type: s.type, coverage: s.coverage, limitations: s.limitations });
const asBox = (b: number[]): BBox => [b[0], b[1], b[2], b[3]];

export function toLiveTerritory(d: z.infer<typeof TerritoryApiDto>): Territory {
  const polygon = d.boundary as unknown as Polygon;
  return {
    id: d.id, name: d.name, isDemo: false, bbox: asBox(d.bbox),
    boundary: { type: 'FeatureCollection', features: [{ type: 'Feature', properties: { name: d.name }, geometry: polygon }] },
    source: toSource(d.source),
  };
}

export function toLiveDates(d: z.infer<typeof DatesApiDto>): AvailableDates {
  const dates = [...d.scenes].sort((a, b) => a.date.localeCompare(b.date)).map((s) => ({ date: s.date, image: s.preview, data: s.ndvi_map }));
  if (dates.length < 2) throw new ApiError(t('common.errNoScenes'), 'NO_SCENES', 409);
  const pairs = d.pairs.map((p) => ({ from: p.before, to: p.after }));
  const rec = d.recommended ? { from: d.recommended.before, to: d.recommended.after } : (pairs[pairs.length - 1] ?? { from: dates[0].date, to: dates[dates.length - 1].date });
  return { dates, pairs, recommended: rec };
}

/** Берём самые заметные зоны спада: первая из них — «участок, который проверить первым». */
const MAX_ZONES = 5;

export function toLiveAnalysisDto(d: z.infer<typeof NdviAnalysisDto>): AnalysisDtoT {
  const decline = new Map((d.series.decline_zones ?? []).map((p) => [p.date, p.ndvi]));
  const zones = d.zones.features
    .filter((f) => f.properties.kind === 'decline')
    .sort((a, b) => a.properties.mean_dndvi - b.properties.mean_dndvi)
    .slice(0, MAX_ZONES)
    .map((f, i) => ({ id: `zone-${i + 1}`, label: t('workspace.zoneN', { n: i + 1 }), ndvi_delta: f.properties.mean_dndvi, geometry: f.geometry as unknown as AnalysisDtoT['zones'][number]['geometry'] }));
  return {
    id: d.task_id, is_demo: false,
    pair: { from: d.date_before, to: d.date_after },
    summary: { ndvi_before: d.ndvi.before, ndvi_after: d.ndvi.after },
    series: d.series.territory.map((p) => ({ date: p.date, territory: p.ndvi, zone: decline.get(p.date) ?? p.ndvi })),
    zones,
    assets: { before: d.images.before, after: d.images.after, change: d.images.change ?? d.images.after },
    bbox: asBox(d.bbox),
    source: toSource(d.source),
  };
}

/** Любая ошибка бэкенда → ApiError, который уже умеют показывать экраны (включая PAIR_UNAVAILABLE со списком пар). */
export function toApiError(e: unknown): ApiError {
  if (e instanceof ApiError) return e;
  if (e instanceof BackendError) {
    if (e.code === 'network') return new ApiError(t('common.errNetwork'), 'NETWORK');
    if (e.code === 'PAIR_UNAVAILABLE') {
      const pairs = (e.details?.available_pairs as { before: string; after: string }[] | undefined) ?? [];
      return new ApiError(e.message, 'PAIR_UNAVAILABLE', e.status, { availablePairs: pairs.map((p) => ({ from: p.before, to: p.after })) });
    }
    if (e.code === 'bad_format') return new ApiError(t('common.errFormat'), 'BAD_FORMAT', e.status);
    if (e.code === 'unauthorized') return new ApiError(t('common.errUnauthorized'), 'UNAUTHORIZED', 401);
    return new ApiError(e.message, e.code.toUpperCase(), e.status, e.details);
  }
  return new ApiError(e instanceof Error ? e.message : String(e), 'UNKNOWN');
}

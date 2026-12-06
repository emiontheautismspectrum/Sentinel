import { z } from 'zod';

/** Схемы по openapi.yaml. Полигоны: GeoJSON EPSG:4326 (lon, lat). */
export const PolygonDto = z.object({ type: z.literal('Polygon'), coordinates: z.array(z.array(z.array(z.number()).min(2))) });
export const PeriodDto = z.string().regex(/^\d{4}-\d{2}-\d{2}\/\d{4}-\d{2}-\d{2}$/);
export const JobState = z.enum(['queued', 'running', 'done', 'failed', 'cancelled']);

export const HealthDto = z.object({ postgres: z.enum(['ok', 'down']).optional(), redis: z.enum(['ok', 'down']).optional() });
export const IdDto = z.object({ id: z.string() });
export const JobIdDto = z.object({ job_id: z.string() });
export const AoiDto = z.object({ id: z.string(), name: z.string(), geometry: PolygonDto, created_at: z.string() });
export const NdviPointDto = z.object({ date: z.string(), ndvi: z.number() });
export const JobStatusDto = z.object({
  status: JobState, stage: z.string().nullable().optional(), progress: z.number(),
  error: z.string().optional(), created_at: z.string(), finished_at: z.string().optional(),
});
export const JobSummaryDto = z.object({
  job_id: z.string(), aoi_id: z.string(), status: JobState, stage: z.string().nullable().optional(), progress: z.number().optional(),
  error: z.string().optional(), source: z.enum(['copernicus', 'local']).optional(), period_before: z.string(), period_after: z.string(),
  loss_area_ha: z.number().nullable().optional(), model_version: z.string().nullable().optional(), monitor_id: z.string().nullable().optional(),
  created_at: z.string(), finished_at: z.string().nullable().optional(),
});
export const CancelDto = z.object({ job_id: z.string(), status: z.enum(['running', 'cancelled']), cancel_requested: z.boolean().optional() });

const LossFeatureDto = z.object({
  type: z.literal('Feature'),
  geometry: z.record(z.string(), z.unknown()),
  properties: z.object({
    area_ha: z.number(),
    cause: z.enum(['fire', 'logging', 'degradation']).nullable().optional(),
    cause_confidence: z.enum(['high', 'medium', 'low']).nullable().optional(),
    cause_evidence: z.string().nullable().optional(),
    became: z.string().nullable().optional(),
    confidence: z.number().nullable().optional(),
  }),
});
export const AnalysisResultDto = z.object({
  job_id: z.string(),
  aoi_id: z.string(),
  period_before: PeriodDto,
  period_after: PeriodDto,
  stats: z.object({ forest_area_ha: z.number(), loss_area_ha: z.number(), loss_percent: z.number() }),
  polygons: z.object({ type: z.literal('FeatureCollection'), features: z.array(LossFeatureDto) }),
  layers: z.object({
    before_rgb: z.string(), after_rgb: z.string(), loss_mask: z.string(),
    bounds: z.tuple([z.tuple([z.number(), z.number()]), z.tuple([z.number(), z.number()])]),
  }),
  model: z.object({ version: z.string() }),
  warnings: z.array(z.string()).optional(),
});
export const MonitorDto = z.object({
  id: z.string(), aoi_id: z.string(), interval_days: z.number(), alert_threshold_ha: z.number(), active: z.boolean(),
  last_run_at: z.string().nullable().optional(),
  last_job: z.object({ job_id: z.string(), status: JobState, loss_area_ha: z.number().nullable().optional(), finished_at: z.string().nullable().optional() }).nullable().optional(),
});
export const AlertDto = z.object({ id: z.number(), monitor_id: z.string(), job_id: z.string(), loss_area_ha: z.number(), is_read: z.boolean(), created_at: z.string() });

export type AnalysisResultDtoT = z.infer<typeof AnalysisResultDto>;

export const ImagerySourceDto = z.object({
  name: z.string(), type: z.string(), provider: z.string().optional(), resolution_m: z.number().optional(), revisit_days: z.number().optional(),
  coverage: z.string(), limitations: z.array(z.string()),
});
const Bbox = z.array(z.number()).length(4);
const Bounds = z.array(z.array(z.number())).length(2);
export const TerritoryApiDto = z.object({
  id: z.string(), name: z.string(), area_km2: z.number().optional(), bbox: Bbox, boundary: PolygonDto, source: ImagerySourceDto,
  scenes: z.object({ count: z.number(), first: z.string().nullable().optional(), last: z.string().nullable().optional() }).optional(),
});
export const DatePairDto = z.object({ before: z.string(), after: z.string(), days: z.number().optional() });
export const DatesApiDto = z.object({
  aoi_id: z.string(), bounds: Bounds.nullable().optional(),
  scenes: z.array(z.object({ date: z.string(), cloud_pct: z.number().optional(), ndvi_mean: z.number().nullable().optional(), preview: z.string(), ndvi_map: z.string() })),
  rules: z.object({ min_gap_days: z.number(), max_cloud_pct: z.number() }).optional(),
  pairs: z.array(DatePairDto), recommended: DatePairDto.nullable().optional(),
});
export const TaskAcceptedDto = z.object({ task_id: z.string(), status: z.enum(['queued', 'running']).optional() });
export const NdviPointsDto = z.array(NdviPointDto);
export const NdviAnalysisDto = z.object({
  task_id: z.string(), aoi_id: z.string(), status: z.enum(['done', 'failed']), error: z.string().optional(),
  date_before: z.string(), date_after: z.string(), bbox: Bbox, bounds: Bounds.optional(),
  ndvi: z.object({ before: z.number(), after: z.number(), mean_change: z.number() }),
  images: z.object({ before: z.string(), after: z.string(), change: z.string().optional(), ndvi_before: z.string().optional(), ndvi_after: z.string().optional() }),
  zones: z.object({
    type: z.literal('FeatureCollection'),
    features: z.array(z.object({
      type: z.literal('Feature'), geometry: PolygonDto,
      properties: z.object({ id: z.union([z.string(), z.number()]).optional(), kind: z.enum(['decline', 'growth']), area_ha: z.number().optional(), mean_dndvi: z.number(), ndvi_before: z.number().optional(), ndvi_after: z.number().optional() }),
    })),
  }),
  series: z.object({ territory: NdviPointsDto, decline_zones: NdviPointsDto.optional() }),
  source: ImagerySourceDto,
});
export const PairUnavailableDto = z.object({ available_pairs: z.array(DatePairDto).optional() });
export const DistrictSummaryDto = z.object({
  name: z.string(), area_km2: z.number().nullable().optional(), period_before: z.string(), period_after: z.string(),
  stats: z.record(z.string(), z.unknown()).optional(), by_cause: z.array(z.record(z.string(), z.unknown())).optional(), periods: z.number().optional(),
});
export const UpdatedDto = z.object({ updated: z.number() });

const PlotGeometry = z.union([PolygonDto, z.object({ type: z.literal('MultiPolygon'), coordinates: z.array(z.array(z.array(z.array(z.number()).min(2)))) })]);
export const PlotsApiDto = z.object({
  task_id: z.string().optional(), aoi_id: z.string(), status: z.enum(['done', 'failed']), error: z.string().optional(),
  plots: z.object({
    type: z.literal('FeatureCollection'),
    features: z.array(z.object({
      type: z.literal('Feature'), geometry: PlotGeometry,
      properties: z.object({
        id: z.union([z.string(), z.number()]), kind: z.string(), worldcover_class: z.union([z.string(), z.number()]).optional(), area_ha: z.number(),
        ndvi: z.number().nullable().optional(), ndvi_date: z.string().nullable().optional(), trend_per_30d: z.number().nullable().optional(),
        dynamics: z.array(NdviPointDto).optional(), score: z.number().optional(), priority: z.enum(['high', 'medium', 'low']), priority_rank: z.number(),
      }),
    })),
    notes: z.unknown().optional(),
  }),
  source: ImagerySourceDto.optional(),
});

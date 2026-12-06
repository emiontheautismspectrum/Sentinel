import { z } from 'zod';
import { PolygonDto, SourceDto } from '@/entities/territory/dto';

export const PlotsDto = z.object({
  is_demo: z.boolean(),
  years: z.array(z.number()).min(1),
  dates: z.array(z.string()).min(2),
  weather: z.array(z.object({ year: z.number(), precip_index: z.number(), temp_anomaly: z.number() })),
  measures: z.record(z.string(), z.object({ label: z.string(), cost_per_ha: z.number() })),
  plots: z.array(z.object({
    id: z.string(), name: z.string(), area_ha: z.number().positive(), geometry: PolygonDto,
    history: z.array(z.object({ year: z.number(), values: z.array(z.number()) })),
    grazing: z.array(z.object({ year: z.number(), value: z.number() })),
    water_km: z.number(), contrast: z.number(),
    intervention: z.object({ date: z.string(), kind: z.string() }).nullable(),
  })),
  source: SourceDto,
});
export type PlotsDtoT = z.infer<typeof PlotsDto>;

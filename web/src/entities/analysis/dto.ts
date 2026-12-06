import { z } from 'zod';
import { BBoxDto, PolygonDto, SourceDto } from '@/entities/territory/dto';

export const AnalysisDto = z.object({
  id: z.string(),
  is_demo: z.boolean(),
  pair: z.object({ from: z.string(), to: z.string() }),
  summary: z.object({ ndvi_before: z.number(), ndvi_after: z.number() }),
  series: z.array(z.object({ date: z.string(), territory: z.number(), zone: z.number() })),
  zones: z.array(z.object({ id: z.string(), label: z.string(), ndvi_delta: z.number(), geometry: PolygonDto })),
  assets: z.object({ before: z.string(), after: z.string(), change: z.string() }),
  bbox: BBoxDto,
  source: SourceDto,
});
export type AnalysisDtoT = z.infer<typeof AnalysisDto>;

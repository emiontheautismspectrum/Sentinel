import { z } from 'zod';

const bbox = z.tuple([z.number(), z.number(), z.number(), z.number()]);
export const SourceDto = z.object({ name: z.string(), type: z.string(), coverage: z.string(), limitations: z.array(z.string()) });
const polygon = z.object({ type: z.literal('Polygon'), coordinates: z.array(z.array(z.tuple([z.number(), z.number()]).rest(z.number()))) });

export const TerritoryDto = z.object({
  id: z.string(),
  name: z.string(),
  is_demo: z.boolean(),
  bbox,
  boundary: z.object({ type: z.literal('FeatureCollection'), features: z.array(z.object({ type: z.literal('Feature'), properties: z.record(z.string(), z.unknown()).nullable(), geometry: polygon })) }),
  source: SourceDto,
});

export const DatesDto = z.object({
  dates: z.array(z.object({ date: z.string(), image: z.string(), data: z.string() })).min(2),
  pairs: z.array(z.object({ from: z.string(), to: z.string() })),
  recommended: z.object({ from: z.string(), to: z.string() }),
});
export { bbox as BBoxDto, polygon as PolygonDto };

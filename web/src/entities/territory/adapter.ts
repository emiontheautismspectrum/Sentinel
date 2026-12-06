import type { z } from 'zod';
import type { AvailableDates, Territory } from './model';
import type { DatesDto, TerritoryDto } from './dto';

export const toTerritory = (d: z.infer<typeof TerritoryDto>): Territory => ({
  id: d.id, name: d.name, isDemo: d.is_demo, bbox: d.bbox,
  boundary: d.boundary as Territory['boundary'], source: d.source,
});

export const toAvailableDates = (d: z.infer<typeof DatesDto>): AvailableDates => ({
  dates: [...d.dates].sort((a, b) => a.date.localeCompare(b.date)),
  pairs: d.pairs, recommended: d.recommended,
});

export const hasPair = (a: AvailableDates, from: string, to: string) => a.pairs.some((p) => p.from === from && p.to === to);

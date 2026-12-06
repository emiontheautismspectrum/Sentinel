import type { Polygon } from 'geojson';
import type { DataSource } from '@/entities/territory/model';

export interface PlotYear { year: number; values: number[] }
export interface Intervention { date: string; kind: string }

export interface Plot {
  id: string;
  name: string;
  areaHa: number;
  geometry: Polygon;
  /** Средний NDVI участка на даты сезона, по годам. */
  history: PlotYear[];
  grazing: { year: number; value: number }[];
  waterKm: number;
  /** Резкость границы изменения (последний сезон): рост снаружи минус изменение внутри. */
  contrast: number;
  intervention: Intervention | null;
}

export interface Weather { year: number; precipIndex: number; tempAnomaly: number }
export interface Measure { label: string; costPerHa: number }

export interface PlotsDataset {
  isDemo: boolean;
  years: number[];
  /** Даты сезона, ММ-ДД. */
  dates: string[];
  weather: Weather[];
  measures: Record<string, Measure>;
  plots: Plot[];
  source: DataSource;
}

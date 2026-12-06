import type { Polygon } from 'geojson';
import type { BBox, DataSource } from '@/entities/territory/model';

export interface Zone {
  id: string;
  label: string;
  /** ΔNDVI «после минус до» в зоне. */
  delta: number;
  center: [lng: number, lat: number];
  bbox: BBox;
  geometry: Polygon;
}

export interface Analysis {
  id: string;
  isDemo: boolean;
  from: string;
  to: string;
  metrics: { before: number; after: number; delta: number };
  zones: Zone[];
  /** Средний NDVI по всем датам набора: территория и зона. Показывает, как расходятся среднее и участок. */
  series: { date: string; territory: number; zone: number }[];
  explanation: string;
  images: { before: string; after: string; change: string };
  bbox: BBox;
  source: DataSource;
}

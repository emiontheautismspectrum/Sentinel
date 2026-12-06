import type { Feature, FeatureCollection, Polygon } from 'geojson';

export type BBox = [west: number, south: number, east: number, north: number];

export interface DataSource {
  name: string;
  type: string;
  coverage: string;
  limitations: string[];
}

export interface Territory {
  id: string;
  name: string;
  isDemo: boolean;
  bbox: BBox;
  boundary: FeatureCollection<Polygon>;
  source: DataSource;
}

export interface AvailableDates {
  dates: { date: string; image: string; data: string }[];
  pairs: { from: string; to: string }[];
  recommended: { from: string; to: string };
}

export type ZoneFeature = Feature<Polygon>;

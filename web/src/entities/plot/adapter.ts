import type { Polygon } from 'geojson';
import type { PlotsDataset } from './model';
import type { PlotsDtoT } from './dto';

export const toPlots = (d: PlotsDtoT): PlotsDataset => ({
  isDemo: d.is_demo, years: [...d.years].sort((a, b) => a - b), dates: d.dates,
  weather: d.weather.map((w) => ({ year: w.year, precipIndex: w.precip_index, tempAnomaly: w.temp_anomaly })),
  measures: Object.fromEntries(Object.entries(d.measures).map(([k, m]) => [k, { label: m.label, costPerHa: m.cost_per_ha }])),
  plots: d.plots.map((p) => ({
    id: p.id, name: p.name, areaHa: p.area_ha, geometry: p.geometry as Polygon,
    history: [...p.history].sort((a, b) => a.year - b.year), grazing: p.grazing,
    waterKm: p.water_km, contrast: p.contrast, intervention: p.intervention,
  })),
  source: d.source,
});

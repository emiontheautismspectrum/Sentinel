import { useEffect, useMemo, useRef, useState } from 'react';
import type { GeoJSONSource, ImageSource, Map as MlMap } from 'maplibre-gl';
import { Download, Map as MapIcon } from 'lucide-react';
import { z } from 'zod';
import { cn } from '@/shared/lib/cn';
import { useT } from '@/shared/i18n';
import { useDistrictLoss, useDistrictResult, useDistricts } from '@/entities/loss/hooks';
import type { LossCause } from '@/entities/loss/model';
import { causeColor } from './AnalysisResult';
import { BaseMap } from './BaseMap';
import { Card, Empty, ErrorBox, Spinner, Stat, fmtHa, fmtRange } from './ui';

type Layer = 'before' | 'after' | 'loss';
const causeKey: Record<string, string> = { fire: 'causeFire', logging: 'causeLogging', degradation: 'causeDegradation' };

/** Only what the screen needs from a result.json (schema 1.1); the rest of the document is ignored. */
const Bounds = z.tuple([z.tuple([z.number(), z.number()]), z.tuple([z.number(), z.number()])]);
const PeriodDoc = z.object({
  id: z.string(), kind: z.string(), year: z.number().nullable().optional(), period_before: z.string(), period_after: z.string(),
  stats: z.object({ forest_area_ha: z.number(), loss_area_ha: z.number(), loss_percent: z.number() }),
  layers: z.object({ before_rgb: z.string(), after_rgb: z.string(), loss_mask: z.string(), bounds: Bounds }),
});
export const ResultDoc = z.object({
  periods: z.array(PeriodDoc).min(1),
  area: z.object({ area_km2: z.number().nullable().optional() }).optional(),
  downloads: z.record(z.string(), z.string()).optional(),
  notes: z.array(z.string()).optional(),
});
export type Period = z.infer<typeof PeriodDoc>;

const coords = (b: Period['layers']['bounds']): [[number, number], [number, number], [number, number], [number, number]] =>
  [[b[0][1], b[1][0]], [b[1][1], b[1][0]], [b[1][1], b[0][0]], [b[0][1], b[0][0]]];

export interface Patch { id: string | number | null; geometry: GeoJSON.Geometry; areaHa: number; year: number | null; cause: LossCause; confidence: string | null; evidence: string | null; construction: boolean }
export const toPatch = (f: { geometry: GeoJSON.Geometry; properties: Record<string, unknown> }): Patch => {
  const p = f.properties, c = p.presumed_cause ?? p.cause;
  return {
    id: typeof p.id === 'string' || typeof p.id === 'number' ? p.id : null, geometry: f.geometry, areaHa: Number(p.area_ha ?? 0), year: typeof p.year === 'number' ? p.year : null,
    cause: c === 'fire' || c === 'logging' || c === 'degradation' ? c : null,
    confidence: typeof p.cause_confidence === 'string' ? p.cause_confidence : null,
    evidence: typeof p.cause_evidence === 'string' ? p.cause_evidence : null, construction: p.construction_signal === true,
  };
};

const geoCoords = (g: GeoJSON.Geometry): number[][] => {
  const out: number[][] = [];
  const walk = (c: unknown) => { if (Array.isArray(c) && typeof c[0] === 'number') out.push(c as number[]); else if (Array.isArray(c)) c.forEach(walk); };
  if ('coordinates' in g) walk(g.coordinates);
  return out;
};
const patchesData = (patches: Patch[]): GeoJSON.FeatureCollection => ({
  type: 'FeatureCollection',
  features: patches.map((p, i) => ({ type: 'Feature', properties: { i, color: causeColor(p.cause), construction: p.construction }, geometry: p.geometry })),
});
/** Bounding-box centres: at district zoom a 0.5 ha polygon is smaller than a pixel, so each patch also gets a visible marker */
const patchPoints = (patches: Patch[]): GeoJSON.FeatureCollection => ({
  type: 'FeatureCollection',
  features: patches.flatMap((p, i) => {
    const pts = geoCoords(p.geometry);
    if (!pts.length) return [];
    const xs = pts.map((c) => c[0]), ys = pts.map((c) => c[1]);
    return [{ type: 'Feature' as const, properties: { i, color: causeColor(p.cause) }, geometry: { type: 'Point' as const, coordinates: [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2] } }];
  }),
});

export function DistrictMap({ period, patches, layer, focus, selected, dataLoading }: { period: Period; patches: Patch[]; layer: Layer; focus: number | null; selected: number | null; dataLoading: boolean }) {
  const { t } = useT();
  const map = useRef<MlMap | null>(null);
  const [idle, setIdle] = useState(false);
  const [relief, setRelief] = useState(false);
  const [online, setOnline] = useState(() => navigator.onLine);
  useEffect(() => {
    const up = () => setOnline(true), down = () => { setOnline(false); setRelief(false); };
    window.addEventListener('online', up); window.addEventListener('offline', down);
    return () => { window.removeEventListener('online', up); window.removeEventListener('offline', down); };
  }, []);
  // 3D relief uses public elevation tiles, so it only exists while online and switches itself off on a tile error
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    if (relief) {
      if (!m.getSource('dem')) m.addSource('dem', { type: 'raster-dem', tiles: ['https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png'], encoding: 'terrarium', tileSize: 256, maxzoom: 14 });
      const fail = (e: unknown) => { if ((e as { sourceId?: string }).sourceId === 'dem') setRelief(false); };
      m.on('error', fail);
      m.setTerrain({ source: 'dem', exaggeration: 1.5 });
      m.easeTo({ pitch: 60, duration: 600 });
      return () => { m.off('error', fail); };
    }
    m.setTerrain(null);
    m.easeTo({ pitch: 0, duration: 400 });
  }, [relief]);
  const b = period.layers.bounds;
  const bounds: [number, number, number, number] = [b[0][1], b[0][0], b[1][1], b[1][0]];
  const urls = { before: period.layers.before_rgb, after: period.layers.after_rgb };
  const latest = useRef(patches);
  latest.current = patches;

  const apply = (m: MlMap, l: Layer) => {
    (m.getSource('rgb') as ImageSource | undefined)?.updateImage({ url: l === 'before' ? urls.before : urls.after, coordinates: coords(b) });
    m.setLayoutProperty('loss', 'visibility', l === 'loss' ? 'visible' : 'none');
  };
  const onReady = (m: MlMap) => {
    map.current = m;
    m.addSource('rgb', { type: 'image', url: urls.after, coordinates: coords(b) });
    m.addSource('loss', { type: 'image', url: period.layers.loss_mask, coordinates: coords(b) });
    m.addSource('patches', { type: 'geojson', data: patchesData(latest.current) });
    m.addSource('patch-points', { type: 'geojson', data: patchPoints(latest.current) });
    // linear resampling smooths the stair-stepped edges of the clipped RGB layer; polygons are the primary layer above it
    m.addLayer({ id: 'rgb', type: 'raster', source: 'rgb', paint: { 'raster-fade-duration': 0, 'raster-resampling': 'linear', 'raster-opacity': 0.8 } });
    m.addLayer({ id: 'loss', type: 'raster', source: 'loss', layout: { visibility: 'none' }, paint: { 'raster-opacity': 0.85, 'raster-fade-duration': 0, 'raster-resampling': 'linear' } });
    m.addLayer({ id: 'patch-dots', type: 'circle', source: 'patch-points', maxzoom: 13, paint: { 'circle-color': ['get', 'color'], 'circle-radius': ['interpolate', ['linear'], ['zoom'], 8, 4, 12, 7], 'circle-stroke-color': '#ffffff', 'circle-stroke-width': 1, 'circle-opacity': 0.95 } });
    m.addLayer({ id: 'patch-fill', type: 'fill', source: 'patches', paint: { 'fill-color': ['get', 'color'], 'fill-opacity': 0.45 } });
    m.addLayer({ id: 'patch-line', type: 'line', source: 'patches', paint: { 'line-color': ['get', 'color'], 'line-width': 2 } });
    // Construction/clearing signal is a flag independent of the cause: dashed light outline on top
    m.addLayer({ id: 'patch-construction', type: 'line', source: 'patches', filter: ['==', ['get', 'construction'], true], paint: { 'line-color': '#ffffff', 'line-width': 1, 'line-dasharray': [2, 2] } });
    m.fitBounds(bounds, { padding: 40, duration: 0 });
    apply(m, layer);
    m.once('idle', () => setIdle(true));
    return () => { map.current = null; };
  };
  // Polygons arrive after the map is built: update the source instead of rebuilding the map
  useEffect(() => {
    (map.current?.getSource('patches') as GeoJSONSource | undefined)?.setData(patchesData(patches));
    (map.current?.getSource('patch-points') as GeoJSONSource | undefined)?.setData(patchPoints(patches));
  }, [patches]);
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    apply(m, layer);
    const hot = selected ?? focus ?? -1;
    m.setPaintProperty('patch-fill', 'fill-opacity', ['case', ['==', ['get', 'i'], hot], 0.7, 0.45]);
    m.setPaintProperty('patch-line', 'line-width', ['case', ['==', ['get', 'i'], hot], 4, 2]);
  }, [layer, focus, selected]); // eslint-disable-line react-hooks/exhaustive-deps
  // Clicking a table row zooms to that patch
  useEffect(() => {
    const m = map.current, g = selected != null ? patches[selected]?.geometry : null;
    if (!m || !g) return;
    const pts = geoCoords(g);
    if (!pts.length) return;
    const xs = pts.map((c) => c[0]), ys = pts.map((c) => c[1]);
    m.fitBounds([Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)], { padding: 80, maxZoom: 15, duration: 600 });
  }, [selected]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <>
      <BaseMap className="size-full" bounds={bounds} ariaLabel={t('monitoring.resultMapAria')} onReady={onReady} />
      {online && idle && <button type="button" aria-pressed={relief} onClick={() => setRelief((v) => !v)} className={cn('absolute top-3 right-3 z-10 cursor-pointer rounded-md px-3 py-1.5 text-[13px] shadow-float transition-colors duration-150', relief ? 'bg-text text-bg' : 'bg-bg/90 text-fg-1 hover:bg-bg')}>3D</button>}
      {(!idle || dataLoading) && <div role="status" className="pointer-events-none absolute inset-0 grid place-items-center bg-bg/40 text-sm text-fg-2">{t('monitoring.distLoadingLayers')}</div>}
    </>
  );
}

function DistrictView({ name }: { name: string }) {
  const { t } = useT();
  const res = useDistrictResult(name);
  const parsed = useMemo(() => (res.data ? ResultDoc.safeParse(res.data) : null), [res.data]);
  const [periodId, setPeriodId] = useState<string | null>(null);
  const [layer, setLayer] = useState<Layer>('after');
  const [focus, setFocus] = useState<number | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [sort, setSort] = useState<'area' | 'year'>('area');
  const [causeFilter, setCauseFilter] = useState<'all' | 'fire' | 'logging' | 'degradation'>('all');
  const [showAll, setShowAll] = useState(false);
  const doc = parsed?.success ? parsed.data : null;
  const period = doc?.periods.find((p) => p.id === periodId) ?? doc?.periods.find((p) => p.kind === 'period') ?? doc?.periods[0] ?? null;
  const loss = useDistrictLoss(period ? name : null, { year: period?.kind === 'annual' && period.year ? period.year : undefined, limit: 500 });
  const patches = useMemo(() => (loss.data ? loss.data.features.map(toPatch) : []), [loss.data]);

  if (res.isPending) return <Spinner label={t('common.loading')} />;
  if (res.isError) return <ErrorBox error={res.error} onRetry={() => res.refetch()} />;
  if (!doc || !period) return <ErrorBox error={new Error(t('common.errFormat'))} />;
  const label = (p: Period) => (p.kind === 'annual' ? t('monitoring.distAnnual', { year: p.year ?? '' }) : t('monitoring.distLong', { from: p.period_before.slice(0, 4), to: p.period_after.slice(0, 4) }));
  const layers: [Layer, string][] = [['before', 'layerBefore'], ['after', 'layerAfter'], ['loss', 'layerLoss']];
  const downloads = Object.entries(doc.downloads ?? {});

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-3 text-sm">
        <label className="flex items-center gap-2">{t('monitoring.distPeriod')}
          <select value={period.id} onChange={(e) => { setPeriodId(e.target.value); setFocus(null); setSelected(null); }} className="h-9 rounded-md border border-line bg-bg px-2.5">
            {doc.periods.map((p) => <option key={p.id} value={p.id}>{label(p)}</option>)}
          </select>
        </label>
        {doc.area?.area_km2 != null && <span className="text-fg-3">{t('monitoring.distAreaKm2', { km2: fmtHa(doc.area.area_km2) })}</span>}
      </div>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="relative h-[24rem] overflow-hidden rounded-lg border border-line lg:h-[32rem]">
          {/* keyed: the map is rebuilt when the district or period changes, so image/polygon sources are replaced */}
          <DistrictMap key={`${name}:${period.id}`} period={period} patches={patches} layer={layer} focus={focus} selected={selected} dataLoading={loss.isPending} />
          <div role="group" aria-label={t('monitoring.layersAria')} className="absolute top-3 left-3 flex gap-0.5 rounded-lg bg-bg/90 p-0.5">
            {layers.map(([id, k]) => (
              <button key={id} type="button" aria-pressed={layer === id} onClick={() => setLayer(id)}
                className={cn('cursor-pointer rounded-md px-3 py-1.5 text-[13px] transition-colors duration-150', layer === id ? 'bg-text text-bg' : 'text-fg-2 hover:text-fg-1')}>{t(`monitoring.${k}`)}</button>
            ))}
          </div>
          <div className="pointer-events-none absolute right-3 bottom-3 flex flex-wrap gap-3 rounded-md bg-bg/90 px-3 py-1.5 text-xs text-fg-2">
            {(['fire', 'logging', 'degradation'] as const).map((c) => <span key={c} className="flex items-center gap-1.5"><i className="size-2 rounded-full" style={{ background: causeColor(c) }} />{t(`monitoring.${causeKey[c]}`)}</span>)}
            <span className="flex items-center gap-1.5"><i className="h-0 w-3 border-t border-dashed border-white" />{t('monitoring.distConstruction')}</span>
          </div>
        </div>

        <Card className="flex flex-col gap-5">
          <p className="text-xs text-fg-3">{fmtRange(period.period_before)} → {fmtRange(period.period_after)}</p>
          <div className="grid grid-cols-2 gap-5">
            <Stat label={t('monitoring.forestArea')} value={fmtHa(period.stats.forest_area_ha)} unit="ha" />
            <Stat label={t('monitoring.lossArea')} value={fmtHa(period.stats.loss_area_ha)} unit="ha" tone="alert" />
          </div>
          <Stat label={t('monitoring.lossPercent')} value={fmtHa(period.stats.loss_percent)} unit="%" />
          <p className="text-xs text-fg-3">{t('monitoring.distStatsNote')}</p>
          <p className="text-xs text-fg-3">{t('monitoring.causeNote')}</p>
          {downloads.length > 0 && (
            <div>
              <p className="mb-1.5 text-sm font-medium">{t('monitoring.distDownloads')}</p>
              <ul className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
                {downloads.map(([k, href]) => <li key={k}><a href={href} download className="inline-flex items-center gap-1 text-accent underline-offset-2 hover:underline"><Download className="size-3.5" />{k.replace(/_/g, ' ')}</a></li>)}
              </ul>
            </div>
          )}
        </Card>
      </div>

      {doc.notes && doc.notes.length > 0 && (
        <div className="mt-4 rounded-md border border-line p-3 text-sm"><p className="mb-1 font-medium">{t('monitoring.distNotes')}</p><ul className="list-disc space-y-1 pl-4 text-fg-2">{doc.notes.map((n) => <li key={n}>{n}</li>)}</ul></div>
      )}

      <h3 className="mt-8 mb-1 text-base font-semibold">{t('monitoring.patches')}</h3>
      {loss.isPending && <Spinner label={t('common.loading')} />}
      {loss.isError && <ErrorBox error={loss.error} onRetry={() => loss.refetch()} />}
      {loss.data && (
        <>
          <p className="mb-1 text-xs text-fg-3">{t('monitoring.distLossShown', { shown: patches.length, total: loss.data.total })}</p>
          {period.kind !== 'annual' && (
            <p className="mb-3 text-sm text-fg-2">
              {t('monitoring.distAllYears', { sum: fmtHa(patches.reduce((s, p) => s + p.areaHa, 0)), n: patches.length, pair: fmtHa(period.stats.loss_area_ha) })}
              {patches.length < loss.data.total && ` ${t('monitoring.distLargest', { n: patches.length, total: loss.data.total })}`}
            </p>
          )}
          {patches.length === 0 ? <p className="text-sm text-fg-2">{t('monitoring.patchesEmpty')}</p> : (() => {
            // rows keep their index in `patches`: the map highlights and zooms by that index
            const rows = patches.map((p, i) => ({ p, i })).filter(({ p }) => causeFilter === 'all' || p.cause === causeFilter)
              .sort((x, y) => (sort === 'area' ? y.p.areaHa - x.p.areaHa : (y.p.year ?? 0) - (x.p.year ?? 0) || y.p.areaHa - x.p.areaHa));
            const shown = showAll ? rows : rows.slice(0, 20);
            const th = 'px-4 py-2.5 font-medium';
            const sortBtn = (k: 'area' | 'year', label: string) => <button type="button" onClick={() => setSort(k)} aria-pressed={sort === k} className={cn('cursor-pointer uppercase', sort === k ? 'text-text' : 'hover:text-fg-1')}>{label}{sort === k ? ' ↓' : ''}</button>;
            return (
              <>
                <div className="mb-2 flex flex-wrap items-center gap-2 text-sm">
                  <span className="text-fg-3">{t('monitoring.colCause')}:</span>
                  {(['all', 'fire', 'logging', 'degradation'] as const).map((c) => (
                    <button key={c} type="button" aria-pressed={causeFilter === c} onClick={() => { setCauseFilter(c); setShowAll(false); }}
                      className={cn('cursor-pointer rounded-md px-2.5 py-1 text-[13px] transition-colors duration-150', causeFilter === c ? 'bg-text text-bg' : 'border border-line text-fg-2 hover:text-fg-1')}>
                      {c === 'all' ? t('monitoring.distAllCauses') : t(`monitoring.${causeKey[c]}`)}
                    </button>
                  ))}
                  <span className="ml-auto text-xs text-fg-3">{t('monitoring.distRows', { shown: shown.length, n: rows.length })}</span>
                </div>
                <div className={cn('overflow-auto rounded-lg border border-line', showAll && 'max-h-[28rem]')}>
                  <table className="w-full min-w-[44rem] border-collapse text-sm">
                    <thead className="sticky top-0 bg-bg-2 text-left font-pixel text-[13px] tracking-[0.08em] text-fg-3 uppercase"><tr>
                      <th className={th}>{t('monitoring.distId')}</th><th className={th}>{sortBtn('area', t('monitoring.colArea'))}</th><th className={th}>{sortBtn('year', t('monitoring.distYear'))}</th>
                      <th className={th}>{t('monitoring.colCause')}</th><th className={th}>{t('monitoring.colConfidence')}</th>
                      <th className={th}>{t('monitoring.distConstruction')}</th><th className={th}>{t('monitoring.colEvidence')}</th></tr></thead>
                    <tbody>
                      {shown.map(({ p, i }) => (
                        <tr key={i} tabIndex={0} aria-selected={selected === i} onClick={() => setSelected(i)} onKeyDown={(e) => { if (e.key === 'Enter') setSelected(i); }}
                          onMouseEnter={() => setFocus(i)} onMouseLeave={() => setFocus(null)} onFocus={() => setFocus(i)} onBlur={() => setFocus(null)}
                          className={cn('cursor-pointer border-t border-line transition-colors duration-150 hover:bg-bg-2 focus-visible:bg-bg-2', selected === i && 'bg-bg-2')}>
                          <td className="px-4 py-2.5 tabular-nums text-fg-3">{p.id ?? '—'}</td>
                          <td className="px-4 py-2.5 font-medium tabular-nums">{fmtHa(p.areaHa)}</td>
                          <td className="px-4 py-2.5 tabular-nums text-fg-2">{p.year ?? t('monitoring.distUndated')}</td>
                          <td className="px-4 py-2.5"><span className="inline-flex items-center gap-2"><i aria-hidden className="size-2 rounded-full" style={{ background: causeColor(p.cause) }} />{p.cause ? t(`monitoring.${causeKey[p.cause]}`) : t('monitoring.causeUnknown')}</span></td>
                          <td className="px-4 py-2.5 text-fg-2">{p.confidence ?? '—'}</td>
                          <td className="px-4 py-2.5 text-fg-2">{p.construction ? '●' : t('monitoring.distNoSignal')}</td>
                          <td className="px-4 py-2.5 text-fg-2">{p.evidence ?? '—'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {rows.length > 20 && <button type="button" onClick={() => setShowAll((v) => !v)} className="mt-2 cursor-pointer text-sm text-accent underline-offset-2 hover:underline">{showAll ? t('monitoring.distTop20') : t('monitoring.distShowAll', { n: rows.length })}</button>}
              </>
            );
          })()}
        </>
      )}
    </div>
  );
}

export function DistrictsTab() {
  const { t } = useT();
  const q = useDistricts();
  const [name, setName] = useState<string | null>(null);
  if (q.isPending) return <Spinner label={t('common.loading')} />;
  if (q.isError) return <ErrorBox error={q.error} onRetry={() => q.refetch()} />;
  if (!q.data.length) return <Empty icon={<MapIcon className="size-6" />} title={t('monitoring.distNoDistricts')} />;
  const current = name ?? q.data[0].name;
  return (
    <div>
      <label className="mb-4 flex items-center gap-2 text-sm">{t('monitoring.distPick')}
        <select value={current} onChange={(e) => setName(e.target.value)} className="h-9 rounded-md border border-line bg-bg px-2.5 capitalize">
          {q.data.map((d) => <option key={d.name} value={d.name}>{d.name}</option>)}
        </select>
      </label>
      <DistrictView key={current} name={current} />
    </div>
  );
}

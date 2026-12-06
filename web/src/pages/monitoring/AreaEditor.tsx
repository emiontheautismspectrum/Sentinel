import { useEffect, useMemo, useRef, useState } from 'react';
import type { GeoJSONSource, Map as MlMap } from 'maplibre-gl';
import type { Polygon } from 'geojson';
import { Check, Eraser, Undo2 } from 'lucide-react';
import { P } from '@/shared/lib/palette';
import { ringAreaKm2 } from '@/shared/lib/geo';
import { Button } from '@/shared/ui/Button';
import { useT } from '@/shared/i18n';
import { CITIES } from '@/scenes/orbit/geo';
import { useCreateAoi } from '@/entities/loss/hooks';
import type { Aoi } from '@/entities/loss/model';
import { BaseMap } from './BaseMap';
import { useErrText } from './ui';

type Pt = [number, number];
const MAX_KM2 = 100;

const toGeo = (pts: Pt[], closed: boolean) => ({
  type: 'FeatureCollection' as const,
  features: [
    ...(pts.length >= 3 && closed ? [{ type: 'Feature' as const, properties: {}, geometry: { type: 'Polygon' as const, coordinates: [[...pts, pts[0]]] } }] : []),
    ...(pts.length >= 2 ? [{ type: 'Feature' as const, properties: {}, geometry: { type: 'LineString' as const, coordinates: closed ? [...pts, pts[0]] : pts } }] : []),
    ...pts.map((p, i) => ({ type: 'Feature' as const, properties: { first: i === 0 ? 1 : 0 }, geometry: { type: 'Point' as const, coordinates: p } })),
  ],
});

/** Рисование области на карте: щелчки ставят углы, двойной щелчок или «Готово» замыкает контур. */
export function AreaEditor({ existing, onDone }: { existing: Aoi[]; onDone: () => void }) {
  const { t } = useT();
  const errText = useErrText();
  const create = useCreateAoi();
  const [pts, setPts] = useState<Pt[]>([]);
  const [closed, setClosed] = useState(false);
  const [name, setName] = useState('');
  const map = useRef<MlMap | null>(null);
  const live = useRef({ pts, closed });
  live.current = { pts, closed };

  const km2 = useMemo(() => (pts.length >= 3 ? ringAreaKm2(pts) : 0), [pts]);
  const tooLarge = km2 > MAX_KM2;
  const canSave = closed && pts.length >= 3 && !tooLarge && name.trim().length > 0 && !create.isPending;

  useEffect(() => { (map.current?.getSource('draft') as GeoJSONSource | undefined)?.setData(toGeo(pts, closed)); }, [pts, closed]);

  const onReady = (m: MlMap) => {
    map.current = m;
    m.addSource('draft', { type: 'geojson', data: toGeo([], false) });
    m.addSource('existing', { type: 'geojson', data: { type: 'FeatureCollection', features: existing.map((a) => ({ type: 'Feature', properties: {}, geometry: a.geometry })) } });
    m.addLayer({ id: 'existing-fill', type: 'fill', source: 'existing', paint: { 'fill-color': P.extra, 'fill-opacity': 0.25 } });
    m.addLayer({ id: 'existing-line', type: 'line', source: 'existing', paint: { 'line-color': P.extra, 'line-width': 1.5 } });
    m.addLayer({ id: 'draft-fill', type: 'fill', source: 'draft', filter: ['==', '$type', 'Polygon'], paint: { 'fill-color': P.accent, 'fill-opacity': 0.22 } });
    m.addLayer({ id: 'draft-line', type: 'line', source: 'draft', filter: ['==', '$type', 'LineString'], paint: { 'line-color': P.accent, 'line-width': 2, 'line-dasharray': [2, 1.5] } });
    m.addLayer({ id: 'draft-pts', type: 'circle', source: 'draft', filter: ['==', '$type', 'Point'], paint: { 'circle-radius': ['case', ['==', ['get', 'first'], 1], 6, 4], 'circle-color': P.bg, 'circle-stroke-color': P.accent, 'circle-stroke-width': 2 } });
    m.getCanvas().style.cursor = 'crosshair';
    m.doubleClickZoom.disable();
    m.on('click', (e) => { if (!live.current.closed) setPts((p) => [...p, [e.lngLat.lng, e.lngLat.lat]]); });
    m.on('dblclick', () => { if (live.current.pts.length >= 3) setClosed(true); });
    // Подгоняем кадр под уже созданные области
    if (existing.length) {
      const xs = existing.flatMap((a) => a.geometry.coordinates[0].map((p) => p[0])), ys = existing.flatMap((a) => a.geometry.coordinates[0].map((p) => p[1]));
      m.fitBounds([Math.min(...xs), Math.min(...ys), Math.max(...xs), Math.max(...ys)], { padding: 80, duration: 0, maxZoom: 9 });
    }
    return () => { map.current = null; };
  };

  const save = () => {
    const geometry: Polygon = { type: 'Polygon', coordinates: [[...pts, pts[0]]] };
    create.mutate({ name: name.trim(), geometry }, { onSuccess: onDone });
  };
  const fly = (lon: number, lat: number) => map.current?.flyTo({ center: [lon, lat], zoom: 9.5, duration: 900 });

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="relative h-[28rem] overflow-hidden rounded-lg border border-line lg:h-[34rem]">
        <BaseMap className="size-full" ariaLabel={t('monitoring.drawMapAria')} onReady={onReady} />
        <div className="pointer-events-none absolute top-3 left-3 max-w-[16rem] rounded-md bg-bg/90 px-3 py-2 text-xs text-fg-2">{t('monitoring.drawHint')}</div>
        <div className="absolute right-3 bottom-10 left-3 flex flex-wrap gap-1.5">
          {CITIES.filter((c) => c.label).slice(0, 6).map((c) => (
            <button key={c.key} type="button" onClick={() => fly(c.lon, c.lat)} className="cursor-pointer rounded-full bg-bg/90 px-3 py-1 text-xs text-fg-2 transition-colors duration-150 hover:text-accent">{t(c.key)}</button>
          ))}
        </div>
      </div>

      <form onSubmit={(e) => { e.preventDefault(); if (canSave) save(); }} className="flex flex-col gap-4 rounded-lg border border-line bg-bg-2 p-5">
        <label className="block text-sm">
          <span className="text-fg-2">{t('monitoring.areaName')}</span>
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} placeholder={t('monitoring.areaNamePh')} autoComplete="off" name="area-name"
            className="mt-1.5 h-10 w-full rounded-md border border-extra bg-bg px-3 text-text placeholder:text-fg-3 focus-visible:border-accent" />
        </label>

        <div className="rounded-md bg-bg p-3 text-sm" aria-live="polite">
          {pts.length < 3 ? <span className="text-fg-3">{t('monitoring.drawNeedPoints')}</span>
            : <span className={tooLarge ? 'text-alert' : 'text-fg-1'}>{tooLarge ? t('monitoring.drawTooLarge') : t('monitoring.drawArea', { km2: km2.toFixed(1) })}</span>}
        </div>

        <div className="flex flex-wrap gap-2">
          <Button type="button" size="sm" variant="outline" disabled={pts.length === 0} onClick={() => { setClosed(false); setPts((p) => p.slice(0, -1)); }}><Undo2 className="size-3.5" />{t('monitoring.drawUndo')}</Button>
          <Button type="button" size="sm" variant="outline" disabled={pts.length === 0} onClick={() => { setPts([]); setClosed(false); }}><Eraser className="size-3.5" />{t('monitoring.drawClear')}</Button>
          <Button type="button" size="sm" variant="outline" disabled={pts.length < 3 || closed} onClick={() => setClosed(true)}><Check className="size-3.5" />{t('monitoring.drawFinish')}</Button>
        </div>

        {create.isError && <p role="alert" className="text-sm text-alert">{errText(create.error)}</p>}
        <div className="mt-auto flex gap-2">
          <Button type="submit" disabled={!canSave} loading={create.isPending} className="flex-1">{create.isPending ? t('monitoring.saving') : t('monitoring.saveArea')}</Button>
          <Button type="button" variant="outline" onClick={onDone}>{t('monitoring.cancel')}</Button>
        </div>
      </form>
    </div>
  );
}

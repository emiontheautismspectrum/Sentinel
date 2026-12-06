import { P } from '@/shared/lib/palette';
import { currentTier } from '@/shared/lib/device';
import { useCallback, useEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react';
import { Map as MlMap, Marker, ScaleControl, setWorkerUrl, type GeoJSONSource, type ImageSource, type StyleSpecification } from 'maplibre-gl';
import workerSource from 'maplibre-gl/dist/maplibre-gl-worker.mjs?raw';
import { Home, Minus, Plus } from 'lucide-react';
import type { Polygon } from 'geojson';
import type { Territory } from '@/entities/territory/model';
import type { Zone } from '@/entities/analysis/model';
import { cn } from '@/shared/lib/cn';
import { fmtDelta } from '@/shared/lib/format';
import { Tooltip } from '@/shared/ui/Tooltip';
import { graticule, imageCoords, zonesToGeoJson } from './geo';
import { ZoneReadout, type ZoneStat } from './ZoneReadout';
import { t as tr, useT } from '@/shared/i18n';

setWorkerUrl(URL.createObjectURL(new Blob([workerSource], { type: 'text/javascript' })));

/** Стиль без внешних тайлов — карта полностью работает офлайн. */
const baseStyle: StyleSpecification = { version: 8, sources: {}, layers: [{ id: 'bg', type: 'background', paint: { 'background-color': P.bg } }] };
const PAD = 56;
const BLINK_MS = 800;
const prefersReduced = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

export interface MapViewProps {
  territory: Territory;
  images: { before: string; after: string; change?: string | null };
  labels: { before: string; after: string };
  compare: boolean;
  showChange: boolean;
  zones: Zone[];
  zoneStat?: ZoneStat;
  focusZone: number;
}

function zoneLabel(z: Zone): HTMLElement {
  const el = document.createElement('div');
  el.className = 'pointer-events-none flex flex-col items-center gap-0.5 rounded-sm bg-bg-0/90 px-2.5 py-1.5 text-xs shadow-float';
  el.innerHTML = `<b class="font-medium"></b><i class="not-italic font-medium text-alert"></i><span class="absolute -bottom-3.5 size-2.5 animate-pulse-ring rounded-full bg-alert"></span>`;
  el.querySelector('b')!.textContent = tr('workspace.checkFirst', { zone: z.label });
  el.querySelector('i')!.textContent = `NDVI ${fmtDelta(z.delta)}`;
  return el;
}

/** Всё вокруг участка: «мир с дыркой». Через него затемняем остальную территорию. */
const spotlight = (zone?: Zone): GeoJSON.FeatureCollection<Polygon> => ({
  type: 'FeatureCollection',
  features: zone ? [{ type: 'Feature', properties: {}, geometry: { type: 'Polygon', coordinates: [[[-180, -85], [180, -85], [180, 85], [-180, 85], [-180, -85]], zone.geometry.coordinates[0]] } }] : [],
});

function addLayers(map: MlMap, p: MapViewProps, role: 'bottom' | 'top') {
  const url = role === 'bottom' ? p.images.before : p.images.after;
  map.addSource('graticule', { type: 'geojson', data: graticule(p.territory.bbox) });
  map.addLayer({ id: 'graticule', type: 'line', source: 'graticule', paint: { 'line-color': P.text, 'line-opacity': 0.06, 'line-width': 1 } });
  map.addSource('img', { type: 'image', url, coordinates: imageCoords(p.territory.bbox) });
  map.addLayer({ id: 'img', type: 'raster', source: 'img', paint: { 'raster-fade-duration': 0, 'raster-resampling': 'linear' } });
  if (role === 'top') {
    map.addSource('change', { type: 'image', url: p.images.change ?? p.images.after, coordinates: imageCoords(p.territory.bbox) });
    map.addLayer({ id: 'change', type: 'raster', source: 'change', layout: { visibility: 'none' }, paint: { 'raster-fade-duration': 0, 'raster-opacity': 0.9 } });
  }
  map.addSource('boundary', { type: 'geojson', data: p.territory.boundary });
  map.addLayer({ id: 'boundary', type: 'line', source: 'boundary', paint: { 'line-color': P.text, 'line-width': 1.5, 'line-dasharray': [3, 2], 'line-opacity': 0.9 } });
  map.addSource('spotlight', { type: 'geojson', data: spotlight() });
  map.addLayer({ id: 'spotlight', type: 'fill', source: 'spotlight', paint: { 'fill-color': P.bg, 'fill-opacity': 0, 'fill-opacity-transition': { duration: 700, delay: 0 } } });
  map.addSource('zones', { type: 'geojson', data: zonesToGeoJson([]) });
  map.addLayer({ id: 'zones-fill', type: 'fill', source: 'zones', layout: { visibility: 'none' }, paint: { 'fill-color': P.alert, 'fill-opacity': 0.1 } });
  map.addLayer({ id: 'zones-line', type: 'line', source: 'zones', layout: { visibility: 'none' }, paint: { 'line-color': P.alert, 'line-width': 2.5 } });
}

/** Плавное движение шторки (до 300 мс; не используем для клавиатурных действий). */
function tween(from: number, to: number, set: (v: number) => void, ms = 450) {
  if (prefersReduced()) { set(to); return; }
  const t0 = performance.now();
  const step = (now: number) => {
    const p = Math.min(1, (now - t0) / ms), e = 1 - Math.pow(1 - p, 3);
    set(from + (to - from) * e);
    if (p < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

export function MapView(props: MapViewProps) {
  const { t: tt } = useT();
  const stageRef = useRef<HTMLDivElement>(null);
  const bottomEl = useRef<HTMLDivElement>(null);
  const topEl = useRef<HTMLDivElement>(null);
  const maps = useRef<MlMap[]>([]);
  const markers = useRef<Marker[]>([]);
  const latest = useRef(props);
  latest.current = props;
  const [ready, setReady] = useState(false);
  const [split, setSplit] = useState(50);
  const [mode, setMode] = useState<'swipe' | 'blink'>('swipe');
  const [spot, setSpot] = useState(false);
  const [view, setView] = useState({ zoom: 0, lng: 0, lat: 0 });

  // Создание двух синхронизированных карт.
  useEffect(() => {
    const p = latest.current, [w, s, e, n] = p.territory.bbox;
    let loaded = 0;
    const make = (el: HTMLElement, role: 'bottom' | 'top') => {
      const m = new MlMap({ container: el, style: baseStyle, bounds: [w, s, e, n], fitBoundsOptions: { padding: PAD }, attributionControl: false, ...(currentTier() === 'high' ? {} : { pixelRatio: 1, fadeDuration: 0, canvasContextAttributes: { antialias: false } }), dragRotate: false, pitchWithRotate: false, maxZoom: 16, minZoom: 8 });
      m.touchZoomRotate.disableRotation();
      m.addControl(new ScaleControl({ maxWidth: 90, unit: 'metric' }), 'bottom-left');
      m.on('load', () => { m.resize(); m.fitBounds([w, s, e, n], { padding: PAD, duration: 0 }); addLayers(m, latest.current, role); loaded += 1; if (loaded === 2) setReady(true); });
      return m;
    };
    const bottom = make(bottomEl.current!, 'bottom'), top = make(topEl.current!, 'top');
    maps.current = [bottom, top];

    let lock = false;
    const link = (from: MlMap, to: MlMap) => from.on('move', () => { if (lock) return; lock = true; to.jumpTo({ center: from.getCenter(), zoom: from.getZoom() }); lock = false; });
    link(top, bottom); link(bottom, top);
    top.on('moveend', () => { const c = top.getCenter(); setView({ zoom: top.getZoom(), lng: c.lng, lat: c.lat }); });

    let touched = false;
    top.on('dragstart', () => (touched = true)); top.on('wheel', () => (touched = true));
    const ro = new ResizeObserver(() => { maps.current.forEach((m) => m.resize()); if (!touched) maps.current.forEach((m) => m.fitBounds([w, s, e, n], { padding: PAD, duration: 0 })); });
    ro.observe(stageRef.current!);
    return () => { ro.disconnect(); markers.current.forEach((m) => m.remove()); markers.current = []; bottom.remove(); top.remove(); maps.current = []; setReady(false); };
  }, [props.territory]);

  // Обновление данных, слоёв и меток при смене пропсов.
  const { images, zones, showChange } = props;
  useEffect(() => {
    if (!ready) return;
    const [bottom, top] = maps.current, coords = imageCoords(props.territory.bbox);
    (bottom.getSource('img') as ImageSource).updateImage({ url: images.before, coordinates: coords });
    (top.getSource('img') as ImageSource).updateImage({ url: images.after, coordinates: coords });
    (top.getSource('change') as ImageSource).updateImage({ url: images.change ?? images.after, coordinates: coords });
    const vis = showChange ? 'visible' : 'none';
    top.setLayoutProperty('change', 'visibility', images.change ? vis : 'none');
    maps.current.forEach((m) => {
      (m.getSource('zones') as GeoJSONSource).setData(zonesToGeoJson(zones));
      (m.getSource('spotlight') as GeoJSONSource).setData(spotlight(zones[0]));
      m.setLayoutProperty('zones-fill', 'visibility', vis);
      m.setLayoutProperty('zones-line', 'visibility', vis);
    });
    markers.current.forEach((m) => m.remove()); markers.current = [];
    if (showChange) zones.forEach((z) => maps.current.forEach((m) => markers.current.push(new Marker({ element: zoneLabel(z), anchor: 'bottom', offset: [0, -10] }).setLngLat(z.center).addTo(m))));
  }, [ready, images.before, images.after, images.change, zones, showChange, props.territory.bbox]);

  // Новый результат или даты — затемнение снимаем.
  useEffect(() => { setSpot(false); }, [zones, images.before, images.after]);
  useEffect(() => {
    if (!ready) return;
    maps.current.forEach((m) => m.setPaintProperty('spotlight', 'fill-opacity', spot ? 0.62 : 0));
  }, [ready, spot]);

  // «Показать участок на карте»: затемнение, полёт камеры, шторка встаёт по центру участка.
  useEffect(() => {
    if (!ready || props.focusZone === 0 || !zones[0]) return;
    const [a, b, c, d] = zones[0].bbox;
    setSpot(true);
    setMode('swipe');
    tween(latest.current.compare ? split : 50, 50, setSplit);
    maps.current[1].fitBounds([a, b, c, d], { padding: 140, maxZoom: 14, duration: 1600 });
  }, [props.focusZone]); // eslint-disable-line

  // Режим мигания: кадры «До» и «После» сменяют друг друга на одном месте.
  useEffect(() => {
    if (mode !== 'blink' || !props.compare) return;
    let side = 0;
    setSplit(0);
    const id = setInterval(() => { side = 1 - side; setSplit(side ? 100 : 0); }, BLINK_MS);
    return () => clearInterval(id);
  }, [mode, props.compare]);

  const zoom = (d: number) => maps.current[1]?.easeTo({ zoom: maps.current[1].getZoom() + d, duration: 250 });
  const reset = () => { const [w, s, e, n] = props.territory.bbox; setSpot(false); maps.current[1]?.fitBounds([w, s, e, n], { padding: PAD, duration: 900 }); };

  const setFromX = useCallback((x: number) => { const r = stageRef.current!.getBoundingClientRect(); setSplit(Math.min(100, Math.max(0, ((x - r.left) / r.width) * 100))); }, []);
  const onDown = (e: PointerEvent) => { e.currentTarget.setPointerCapture(e.pointerId); setFromX(e.clientX); };
  const onMove = (e: PointerEvent) => { if (e.currentTarget.hasPointerCapture(e.pointerId)) setFromX(e.clientX); };
  const onKey = (e: KeyboardEvent) => {
    const step = e.shiftKey ? 10 : 3;
    if (e.key === 'ArrowLeft') setSplit((s) => Math.max(0, s - step));
    else if (e.key === 'ArrowRight') setSplit((s) => Math.min(100, s + step));
    else if (e.key === 'Home') setSplit(0);
    else if (e.key === 'End') setSplit(100);
    else return;
    e.preventDefault();
  };

  const blink = mode === 'blink';
  const tag = 'pointer-events-none absolute top-4 z-10 rounded-sm bg-bg-0/85 px-2.5 py-1 text-xs shadow-float';
  const noBlink = prefersReduced();
  return (
    <div ref={stageRef} className="relative size-full overflow-hidden bg-bg" style={{ ['--split' as string]: props.compare ? `${split}%` : '100%' }}>
      {/* MapLibre сам задаёт контейнеру position:relative, поэтому позиционируем внешние обёртки. */}
      <div className="absolute inset-0"><div ref={bottomEl} className="size-full" role="region" aria-label={tt('workspace.mapBeforeRegion')} /></div>
      <div className="absolute inset-0 [clip-path:inset(0_0_0_var(--split))]"><div ref={topEl} className="size-full" role="region" aria-label={tt('workspace.mapAfterRegion')} /></div>
      

      <div className="absolute top-4 right-4 z-10 flex flex-col overflow-hidden rounded-lg bg-bg-0/85 shadow-float">
        {[{ l: tt('workspace.zoomIn'), i: <Plus className="size-4" />, f: () => zoom(1) }, { l: tt('workspace.zoomOut'), i: <Minus className="size-4" />, f: () => zoom(-1) }, { l: tt('workspace.resetView'), i: <Home className="size-4" />, f: reset }].map((b) => (
          <Tooltip key={b.l} label={b.l} side="left"><button aria-label={b.l} onClick={b.f} className="grid size-9 cursor-pointer place-items-center border-b border-line text-fg-1 transition-colors duration-150 last:border-0 hover:bg-white/10">{b.i}</button></Tooltip>
        ))}
      </div>

      {props.compare ? (
        <>
          {!blink && (
            <>
              <div className="pointer-events-none absolute inset-y-0 z-[5] w-px bg-ink" style={{ left: 'var(--split)' }} />
              <div
                role="slider" tabIndex={0} aria-label={tt('workspace.sliderName')} aria-orientation="horizontal"
                aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(split)} aria-valuetext={tt('workspace.sliderText', { pct: Math.round(100 - split) })}
                onPointerDown={onDown} onPointerMove={onMove} onKeyDown={onKey}
                className="absolute top-1/2 z-[6] grid size-11 -translate-x-1/2 -translate-y-1/2 cursor-ew-resize touch-none place-items-center rounded-full bg-ink text-[11px] text-bg-0 shadow-float select-none transition-transform duration-150 hover:scale-105 focus-visible:scale-105"
                style={{ left: 'var(--split)' }}
              >◂ ▸</div>
              <span className={`${tag} left-4`}>{tt('workspace.beforeTag', { label: props.labels.before })}</span>
              <span className={`${tag} right-16`}>{tt('workspace.afterTag', { label: props.labels.after })}</span>
            </>
          )}
          {blink && (
            <span aria-live="off" className="pointer-events-none absolute top-4 left-1/2 z-10 -translate-x-1/2 rounded-sm bg-ink px-3 py-1 text-sm font-medium text-bg-0 shadow-float">
              {split === 0 ? tt('workspace.afterTag', { label: props.labels.after }) : tt('workspace.beforeTag', { label: props.labels.before })}
            </span>
          )}
          <div role="group" aria-label={tt('workspace.compareMode')} className="absolute bottom-4 left-1/2 z-10 flex -translate-x-1/2 gap-0.5 rounded-lg bg-bg-0/90 p-0.5 shadow-float">
            {([['swipe', tt('workspace.modeSwipe')], ['blink', tt('workspace.modeBlink')]] as const).map(([id, label]) => (
              <Tooltip key={id} label={id === 'blink' ? (noBlink ? tt('workspace.blinkDisabled') : tt('workspace.blinkHint')) : tt('workspace.swipeHint')}>
                <button aria-pressed={mode === id} disabled={id === 'blink' && noBlink} onClick={() => { setMode(id); if (id === 'swipe') setSplit(50); }}
                  className={cn('cursor-pointer rounded-md px-3 py-1.5 text-[13px] transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-40', mode === id ? 'bg-ink text-bg-0' : 'text-fg-2 hover:text-fg-1')}>{label}</button>
              </Tooltip>
            ))}
          </div>
        </>
      ) : (
        <span className={`${tag} left-4`}>{tt('workspace.imageTag', { label: props.labels.before })}</span>
      )}

      {props.zoneStat && <ZoneReadout stat={props.zoneStat} visible={spot} />}

      <div className="pointer-events-none absolute bottom-3 left-28 z-10 text-[10px] text-fg-3 max-md:hidden">
        {view.lat.toFixed(4)}°N {view.lng.toFixed(4)}°E · z{view.zoom.toFixed(1)}
      </div>
      {showChange && images.change && (
        <div className="absolute right-4 bottom-4 z-10 max-w-60 rounded-lg bg-bg-0/90 p-3 text-xs shadow-float">
          <div className="mb-1.5 font-medium">{tt('workspace.legendChange')}</div>
          <div className="flex items-center gap-2"><span className="h-2.5 w-10 shrink-0 rounded-sm bg-alert" /><span className="text-fg-2">{tt('workspace.legendDrop')}</span></div>
          <div className="mt-1.5 flex items-center gap-2"><span className="h-3 w-10 shrink-0 rounded-sm border-2 border-alert" /><span className="text-fg-2">{tt('workspace.legendZone')}</span></div>
        </div>
      )}
    </div>
  );
}

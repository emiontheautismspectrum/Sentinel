import { useEffect, useRef } from 'react';
import { Map as MlMap, Marker, ScaleControl, setWorkerUrl, type StyleSpecification } from 'maplibre-gl';
import workerSource from 'maplibre-gl/dist/maplibre-gl-worker.mjs?raw';
import { feature, mesh } from 'topojson-client';
import type { GeometryCollection, Topology } from 'topojson-specification';
import type { FeatureCollection, Geometry } from 'geojson';
import world50 from 'world-atlas/countries-50m.json';
import { P } from '@/shared/lib/palette';
import { t } from '@/shared/i18n';
import { CITIES } from '@/scenes/orbit/geo';
import { currentTier } from '@/shared/lib/device';

// Воркер карты из бандла: работает без внешних запросов и из автономного HTML
setWorkerUrl(URL.createObjectURL(new Blob([workerSource], { type: 'text/javascript' })));

/** Офлайн-подложка: страны и границы Natural Earth, сетка градусов, города. Без внешних тайлов. */
const topo = world50 as unknown as Topology;
const land = feature(topo, topo.objects.countries as GeometryCollection) as unknown as FeatureCollection;
const borders = mesh(topo, topo.objects.countries as GeometryCollection, (a, b) => a !== b) as Geometry;
const graticule: FeatureCollection = {
  type: 'FeatureCollection',
  features: [
    ...Array.from({ length: 37 }, (_, i) => ({ type: 'Feature' as const, properties: {}, geometry: { type: 'LineString' as const, coordinates: [[40 + i * 1, 30], [40 + i * 1, 52]] } })),
    ...Array.from({ length: 23 }, (_, i) => ({ type: 'Feature' as const, properties: {}, geometry: { type: 'LineString' as const, coordinates: [[40, 30 + i * 1], [76, 30 + i * 1]] } })),
  ],
};

const style = (): StyleSpecification => ({
  version: 8,
  sources: {
    land: { type: 'geojson', data: land },
    borders: { type: 'geojson', data: { type: 'Feature', properties: {}, geometry: borders } },
    graticule: { type: 'geojson', data: graticule },
  },
  layers: [
    { id: 'bg', type: 'background', paint: { 'background-color': P.bg } },
    { id: 'land', type: 'fill', source: 'land', paint: { 'fill-color': P.bg2 } },
    { id: 'graticule', type: 'line', source: 'graticule', paint: { 'line-color': P.extra, 'line-opacity': 0.18, 'line-width': 1 } },
    { id: 'borders', type: 'line', source: 'borders', paint: { 'line-color': P.extra, 'line-opacity': 0.7, 'line-width': 1 } },
  ],
});

export interface BaseMapProps {
  className?: string;
  center?: [number, number];
  zoom?: number;
  bounds?: [number, number, number, number];
  /** Вызывается один раз, когда карта загрузилась; вернуть функцию очистки. */
  onReady: (map: MlMap) => void | (() => void);
  ariaLabel: string;
}

export function BaseMap({ className, center = [65.5, 41.4], zoom = 4.6, bounds, onReady, ariaLabel }: BaseMapProps) {
  const el = useRef<HTMLDivElement>(null);
  const ready = useRef(onReady);
  ready.current = onReady;
  useEffect(() => {
    const light = currentTier() !== 'high';
    const map = new MlMap({
      container: el.current!, style: style(), center, zoom, attributionControl: false, dragRotate: false, pitchWithRotate: false, maxZoom: 16, minZoom: 3,
      ...(light ? { pixelRatio: 1, fadeDuration: 0, canvasContextAttributes: { antialias: false } } : {}), ...(bounds ? { bounds, fitBoundsOptions: { padding: 40 } } : {}),
    });
    map.touchZoomRotate.disableRotation();
    map.addControl(new ScaleControl({ maxWidth: 90, unit: 'metric' }), 'bottom-left');
    const markers = CITIES.filter((c) => c.label).map((c) => {
      const d = document.createElement('div');
      d.className = 'pointer-events-none flex items-center gap-1.5 text-[11px] text-fg-3';
      d.innerHTML = '<i class="size-1.5 rounded-full bg-fg-3"></i>';
      d.append(document.createTextNode(t(c.key)));
      return new Marker({ element: d, anchor: 'left' }).setLngLat([c.lon, c.lat]).addTo(map);
    });
    let cleanup: void | (() => void);
    map.on('load', () => { cleanup = ready.current(map); });
    return () => { cleanup?.(); markers.forEach((m) => m.remove()); map.remove(); };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return <div ref={el} role="region" aria-label={ariaLabel} className={className} />;
}

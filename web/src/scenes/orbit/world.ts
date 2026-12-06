import { P } from '@/shared/lib/palette';
import { t } from '@/shared/i18n';
import * as THREE from 'three';
import { feature, mesh } from 'topojson-client';
import type { Topology, GeometryCollection } from 'topojson-specification';
import type { Feature, FeatureCollection, MultiPolygon, Polygon, Geometry } from 'geojson';
import world50 from 'world-atlas/countries-50m.json';
import { CITIES, REGION } from './geo';

// Natural Earth через пакет world-atlas (общественное достояние): реальные континенты и границы стран.
const topo = world50 as unknown as Topology;
const countries = topo.objects.countries as GeometryCollection;
const land = feature(topo, topo.objects.land as GeometryCollection) as unknown as FeatureCollection | Feature;
const countryFeatures = (feature(topo, countries) as unknown as FeatureCollection<Polygon | MultiPolygon, { name: string }>).features;
const borders = mesh(topo, countries, (a, b) => a !== b);

type Proj = (lon: number, lat: number) => [number, number];

function tracePolygons(ctx: CanvasRenderingContext2D, g: Geometry, p: Proj) {
  const polys = g.type === 'Polygon' ? [g.coordinates] : g.type === 'MultiPolygon' ? g.coordinates : g.type === 'GeometryCollection' ? [] : [];
  for (const poly of polys) for (const ring of poly) {
    ring.forEach(([lon, lat], i) => { const [x, y] = p(lon, lat); if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); });
    ctx.closePath();
  }
}
const geomsOf = (f: FeatureCollection | Feature): Geometry[] => ('features' in f ? f.features.map((x) => x.geometry) : [f.geometry]);
const mk = (w: number, h: number) => { const c = document.createElement('canvas'); c.width = w; c.height = h; return { c, ctx: c.getContext('2d')! }; };
const texture = (c: HTMLCanvasElement, srgb: boolean) => {
  const t = new THREE.CanvasTexture(c);
  if (srgb) t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8; t.wrapS = THREE.RepeatWrapping; t.generateMipmaps = true; t.minFilter = THREE.LinearMipmapLinearFilter;
  return t;
};

/** Мировая маска для шейдера Земли: R — суша, G — границы стран. */
export function makeWorldTexture(): THREE.CanvasTexture {
  const W = 4096, H = 2048, { c, ctx } = mk(W, H);
  const p: Proj = (lon, lat) => [((lon + 180) / 360) * W, ((90 - lat) / 180) * H];
  ctx.fillStyle = '#000'; ctx.fillRect(0, 0, W, H);
  ctx.fillStyle = '#ff0000';
  ctx.beginPath(); for (const g of geomsOf(land)) tracePolygons(ctx, g, p); ctx.fill('evenodd');
  ctx.strokeStyle = '#00ff00'; ctx.lineWidth = 1.4; ctx.lineJoin = 'round';
  ctx.beginPath();
  for (const line of borders.type === 'MultiLineString' ? borders.coordinates : []) line.forEach(([lon, lat], i) => { const [x, y] = p(lon, lat); if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); });
  ctx.stroke();
  return texture(c, false);
}

const LABELS: { key: string; lat: number; lon: number; size: number; spacing: number; alpha: number }[] = [
  { key: 'pages.country_uz', lat: 41.9, lon: 63.9, size: 104, spacing: 22, alpha: 0.7 },
  { key: 'pages.country_kz', lat: 46.2, lon: 66.0, size: 84, spacing: 26, alpha: 0.34 },
  { key: 'pages.country_tm', lat: 38.9, lon: 58.4, size: 64, spacing: 18, alpha: 0.34 },
  { key: 'pages.country_kg', lat: 41.6, lon: 75.1, size: 58, spacing: 14, alpha: 0.34 },
  { key: 'pages.country_tj', lat: 38.7, lon: 71.2, size: 58, spacing: 14, alpha: 0.34 },
  { key: 'pages.country_af', lat: 35.9, lon: 66.0, size: 64, spacing: 18, alpha: 0.34 },
  { key: 'pages.country_ir', lat: 35.5, lon: 56.6, size: 60, spacing: 22, alpha: 0.3 },
  { key: 'pages.sea_caspian', lat: 41.4, lon: 52.3, size: 0, spacing: 0, alpha: 0 },
];

/** Подробная карта региона: настоящие границы, береговые линии, города и подписи. */
export function makeRegionTexture(): THREE.CanvasTexture {
  const W = 3072, H = Math.round((W * (REGION.latN - REGION.latS)) / (REGION.lonE - REGION.lonW)), { c, ctx } = mk(W, H);
  const p: Proj = (lon, lat) => [((lon - REGION.lonW) / (REGION.lonE - REGION.lonW)) * W, ((REGION.latN - lat) / (REGION.latN - REGION.latS)) * H];
  const spacing = (px: number) => { (ctx as unknown as { letterSpacing: string }).letterSpacing = `${px}px`; };

  // Вода и суша берутся из шейдера Земли под фрагментом: здесь только карто­графический слой поверх, без сплошной заливки.
  // Лёгкое затемнение суши повышает контраст подписей
  ctx.fillStyle = 'rgba(6, 14, 34, 0.10)';
  ctx.beginPath(); for (const g of geomsOf(land)) tracePolygons(ctx, g, p); ctx.fill('evenodd');
  // Соседи светлее, чтобы читались отдельно
  const tints: Record<string, string> = { Kazakhstan: 'rgba(90,215,255,0.05)', Turkmenistan: 'rgba(255,255,255,0.06)', Kyrgyzstan: 'rgba(255,255,255,0.075)', Tajikistan: 'rgba(90,215,255,0.07)', Afghanistan: 'rgba(255,255,255,0.045)', Iran: 'rgba(255,255,255,0.035)', China: 'rgba(255,255,255,0.04)' };
  for (const f of countryFeatures) {
    const t = tints[f.properties.name]; if (!t) continue;
    ctx.fillStyle = t; ctx.beginPath(); tracePolygons(ctx, f.geometry, p); ctx.fill('evenodd');
  }
  // Береговая линия
  ctx.strokeStyle = 'rgba(160, 215, 255, 0.5)'; ctx.lineWidth = 4; ctx.lineJoin = 'round';
  ctx.beginPath(); for (const g of geomsOf(land)) tracePolygons(ctx, g, p); ctx.stroke();
  // Границы
  ctx.strokeStyle = 'rgba(255,255,255,0.32)'; ctx.lineWidth = 4;
  ctx.beginPath();
  for (const line of borders.type === 'MultiLineString' ? borders.coordinates : []) line.forEach(([lon, lat], i) => { const [x, y] = p(lon, lat); if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y); });
  ctx.stroke();

  // Узбекистан: заливка и светящийся контур
  const uz = countryFeatures.find((f) => f.properties.name === 'Uzbekistan');
  if (uz) {
    ctx.globalAlpha = 0.42; ctx.fillStyle = P.accent; ctx.beginPath(); tracePolygons(ctx, uz.geometry, p); ctx.fill('evenodd'); ctx.globalAlpha = 1;
    // Тёмная подложка контура: граница читается и на светлой пустыне, и на облаках
    ctx.save(); ctx.strokeStyle = 'rgba(6,14,34,0.75)'; ctx.lineWidth = 16; ctx.lineJoin = 'round';
    ctx.beginPath(); tracePolygons(ctx, uz.geometry, p); ctx.stroke(); ctx.restore();
    ctx.save(); ctx.shadowBlur = 0; ctx.strokeStyle = P.accent; ctx.lineWidth = 10; ctx.lineJoin = 'round';
    ctx.beginPath(); tracePolygons(ctx, uz.geometry, p); ctx.stroke(); ctx.restore();
    ctx.strokeStyle = P.text; ctx.lineWidth = 5; ctx.beginPath(); tracePolygons(ctx, uz.geometry, p); ctx.stroke();
  }

  // Подписи стран
  ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
  for (const l of LABELS) {
    if (!l.size) continue;
    const [x, y] = p(l.lon, l.lat);
    ctx.font = `500 ${l.size}px Poppins, "Onest Variable", sans-serif`; spacing(l.spacing);
    ctx.fillStyle = `rgba(255,255,255,${l.alpha})`; ctx.fillText(t(l.key), x, y);
  }
  // Города
  spacing(0);
  for (const city of CITIES) {
    const [x, y] = p(city.lon, city.lat);
    ctx.fillStyle = P.text; ctx.beginPath(); ctx.arc(x, y, 9, 0, 6.283); ctx.fill();
    ctx.strokeStyle = 'rgba(218,123,147,0.85)'; ctx.lineWidth = 3; ctx.beginPath(); ctx.arc(x, y, 17, 0, 6.283); ctx.stroke();
    if (city.label) { ctx.textAlign = 'left'; ctx.font = '500 46px Poppins, "Onest Variable", sans-serif'; ctx.fillStyle = 'rgba(255,255,255,0.88)'; ctx.fillText(t(city.key), x + 26, y - 2); }
  }
  // Каспий / Арал подписи
  ctx.textAlign = 'center'; ctx.font = 'italic 400 44px Poppins, "Onest Variable", sans-serif'; ctx.fillStyle = 'rgba(160,210,255,0.55)';
  ctx.fillText(t('pages.sea_caspian'), ...p(51.0 < REGION.lonW ? REGION.lonW + 1.6 : 51.0, 40.6));
  ctx.fillText(t('pages.sea_aral'), ...p(59.6, 45.0));

  // Плавное затухание по краям прямоугольника, чтобы фрагмент растворялся в Земле
  ctx.globalCompositeOperation = 'destination-in';
  const fadeX = ctx.createLinearGradient(0, 0, W, 0);
  fadeX.addColorStop(0, 'rgba(0,0,0,0)'); fadeX.addColorStop(0.08, 'rgba(0,0,0,1)'); fadeX.addColorStop(0.92, 'rgba(0,0,0,1)'); fadeX.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.fillStyle = fadeX; ctx.fillRect(0, 0, W, H);
  const fadeY = ctx.createLinearGradient(0, 0, 0, H);
  fadeY.addColorStop(0, 'rgba(0,0,0,0)'); fadeY.addColorStop(0.1, 'rgba(0,0,0,1)'); fadeY.addColorStop(0.9, 'rgba(0,0,0,1)'); fadeY.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.fillStyle = fadeY; ctx.fillRect(0, 0, W, H);
  ctx.globalCompositeOperation = 'source-over';

  return texture(c, true);
}

/* ───────── Климат и рельеф для шейдера Земли ───────── */
type Pt = [number, number];
// Горные системы: ломаная [lon, lat], полуширина в градусах и высота 0..1
const RANGES: { pts: Pt[]; w: number; h: number }[] = [
  { pts: [[73, 35.8], [77, 35.6], [80, 32.8], [85, 28.4], [90, 27.9], [96, 28.6]], w: 2.4, h: 1 }, // Гималаи, Каракорум
  { pts: [[69, 41], [74, 42], [80, 42.2], [86, 43.3], [91, 43]], w: 1.9, h: 0.9 }, // Тянь-Шань
  { pts: [[71, 39.2], [74, 38.2], [75.5, 37.2]], w: 1.8, h: 0.95 }, // Памир
  { pts: [[65.5, 35], [69.5, 36], [72.5, 36.6]], w: 1.6, h: 0.8 }, // Гиндукуш
  { pts: [[67.8, 39.4], [70.5, 39.3], [72, 40]], w: 1.2, h: 0.6 }, // Гиссаро-Алай, горы вокруг Ферганы
  { pts: [[84, 49], [90, 50], [96, 50.6]], w: 1.6, h: 0.75 }, // Алтай
  { pts: [[59, 50], [60, 56], [61, 62], [64, 68]], w: 0.9, h: 0.45 }, // Урал
  { pts: [[40, 43.5], [45, 42.6], [48, 41.6]], w: 1.1, h: 0.8 }, // Кавказ
  { pts: [[6, 45.5], [10, 46.8], [14, 47]], w: 1.3, h: 0.8 }, // Альпы
  { pts: [[46, 35], [50, 32], [55, 28]], w: 1.8, h: 0.6 }, // Загрос
  { pts: [[50, 36.6], [54, 36.5], [57, 37.3]], w: 1.2, h: 0.65 }, // Эльбурс
  { pts: [[-120, 55], [-114, 50], [-110, 44], [-107, 38], [-106, 33]], w: 2.6, h: 0.75 }, // Скалистые горы
  { pts: [[-120, 48], [-121, 40], [-118, 36]], w: 1.2, h: 0.6 }, // Сьерра-Невада
  { pts: [[-78, 2], [-77, -8], [-71, -18], [-69.5, -30], [-71, -42], [-73, -52]], w: 1.8, h: 0.95 }, // Анды
  { pts: [[-84, 36], [-78, 40], [-72, 44]], w: 1.2, h: 0.35 }, // Аппалачи
  { pts: [[-5, 32], [5, 35], [10, 36]], w: 1.2, h: 0.55 }, // Атлас
  { pts: [[7, 60], [14, 66], [20, 69]], w: 1.4, h: 0.55 }, // Скандинавские горы
  { pts: [[29, -29], [30, -25]], w: 1.2, h: 0.5 }, // Драконовы горы
  { pts: [[36, 6], [38, 11]], w: 2.2, h: 0.55 }, // Эфиопское нагорье
  { pts: [[34.5, -4], [36.5, 1]], w: 1.6, h: 0.45 }, // Восточная Африка
  { pts: [[96, 28], [100, 25], [104, 31]], w: 2, h: 0.7 }, // Юньнаньские и Сычуаньские горы
  { pts: [[145, -17], [150, -26], [150, -37]], w: 1.2, h: 0.35 }, // Большой Водораздельный хребет
];
const PLATEAUS: { lon: number; lat: number; rx: number; ry: number; h: number }[] = [
  { lon: 88, lat: 33.5, rx: 10, ry: 4.5, h: 0.72 }, // Тибет
  { lon: 100, lat: 46, rx: 9, ry: 3.5, h: 0.3 }, // Монголия
  { lon: 35, lat: 39, rx: 5, ry: 2, h: 0.32 }, // Анатолия
  { lon: 55, lat: 33, rx: 6, ry: 3.2, h: 0.32 }, // Иранское нагорье
  { lon: -40, lat: 73, rx: 10, ry: 5, h: 0.75 }, // Гренландия
  { lon: -108, lat: 38, rx: 6, ry: 4, h: 0.38 }, // Колорадо
  { lon: -68, lat: -18, rx: 3, ry: 3, h: 0.55 }, // Альтиплано
  { lon: 24, lat: -26, rx: 8, ry: 3, h: 0.3 }, // Южная Африка
];
// Сухие области: 1 — пустыня
const DRY: { lon: number; lat: number; rx: number; ry: number; v: number }[] = [
  { lon: 8, lat: 24, rx: 24, ry: 7, v: 1 }, { lon: 24, lat: 26, rx: 10, ry: 5, v: 1 }, // Сахара
  { lon: 45, lat: 24, rx: 12, ry: 7, v: 1 }, { lon: 40, lat: 31, rx: 5, ry: 3, v: 0.6 }, // Аравия
  { lon: 63.5, lat: 42.2, rx: 5, ry: 2.4, v: 0.95 }, // Кызылкум
  { lon: 59, lat: 39, rx: 5, ry: 3, v: 1 }, // Каракумы
  { lon: 56, lat: 31, rx: 8, ry: 4, v: 0.85 }, { lon: 62, lat: 30, rx: 5, ry: 3, v: 0.8 }, // Иран
  { lon: 71, lat: 27, rx: 4, ry: 3, v: 0.9 }, // Тар
  { lon: 84, lat: 39, rx: 6, ry: 2.2, v: 1 }, // Такла-Макан
  { lon: 104, lat: 42, rx: 10, ry: 3.5, v: 0.95 }, // Гоби
  { lon: 134, lat: -25, rx: 14, ry: 7, v: 0.9 }, // Австралия
  { lon: 21, lat: -24, rx: 7, ry: 5, v: 0.85 }, { lon: 14, lat: -22, rx: 2, ry: 5, v: 1 }, // Калахари, Намиб
  { lon: -70, lat: -23, rx: 1.6, ry: 5, v: 1 }, { lon: -68, lat: -44, rx: 3, ry: 6, v: 0.65 }, // Атакама, Патагония
  { lon: -112, lat: 34, rx: 6, ry: 4, v: 0.85 }, { lon: -104, lat: 28, rx: 5, ry: 3, v: 0.7 }, { lon: -100, lat: 40, rx: 8, ry: 6, v: 0.4 }, // США, Мексика
  { lon: 46, lat: 6, rx: 4, ry: 4, v: 0.8 }, { lon: 18, lat: 15, rx: 12, ry: 4, v: 0.7 }, // Сомали, Сахель
  { lon: 68, lat: 48, rx: 14, ry: 4, v: 0.5 }, { lon: 78, lat: 48, rx: 8, ry: 3, v: 0.45 }, // Казахская степь
  { lon: 48, lat: 47, rx: 6, ry: 3, v: 0.55 }, // Прикаспий
];

/** Климатическая карта: R — высота рельефа, G — засушливость. Масштаб 2048×1024, равнопромежуточная проекция. */
export function makeClimateTexture(): THREE.CanvasTexture {
  const W = 2048, H = 1024, { c, ctx } = mk(W, H);
  const px = (lon: number) => ((lon + 180) / 360) * W, py = (lat: number) => ((90 - lat) / 180) * H, sx = W / 360, sy = H / 180;
  ctx.fillStyle = '#000'; ctx.fillRect(0, 0, W, H);
  const blob = (lon: number, lat: number, rx: number, ry: number, rgb: string, a: number) => {
    ctx.save(); ctx.translate(px(lon), py(lat)); ctx.scale(rx * sx, ry * sy);
    const g = ctx.createRadialGradient(0, 0, 0, 0, 0, 1);
    g.addColorStop(0, `rgba(${rgb},${a})`); g.addColorStop(0.55, `rgba(${rgb},${a * 0.6})`); g.addColorStop(1, `rgba(${rgb},0)`);
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(0, 0, 1, 0, 6.2832); ctx.fill(); ctx.restore();
  };
  ctx.globalCompositeOperation = 'lighter';
  for (const d of DRY) blob(d.lon, d.lat, d.rx, d.ry, '0,255,0', d.v);
  for (const p of PLATEAUS) blob(p.lon, p.lat, p.rx, p.ry, '255,0,0', p.h);
  ctx.filter = 'blur(2.2px)'; ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  for (const r of RANGES) {
    ctx.strokeStyle = `rgba(255,0,0,${r.h})`; ctx.lineWidth = r.w * 2 * sx;
    ctx.beginPath(); r.pts.forEach(([lo, la], i) => (i ? ctx.lineTo(px(lo), py(la)) : ctx.moveTo(px(lo), py(la)))); ctx.stroke();
  }
  ctx.filter = 'none'; ctx.globalCompositeOperation = 'source-over';
  const t = new THREE.CanvasTexture(c);
  t.wrapS = THREE.RepeatWrapping; t.generateMipmaps = true; t.minFilter = THREE.LinearMipmapLinearFilter; t.anisotropy = 8;
  return t;
}

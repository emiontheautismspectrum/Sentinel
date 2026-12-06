// Генерирует ПРИДУМАННЫЕ демонстрационные данные (не реальные снимки):
// 3 растра NDVI (по датам), 3 растра «слой изменений» (по парам), границу, зону и JSON-фикстуры API.
// Запуск: npm run gen:demo
import { deflateSync } from 'node:zlib';
import { writeFileSync, mkdirSync } from 'node:fs';

const PUB = new URL('../public/demo/', import.meta.url);
const FIX = new URL('../src/mocks/fixtures/', import.meta.url);
mkdirSync(PUB, { recursive: true });
mkdirSync(FIX, { recursive: true });

const N = 800;
// Условная территория (вымышленные границы). Квадрат в проекции Web Mercator.
const BBOX = { west: 69.1, east: 69.3, south: 41.2, north: 41.2 + 0.2 * Math.cos((41.3 * Math.PI) / 180) };
const DATES = ['2025-05-14', '2025-06-10', '2025-07-12', '2025-08-05', '2025-08-28', '2025-09-20'];
// Индексы дат: 1 = 10.06 (опорная, NDVI 0.52), 2 = 12.07 (0.56), 3 = 05.08 (0.60, здесь начинается снижение на участке)
const ZONE = { cx: 0.68 * N, cy: 0.35 * N, hw: 66, hh: 48, rot: (22 * Math.PI) / 180 };
const ZONE_THRESHOLD = -0.1; // демонстрационный порог выделения зоны (средний ΔNDVI)

// ---- детерминированный генератор ----
let seed = 20251;
const rnd = () => { seed |= 0; seed = (seed + 0x6d2b79f5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
const uni = (a, b) => a + (b - a) * rnd();

// ---- поля: Voronoi по джиттер-сетке ----
const CELL = 80, G = N / CELL;
const seeds = [];
for (let j = 0; j < G; j++) for (let i = 0; i < G; i++) {
  seeds.push({
    x: (i + uni(0.15, 0.85)) * CELL, y: (j + uni(0.15, 0.85)) * CELL,
    fallow: rnd() < 0.12, b: uni(0.3, 0.74), g1: uni(0.01, 0.07), h: uni(0.02, 0.09), gM: uni(0.1, 0.2), s4: uni(0.01, 0.05), s5: uni(0.07, 0.14),
  });
}
const owner = new Int16Array(N * N), edge = new Float32Array(N * N);
for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) {
  const ci = Math.floor(x / CELL), cj = Math.floor(y / CELL);
  let d1 = 1e9, d2 = 1e9, id = 0;
  for (let dj = -1; dj <= 1; dj++) for (let di = -1; di <= 1; di++) {
    const a = ci + di, b = cj + dj; if (a < 0 || b < 0 || a >= G || b >= G) continue;
    const s = seeds[b * G + a], d = Math.hypot(s.x - x, s.y - y);
    if (d < d1) { d2 = d1; d1 = d; id = b * G + a; } else if (d < d2) d2 = d;
  }
  owner[y * N + x] = id; edge[y * N + x] = d2 - d1;
}
// ---- гладкий шум ----
const grid = (n) => Array.from({ length: (n + 1) * (n + 1) }, () => rnd());
const vn = (g, n, x, y) => { const fx = x * n, fy = y * n, i = Math.floor(fx), j = Math.floor(fy), u = fx - i, v = fy - j, s = (t) => t * t * (3 - 2 * t), w = n + 1; const a = g[j * w + i], b = g[j * w + i + 1], c = g[(j + 1) * w + i], d = g[(j + 1) * w + i + 1]; return (a + (b - a) * s(u)) * (1 - s(v)) + (c + (d - c) * s(u)) * s(v); };
const g1 = grid(90), g2 = grid(28), gd = [grid(60), grid(60), grid(60)];
const riverY = (x) => 0.64 * N + 0.1 * N * Math.sin((x / N) * 5 + 0.8) + 0.18 * N * (x / N - 0.5);

const N2 = N * N;
const base = new Float32Array(N2), gA = new Float32Array(N2), gB = new Float32Array(N2), gM = new Float32Array(N2), gS4 = new Float32Array(N2), gS5 = new Float32Array(N2);
const water = new Uint8Array(N2), road = new Uint8Array(N2), w = new Float32Array(N2), zmask = new Uint8Array(N2);
const cos = Math.cos(ZONE.rot), sin = Math.sin(ZONE.rot);
for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) {
  const i = y * N + x, s = seeds[owner[i]], u = x / N, v = y / N;
  const tex = (vn(g1, 90, u * 0.999, v * 0.999) - 0.5) * 0.09 + (vn(g2, 28, u * 0.999, v * 0.999) - 0.5) * 0.12;
  let b = s.fallow ? 0.17 + tex * 0.5 : s.b + tex;
  let a = s.fallow ? 0.005 : s.g1, h = s.fallow ? 0.01 : s.h, m = s.fallow ? 0.02 : s.gM, s4 = s.fallow ? 0 : s.s4, s5 = s.fallow ? 0 : s.s5;
  if (edge[i] < 2.6) { b = 0.19; a = 0; h = 0; m = 0; s4 = 0; s5 = 0; road[i] = 1; }
  if (Math.abs(y - riverY(x)) < 7) { b = -0.08; a = 0; h = 0; m = 0; s4 = 0; s5 = 0; water[i] = 1; }
  base[i] = b; gA[i] = a; gB[i] = a + h; gM[i] = m; gS4[i] = s4; gS5[i] = s5;
  const dx = x - ZONE.cx, dy = y - ZONE.cy, uu = (dx * cos + dy * sin) / ZONE.hw, vv = (-dx * sin + dy * cos) / ZONE.hh;
  const q = Math.pow(Math.pow(Math.abs(uu), 4) + Math.pow(Math.abs(vv), 4), 0.25);
  if (q <= 1) zmask[i] = 1;
  const t = Math.min(1, Math.max(0, (q - 0.82) / 0.18));
  w[i] = water[i] || road[i] ? 0 : 1 - t * t * (3 - 2 * t);
}
// ---- пастбищные участки: контуры и маски (участок 1 совпадает с зоной снижения) ----
const PLOTS = [
  { id: 'plot-1', cx: ZONE.cx, cy: ZONE.cy, hw: ZONE.hw, hh: ZONE.hh, rot: 22 },
  { id: 'plot-2', cx: 140, cy: 150, hw: 60, hh: 50, rot: -10 },
  { id: 'plot-3', cx: 330, cy: 110, hw: 70, hh: 45, rot: 8 },
  { id: 'plot-4', cx: 180, cy: 380, hw: 64, hh: 52, rot: 15 },
  { id: 'plot-5', cx: 400, cy: 330, hw: 60, hh: 48, rot: -18 },
  { id: 'plot-6', cx: 690, cy: 120, hw: 62, hh: 50, rot: 10 },
  { id: 'plot-7', cx: 700, cy: 420, hw: 62, hh: 46, rot: -8 },
  { id: 'plot-8', cx: 200, cy: 650, hw: 70, hh: 50, rot: 6 },
  { id: 'plot-9', cx: 480, cy: 690, hw: 70, hh: 46, rot: -6 },
  { id: 'plot-10', cx: 700, cy: 640, hw: 64, hh: 50, rot: 12 },
];
const qOf = (p, x, y) => { const r = (p.rot * Math.PI) / 180, dx = x - p.cx, dy = y - p.cy; const u = (dx * Math.cos(r) + dy * Math.sin(r)) / p.hw, v = (-dx * Math.sin(r) + dy * Math.cos(r)) / p.hh; return Math.pow(Math.pow(Math.abs(u), 4) + Math.pow(Math.abs(v), 4), 0.25); };
const pmask = PLOTS.map(() => new Uint8Array(N2)), pweight = PLOTS.map(() => new Float32Array(N2));
PLOTS.forEach((p, k) => { for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) { const q = qOf(p, x, y), i = y * N + x; if (q <= 1) pmask[k][i] = 1; const t = Math.min(1, Math.max(0, (q - 0.82) / 0.18)); pweight[k][i] = 1 - t * t * (3 - 2 * t); } });
{ // участки не должны пересекаться
  for (let i = 0; i < N2; i++) { let c = 0; for (let k = 0; k < PLOTS.length; k++) c += pmask[k][i]; if (c > 1) throw new Error('Участки пересекаются'); }
}
// восстановленные участки позеленели после меры: добавляем рост ДО калибровки, чтобы общие средние остались прежними
const EXTRA = { 'plot-5': [0.05, 0.1], 'plot-7': [0.035, 0.07] };
PLOTS.forEach((p, k) => { const e = EXTRA[p.id]; if (!e) return; for (let i = 0; i < N2; i++) if (!water[i] && !road[i]) { gA[i] += e[0] * pweight[k][i]; gB[i] += e[1] * pweight[k][i]; } });

// постепенное снижение двух участков (вид: смешанная причина и ползучий перевыпас); нарастает как на участке 1
const DROPS = { 'plot-4': 0.09, 'plot-9': 0.11 };
const dropW = new Float32Array(N2);
PLOTS.forEach((p, k) => { const d = DROPS[p.id]; if (!d) return; for (let i = 0; i < N2; i++) if (!water[i] && !road[i]) dropW[i] += d * pweight[k][i]; });

const mean = (f, mask) => { let s = 0, c = 0; for (let i = 0; i < N2; i++) if (!mask || mask[i]) { s += f[i]; c++; } return s / c; };
const meanW = (mask) => mean(w, mask);

// ---- калибровка: 0.52 → 0.56 → 0.60, зона Δ(06-10→08-05) = −0.15 ----
const A0 = mean(base); const s0 = 0.52 - A0; for (let i = 0; i < N2; i++) base[i] += s0;
const mA = mean(gA), mB = mean(gB);
const c1 = 0.56 - 0.52 - mA; // сдвиг роста к 12.07
const Zg = mean(gB, zmask), Wm = meanW(null), Wz = meanW(zmask);
// d3 = base + gB + c3 − D·w ; mean = 0.60 ; zone Δ = Zg + c3 − D·Wz = −0.15
const Wd = mean(dropW);
const D = (Zg + 0.6 - (0.52 + mB) + 0.15 + Wd) / (Wz - Wm);
const c3 = 0.6 - 0.52 - mB + D * Wm + Wd;
const field = Array.from({ length: 6 }, () => new Float32Array(N2));
const noise = [0, 1, 2, 3, 4, 5].map((k) => (x, y) => (vn(gd[k % 3], 60, (x / N) * 0.999, (y / N) * 0.999) - 0.5) * 0.016 * (k > 2 ? 0.8 : 1));
const DEEPEN = [0, 0, 0, 1, 1.25, 1.5]; // снижение на участке нарастает после 05.08
for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) {
  const i = y * N + x, fixed = water[i] || road[i], g3 = gB[i] + c3;
  const v = [
    base[i] - gM[i] + noise[0](x, y),
    base[i] + noise[1](x, y),
    base[i] + gA[i] + c1 + noise[2](x, y),
    base[i] + g3 - D * DEEPEN[3] * w[i] - dropW[i] + noise[3](x, y),
    base[i] + g3 - gS4[i] - D * DEEPEN[4] * w[i] - dropW[i] * 1.2 + noise[4](x, y),
    base[i] + g3 - gS5[i] - D * DEEPEN[5] * w[i] - dropW[i] * 1.4 + noise[5](x, y),
  ];
  for (let k = 0; k < 6; k++) field[k][i] = fixed ? base[i] : v[k];
}

// ---- цвет и PNG ----
const stops = [[-0.1, [30, 70, 140]], [0.1, [150, 120, 80]], [0.25, [200, 170, 90]], [0.4, [222, 205, 90]], [0.55, [140, 190, 70]], [0.7, [50, 150, 60]], [0.85, [10, 100, 45]]];
const ramp = (v) => { if (v <= stops[0][0]) return stops[0][1]; for (let k = 1; k < stops.length; k++) if (v <= stops[k][0]) { const [a, ca] = stops[k - 1], [b, cb] = stops[k], t = (v - a) / (b - a); return ca.map((c, j) => Math.round(c + (cb[j] - c) * t)); } return stops[stops.length - 1][1]; };
const crcT = Array.from({ length: 256 }, (_, n) => { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; return c >>> 0; });
const crc32 = (b) => { let c = 0xffffffff; for (const x of b) c = crcT[(c ^ x) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
const chunk = (t, d) => { const l = Buffer.alloc(4); l.writeUInt32BE(d.length); const td = Buffer.concat([Buffer.from(t), d]); const c = Buffer.alloc(4); c.writeUInt32BE(crc32(td)); return Buffer.concat([l, td, c]); };
const png = (px, ch) => { const row = N * ch + 1, raw = Buffer.alloc(row * N); for (let y = 0; y < N; y++) { raw[y * row] = 0; px(y, (x, c) => { for (let k = 0; k < ch; k++) raw[y * row + 1 + x * ch + k] = c[k]; }); } const ih = Buffer.alloc(13); ih.writeUInt32BE(N, 0); ih.writeUInt32BE(N, 4); ih[8] = 8; ih[9] = ch === 4 ? 6 : 2; return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', ih), chunk('IDAT', deflateSync(raw, { level: 9 })), chunk('IEND', Buffer.alloc(0))]); };
const ndviPng = (f) => png((y, put) => { for (let x = 0; x < N; x++) put(x, ramp(f[y * N + x])); }, 3);
const changePng = (a, b) => png((y, put) => { for (let x = 0; x < N; x++) { const i = y * N + x, dec = a[i] - b[i]; if (dec < 0.05) put(x, [0, 0, 0, 0]); else put(x, [255, 70, 90, Math.round(255 * Math.min(0.85, 0.4 + (dec - 0.05) * 3))]); } }, 4);

// ---- координаты, зона, фикстуры ----
const lon = (px) => BBOX.west + (px / N) * (BBOX.east - BBOX.west);
const lat = (py) => BBOX.north - (py / N) * (BBOX.north - BBOX.south);
const zoneRing = Array.from({ length: 41 }, (_, k) => {
  const a = (k / 40) * Math.PI * 2, c = Math.cos(a), s = Math.sin(a);
  const r = 1 / Math.pow(Math.pow(Math.abs(c), 4) + Math.pow(Math.abs(s), 4), 0.25);
  const lx = c * r * ZONE.hw, ly = s * r * ZONE.hh;
  return [+lon(ZONE.cx + lx * cos - ly * sin).toFixed(6), +lat(ZONE.cy + lx * sin + ly * cos).toFixed(6)];
});
const r2 = (n) => Math.round(n * 100) / 100;
const write = (n, d, dir = PUB) => writeFileSync(new URL(n, dir), d);

const M = N / 2; // карта высот для 3D вдвое меньше
const grayPng = (f) => { const row = M + 1, raw = Buffer.alloc(row * M); for (let y = 0; y < M; y++) { for (let x = 0; x < M; x++) { let t = 0; for (let dy = 0; dy < 2; dy++) for (let dx = 0; dx < 2; dx++) t += f[(y * 2 + dy) * N + x * 2 + dx]; raw[y * row + 1 + x] = Math.max(0, Math.min(255, Math.round(((t / 4 + 0.1) / 1.0) * 255))); } } const ih = Buffer.alloc(13); ih.writeUInt32BE(M, 0); ih.writeUInt32BE(M, 4); ih[8] = 8; ih[9] = 0; return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk('IHDR', ih), chunk('IDAT', deflateSync(raw, { level: 9 })), chunk('IEND', Buffer.alloc(0))]); };
DATES.forEach((d, k) => { write(`ndvi-${d}.png`, ndviPng(field[k])); write(`ndvi-data-${d}.png`, grayPng(field[k])); });
const pairs = []; for (let a = 0; a < DATES.length; a++) for (let b = a + 1; b < DATES.length; b++) pairs.push([a, b]);
const series = DATES.map((date, k) => ({ date, territory: r2(mean(field[k])), zone: r2(mean(field[k], zmask)) }));
const boundary = { type: 'FeatureCollection', features: [{ type: 'Feature', properties: { id: 'demo-territory' }, geometry: { type: 'Polygon', coordinates: [[[BBOX.west, BBOX.north], [BBOX.east, BBOX.north], [BBOX.east, BBOX.south], [BBOX.west, BBOX.south], [BBOX.west, BBOX.north]]] } }] };
const source = { name: 'Спутниковые снимки NDVI', type: 'Растр NDVI', coverage: 'Вся территория, 800×800 пикселей', limitations: ['На значения NDVI влияют облачность и сезон съёмки.', 'Порог выделения зон: ΔNDVI ≤ −0,10.'] };

write('territory.json', JSON.stringify({ id: 'demo-territory', name: 'Район Ташкента', is_demo: true, bbox: [BBOX.west, BBOX.south, BBOX.east, BBOX.north], boundary, source }, null, 2), FIX);
write('dates.json', JSON.stringify({ dates: DATES.map((date) => ({ date, image: `/demo/ndvi-${date}.png`, data: `/demo/ndvi-data-${date}.png` })), pairs: pairs.map(([a, b]) => ({ from: DATES[a], to: DATES[b] })), recommended: { from: DATES[1], to: DATES[3] } }, null, 2), FIX);

const report = [];
for (const [a, b] of pairs) {
  const mb = mean(field[a]), ma = mean(field[b]);
  const zd = mean(field[b], zmask) - mean(field[a], zmask);
  const hasZone = zd <= ZONE_THRESHOLD;
  write(`change-${DATES[a]}_${DATES[b]}.png`, changePng(field[a], field[b]));
  const dto = {
    id: `an-${DATES[a]}_${DATES[b]}`, is_demo: true, pair: { from: DATES[a], to: DATES[b] },
    summary: { ndvi_before: r2(mb), ndvi_after: r2(ma) }, series,
    zones: hasZone ? [{ id: 'zone-1', label: 'Участок 1', ndvi_delta: r2(zd), geometry: { type: 'Polygon', coordinates: [zoneRing] } }] : [],
    assets: { before: `/demo/ndvi-${DATES[a]}.png`, after: `/demo/ndvi-${DATES[b]}.png`, change: `/demo/change-${DATES[a]}_${DATES[b]}.png` },
    bbox: [BBOX.west, BBOX.south, BBOX.east, BBOX.north], source,
  };
  write(`analysis-${DATES[a]}_${DATES[b]}.json`, JSON.stringify(dto, null, 2), FIX);
  report.push(`${DATES[a]} → ${DATES[b]}: ${r2(mb)} → ${r2(ma)} (${r2(ma - mb) >= 0 ? '+' : ''}${r2(ma - mb)}), зона ${hasZone ? r2(zd) : '—'}`);
}
console.log(report.join('\n'));

// ================= УЧАСТКИ: история 2019–2025, погода, выпас, вмешательства (ДЕМОНСТРАЦИОННЫЕ) =================
const rng2 = (a) => () => { a |= 0; a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
const R = rng2(777);
const gauss = () => Math.sqrt(-2 * Math.log(R() + 1e-9)) * Math.cos(2 * Math.PI * R());
const YEARS = [2019, 2020, 2021, 2022, 2023, 2024, 2025];
const WEATHER = [
  { year: 2019, precip_index: 5, temp_anomaly: 0.2 }, { year: 2020, precip_index: -8, temp_anomaly: 0.5 },
  { year: 2021, precip_index: -45, temp_anomaly: 1.8 }, { year: 2022, precip_index: -5, temp_anomaly: 0.4 },
  { year: 2023, precip_index: 18, temp_anomaly: -0.2 }, { year: 2024, precip_index: 2, temp_anomaly: 0.6 },
  { year: 2025, precip_index: -12, temp_anomaly: 0.7 },
];
const yearEffectRaw = (w) => 0.4 * (w.precip_index / 100) - 0.02 * w.temp_anomaly; // влияние погоды на NDVI (допущение; то же правило в analytics/config.ts)
const MEAN_EFFECT = WEATHER.filter((w) => w.year < 2025).reduce((a, w) => a + yearEffectRaw(w), 0) / 6;
const yearEffect = (w) => yearEffectRaw(w) - MEAN_EFFECT; // история центрирована: средний год = норма
const SEASON_W = [0.4, 0.8, 1, 1, 0.9, 0.7];
const PX_HA = (20.9 * 20.7) / 10000;
// Деградация истории (доля от нормы) и нагрузка выпаса по годам: сценарии трёх участков с мерами и участка 1
const DEGRADE = {
  'plot-5': (y) => (y <= 2022 ? 0.2 : y === 2023 ? 0.05 : 0),
  'plot-6': (y) => (y <= 2024 ? 0.15 : 0),
  'plot-7': (y) => (y <= 2021 ? 0.24 : y === 2022 ? 0.08 : y === 2023 ? 0.03 : 0.01),
};
const GRAZING = {
  'plot-1': (y) => (y === 2025 ? 0.9 : 0.4),
  'plot-5': (y) => (y <= 2022 ? 0.85 : 0.25),
  'plot-6': () => 0.8,
  'plot-7': (y) => (y <= 2021 ? 0.7 : 0.45),
  'plot-9': (y) => (y === 2025 ? 0.75 : 0.45),
  'plot-4': () => 0.5,
};
const INTERVENTIONS = {
  'plot-5': { date: '2023-04-20', kind: 'grazing_limit' },
  'plot-6': { date: '2024-04-15', kind: 'fencing' },
  'plot-7': { date: '2022-05-10', kind: 'reseeding' },
};
const MEASURES = {
  grazing_limit: { label: 'Ограничение выпаса и подсев трав', cost_per_ha: 18 },
  fencing: { label: 'Ограждение и водопой', cost_per_ha: 26 },
  reseeding: { label: 'Подсев трав', cost_per_ha: 22 },
  monitoring: { label: 'Наблюдение без вложений', cost_per_ha: 0 },
};
const terr = DATES.map((_, k) => mean(field[k]));
const mkRing = (p) => Array.from({ length: 41 }, (_, k) => {
  const a = (k / 40) * Math.PI * 2, c = Math.cos(a), sn = Math.sin(a), r = 1 / Math.pow(Math.pow(Math.abs(c), 4) + Math.pow(Math.abs(sn), 4), 0.25), rot = (p.rot * Math.PI) / 180;
  const lx = c * r * p.hw, ly = sn * r * p.hh;
  return [+lon(p.cx + lx * Math.cos(rot) - ly * Math.sin(rot)).toFixed(6), +lat(p.cy + lx * Math.sin(rot) + ly * Math.cos(rot)).toFixed(6)];
});
const plotsOut = PLOTS.map((p, k) => {
  const stat = (f, m) => { let sm = 0, c = 0; for (let i = 0; i < N2; i++) if (m[i] && !water[i] && !road[i]) { sm += f[i]; c++; } return { mean: sm / c, n: c }; };
  const obs = DATES.map((_, d) => stat(field[d], pmask[k]).mean);
  const px = stat(field[0], pmask[k]).n;
  // резкость границы: изменение 06-10 → 05-08 снаружи (кольцо) минус внутри
  const ring = new Uint8Array(N2);
  for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) { const q = qOf(p, x, y); if (q > 1 && q <= 1.35) ring[y * N + x] = 1; }
  const delta = new Float32Array(N2); for (let i = 0; i < N2; i++) delta[i] = field[3][i] - field[1][i];
  const contrast = stat(delta, ring).mean - stat(delta, pmask[k]).mean;
  const clim = DATES.map((_, d) => terr[d] * (obs[1] / terr[1]));
  const history = YEARS.map((y) => {
    if (y === 2025) return { year: y, values: obs.map((v) => +v.toFixed(3)) };
    const w = WEATHER.find((x) => x.year === y), deg = DEGRADE[p.id] ? DEGRADE[p.id](y) : 0;
    return { year: y, values: clim.map((c, d) => +Math.max(0.02, c * (1 + yearEffect(w) * SEASON_W[d]) * (1 - deg * (d === 0 ? 0.6 : 1)) + gauss() * 0.012).toFixed(3)) };
  });
  const gBase = 0.3 + R() * 0.3;
  const grazing = YEARS.map((y) => ({ year: y, value: +Math.min(1, Math.max(0, (GRAZING[p.id] ? GRAZING[p.id](y) : gBase) + (GRAZING[p.id] ? 0 : gauss() * 0.03))).toFixed(2) }));
  return {
    id: p.id, name: `Участок ${k + 1}`, area_ha: Math.round(px * PX_HA), geometry: { type: 'Polygon', coordinates: [mkRing(p)] },
    history, grazing, water_km: p.id === 'plot-1' ? 0.6 : +(0.4 + R() * 4.1).toFixed(1), contrast: +contrast.toFixed(3),
    intervention: INTERVENTIONS[p.id] ?? null,
  };
});
write('plots.json', JSON.stringify({ is_demo: true, years: YEARS, dates: DATES.map((d) => d.slice(5)), weather: WEATHER, measures: MEASURES, plots: plotsOut, source: { ...source, name: 'Участки территории', limitations: ['История 2019–2024, погода, выпас и меры — исходные данные расчёта.', 'Значения 2025 года взяты из растров NDVI.', 'Пороги и стоимости мер — расчётные допущения.'] } }, null, 1), FIX);
console.log('\nУчастки:');
for (const p of plotsOut) { const h25 = p.history.find((h) => h.year === 2025).values, sum = (v) => (v[2] + v[3] + v[4]) / 3; console.log(p.id, p.area_ha + ' га', 'лето2025', sum(h25).toFixed(3), 'контраст', p.contrast, p.intervention ? p.intervention.kind : ''); }

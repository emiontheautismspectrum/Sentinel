import * as THREE from 'three';

const canvas = (w: number, h: number) => {
  const c = document.createElement('canvas');
  c.width = w; c.height = h;
  return { c, ctx: c.getContext('2d')! };
};

/** Радиальный градиент для свечения и бликов. */
export function radialTexture(stops: [number, string][], size = 256): THREE.CanvasTexture {
  const { c, ctx } = canvas(size, size);
  const g = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  stops.forEach(([o, col]) => g.addColorStop(o, col));
  ctx.fillStyle = g; ctx.fillRect(0, 0, size, size);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t;
}

/** Кольцо для «призраков» линзового блика. */
export function ringTexture(size = 256): THREE.CanvasTexture {
  const { c, ctx } = canvas(size, size);
  const g = ctx.createRadialGradient(size / 2, size / 2, size * 0.28, size / 2, size / 2, size / 2);
  g.addColorStop(0, 'rgba(255,255,255,0)'); g.addColorStop(0.7, 'rgba(255,255,255,0.55)'); g.addColorStop(0.85, 'rgba(255,255,255,0.18)'); g.addColorStop(1, 'rgba(255,255,255,0)');
  ctx.fillStyle = g; ctx.fillRect(0, 0, size, size);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t;
}

/** Горизонтальная анаморфная вспышка. */
export function streakTexture(): THREE.CanvasTexture {
  const { c, ctx } = canvas(512, 64);
  const g = ctx.createLinearGradient(0, 0, 512, 0);
  g.addColorStop(0, 'rgba(255,200,140,0)'); g.addColorStop(0.5, 'rgba(255,235,200,0.95)'); g.addColorStop(1, 'rgba(255,200,140,0)');
  ctx.fillStyle = g; ctx.fillRect(0, 0, 512, 64);
  const v = ctx.createLinearGradient(0, 0, 0, 64);
  v.addColorStop(0, 'rgba(0,0,0,1)'); v.addColorStop(0.5, 'rgba(0,0,0,0)'); v.addColorStop(1, 'rgba(0,0,0,1)');
  ctx.globalCompositeOperation = 'destination-out'; ctx.fillStyle = v; ctx.fillRect(0, 0, 512, 64);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; return t;
}

/** Солнечная панель: тёмные кремниевые элементы со скошенными углами, шины и подложка. */
export function solarCellTexture(cols = 8, rows = 12): THREE.CanvasTexture {
  const W = 1024, H = Math.round((W * rows) / cols * 0.92);
  const { c, ctx } = canvas(W, H);
  ctx.fillStyle = '#7d8896'; ctx.fillRect(0, 0, W, H); // серебристая подложка в зазорах
  const pad = 14, cw = (W - pad * 2) / cols, ch = (H - pad * 2) / rows, gap = 5, cut = 9;
  for (let j = 0; j < rows; j++) for (let i = 0; i < cols; i++) {
    const x = pad + i * cw + gap / 2, y = pad + j * ch + gap / 2, w = cw - gap, h = ch - gap;
    const g = ctx.createLinearGradient(x, y, x + w, y + h);
    const k = ((i * 7 + j * 3) % 5) / 5; // небольшой разброс тона от элемента к элементу
    g.addColorStop(0, `rgb(${10 + k * 6}, ${28 + k * 8}, ${62 + k * 10})`); g.addColorStop(1, `rgb(${6 + k * 4}, ${18 + k * 6}, ${44 + k * 8})`);
    ctx.fillStyle = g;
    ctx.beginPath(); ctx.moveTo(x + cut, y); ctx.lineTo(x + w - cut, y); ctx.lineTo(x + w, y + cut); ctx.lineTo(x + w, y + h - cut); ctx.lineTo(x + w - cut, y + h); ctx.lineTo(x + cut, y + h); ctx.lineTo(x, y + h - cut); ctx.lineTo(x, y + cut); ctx.closePath(); ctx.fill();
    ctx.strokeStyle = 'rgba(190,205,225,0.55)'; ctx.lineWidth = 1.4;
    for (let b = 1; b <= 3; b++) { const bx = x + (w * b) / 4; ctx.beginPath(); ctx.moveTo(bx, y + 2); ctx.lineTo(bx, y + h - 2); ctx.stroke(); }
    ctx.strokeStyle = 'rgba(140,170,220,0.12)'; ctx.lineWidth = 0.8;
    for (let f = 1; f < 18; f++) { const fy = y + (h * f) / 18; ctx.beginPath(); ctx.moveTo(x + 3, fy); ctx.lineTo(x + w - 3, fy); ctx.stroke(); }
  }
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 16; return t;
}

/** Мятая фольга: карта неровностей для золотой термоизоляции корпуса. */
export function foilBumpTexture(): THREE.CanvasTexture {
  const S = 512, { c, ctx } = canvas(S, S), tmp = canvas(S, S);
  tmp.ctx.fillStyle = '#808080'; tmp.ctx.fillRect(0, 0, S, S);
  let seed = 7; const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  for (let i = 0; i < 2600; i++) {
    const x = rnd() * S, y = rnd() * S, a = rnd() * Math.PI, l = 10 + rnd() * 46, v = 70 + rnd() * 120;
    tmp.ctx.strokeStyle = `rgb(${v},${v},${v})`; tmp.ctx.lineWidth = 1 + rnd() * 3.5;
    tmp.ctx.beginPath(); tmp.ctx.moveTo(x, y); tmp.ctx.lineTo(x + Math.cos(a) * l, y + Math.sin(a) * l); tmp.ctx.stroke();
  }
  ctx.filter = 'blur(1.6px)'; ctx.drawImage(tmp.c, 0, 0);
  const t = new THREE.CanvasTexture(c); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(2, 2); t.anisotropy = 8; return t;
}

/** Белые радиаторные панели с жалюзи. */
export function louverTexture(): THREE.CanvasTexture {
  const S = 512, { c, ctx } = canvas(S, S);
  ctx.fillStyle = '#e7ebf0'; ctx.fillRect(0, 0, S, S);
  for (let y = 8; y < S; y += 12) { ctx.fillStyle = 'rgba(70,82,98,0.32)'; ctx.fillRect(0, y, S, 2.4); ctx.fillStyle = 'rgba(255,255,255,0.55)'; ctx.fillRect(0, y + 2.4, S, 1.6); }
  ctx.strokeStyle = 'rgba(70,82,98,0.4)'; ctx.lineWidth = 3; ctx.strokeRect(6, 6, S - 12, S - 12);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; return t;
}

/** Эмблема миссии: полоса цветов флага Узбекистана, название и орбитальная дуга. */
export function missionPatchTexture(): THREE.CanvasTexture {
  const W = 680, H = 400, { c, ctx } = canvas(W, H);
  ctx.fillStyle = '#0a1230'; ctx.fillRect(0, 0, W, H);
  ctx.strokeStyle = '#d9e3ff'; ctx.lineWidth = 8; ctx.strokeRect(10, 10, W - 20, H - 20);
  // флаг: синий, белый, зелёный, красные разделители
  const fy = 46, fh = 46, fw = W - 120, fx = 60;
  [['#1eb4e8', 0], ['#ce1126', 1], ['#ffffff', 2], ['#ce1126', 3], ['#1eb53a', 4]].forEach(([col, i]) => {
    const hh = i === 1 || i === 3 ? 4 : fh / 3; const y = fy + (i === 0 ? 0 : i === 1 ? fh / 3 : i === 2 ? fh / 3 + 4 : i === 3 ? fh / 3 * 2 + 4 : fh / 3 * 2 + 8);
    ctx.fillStyle = col as string; ctx.fillRect(fx, y, fw, hh);
  });
  ctx.fillStyle = '#fff'; ctx.font = '700 104px system-ui, sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText('TERRAXIS', W / 2, 190);
  ctx.strokeStyle = '#DA7B93'; ctx.lineWidth = 6; ctx.beginPath(); ctx.ellipse(W / 2, 290, 250, 46, -0.06, 0.1, Math.PI - 0.1); ctx.stroke();
  ctx.fillStyle = '#E5675C'; ctx.beginPath(); ctx.arc(W / 2 + 232, 300, 13, 0, 6.283); ctx.fill();
  ctx.fillStyle = '#C9D3D2'; ctx.font = '500 36px system-ui, sans-serif'; ctx.fillText('NDVI · EARTH OBSERVATION', W / 2, 352);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; return t;
}

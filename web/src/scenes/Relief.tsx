import { useEffect, useMemo, useRef, useState } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { animate } from 'motion';
import { Play, Crosshair } from 'lucide-react';
import type { BBox } from '@/entities/territory/model';
import { Button } from '@/shared/ui/Button';
import { useT } from '@/shared/i18n';
import { env } from '@/shared/config/env';
import { currentTier } from '@/shared/lib/device';

const G = currentTier() === 'high' ? 200 : 120; // ячеек по стороне (на слабых устройствах реже)
const SCALE = 0.4; // высота на единицу NDVI
const SMOOTH = 9; // радиус сглаживания высот в пикселях карты данных: резкие границы полей становятся склонами
const reduced = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

/** Читает 8-битную карту NDVI (значение = (ndvi + 0.1) * 255) в массив чисел NDVI. */
async function loadNdvi(url: string): Promise<{ data: Float32Array; size: number }> {
  const img = new Image();
  img.src = url;
  await img.decode();
  const c = document.createElement('canvas');
  c.width = img.width; c.height = img.height;
  const ctx = c.getContext('2d', { willReadFrequently: true })!;
  ctx.drawImage(img, 0, 0);
  const px = ctx.getImageData(0, 0, img.width, img.height).data;
  const data = new Float32Array(img.width * img.height);
  // Демо-карта: (ndvi + 0.1) * 255. Карта бэкенда: round((ndvi + 1) / 2 * 254), 255 — нет данных.
  for (let i = 0; i < data.length; i++) {
    const v = px[i * 4];
    data[i] = env.live ? (v === 255 ? -0.1 : (v / 254) * 2 - 1) : v / 255 - 0.1;
  }
  return { data, size: img.width };
}

/** Двойное «ящичное» размытие по двум осям — дёшево и достаточно гладко для высот. */
function blur(src: Float32Array, size: number, r: number): Float32Array {
  let a = Float32Array.from(src);
  const pass = (inp: Float32Array, horizontal: boolean) => {
    const out = new Float32Array(inp.length);
    for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
      let t = 0, c = 0;
      for (let k = -r; k <= r; k++) { const xx = horizontal ? Math.min(size - 1, Math.max(0, x + k)) : x, yy = horizontal ? y : Math.min(size - 1, Math.max(0, y + k)); t += inp[yy * size + xx]; c++; }
      out[y * size + x] = t / c;
    }
    return out;
  };
  for (let i = 0; i < 2; i++) { a = pass(a, true); a = pass(a, false); }
  return a;
}

const pointInRing = (x: number, y: number, ring: number[][]) => {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i], [xj, yj] = ring[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
};

/** Расстояние от точки до контура: отрицательное внутри. Интерполяция по треугольникам даёт гладкую границу участка. */
function signedDistance(x: number, y: number, ring: number[][]): number {
  let d = 1e9;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [ax, ay] = ring[j], [bx, by] = ring[i], dx = bx - ax, dy = by - ay;
    const t = Math.max(0, Math.min(1, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy || 1)));
    d = Math.min(d, Math.hypot(x - (ax + t * dx), y - (ay + t * dy)));
  }
  return pointInRing(x, y, ring) ? -d : d;
}

const vertex = /* glsl */ `
attribute float aH0; attribute float aH1; attribute float aC0; attribute float aC1; attribute float aSkirt; attribute float aZone;
uniform float uMix; uniform float uScale;
varying float vN; varying vec3 vPos; varying float vSkirt; varying float vZone;
void main() {
  float n = mix(aH0, aH1, uMix);
  vN = mix(aC0, aC1, uMix); vSkirt = aSkirt; vZone = aZone;
  float h = max(n, 0.0) * uScale;
  if (aSkirt > 0.5) h = -0.07;
  vec3 p = vec3(position.x, h, position.z);
  vPos = p;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0);
}`;

const fragment = /* glsl */ `
varying float vN; varying vec3 vPos; varying float vSkirt; varying float vZone;
uniform float uZoneOn;
vec3 ramp(float v) {
  vec3 c0 = vec3(30., 70., 140.) / 255.; vec3 c1 = vec3(150., 120., 80.) / 255.; vec3 c2 = vec3(200., 170., 90.) / 255.;
  vec3 c3 = vec3(222., 205., 90.) / 255.; vec3 c4 = vec3(140., 190., 70.) / 255.; vec3 c5 = vec3(50., 150., 60.) / 255.; vec3 c6 = vec3(10., 100., 45.) / 255.;
  if (v < 0.1) return mix(c0, c1, clamp((v + 0.1) / 0.2, 0., 1.));
  if (v < 0.25) return mix(c1, c2, (v - 0.1) / 0.15);
  if (v < 0.4) return mix(c2, c3, (v - 0.25) / 0.15);
  if (v < 0.55) return mix(c3, c4, (v - 0.4) / 0.15);
  if (v < 0.7) return mix(c4, c5, (v - 0.55) / 0.15);
  return mix(c5, c6, clamp((v - 0.7) / 0.15, 0., 1.));
}
void main() {
  vec3 col;
  if (vSkirt > 0.5) { col = vec3(0.07, 0.09, 0.08); }
  else {
    col = ramp(vN);
    vec3 n = normalize(cross(dFdx(vPos), dFdy(vPos)));
    if (n.y < 0.) n = -n;
    float l = clamp(dot(n, normalize(vec3(-0.6, 1.0, 0.5))), 0., 1.);
    col *= 0.5 + 0.65 * l;
    // vZone — расстояние до контура участка (минус внутри): линия на нуле и лёгкая заливка внутри
    float edge = (1.0 - smoothstep(0.0012, 0.0034, abs(vZone))) * uZoneOn;
    float fill = (1.0 - smoothstep(-0.004, 0.0, vZone)) * 0.16 * uZoneOn;
    col = mix(col, vec3(1.0, 0.42, 0.34), clamp(edge + fill, 0., 1.));
  }
  gl_FragColor = vec4(col, 1.0);
}`;

interface SceneProps { a: Float32Array; b: Float32Array; ca: Float32Array; cb: Float32Array; size: number; ring: number[][]; mix: React.MutableRefObject<number>; goal: React.MutableRefObject<number>; zoneOn: boolean; zoneXZ: [number, number] | null }

function Terrain({ a, b, ca, cb, size, ring, mix, zoneOn }: SceneProps) {
  const geo = useMemo(() => {
    const V = (G + 1) * (G + 1);
    const pos: number[] = [], h0: number[] = [], h1: number[] = [], c0: number[] = [], c1: number[] = [], sk: number[] = [], zn: number[] = [], idx: number[] = [];
    const sample = (arr: Float32Array, i: number, j: number) => arr[Math.min(size - 1, Math.round((j / G) * (size - 1))) * size + Math.min(size - 1, Math.round((i / G) * (size - 1)))];
    for (let j = 0; j <= G; j++) for (let i = 0; i <= G; i++) {
      pos.push((i / G) * 2 - 1, 0, (j / G) * 2 - 1);
      h0.push(sample(a, i, j)); h1.push(sample(b, i, j)); c0.push(sample(ca, i, j)); c1.push(sample(cb, i, j)); sk.push(0);
      zn.push(ring.length ? signedDistance(i / G, j / G, ring) : 1);
    }
    for (let j = 0; j < G; j++) for (let i = 0; i < G; i++) { const k = j * (G + 1) + i; idx.push(k, k + 1, k + G + 1, k + 1, k + G + 2, k + G + 1); }
    // юбка по периметру: рельеф выглядит как срез земли, а не парящий лист
    const edge = (get: (t: number) => number) => {
      const base = pos.length / 3;
      for (let t = 0; t <= G; t++) {
        const k = get(t);
        pos.push(pos[k * 3], 0, pos[k * 3 + 2]); h0.push(h0[k]); h1.push(h1[k]); c0.push(c0[k]); c1.push(c1[k]); sk.push(0); zn.push(1);
        pos.push(pos[k * 3], 0, pos[k * 3 + 2]); h0.push(h0[k]); h1.push(h1[k]); c0.push(c0[k]); c1.push(c1[k]); sk.push(1); zn.push(1);
      }
      for (let t = 0; t < G; t++) { const q = base + t * 2; idx.push(q, q + 1, q + 2, q + 1, q + 3, q + 2); }
    };
    edge((t) => t); edge((t) => G * (G + 1) + t); edge((t) => t * (G + 1)); edge((t) => t * (G + 1) + G);
    void V;
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute('aH0', new THREE.Float32BufferAttribute(h0, 1));
    g.setAttribute('aH1', new THREE.Float32BufferAttribute(h1, 1));
    g.setAttribute('aC0', new THREE.Float32BufferAttribute(c0, 1));
    g.setAttribute('aC1', new THREE.Float32BufferAttribute(c1, 1));
    g.setAttribute('aSkirt', new THREE.Float32BufferAttribute(sk, 1));
    g.setAttribute('aZone', new THREE.Float32BufferAttribute(zn, 1));
    g.setIndex(idx);
    return g;
  }, [a, b, ca, cb, size, ring]);
  const mat = useRef<THREE.ShaderMaterial>(null);
  useFrame(() => { if (mat.current) { mat.current.uniforms.uMix.value = mix.current; mat.current.uniforms.uZoneOn.value = zoneOn ? 1 : 0; } });
  return (
    <mesh geometry={geo} frustumCulled={false}>
      <shaderMaterial ref={mat} vertexShader={vertex} fragmentShader={fragment} side={THREE.DoubleSide} uniforms={{ uMix: { value: 0 }, uScale: { value: SCALE }, uZoneOn: { value: 1 } }} />
    </mesh>
  );
}

function Rig({ zoneXZ, goal }: { zoneXZ: [number, number] | null; goal: React.MutableRefObject<number> }) {
  const { camera, gl } = useThree();
  const controls = useRef<OrbitControls | null>(null);
  const fly = useRef({ t: 1, from: new THREE.Vector3(), to: new THREE.Vector3(), tFrom: new THREE.Vector3(), tTo: new THREE.Vector3() });
  const last = useRef(0);
  useEffect(() => {
    camera.position.set(1.8, 1.45, 2.2);
    const c = new OrbitControls(camera, gl.domElement);
    c.enableDamping = true; c.dampingFactor = 0.08; c.maxPolarAngle = Math.PI * 0.47; c.minDistance = 0.9; c.maxDistance = 5; c.target.set(0, 0.1, 0);
    c.autoRotate = !reduced(); c.autoRotateSpeed = 0.35;
    c.addEventListener('start', () => { c.autoRotate = false; });
    controls.current = c;
    return () => c.dispose();
  }, [camera, gl]);
  useFrame((_, dt) => {
    const c = controls.current; if (!c) return;
    if (goal.current !== last.current && zoneXZ) { // «К участку»: плавный подлёт
      last.current = goal.current; const f = fly.current;
      f.from.copy(camera.position); f.tFrom.copy(c.target);
      f.tTo.set(zoneXZ[0], 0.2, zoneXZ[1]); f.to.set(zoneXZ[0] + 0.3, 0.55, zoneXZ[1] + 0.75); f.t = 0; c.autoRotate = false;
    }
    const f = fly.current;
    if (f.t < 1) { f.t = Math.min(1, f.t + dt / 1.3); const e = f.t < 0.5 ? 4 * f.t ** 3 : 1 - (-2 * f.t + 2) ** 3 / 2; camera.position.lerpVectors(f.from, f.to, e); c.target.lerpVectors(f.tFrom, f.tTo, e); }
    c.update();
  });
  return null;
}

export interface ReliefProps {
  fromData: string;
  toData: string;
  labels: { before: string; after: string };
  bbox: BBox;
  /** Контур участка в координатах карты (долгота, широта). */
  ring: number[][] | null;
  zoneLabel?: string;
}

export default function Relief({ fromData, toData, labels, bbox, ring, zoneLabel }: ReliefProps) {
  const { t } = useT();
  const [arrays, setArrays] = useState<{ a: Float32Array; b: Float32Array; ca: Float32Array; cb: Float32Array; size: number } | null>(null);
  const [error, setError] = useState(false);
  const [mixV, setMixV] = useState(0);
  const mix = useRef(0), goal = useRef(0);
  const [w, s, e, n] = bbox;
  const uvRing = useMemo(() => (ring ?? []).map(([x, y]) => [(x - w) / (e - w), (n - y) / (n - s)]), [ring, w, s, e, n]);
  const zoneXZ = useMemo<[number, number] | null>(() => {
    if (!uvRing.length) return null;
    const cx = uvRing.reduce((t, p) => t + p[0], 0) / uvRing.length, cy = uvRing.reduce((t, p) => t + p[1], 0) / uvRing.length;
    return [cx * 2 - 1, cy * 2 - 1];
  }, [uvRing]);

  useEffect(() => {
    let alive = true;
    Promise.all([loadNdvi(fromData), loadNdvi(toData)]).then(([a, b]) => { if (alive) setArrays({ a: blur(a.data, a.size, SMOOTH), b: blur(b.data, b.size, SMOOTH), ca: a.data, cb: b.data, size: a.size }); }).catch(() => alive && setError(true));
    return () => { alive = false; };
  }, [fromData, toData]);

  const set = (v: number) => { mix.current = v; setMixV(v); };
  const play = () => {
    set(0);
    if (reduced()) { set(1); return; }
    animate(0, 1, { duration: 2.6, ease: [0.77, 0, 0.175, 1], onUpdate: set });
  };
  // При открытии 3D один раз проигрываем смену «До → После».
  useEffect(() => { if (arrays) { const t = setTimeout(play, 600); return () => clearTimeout(t); } }, [arrays]); // eslint-disable-line

  if (error) return <div role="alert" className="grid size-full place-items-center text-sm text-fg-2">{t('pages.reliefFailed')}</div>;
  return (
    <div className="relative size-full bg-bg">
      {arrays ? (
        <Canvas dpr={currentTier() === 'high' ? [1, 1.5] : 1} camera={{ fov: 38, near: 0.05, far: 50 }} gl={{ antialias: currentTier() === 'high' }} aria-label={t('pages.reliefAria')}>
          <Terrain {...arrays} ring={uvRing} mix={mix} goal={goal} zoneOn zoneXZ={zoneXZ} />
          <Rig zoneXZ={zoneXZ} goal={goal} />
        </Canvas>
      ) : (
        <div className="grid size-full place-items-center text-sm text-fg-2" aria-busy="true">{t('pages.reliefBuilding')}</div>
      )}

      <div className="absolute inset-x-0 bottom-4 z-10 mx-auto flex w-[min(420px,calc(100%-2rem))] flex-col gap-2 rounded-lg bg-bg-0/90 p-3 shadow-float">
        <div className="flex items-center gap-3 text-xs">
          <span className={mixV < 0.5 ? 'text-fg-1' : 'text-fg-3'}>{t('workspace.beforeTag', { label: labels.before })}</span>
          <input type="range" name="season-mix" autoComplete="off" min={0} max={1} step={0.01} value={mixV} onChange={(ev) => set(Number(ev.target.value))} aria-label={t('pages.reliefMix')} className="h-1 flex-1 cursor-pointer accent-[var(--color-straw)]" />
          <span className={mixV >= 0.5 ? 'text-fg-1' : 'text-fg-3'}>{t('workspace.afterTag', { label: labels.after })}</span>
        </div>
        <div className="flex items-center gap-2">
          <Button size="sm" variant="outline" onClick={play}><Play className="size-3.5" />{t('pages.reliefPlay')}</Button>
          {zoneXZ && <Button size="sm" variant="outline" onClick={() => { goal.current += 1; }}><Crosshair className="size-3.5" />{t('pages.reliefToZone')}{zoneLabel ? ` · ${zoneLabel}` : ''}</Button>}
        </div>
      </div>
      <p className="pointer-events-none absolute top-4 right-4 left-4 text-right text-xs text-fg-2 md:left-auto md:max-w-60">{t('pages.reliefHint')}</p>
    </div>
  );
}

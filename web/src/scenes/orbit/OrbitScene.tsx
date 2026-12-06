import { P } from '@/shared/lib/palette';
import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import * as THREE from 'three';
import { Earth } from './Earth';
import { Moon, Stars, Sun } from './Sky';
import { TripoSatellite, LOCAL_MODEL_URL, setupLoader } from './TripoSatellite';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { useLoader } from '@react-three/fiber';
// Процедурный спутник нужен только если файла модели нет: грузим его по требованию вместе с его текстурами
const Satellite = lazy(() => import('./Satellite').then((m) => ({ default: m.Satellite })));
import { ErrorBoundary } from '@/shared/ui/ErrorBoundary';
import { Beam } from './Beam';
import { LIGHT_DIR, type OrbitCtl } from './ctl';
import type { BeaconId } from './geo';
import { makeEnvironment } from './env';

/** Отражения на металле и стекле спутника. */
function Environment() {
  const { gl, scene } = useThree();
  useEffect(() => {
    const tex = makeEnvironment(gl);
    scene.environment = tex.texture;
    scene.environmentIntensity = 1;
    return () => {
      scene.environment = null;
      tex.dispose();
    };
  }, [gl, scene]);
  return null;
}

const ease = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
const LABEL_IDS: BeaconId[] = ['tashkent'];
// Подписи разнесены, чтобы не накладывались: справа, слева и справа-выше
const LABEL_SHIFT: Record<BeaconId, string> = { tashkent: 'translate(14px, -70%)' };

/** Есть ли файл модели. Проверяем один раз; SPA-сервер на отсутствующий файл отдаёт HTML, его не принимаем за модель. */
let modelCheck: Promise<boolean> | undefined;
const hasModel = () =>
  (modelCheck ??= fetch(LOCAL_MODEL_URL, { method: 'HEAD' })
    .then((r) => r.ok && !(r.headers.get('content-type') ?? '').includes('text/html'))
    .catch(() => false));
// Загрузка модели стартует вместе с чанком сцены, параллельно текстурам Земли и инициализации WebGL
if (typeof window !== 'undefined') void hasModel().then((ok) => { if (ok) useLoader.preload(GLTFLoader, LOCAL_MODEL_URL, setupLoader); });

type ModelState = 'checking' | 'glb' | 'procedural';
function SatelliteModel({ ctl, lite }: { ctl: OrbitCtl; lite: boolean }) {
  const [state, setState] = useState<ModelState>('checking');
  useEffect(() => { let on = true; void hasModel().then((v) => on && setState(v ? 'glb' : 'procedural')); return () => { on = false; }; }, []);
  // Пока файл проверяется или грузится, ничего не показываем: процедурную модель с её текстурами не тянем зря
  if (state === 'checking') return null;
  return state === 'glb'
    ? <Suspense fallback={null}><TripoSatellite ctl={ctl} url={LOCAL_MODEL_URL} /></Suspense>
    : <Suspense fallback={null}><Satellite ctl={ctl} lite={lite} /></Suspense>;
}

/**
 * Отрисовка кадров 3D. Свой requestAnimationFrame регистрируется после gsap.ticker, поэтому в каждом кадре порядок такой:
 * Lenis двигает страницу → ScrollTrigger обновляет камеру → рисуем сцену. Время берём из метки кадра браузера (она одна на всех
 * и точная). Раньше в advance уходили миллисекунды вместо секунд: часы сцены шли в 1000 раз быстрее, отсюда дрожь спутника и Луны.
 */
function FrameDriver({ active }: { active: boolean }) {
  const advance = useThree((s) => s.advance);
  useEffect(() => {
    if (!active) return;
    let id = 0;
    // В режиме frameloop="never" R3F ждёт время в СЕКУНДАХ (метка rAF приходит в миллисекундах)
    const loop = (t: number) => { advance(t / 1000); id = requestAnimationFrame(loop); };
    id = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(id);
  }, [active, advance]);
  return null;
}

/** Монтируется только после загрузки Земли (в одной границе Suspense с ней). */
function Ready({ onReady }: { onReady?: () => void }) {
  useEffect(() => { onReady?.(); }, [onReady]);
  return null;
}

/** Камера: лёгкий параллакс от мыши, наклон к карте при прокрутке и подлёт к Ташкенту. */
function Rig({ ctl, onLowFps }: { ctl: OrbitCtl; onLowFps?: () => void }) {
  const sm = useRef({ x: 0, y: 0 });
  const look = useRef(new THREE.Vector3());
  const pos = useRef(new THREE.Vector3());
  const tmp = useRef(new THREE.Vector3());
  const fps = useRef({ n: 0, t: 0, slow: 0 });
  const setDpr = useThree((st) => st.setDpr);

  useFrame(({ camera, size }, dt) => {
    const c = camera as THREE.PerspectiveCamera;
    const f = fps.current;
    // Скрытая вкладка и провалы больше 0,25 с (браузер придержал кадры) в замер не идут: это не «слабое железо»
    if (document.hidden || dt > 0.25) { f.n = 0; f.t = 0; }
    else {
      f.n += 1;
      f.t += dt;
      // Адаптивное разрешение: если кадры идут медленно, снижаем плотность пикселей (сцена остаётся той же)
      if (f.n >= 90) {
        const rate = f.n / f.t;
        if (rate < 45) setDpr(1);
        f.n = 0; f.t = 0;
        // Перезапуск сцены в лёгком виде: только если совсем медленно две проверки подряд
        f.slow = rate < 18 ? f.slow + 1 : 0;
        if (f.slow >= 2) { f.slow = 0; onLowFps?.(); }
      }
    }

    sm.current.x += (ctl.pointer.x - sm.current.x) * Math.min(1, dt * 2.5);
    sm.current.y += (ctl.pointer.y - sm.current.y) * Math.min(1, dt * 2.5);
    const aspect = size.width / size.height,
      s = ctl.scroll,
      d = ease(Math.min(1, ctl.dive));
    const baseFov = aspect < 0.9 ? 66 : aspect < 1.4 ? 52 : 40;
    pos.current.set(sm.current.x * 0.45, 0.5 + sm.current.y * 0.25 - s * 3.1, 12 - s * 3.4);
    look.current.set(sm.current.x * 0.15, 0.2 - s * 2.3 + (aspect < 0.9 ? 2.3 : 0), 0); // на узком экране сцена ниже, текст сверху
    if (d > 0) {
      const t = ctl.beacon.tashkent;
      tmp.current.set(t.x + 0.25, t.y + 1.15, t.z + 3.1);
      pos.current.lerp(tmp.current, d);
      look.current.lerp(t, d);
    }
    c.position.copy(pos.current);
    c.lookAt(look.current);
    c.fov = baseFov - d * 16;
    c.updateProjectionMatrix();

    // Подписи маяков: проекция мировых координат на экран, без setState
    for (const id of LABEL_IDS) {
      const el = ctl.labels[id];
      if (!el) continue;
      tmp.current.copy(ctl.beacon[id]);
      tmp.current.y += 0.62;
      tmp.current.project(c);
      const visible = tmp.current.z < 1 && d < 0.6 && s < 0.7;
      el.style.opacity = visible ? '1' : '0';
      const sx = (tmp.current.x * 0.5 + 0.5) * size.width,
        left = sx > size.width - 190; // подпись уходит влево, если не помещается справа
      el.style.transform = `translate3d(${sx.toFixed(1)}px, ${((-tmp.current.y * 0.5 + 0.5) * size.height).toFixed(1)}px, 0) ${left ? 'translate(calc(-100% - 14px), -70%)' : LABEL_SHIFT[id]}`;
    }
  });
  return null;
}

export default function OrbitScene({
  ctl,
  lite = false,
  onLowFps,
  onReady,
}: {
  ctl: OrbitCtl;
  lite?: boolean;
  onLowFps?: () => void;
  onReady?: () => void;
}) {
  useEffect(() => {
    const move = (e: PointerEvent) => {
      ctl.pointer.x = (e.clientX / window.innerWidth) * 2 - 1;
      ctl.pointer.y = -((e.clientY / window.innerHeight) * 2 - 1);
    };
    window.addEventListener('pointermove', move);
    return () => window.removeEventListener('pointermove', move);
  }, [ctl]);

  // Не рендерим, пока сцена вне экрана или вкладка скрыта: ни кадров, ни нагрузки на GPU.
  const host = useRef<HTMLDivElement>(null);
  const [active, setActive] = useState(true);
  useEffect(() => {
    let onScreen = true;
    const apply = () => setActive(onScreen && !document.hidden);
    const io = new IntersectionObserver(([e]) => { onScreen = e.isIntersecting; apply(); });
    if (host.current) io.observe(host.current);
    document.addEventListener('visibilitychange', apply);
    return () => { io.disconnect(); document.removeEventListener('visibilitychange', apply); };
  }, []);

  return (
    <div ref={host} className="size-full">
    <Canvas
      dpr={lite ? 1 : [1, 1.25]}
      frameloop="never"
      camera={{ fov: 40, near: 0.1, far: 220, position: [0, 0.5, 12] }}
      gl={{
        antialias: true,
        powerPreference: 'high-performance',
        toneMapping: THREE.ACESFilmicToneMapping,
        toneMappingExposure: 1.15,
      }}
      onCreated={({ scene, gl }) => {
        gl.domElement.addEventListener('webglcontextlost', (e) => e.preventDefault());
        /* даём браузеру восстановить контекст вместо падения сцены */ scene.background =
          new THREE.Color(P.bg);
      }}
      aria-hidden
    >
      <Environment />
      <ambientLight intensity={0.035} color="#b7cbe2" />
      <directionalLight
        position={LIGHT_DIR.clone().multiplyScalar(40)}
        intensity={3.4}
        color="#fff4e4"
        castShadow={false}
        shadow-mapSize={[1024, 1024]}
        shadow-bias={-0.00015}
        shadow-normalBias={0.008}
        shadow-camera-left={-10}
        shadow-camera-right={10}
        shadow-camera-top={8}
        shadow-camera-bottom={-5}
        shadow-camera-near={1}
        shadow-camera-far={70}
      />
      <hemisphereLight args={['#080c14', '#8ab5d4', 0.25]} />
      <Stars ctl={ctl} lite={lite} />
      <Sun ctl={ctl} />
      <Moon />
      <Suspense fallback={null}>
        <Earth ctl={ctl} lite={lite} />
        <Ready onReady={onReady} />
      </Suspense>
      <Beam ctl={ctl} />
      <Suspense fallback={null}>
        {/* Локальный GLB (public/models/satellite.glb), иначе процедурная модель. */}
        <ErrorBoundary fallback={() => <Suspense fallback={null}><Satellite ctl={ctl} lite={lite} /></Suspense>}>
          <SatelliteModel ctl={ctl} lite={lite} />
        </ErrorBoundary>
      </Suspense>
      <FrameDriver active={active} />
      <Rig ctl={ctl} onLowFps={onLowFps} />
    </Canvas>
    </div>
  );
}

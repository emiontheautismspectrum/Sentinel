import { useWorkspace } from '@/features/workspace/store';

/** high — полная сцена; low — та же сцена в облегчённом виде; none — без 3D (запасной 2D-вариант). */
export type Tier = 'high' | 'low' | 'none';

interface NetInfo { saveData?: boolean; effectiveType?: string }
type Nav = Navigator & { deviceMemory?: number; connection?: NetInfo };

let detected: Tier | undefined;

/** Определяет класс устройства по доступным признакам: программный рендер, память, ядра, режим экономии трафика. */
export function detectTier(): Tier {
  if (detected) return detected;
  if (typeof navigator === 'undefined') return (detected = 'high');
  const nav = navigator as Nav;
  const mem = nav.deviceMemory, cores = navigator.hardwareConcurrency, net = nav.connection;
  let software = false;
  try {
    const gl = document.createElement('canvas').getContext('webgl');
    const info = gl?.getExtension('WEBGL_debug_renderer_info');
    const name = info ? String(gl!.getParameter(info.UNMASKED_RENDERER_WEBGL)) : '';
    software = /swiftshader|llvmpipe|software|basic render/i.test(name);
  } catch { /* нет WebGL: решает hasWebGL */ }
  const saving = !!net?.saveData || net?.effectiveType === 'slow-2g' || net?.effectiveType === '2g';
  if (software || saving || (mem !== undefined && mem <= 2)) return (detected = 'none');
  const mobile = matchMedia('(pointer: coarse)').matches && Math.min(screen.width, screen.height) < 820;
  if ((mem !== undefined && mem <= 4) || (cores !== undefined && cores <= 4) || net?.effectiveType === '3g' || mobile) return (detected = 'low');
  return (detected = 'high');
}

/** Выбор пользователя («Авто / Высокое / Без 3D») поверх определения устройства. */
export function resolveTier(quality: 'auto' | 'high' | '2d'): Tier {
  return quality === '2d' ? 'none' : quality === 'high' ? 'high' : detectTier();
}

export const currentTier = () => resolveTier(useWorkspace.getState().quality);
export const useTier = () => resolveTier(useWorkspace((s) => s.quality));

/** Кладёт класс устройства в <html data-perf>, чтобы CSS мог выключать тяжёлые эффекты. */
export function applyPerfAttribute() {
  const set = () => { document.documentElement.dataset.perf = currentTier(); };
  set();
  useWorkspace.subscribe(set);
}

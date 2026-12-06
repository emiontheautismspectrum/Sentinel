let cached: boolean | undefined;

/** true, если браузер умеет WebGL (иначе показываем 2D-версию). */
export function hasWebGL(): boolean {
  if (cached !== undefined) return cached;
  try {
    const c = document.createElement('canvas');
    cached = !!(c.getContext('webgl2') || c.getContext('webgl'));
  } catch {
    cached = false;
  }
  return cached;
}

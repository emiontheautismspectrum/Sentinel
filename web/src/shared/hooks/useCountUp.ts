import { useEffect, useState } from 'react';
import { animate } from 'motion';

const reduced = () => typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

/** Плавно «досчитывает» число от 0 до target; без анимации при reduced-motion. */
export function useCountUp(target: number, ms = 800): number {
  const [v, setV] = useState(() => (reduced() ? target : 0));
  useEffect(() => {
    if (reduced()) { setV(target); return; }
    const c = animate(0, target, { duration: ms / 1000, ease: [0.22, 1, 0.36, 1], onUpdate: setV });
    return () => c.stop();
  }, [target, ms]);
  return v;
}

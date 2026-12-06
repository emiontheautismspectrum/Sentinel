import { useEffect, useRef } from 'react';
import { P } from '@/shared/lib/palette';

/** Лёгкое 2D-звёздное небо для запасного варианта главной. */
export function Starfield({ animated = true, max = 220 }: { animated?: boolean; max?: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current!, ctx = canvas.getContext('2d')!;
    let stars: { x: number; y: number; r: number; a: number; s: number; p: number; azure: boolean; warm?: boolean }[] = [], w = 0, h = 0, raf = 0;
    const resize = () => {
      w = canvas.width = canvas.offsetWidth; h = canvas.height = canvas.offsetHeight;
      stars = Array.from({ length: Math.min(max, Math.floor((w * h) / 4800)) }, () => ({ x: Math.random() * w, y: Math.random() * h, r: Math.random() < 0.06 ? Math.random() * 1 + 1.4 : Math.random() * 1.3 + 0.3, a: Math.random() * 0.65 + 0.3, s: Math.random() * 0.012 + 0.003, p: Math.random() * 6.28, azure: Math.random() > 0.78, warm: Math.random() > 0.93 }));
    };
    const colorA = P.accent, colorT = P.text;
    const draw = (t: number) => {
      ctx.clearRect(0, 0, w, h);
      ctx.globalAlpha = 1;
      for (const s of stars) {
        const a = s.a * (0.65 + 0.35 * Math.sin(t * s.s + s.p));
        ctx.beginPath(); ctx.arc(s.x, s.y, s.r, 0, 6.283); ctx.globalAlpha = a; ctx.fillStyle = s.azure ? colorA : colorT; ctx.fill();
      }
      ctx.globalAlpha = 1;
      if (animated && visible) raf = requestAnimationFrame(draw);
    };
    // Рисуем только пока блок на экране
    let visible = true;
    const io = new IntersectionObserver(([e]) => { visible = e.isIntersecting; if (visible) { cancelAnimationFrame(raf); raf = requestAnimationFrame(draw); } });
    io.observe(canvas);
    resize(); raf = requestAnimationFrame(draw);
    window.addEventListener('resize', resize);
    return () => { io.disconnect(); cancelAnimationFrame(raf); window.removeEventListener('resize', resize); };
  }, [animated, max]);
  return <canvas ref={ref} aria-hidden className="absolute inset-0 size-full" />;
}

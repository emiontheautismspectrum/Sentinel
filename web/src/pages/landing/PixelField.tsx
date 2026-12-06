import { useEffect, useMemo, useRef } from 'react';
import { cn } from '@/shared/lib/cn';

/**
 * Разбросанные «пиксельные» фигурки по краям раздела: одиночные клетки, уголки, ступеньки и столбики.
 * Они по очереди появляются и гаснут шагами (без плавности), как пиксели на экране. Положение зависит только от seed.
 */
const SHAPES: [number, number][][] = [
  [[0, 0]],
  [[0, 0], [1, 0]],
  [[0, 0], [1, 0], [2, 0]],
  [[0, 0], [0, 1], [1, 1]],
  [[0, 0], [1, 0], [1, 1], [2, 1]],
  [[0, 0], [1, 0], [0, 1], [1, 1]],
  [[1, 0], [0, 1], [1, 1], [2, 1]],
  [[0, 0], [0, 1], [0, 2], [1, 2]],
];

function rng(seed: number) {
  let a = seed * 2654435761;
  return () => { a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}

interface Cluster { left: number; top: number; cell: number; cells: [number, number][]; dur: number; delay: number; ring: boolean }

export function PixelField({ seed, count = 9, tone = 'accent', className }: { seed: number; count?: number; tone?: 'accent' | 'dark'; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const clusters = useMemo<Cluster[]>(() => {
    const rand = rng(seed);
    return Array.from({ length: count }, (_, i) => {
      const side = rand() < 0.5;
      // только поля по бокам, чтобы не лезть на текст
      const left = side ? rand() * 7 : 90 + rand() * 8;
      return {
        left, top: 3 + (i / count) * 92 + rand() * 6, cell: [10, 12, 14, 18][Math.floor(rand() * 4)],
        cells: SHAPES[Math.floor(rand() * SHAPES.length)], dur: 4 + rand() * 6, delay: -rand() * 8, ring: i % 5 === 3,
      };
    });
  }, [seed, count]);

  // Движется только то, что на экране
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof IntersectionObserver === 'undefined') return;
    const io = new IntersectionObserver(([e]) => el.classList.toggle('px-on', e.isIntersecting), { rootMargin: '80px' });
    io.observe(el);
    return () => io.disconnect();
  }, []);

  const color = tone === 'dark' ? 'var(--color-bg)' : 'var(--color-accent)';
  return (
    <div ref={ref} aria-hidden className={cn('pixels pointer-events-none absolute inset-0 overflow-hidden max-md:hidden', className)} style={{ color }}>
      {clusters.map((c, i) => {
        const w = Math.max(...c.cells.map(([x]) => x)) + 1, h = Math.max(...c.cells.map(([, y]) => y)) + 1;
        return c.ring ? (
          <span key={i} className="px-blink absolute block border-2 border-current" style={{ left: `${c.left}%`, top: `${c.top}%`, width: c.cell + 4, height: c.cell + 4, animationDuration: `${c.dur}s`, animationDelay: `${c.delay}s` }}>
            <i className="absolute inset-[3px] block bg-current" />
          </span>
        ) : (
          <svg key={i} className="px-blink absolute" width={w * c.cell} height={h * c.cell} style={{ left: `${c.left}%`, top: `${c.top}%`, animationDuration: `${c.dur}s`, animationDelay: `${c.delay}s` }}>
            {c.cells.map(([x, y]) => <rect key={`${x}${y}`} x={x * c.cell} y={y * c.cell} width={c.cell} height={c.cell} fill="currentColor" />)}
          </svg>
        );
      })}
    </div>
  );
}

import { cn } from '@/shared/lib/cn';

/**
 * Знак Terraxis: пиксельное дерево в рамке видоискателя спутника. Левая половина кроны (лес до) тусклая, с дырками и мигает,
 * правая (лес после) плотная и неподвижная; между ними идёт линия сканирования. Клетки считаются один раз и всегда одинаковы.
 */
const N = 9, S = 4.4, OX = (64 - N * S) / 2, OY = 9, PAD = 0.35;

function rng(seed: number) {
  let a = seed;
  return () => { a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
}

interface Cell { x: number; y: number; right: boolean; op: number; lo: number; hi: number; dur: number; delay: number }
const cells: Cell[] = (() => {
  const rand = rng(5), out: Cell[] = [];
  for (let r = 0; r < N; r++) for (let c = 0; c < N; c++) {
    const dx = (c - 4) / 4.4, dy = (r - 3.6) / 3.9;
    if (dx * dx + dy * dy > 1 || r > 6) continue;
    const x = OX + c * S + PAD, y = OY + r * S + PAD;
    if (c < 4) {
      if (rand() < 0.3) continue; // клетки, где леса уже нет
      out.push({ x, y, right: false, op: 0, lo: [0.05, 0.08, 0.12][Math.floor(rand() * 3)], hi: 0.3 + 0.3 * rand(), dur: 1.3 + rand() * 2.4, delay: -rand() * 3.5 });
    } else {
      out.push({ x, y, right: true, op: (c === 4 ? 0.55 : 0.65) + (c === 4 ? 0.3 : 0.35) * rand(), lo: 0, hi: 0, dur: 0, delay: 0 });
    }
  }
  return out;
})();

export function LogoMark({ className, animated = true }: { className?: string; animated?: boolean }) {
  const w = S - PAD * 2;
  return (
    <svg viewBox="0 0 64 64" className={cn('size-[34px] shrink-0', className)} aria-hidden>
      <path d="M6 16V8a2 2 0 0 1 2-2h8M48 6h8a2 2 0 0 1 2 2v8M58 48v8a2 2 0 0 1-2 2h-8M16 58H8a2 2 0 0 1-2-2v-8" fill="none" stroke="var(--color-extra)" strokeWidth="2" strokeLinecap="round" />
      {cells.map((c, i) => c.right
        ? <rect key={i} x={c.x} y={c.y} width={w} height={w} rx=".6" fill="var(--color-accent)" fillOpacity={c.op} />
        : <rect key={i} x={c.x} y={c.y} width={w} height={w} rx=".6" fill="var(--color-extra)" fillOpacity={c.hi} className={animated ? 'logo-blink' : undefined}
            style={animated ? ({ '--lo': c.lo, '--hi': c.hi, animationDuration: `${c.dur}s`, animationDelay: `${c.delay}s` } as React.CSSProperties) : undefined} />)}
      <rect x={OX + 4 * S + 0.8} y={OY + 7 * S - 1} width={S - 1.6} height={2.6 * S} fill="var(--color-text)" />
      <path className={animated ? 'logo-scan' : undefined} d={`M${OX + 4.5 * S} 5.5V52`} stroke="var(--color-text)" strokeWidth="1" strokeDasharray="2 2.2" strokeOpacity=".7" fill="none" />
    </svg>
  );
}

/** Знак и слово: «TERRA» плотнее, «X» акцентом, «IS» легче. */
export function Logo({ className, markClassName }: { className?: string; markClassName?: string }) {
  return (
    <span translate="no" className={cn('inline-flex items-center gap-2.5 text-[18px] leading-none tracking-tight', className)}>
      <LogoMark className={markClassName} />
      <span><b className="font-bold">TERRA</b><b className="font-bold text-accent">X</b><span className="font-medium">IS</span></span>
    </span>
  );
}

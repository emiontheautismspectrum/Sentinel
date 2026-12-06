import { Starfield } from './Starfield';

/** Запасная сцена без WebGL: звёзды, изгиб Земли и спутник в векторе. */
export function HeroFallback({ animated }: { animated: boolean }) {
  return (
    <div aria-hidden className="absolute inset-0 overflow-hidden bg-bg" data-scene-fallback="2d">
      <Starfield animated={animated} />
      <div className="absolute top-[58%] left-1/2 aspect-square w-[170%] -translate-x-1/2 rounded-full border-t border-accent/70 bg-bg-2" />
      <svg viewBox="0 0 220 120" className="absolute top-[22%] right-[12%] w-[min(34vw,320px)]">
        <g transform="rotate(-14 110 60)">
          <polygon points="6,40 70,48 70,76 6,68" fill="var(--color-extra)" stroke="var(--color-accent)" strokeWidth="1.2" />
          <polygon points="150,48 214,40 214,68 150,76" fill="var(--color-extra)" stroke="var(--color-accent)" strokeWidth="1.2" />
          <rect x="82" y="34" width="56" height="50" rx="4" fill="var(--color-text-muted)" stroke="var(--color-text)" strokeOpacity="0.6" />
          <circle cx="110" cy="94" r="7" fill="var(--color-bg)" stroke="var(--color-accent)" />
          <line x1="110" y1="34" x2="110" y2="18" stroke="var(--color-text)" /><circle cx="110" cy="16" r="3" fill="var(--color-alert)" />
        </g>
      </svg>
    </div>
  );
}

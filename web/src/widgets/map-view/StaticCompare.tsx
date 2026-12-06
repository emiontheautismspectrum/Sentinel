import { useState, type KeyboardEvent, type PointerEvent, useRef } from 'react';
import type { Zone } from '@/entities/analysis/model';
import type { BBox } from '@/entities/territory/model';
import { useT } from '@/shared/i18n';

interface Props {
  images: { before: string; after: string; change?: string | null };
  labels: { before: string; after: string };
  zones: Zone[];
  bbox: BBox;
  showChange: boolean;
  reason?: string;
}

/** Резервное сравнение без карты и WebGL: две картинки и шторка. Для питча при проблемах с картой. */
export function StaticCompare({ images, labels, zones, bbox, showChange, reason }: Props) {
  const { t: tt } = useT();
  const ref = useRef<HTMLDivElement>(null);
  const [split, setSplit] = useState(50);
  const set = (x: number) => { const r = ref.current!.getBoundingClientRect(); setSplit(Math.min(100, Math.max(0, ((x - r.left) / r.width) * 100))); };
  const onKey = (e: KeyboardEvent) => { if (e.key === 'ArrowLeft') setSplit((s) => Math.max(0, s - 3)); if (e.key === 'ArrowRight') setSplit((s) => Math.min(100, s + 3)); };
  const [w, s, e, n] = bbox;
  const pts = (z: Zone) => z.geometry.coordinates[0].map(([x, y]) => `${((x - w) / (e - w)) * 100},${((n - y) / (n - s)) * 100}`).join(' ');

  const layer = (src: string, clip?: string) => (
    <div className="absolute inset-0 grid place-items-center" style={clip ? { clipPath: clip } : undefined}>
      <div className="relative aspect-square h-full max-h-full max-w-full">
        <img src={src} alt="" width={800} height={800} className="size-full object-fill" draggable={false} />
        {showChange && images.change && clip && <img src={images.change} alt="" width={800} height={800} className="absolute inset-0 size-full object-fill" draggable={false} />}
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="absolute inset-0 size-full overflow-visible">
          <rect x="0" y="0" width="100" height="100" fill="none" stroke="var(--color-text)" strokeWidth="0.3" strokeDasharray="1.5 1" vectorEffect="non-scaling-stroke" />
          {showChange && zones.map((z) => <polygon key={z.id} points={pts(z)} fill="color-mix(in srgb, var(--color-alert) 12%, transparent)" stroke="var(--color-alert)" strokeWidth="2" vectorEffect="non-scaling-stroke" />)}
        </svg>
      </div>
    </div>
  );

  return (
    <div ref={ref} className="relative size-full overflow-hidden bg-bg">
      {layer(images.before)}
      {layer(images.after, `inset(0 0 0 ${split}%)`)}
      <div className="pointer-events-none absolute inset-y-0 w-px bg-ink" style={{ left: `${split}%` }} />
      <div
        role="slider" tabIndex={0} aria-label={tt('workspace.staticSlider')} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(split)}
        onPointerDown={(ev: PointerEvent) => { ev.currentTarget.setPointerCapture(ev.pointerId); set(ev.clientX); }}
        onPointerMove={(ev: PointerEvent) => { if (ev.currentTarget.hasPointerCapture(ev.pointerId)) set(ev.clientX); }}
        onKeyDown={onKey}
        className="absolute top-1/2 grid size-11 -translate-x-1/2 -translate-y-1/2 cursor-ew-resize touch-none place-items-center rounded-full bg-ink text-[11px] text-bg-0 shadow-float select-none"
        style={{ left: `${split}%` }}
      >◂ ▸</div>
      <span className="absolute top-4 left-4 rounded-sm bg-bg-0/85 px-2.5 py-1 text-xs shadow-float">{tt('workspace.beforeTag', { label: labels.before })}</span>
      <span className="absolute top-4 right-4 rounded-sm bg-bg-0/85 px-2.5 py-1 text-xs shadow-float">{tt('workspace.afterTag', { label: labels.after })}</span>
      <div className="absolute bottom-4 left-4 max-w-sm rounded-sm border border-straw/50 bg-bg-0/90 px-3 py-2 text-xs text-straw">
        {tt('workspace.staticTitle')}{reason ? tt('workspace.staticReason', { reason }) : ''}
      </div>
    </div>
  );
}

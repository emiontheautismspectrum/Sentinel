import { lazy, Suspense, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import Lenis from 'lenis';
import 'lenis/dist/lenis.css';
import { Link, useNavigate } from 'react-router';
import gsap from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';
import { useGSAP } from '@gsap/react';
import { ArrowRight } from 'lucide-react';
import { SettingsMenu } from '@/features/quality-switch/SettingsMenu';
import { hasWebGL } from '@/shared/hooks/useWebGL';
import { Logo } from '@/shared/ui/Logo';
import { ErrorBoundary } from '@/shared/ui/ErrorBoundary';
import { createCtl } from '@/scenes/orbit/ctl';
import { LiveCompare } from './LiveCompare';
import { Starfield } from './Starfield';
import { PixelField } from './PixelField';
import { HeroFallback } from './HeroFallback';
import { currentTier, useTier } from '@/shared/lib/device';
import { usePageTitle } from '@/shared/hooks/usePageTitle';
import { CauseIcon, CompareIcon, NormIcon, PriorityIcon, RecoveryIcon, ZoneIcon } from './FeatureIcons';
import { DotMarker, Eyebrow, HudFrame } from './Cosmos';
import { useT } from '@/shared/i18n';
import { PlanCards } from '@/pages/billing/PlanCards';

gsap.registerPlugin(ScrollTrigger, useGSAP);
// Чанк сцены начинает грузиться сразу при открытии страницы, а не после первого рендера.
const orbitChunk = typeof window !== 'undefined' && hasWebGL() && currentTier() !== 'none' ? import('@/scenes/orbit/OrbitScene') : null;
const OrbitScene = lazy(() => orbitChunk ?? import('@/scenes/orbit/OrbitScene'));
/** Когда страница простаивает, подгружаем рабочую область: переход по кнопке становится мгновенным. */
const prefetchWorkspace = () => {
  void import('@/pages/workspace/WorkspacePage');
  void import('@/widgets/map-view/MapView');
  for (const d of ['2025-06-10', '2025-08-05']) new Image().src = `/demo/ndvi-${d}.webp`;
};
const reduced = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

/** Анимация иконки растянута на весь шаг прокрутки: к началу следующего модуля она проиграна целиком. */
const ANIM_SHARE = 1;

const steps = [1, 2, 3, 4].map((i) => ({ n: `0${i}`, title: `landing.st${i}`, text: `landing.st${i}Text` }));

const cards = [
  { Icon: CompareIcon, to: '/workspace?from=2025-06-10&to=2025-08-05&run=1', k: 'landing.m1' },
  { Icon: ZoneIcon, to: '/workspace?from=2025-06-10&to=2025-08-05&run=1', k: 'landing.m2' },
  { Icon: NormIcon, to: '/plots?plot=plot-6&tab=norm', k: 'landing.m3' },
  { Icon: CauseIcon, to: '/plots?plot=plot-1&tab=cause', k: 'landing.m4' },
  { Icon: RecoveryIcon, to: '/plots?plot=plot-5&tab=recovery', k: 'landing.m5' },
  { Icon: PriorityIcon, to: '/plots', k: 'landing.m6' },
];

/** Плоская схема орбиты: кольца, планета и спутник, который идёт по кольцу. Только цвета палитры. */
function OrbitArt() {
  return (
    <svg data-reveal viewBox="0 0 400 400" role="img" aria-label="Satellite orbit" className="mx-auto w-full max-w-sm">
      {[170, 125, 80].map((r, i) => <circle key={r} cx="200" cy="200" r={r} fill="none" stroke="var(--color-bg)" strokeOpacity={0.35 - i * 0.07} strokeDasharray={i === 1 ? '4 6' : undefined} />)}
      <circle cx="200" cy="200" r="46" fill="var(--color-bg)" />
      <path d="M170 210c10-12 24-12 32-4s18 6 28-6" fill="none" stroke="var(--color-accent)" strokeWidth="3" strokeLinecap="round" />
      <g className="orbit-spin" style={{ transformOrigin: '200px 200px' }}>
        <circle cx="370" cy="200" r="9" fill="var(--color-bg)" />
        <rect x="352" y="196" width="14" height="8" fill="var(--color-bg)" /><rect x="374" y="196" width="14" height="8" fill="var(--color-bg)" />
      </g>
      <g className="orbit-spin-rev" style={{ transformOrigin: '200px 200px' }}>
        <circle cx="200" cy="75" r="6" fill="var(--color-accent)" stroke="var(--color-bg)" strokeWidth="2" />
      </g>
    </svg>
  );
}

export default function LandingPage() {
  usePageTitle();
  const { t, locale } = useT();
  const nav = useNavigate();
  const root = useRef<HTMLDivElement>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const hero = useRef<HTMLDivElement>(null);
  const veil = useRef<HTMLDivElement>(null);
  const beatA = useRef<HTMLDivElement>(null);
  const beatB = useRef<HTMLDivElement>(null);
  const ctl = useMemo(createCtl, []);
  const [busy, setBusy] = useState(false);
  const [mod, setMod] = useState(0);
  const featRef = useRef<HTMLElement>(null);
  const lastMod = useRef(0);
  const modWrap = useRef<HTMLDivElement>(null);
  const modRail = useRef<HTMLSpanElement>(null);
  const pinned = typeof window !== 'undefined' && !reduced();
  const ModIcon = cards[mod].Icon;
  const [sceneReady, setSceneReady] = useState(false);
  const tier = useTier();
  // Если сцена тормозит, не заменяем её плоской версией, а перезапускаем в облегчённом виде
  const [slow, setSlow] = useState(false);
  const use3d = hasWebGL() && tier !== 'none';
  const lite = tier === 'low' || (slow && tier === 'high');
  const rich = tier === 'high' && !slow;


  useGSAP(() => {
    const mm = gsap.matchMedia();
    mm.add('(prefers-reduced-motion: no-preference)', () => {
      // Единый вход: заголовок, текст, секторы и кнопка появляются друг за другом
      gsap.from('[data-intro]', { opacity: 0, y: 22, duration: 0.8, ease: 'power3.out', stagger: 0.09, delay: 0.15 });
      // Прокрутка первого экрана ведёт камеру к карте и убирает текст
      // Скроллджекинг: экран закреплён, прокрутка ведёт сюжет — наклон к карте, затем приближение к цели, подписи по ходу
      const clamp = (v: number) => Math.min(1, Math.max(0, v));
      const beat = (p: number, from: number, to: number) => Math.min(clamp((p - from) / 0.06), clamp((to - p) / 0.06));
      ScrollTrigger.create({
        trigger: wrap.current, start: 'top top', end: 'bottom bottom', scrub: true,
        onUpdate: (self) => {
          const p = self.progress;
          ctl.scroll = clamp(p / 0.3);
          ctl.dive = clamp((p - 0.4) / 0.4) * 0.8;
          if (beatA.current) { const o = beat(p, 0.14, 0.42); beatA.current.style.opacity = String(o); beatA.current.style.transform = `translateY(${(1 - o) * 14}px)`; }
          if (beatB.current) { const o = beat(p, 0.52, 0.9); beatB.current.style.opacity = String(o); beatB.current.style.transform = `translateY(${(1 - o) * 14}px)`; }
        },
      });
      gsap.to(hero.current, { opacity: 0, y: -70, ease: 'none', scrollTrigger: { trigger: wrap.current, start: 'top top', end: '14% top', scrub: true } });
      if (rich) gsap.utils.toArray<HTMLElement>('[data-parallax]').forEach((el) => {
        gsap.to(el, { y: () => parseFloat(el.dataset.parallax ?? '0') * 3, ease: 'none', scrollTrigger: { trigger: el, start: 'top bottom', end: 'bottom top', scrub: true } });
      });
      // Модули листаются прокруткой: пока экран закреплён, активный модуль меняется с прогрессом; после шестого страница идёт дальше
      ScrollTrigger.create({
        trigger: modWrap.current, start: 'top top', end: 'bottom bottom',
        onUpdate: (self) => {
          // Прогресс прокрутки внутри шага ведёт анимацию иконки (--p) и полосу под вкладкой (--seg): без таймеров, ровно за пальцем
          const raw = self.progress * cards.length, idx = Math.min(cards.length - 1, Math.floor(raw)), seg = Math.min(1, raw - idx);
          setMod(idx);
          const feat = featRef.current;
          if (feat) {
            const p = Math.min(1, seg / ANIM_SHARE);
            // Новый модуль начинается с нуля сразу, внутри шага значение догоняет прокрутку мягко: без ступенек на колесе мыши
            if (idx !== lastMod.current) { lastMod.current = idx; gsap.set(feat, { '--p': p }); }
            gsap.to(feat, { '--p': p, duration: 0.45, ease: 'power2.out', overwrite: 'auto' });
            feat.style.setProperty('--seg', String(seg));
          }
          if (modRail.current) modRail.current.style.transform = `scaleY(${self.progress})`;
        },
      });
    });
    return () => mm.revert();
  }, { scope: root, dependencies: [use3d, rich] });

  // Пересчёт позиций прокрутки, когда страница и шрифты догрузились: иначе закреплённые экраны сдвигаются
  useEffect(() => {
    const refresh = () => ScrollTrigger.refresh();
    void document.fonts?.ready.then(refresh);
    window.addEventListener('load', refresh);
    const id = window.setTimeout(refresh, 1500);
    return () => { window.removeEventListener('load', refresh); window.clearTimeout(id); };
  }, []);

  // Появление блоков при прокрутке на IntersectionObserver: не зависит от расчёта позиций ScrollTrigger и не оставляет блоки невидимыми
  useLayoutEffect(() => {
    const host = root.current;
    if (!host) return;
    const els = [...host.querySelectorAll<HTMLElement>('[data-reveal], [data-dots]')];
    if (reduced() || typeof IntersectionObserver === 'undefined') return;
    const idx = new Map<Element, number>();
    els.forEach((el) => { if (el.hasAttribute('data-dots')) return; const n = idx.get(el.parentElement!) ?? 0; idx.set(el.parentElement!, n + 1); el.style.setProperty('--d', `${Math.min(n, 5) * 90}ms`); });
    const io = new IntersectionObserver((entries) => entries.forEach((e) => {
      // «выше экрана» тоже считается показанным: так не остаётся пустых мест после перехода по якорю или перезагрузки на середине страницы
      if (e.isIntersecting || e.boundingClientRect.top < 0) { e.target.classList.add('is-in'); io.unobserve(e.target); }
    }), { rootMargin: '0px 0px -8% 0px' });
    els.forEach((el) => { if (!el.hasAttribute('data-dots')) el.classList.add('reveal'); io.observe(el); });
    // Запасной выход: если наблюдатель по какой-то причине не сработал, через 4 секунды всё, что уже выше нижнего края экрана, показываем
    const t = window.setTimeout(() => els.forEach((el) => { if (el.getBoundingClientRect().top < window.innerHeight) el.classList.add('is-in'); }), 4000);
    return () => { window.clearTimeout(t); io.disconnect(); els.forEach((el) => el.classList.remove('reveal', 'is-in')); };
  }, [locale, rich]);

  // Плавная прокрутка (Lenis) в связке с ScrollTrigger: без рывков на колесе и трекпаде
  useEffect(() => {
    if (reduced() || !rich) return;
    const lenis = new Lenis({ lerp: 0.12 });
    lenis.on('scroll', ScrollTrigger.update);
    const tick = (time: number) => lenis.raf(time * 1000);
    gsap.ticker.add(tick);
    gsap.ticker.lagSmoothing(0);
    return () => { gsap.ticker.remove(tick); lenis.destroy(); };
  }, [rich]);
  useEffect(() => {
    if (!sceneReady && use3d) return;
    const idle = window.requestIdleCallback ?? ((cb: () => void) => window.setTimeout(cb, 1500));
    const id = idle(prefetchWorkspace);
    return () => { window.cancelIdleCallback?.(id as number); };
  }, [sceneReady, use3d]);

  /** Клик по модулю прокручивает страницу к его шагу (при закреплённом экране) или просто выбирает его. */
  const goToModule = (i: number) => {
    setMod(i);
    const el = modWrap.current;
    if (!pinned || !el) return;
    const top = el.getBoundingClientRect().top + window.scrollY;
    const range = el.offsetHeight - window.innerHeight;
    // встаём в точку шага, где анимация иконки уже проиграна целиком
    window.scrollTo({ top: top + ((i + 0.97) / cards.length) * range, behavior: 'smooth' });
  };

  /** Стрелки переключают модули, как в стандартном шаблоне вкладок. */
  const onTabKeys = (e: React.KeyboardEvent) => {
    const next = e.key === 'ArrowDown' || e.key === 'ArrowRight' ? 1 : e.key === 'ArrowUp' || e.key === 'ArrowLeft' ? -1 : 0;
    if (!next) return;
    e.preventDefault();
    const i = (mod + next + cards.length) % cards.length;
    goToModule(i);
    document.getElementById(`mod-tab-${i}`)?.focus();
  };

  const start = () => {
    if (busy) return;
    setBusy(true);
    if (reduced()) { nav('/workspace'); return; }
    const tl = gsap.timeline({ onComplete: () => nav('/workspace') });
    if (use3d) {
      // Луч вспыхивает на цели, затем камера подлетает к ней
      tl.fromTo(ctl, { scanPulse: 0 }, { scanPulse: 1, duration: 0.45, ease: 'power2.out' });
      tl.to(ctl, { scanPulse: 0, duration: 0.5 }, '>');
      tl.to(ctl, { dive: 1, duration: 1.8, ease: 'power2.inOut' }, '-=0.5');
      tl.to(veil.current, { opacity: 1, duration: 0.55, ease: 'power2.in' }, '-=0.6');
    } else {
      tl.to(veil.current, { opacity: 1, duration: 0.35 });
    }
  };

  ctl.onSelect = start;
  const setLabel = (el: HTMLDivElement | null) => { ctl.labels.tashkent = el; };

  return (
    <div ref={root} className="bg-bg text-text">
      <div ref={wrap} className="relative h-[340vh]">
        <div className="sticky top-0 h-dvh overflow-hidden">
          {/* Сцена */}
          <div className="absolute inset-0">
            {use3d ? (
              <ErrorBoundary fallback={() => null}>
                <Suspense fallback={null}>
                  <OrbitScene key={`${locale}${lite}`} ctl={ctl} lite={lite} onLowFps={() => setSlow(true)} onReady={() => setSceneReady(true)} />
                </Suspense>
              </ErrorBoundary>
            ) : <HeroFallback animated={!reduced() && tier !== 'none'} />}
          </div>

          {/* Подписи маяков (позиции обновляет сцена) */}
          {use3d && (
            <div ref={setLabel} aria-hidden className="pointer-events-none absolute top-0 left-0 z-[5] whitespace-nowrap rounded-sm bg-bg/85 px-2.5 py-1 opacity-0">
              <span className="block text-[13px] font-semibold text-text">{t('landing.targetName')}</span>
              <span className="block text-[11px] text-fg-2">{t('landing.targetSub')}</span>
            </div>
          )}

          {/* Шапка */}
          <header data-intro className="absolute inset-x-0 top-0 z-20 flex flex-wrap items-center gap-x-6 gap-y-2 px-5 py-4 md:px-10">
            <Logo />
            <div className="ml-auto flex items-center gap-4 text-sm text-fg-2">
              <a href="#pricing" className="whitespace-nowrap hover:text-text max-sm:hidden">{t('common.navBilling')}</a>
              <Link to="/about" className="whitespace-nowrap hover:text-text max-sm:hidden">{t('common.navAbout')}</Link>
              <SettingsMenu />
            </div>
          </header>

          {/* Тёмная колонка под текстом: плавно растворяется вправо, без жёсткой рамки */}
          <div aria-hidden className="pointer-events-none absolute inset-y-0 left-0 z-[9] w-full bg-gradient-to-r from-bg via-bg/80 to-transparent lg:w-[52rem]" />

          {/* Текст первого экрана */}
          <main id="main" ref={hero} className="pointer-events-none relative z-10 mx-auto flex h-full w-full max-w-7xl flex-col px-5 pt-24 md:px-10 lg:pt-28">
            <div className="pointer-events-auto flex max-w-[36rem] flex-col space-y-6 lg:space-y-7 lg:pl-10">
              <h1 data-intro className="max-w-[34rem] text-[clamp(2.6rem,5vw,4.5rem)] leading-[1.04] font-semibold tracking-[-0.03em]">{t('landing.h1')}</h1>
              <p data-intro className="max-w-md text-lg leading-relaxed text-fg-2 lg:text-xl">{t('landing.lead')}</p>
              <div data-intro className="flex flex-wrap items-center gap-x-6 gap-y-3">
                <Link to="/monitoring?tab=districts" className="group inline-flex cursor-pointer items-center gap-3 rounded-md bg-accent px-8 py-3.5 font-pixel text-[15px] font-semibold tracking-[0.1em] uppercase text-bg transition-opacity duration-200 hover:opacity-90">
                  {t('landing.ctaDistricts')}
                  <ArrowRight aria-hidden className="size-4 transition-transform duration-200 group-hover:translate-x-1" />
                </Link>
                <button onClick={start} disabled={busy} className="group inline-flex cursor-pointer items-center gap-2 text-base text-fg-1 underline decoration-line-2 underline-offset-[6px] transition-colors duration-150 hover:text-accent hover:decoration-accent disabled:opacity-70">
                  {t('landing.cta')}
                  <ArrowRight aria-hidden className="size-4 transition-transform duration-200 group-hover:translate-x-1" />
                </button>
              </div>
              <p data-intro className="text-sm tracking-[0.04em] text-fg-2">{t('landing.fact1')} · {t('landing.fact3')}</p>
            </div>
          </main>

          {[[beatA, 'landing.beatA'], [beatB, 'landing.beatB']].map(([r, k]) => (
            <div key={k as string} ref={r as React.RefObject<HTMLDivElement>} aria-hidden className="pointer-events-none absolute bottom-[14%] left-0 z-10 max-w-md rounded-lg bg-bg/85 p-5 opacity-0 backdrop-blur-sm max-lg:left-5 lg:ml-10 lg:left-[max(0px,calc((100vw-80rem)/2))]">
              <h2 className="text-2xl font-semibold tracking-[-0.02em] sm:text-3xl">{t(k as string)}</h2>
              <p className="mt-2 text-fg-2">{t(`${k}Text`)}</p>
            </div>
          ))}
          <div aria-hidden className="pointer-events-none absolute inset-x-0 bottom-5 z-10 text-center font-pixel text-[13px] font-semibold tracking-[0.18em] text-fg-3 uppercase">{t('landing.scrollDown')}</div>
          {use3d && (
            <div aria-hidden className={`pointer-events-none absolute inset-0 z-0 overflow-hidden bg-bg transition-opacity duration-700 ${sceneReady ? 'opacity-0' : 'opacity-100'}`}>
              <div className="absolute -bottom-[42%] left-1/2 aspect-square w-[130%] -translate-x-1/2 rounded-full border-t border-extra bg-bg-2" />
            </div>
          )}
          <div ref={veil} aria-hidden className="pointer-events-none absolute inset-0 z-30 bg-bg opacity-0" />
        </div>
      </div>

      <div className="relative">
        

        {/* Живой пример: светлее первого экрана, отдельная полоса */}
        <section className="relative z-10 overflow-hidden bg-bg-2 py-20 sm:py-28">
          <div data-parallax="-8" aria-hidden className="pointer-events-none absolute -inset-y-16 inset-x-0"><Starfield max={rich ? 140 : 50} animated={rich} /></div>
          <PixelField seed={11} count={8} />
          <div data-demo-wrap className="relative mx-auto grid max-w-6xl items-center gap-12 px-5 md:px-10 lg:grid-cols-[1fr_minmax(0,min(52vh,520px))] lg:gap-20">
            <div>
              <div data-reveal><Eyebrow n="01">{t('landing.s1')}</Eyebrow></div>
              <h2 data-reveal className="max-w-[16ch] text-[clamp(1.9rem,4vw,3rem)] leading-[1.08] font-semibold tracking-[-0.03em]">{t('landing.s1Title')}</h2>
              <p data-reveal className="mt-5 max-w-[46ch] font-pixel font-bold tracking-[0.02em] text-lg leading-relaxed text-fg-2">{t('landing.s1Text')}</p>
              <Link data-reveal to="/about" className="mt-6 inline-flex items-center gap-2 text-accent underline decoration-accent/40 underline-offset-4 transition-colors duration-150 hover:text-text">{t('landing.s1Link')} <ArrowRight aria-hidden className="size-4" /></Link>
            </div>
            <div data-reveal className="relative">
              <HudFrame label={t('landing.frameLabel')} meta={t('landing.frameMeta')} className="relative bg-bg shadow-float"><LiveCompare /></HudFrame>
            </div>
          </div>
        </section>

        {/* Как это работает: бордовая полоса, вертикальный ход с крупными номерами */}
        <section className="relative z-10 overflow-hidden bg-bg py-20 sm:py-28">
          <div data-parallax="-8" aria-hidden className="pointer-events-none absolute -inset-y-16 inset-x-0"><Starfield max={rich ? 160 : 50} animated={rich} /></div>
          <PixelField seed={23} count={9} />
          <div className="relative mx-auto grid max-w-6xl gap-12 px-5 md:px-10 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] lg:gap-20">
            <div className="lg:sticky lg:top-24 lg:self-start">
              <Eyebrow n="02">{t('landing.s2')}</Eyebrow>
              <h2 className="max-w-[18ch] text-[clamp(1.8rem,3.4vw,2.7rem)] leading-[1.1] font-semibold tracking-[-0.02em]">{t('landing.s2Title')}</h2>
            </div>
            <ol data-steps className="divide-y divide-white/10">
              {steps.map((st) => (
                <li data-reveal key={st.n} className="grid grid-cols-[4.5rem_1fr] items-baseline gap-5 py-7 first:pt-0 last:pb-0 sm:grid-cols-[6rem_1fr]">
                  <span className="font-pixel text-[clamp(2.8rem,6.5vw,4.4rem)] leading-none font-black tracking-[-0.02em] text-accent">{st.n}</span>
                  <div>
                    <h3 className="text-lg font-semibold">{t(st.title)}</h3>
                    <p className="mt-2 max-w-[44ch] font-pixel font-bold tracking-[0.02em] text-[15px] leading-relaxed text-fg-2">{t(st.text)}</p>
                  </div>
                </li>
              ))}
            </ol>
          </div>
        </section>

        {/* Что покажет продукт: мозаика разных по размеру плиток */}
        <section id="features" ref={featRef} className="relative z-10 bg-bg-2">
          <PixelField seed={37} count={12} />
          <div ref={modWrap} className="relative" style={pinned ? { height: `${cards.length * 55 + 45}vh` } : undefined}>
            <div className={pinned ? 'sticky top-0 flex h-dvh items-center py-16' : 'py-20 sm:py-28'}>
              <div className="mx-auto w-full max-w-6xl px-5 md:px-10">
                <Eyebrow n="03">{t('landing.s3')}</Eyebrow>
                <h2 className="max-w-[24ch] text-[clamp(1.7rem,3.2vw,2.5rem)] leading-tight font-semibold tracking-[-0.02em]">{t('landing.s3Title')}</h2>
                <div data-cards className="mt-8 grid gap-5 lg:mt-10 lg:grid-cols-[minmax(0,5fr)_minmax(0,7fr)] lg:gap-10">
                  <div role="tablist" aria-orientation="vertical" aria-label={t('landing.s3')} onKeyDown={onTabKeys} className="relative flex gap-2 lg:flex-col">
                    {pinned && <span aria-hidden className="absolute top-0 -left-4 hidden h-full w-px bg-extra/30 lg:block"><span ref={modRail} className="block h-full origin-top scale-y-0 bg-accent" /></span>}
                    {cards.map(({ k }, i) => (
                      <button key={k} data-reveal role="tab" tabIndex={mod === i ? 0 : -1} id={`mod-tab-${i}`} aria-selected={mod === i} aria-controls="mod-panel" aria-label={t(k)} onClick={() => goToModule(i)}
                        className={`relative flex flex-1 cursor-pointer items-center justify-center gap-4 overflow-hidden rounded-lg border p-3 text-left transition-colors duration-200 lg:flex-none lg:justify-start lg:p-4 ${mod === i ? 'border-accent bg-bg' : 'border-transparent hover:border-extra/50 hover:bg-bg/50'}`}>
                        {mod === i && pinned && <span aria-hidden className="absolute inset-x-0 bottom-0 h-0.5 origin-left scale-x-[var(--seg,0)] bg-accent" />}
                        <span className={`text-sm tabular-nums transition-colors ${mod === i ? 'text-accent' : 'text-fg-3'}`}>0{i + 1}</span>
                        <span className={`hidden font-pixel text-[15px] font-bold tracking-[0.06em] uppercase transition-colors lg:inline ${mod === i ? 'text-text' : 'text-fg-2'}`}>{t(k)}</span>
                      </button>
                    ))}
                  </div>
                  <div id="mod-panel" role="tabpanel" aria-labelledby={`mod-tab-${mod}`} className="relative flex min-h-72 flex-col justify-between overflow-hidden rounded-lg border border-extra/40 bg-bg p-6 sm:p-8">
                    <span aria-hidden className="absolute -top-6 right-4 text-[9rem] leading-none font-semibold tracking-[-0.06em] text-extra/15 select-none">0{mod + 1}</span>
                    <div key={mod} className="module-in relative">
                      <DotMarker n={mod + 1} play className="mb-5 text-accent" />
                      <div className="icon-once origin-top-left scale-[1.9] pb-14"><ModIcon /></div>
                      <h3 className="mt-6 text-2xl font-semibold tracking-[-0.02em]">{t(cards[mod].k)}</h3>
                      <p className="mt-3 max-w-[48ch] font-pixel font-bold tracking-[0.02em] text-base leading-relaxed text-fg-2">{t(`${cards[mod].k}Text`)}</p>
                    </div>
                    <Link to={cards[mod].to} className="group relative mt-8 inline-flex w-fit items-center gap-2 text-accent underline decoration-accent/40 underline-offset-4 transition-colors hover:text-text">
                      {cards[mod].to.startsWith('/plots') ? t('pages.openPlots') : t('landing.cta')} <ArrowRight aria-hidden className="size-4 transition-transform duration-200 group-hover:translate-x-1" />
                    </Link>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Тарифы */}
        <section id="pricing" className="relative z-10 overflow-hidden bg-bg py-20 sm:py-28">
          <div className="mx-auto max-w-6xl px-5 md:px-10">
            <div data-reveal><Eyebrow n="04">{t('landing.sPricing')}</Eyebrow></div>
            <h2 data-reveal className="max-w-[20ch] text-[clamp(2rem,4.6vw,3.4rem)] leading-[1.06] font-semibold tracking-[-0.03em]">{t('landing.pricingTitle')}</h2>
            <p data-reveal className="mt-4 mb-10 max-w-xl text-lg text-fg-2">{t('billing.lead')}</p>
            <div data-reveal><PlanCards /></div>
            <p className="mt-6 text-xs text-fg-3">{t('billing.note')}</p>
          </div>
        </section>

        {/* Финальный призыв: бирюзовая полоса */}
        <section data-cta-wrap className="relative z-10 overflow-hidden bg-extra text-bg py-24 sm:py-32">
          <PixelField seed={51} count={9} tone="dark" />
          <div className="relative mx-auto grid max-w-6xl items-center gap-14 px-5 md:px-10 lg:grid-cols-[minmax(0,1fr)_minmax(0,26rem)]">
            <div>
              <div data-reveal><Eyebrow n="05" className="text-bg">{t('landing.s4')}</Eyebrow></div>
              <h2 data-reveal className="max-w-[16ch] text-[clamp(2rem,4.6vw,3.4rem)] leading-[1.06] font-semibold tracking-[-0.03em]">{t('landing.s4Title')}</h2>
              <p data-reveal className="mt-5 max-w-[46ch] font-pixel text-lg font-bold leading-relaxed text-bg">{t('landing.s4Text')}</p>
              <div data-reveal className="mt-8">
                <Link to="/workspace?from=2025-06-10&to=2025-08-05&run=1" className="group inline-flex items-center gap-3 rounded-md bg-bg px-8 py-3.5 text-base font-semibold text-text transition-[background-color,transform] duration-150 hover:bg-bg-2 active:scale-[0.97]">
                  {t('landing.cta')} <ArrowRight aria-hidden className="size-4 transition-transform duration-200 group-hover:translate-x-1" />
                </Link>
              </div>
            </div>
            <OrbitArt />
          </div>
        </section>

        <footer className="relative z-10 bg-bg py-8">
          <div className="mx-auto flex max-w-6xl flex-col items-center justify-between gap-3 px-5 text-xs text-fg-3 sm:flex-row md:px-10">
            <div className="flex items-center gap-3"><Logo className="text-text" markClassName="size-[29px]" /><span>{t('landing.footerNote')}</span></div>
            <div className="text-fg-3">{t('landing.footerArea')}</div>
          </div>
        </footer>
      </div>
    </div>
  );
}

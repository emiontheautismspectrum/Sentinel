import { useState } from 'react';
import { useSearchParams } from 'react-router';
import { Header } from '@/widgets/header/Header';
import { usePageTitle } from '@/shared/hooks/usePageTitle';
import { useT } from '@/shared/i18n';
import { cn } from '@/shared/lib/cn';
import { useAlerts } from '@/entities/loss/hooks';
import { AlertsTab } from './AlertsTab';
import { AnalysesTab } from './AnalysesTab';
import { AnalysisResult } from './AnalysisResult';
import { AreasTab } from './AreasTab';
import { MonitorsTab } from './MonitorsTab';
import { DistrictsTab } from './DistrictsTab';
import { ErrorBoundary } from '@/shared/ui/ErrorBoundary';

type Tab = 'areas' | 'analyses' | 'monitors' | 'alerts' | 'districts';
const tabs: [Tab, string][] = [['districts', 'tabDistricts'], ['areas', 'tabAreas'], ['analyses', 'tabAnalyses'], ['monitors', 'tabMonitors'], ['alerts', 'tabAlerts']];

export default function MonitoringPage() {
  const { t } = useT();
  usePageTitle(t('monitoring.pageTitle'));
  const [params] = useSearchParams();
  const fromUrl = tabs.find(([id]) => id === params.get('tab'))?.[0];
  const [tab, setTab] = useState<Tab>(fromUrl ?? 'districts');
  const [area, setArea] = useState<string | null>(null);
  const [alertJob, setAlertJob] = useState<string | null>(null);
  const unread = useAlerts({ limit: 1, isRead: false }).data?.total ?? 0;
  const go = (next: Tab, aoi: string | null = null) => { setArea(aoi); setAlertJob(null); setTab(next); };

  return (
    <div className="flex min-h-dvh flex-col">
      <Header />
      <main id="main" className="mx-auto w-full max-w-7xl flex-1 px-5 py-8 md:px-8">
        <h1 className="text-[clamp(1.6rem,3vw,2.2rem)] font-semibold tracking-[-0.02em]">{t('monitoring.h1')}</h1>
        <p className="mt-1.5 max-w-2xl text-fg-2">{t('monitoring.lead')}</p>

        <div role="tablist" aria-label={t('monitoring.tabsAria')} className="mt-7 mb-6 flex gap-1 overflow-x-auto border-b border-line">
          {tabs.map(([id, k]) => (
            <button key={id} role="tab" id={`mon-tab-${id}`} aria-selected={tab === id} aria-controls="mon-panel" tabIndex={tab === id ? 0 : -1} onClick={() => go(id)}
              onKeyDown={(e) => { const i = tabs.findIndex(([x]) => x === tab), n = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0; if (n) { e.preventDefault(); const nx = tabs[(i + n + tabs.length) % tabs.length][0]; go(nx); document.getElementById(`mon-tab-${nx}`)?.focus(); } }}
              className={cn('-mb-px flex shrink-0 cursor-pointer items-center gap-2 border-b-2 px-4 py-2.5 font-pixel text-[15px] font-bold tracking-[0.08em] uppercase transition-colors duration-150', tab === id ? 'border-accent text-text' : 'border-transparent text-fg-2 hover:text-text')}>
              {t(`monitoring.${k}`)}
              {id === 'alerts' && unread > 0 && <span className="rounded-full bg-alert px-1.5 py-px text-[11px] leading-4 font-semibold text-bg" aria-label={t('monitoring.unreadCount', { n: unread })}>{unread}</span>}
            </button>
          ))}
        </div>

        <div id="mon-panel" role="tabpanel" aria-labelledby={`mon-tab-${tab}`}>
          <ErrorBoundary key={tab} fallback={(reset, e) => <div role="alert" className="rounded-lg border border-alert/50 p-4 text-sm"><p>{e.message}</p><button className="mt-2 cursor-pointer text-accent underline" onClick={reset}>{t('monitoring.retry')}</button></div>}>
            {tab === 'areas' && <AreasTab onAnalyse={(id) => go('analyses', id)} onMonitor={(id) => go('monitors', id)} />}
            {tab === 'analyses' && <AnalysesTab presetAoi={area} />}
            {tab === 'monitors' && <MonitorsTab presetAoi={area} />}
            {tab === 'districts' && <DistrictsTab />}
            {tab === 'alerts' && (alertJob ? <AnalysisResult jobId={alertJob} onBack={() => setAlertJob(null)} /> : <AlertsTab onOpenResult={setAlertJob} />)}
          </ErrorBoundary>
        </div>
      </main>
    </div>
  );
}

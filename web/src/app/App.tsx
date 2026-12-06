import { useT } from '@/shared/i18n';
import { lazy, Suspense } from 'react';
import { BrowserRouter, HashRouter, Route, Routes } from 'react-router';

const Router = import.meta.env.VITE_STANDALONE ? HashRouter : BrowserRouter;
import { Loader2 } from 'lucide-react';
import { Providers } from './providers';
import { ErrorBoundary } from '@/shared/ui/ErrorBoundary';
import { env } from '@/shared/config/env';

const Landing = lazy(() => import('@/pages/landing/LandingPage'));
const Workspace = lazy(() => import('@/pages/workspace/WorkspacePage'));
const Monitoring = lazy(() => import('@/pages/monitoring/MonitoringPage'));
const DemoPlots = lazy(() => import('@/pages/plots/PlotsPage'));
const LivePlots = lazy(() => import('@/pages/plots/LivePlots'));
/** Участки: с настоящим бэкендом — его /plots, иначе богатый демо-набор. */
const Plots = () => (env.live ? <LivePlots /> : <DemoPlots />);
const Report = lazy(() => import('@/pages/report/ReportPage'));
const Billing = lazy(() => import('@/pages/billing/BillingPage'));
const About = lazy(() => import('@/pages/about/AboutPage'));
const NotFound = lazy(() => import('@/pages/NotFoundPage'));


/** Без анимации переходов между страницами: к ним возвращаются десятки раз за сеанс. */
function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<Landing />} />
      <Route path="/workspace" element={<Workspace />} />
      <Route path="/monitoring" element={<Monitoring />} />
      <Route path="/plots" element={<Plots />} />
      <Route path="/report" element={<Report />} />
      <Route path="/billing" element={<Billing />} />
      <Route path="/about" element={<About />} />
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}

export function App() {
  const { t } = useT();
  return (
    <ErrorBoundary fallback={(reset, e) => (
      <div role="alert" className="grid min-h-dvh place-items-center p-6 text-center"><div className="max-w-md">
        <h1 className="text-xl font-medium">{t('common.somethingWrong')}</h1><p className="mt-2 text-sm text-fg-2">{e.message}</p>
        <button onClick={() => { reset(); location.assign(import.meta.env.VITE_STANDALONE ? '#/workspace' : '/workspace'); }} className="mt-4 cursor-pointer rounded-lg bg-accent px-4 py-2 font-medium text-bg">{t('common.reload')}</button>
      </div></div>
    )}>
    <Providers>
      <Router>
        <a href="#main" className="sr-only-focus fixed top-2 left-2 z-[100] rounded-lg bg-accent px-4 py-2 text-sm font-medium text-bg focus:static">{t('common.skipToContent')}</a>
        <Suspense fallback={<div className="grid min-h-dvh place-items-center"><Loader2 className="size-6 animate-spin text-straw" aria-label={t('common.loading')} /></div>}>
          <AppRoutes />
        </Suspense>
      </Router>
    </Providers>
    </ErrorBoundary>
  );
}

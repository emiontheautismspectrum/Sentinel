import { useT } from '@/shared/i18n';
import { NavLink, Link } from 'react-router';
import { cn } from '@/shared/lib/cn';
import { Logo } from '@/shared/ui/Logo';
import { SettingsMenu } from '@/features/quality-switch/SettingsMenu';
import { useAlerts } from '@/entities/loss/hooks';

const links = [{ to: '/workspace', key: 'common.navWorkspace' }, { to: '/monitoring', key: 'monitoring.nav' }, { to: '/plots', key: 'common.navPlots' }, { to: '/report', key: 'common.navReport' }, { to: '/billing', key: 'common.navBilling' }, { to: '/about', key: 'common.navAbout' }];

/** `demo` оставлен для совместимости вызовов: надпись «Demo data» в шапке убрана, а происхождение данных видно в описании набора данных. */
export function Header(_props: { demo?: boolean }) {
  const { t } = useT();
  const unread = useAlerts({ limit: 1, isRead: false }).data?.total ?? 0;
  return (
    <header className="no-print z-20 flex min-h-13 shrink-0 flex-wrap items-center gap-x-6 gap-y-0 border-b border-line bg-bg-0 px-4 md:px-6">
      <Link to="/" aria-label={t('common.homeLink')} className="rounded-md"><Logo /></Link>
      <nav aria-label={t('common.mainNav')} className="order-last flex basis-full items-center gap-4 overflow-x-auto sm:order-none sm:basis-auto sm:gap-5 sm:self-stretch">
        {links.map((l) => (
          <NavLink key={l.to} to={l.to} className={({ isActive }) => cn('flex items-center border-b-2 py-2 font-pixel text-[15px] font-bold tracking-[0.08em] uppercase whitespace-nowrap transition-colors duration-150 sm:py-0', isActive ? 'border-accent text-fg-1' : 'border-transparent text-fg-2 hover:text-fg-1')}>{t(l.key)}{l.to === '/monitoring' && unread > 0 && <span className="ml-1.5 rounded-full bg-alert px-1.5 text-[11px] leading-4 font-semibold text-bg">{unread}</span>}</NavLink>
        ))}
      </nav>
      <div className="ml-auto flex items-center gap-3 py-2 sm:py-0">
        <SettingsMenu />
      </div>
    </header>
  );
}

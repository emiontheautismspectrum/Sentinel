import { useT } from '@/shared/i18n';
import { usePageTitle } from '@/shared/hooks/usePageTitle';
import { Link } from 'react-router';
import { Panel } from '@/shared/ui/Panel';
import { Header } from '@/widgets/header/Header';

const data = [1, 2, 3, 4, 5].map((i) => [`pages.d${i}`, `pages.d${i}Text`]);

export default function AboutPage() {
  const { t } = useT();
  usePageTitle(t('pages.aboutTitle'));
  return (
    <div className="min-h-dvh">
      <Header />
      <main id="main" className="mx-auto max-w-2xl p-6 pb-16">
        <h1 className="text-4xl font-medium tracking-tight">{t('pages.aboutTitle')}</h1>
        <p className="mt-3 text-lg leading-relaxed text-fg-2">{t('pages.aboutLead1')} <span className="text-fg-1">{t('pages.aboutLead2')}</span>.</p>

        <Panel title={t('pages.howRead')} className="mt-8">
          <ul className="list-disc space-y-2 pl-5 leading-relaxed text-fg-1/90">
            <li><b>{t('pages.r1a')}</b> {t('pages.r1b')}</li>
            <li>{t('pages.r2')}</li>
            <li>{t('pages.r3')}</li>
            <li>{t('pages.r4')}</li>
          </ul>
        </Panel>

        <Panel title={t('pages.methods')}>
          <dl className="space-y-3 text-sm leading-relaxed">
            {[1, 2, 3, 4].map((i) => [`pages.me${i}`, `pages.me${i}Text`]).map(([k, v]) => (
              <div key={k}><dt className="font-medium">{t(k)}</dt><dd className="text-fg-2">{t(v)}</dd></div>
            ))}
          </dl>
          <Link to="/plots" className="mt-3 inline-block underline decoration-line-2 underline-offset-4 hover:text-fg-1">{t('pages.openPlots')}</Link>
          <p className="mt-2 text-xs text-fg-3">{t('pages.rulesNote')}</p>
        </Panel>

        <Panel title={t('pages.dataTitle')} className="border-straw/40">
          <p className="leading-relaxed">{t('pages.dataText1')} <b className="text-straw">{t('pages.dataText2')}</b>{t('pages.dataText3')}</p>
        </Panel>

        <Panel title={t('pages.realTitle')}>
          <table className="w-full text-sm"><tbody>{data.map(([k, v]) => <tr key={k} className="border-t border-line first:border-0"><th className="w-36 py-2.5 pr-3 text-left align-top font-medium">{t(k)}</th><td className="py-2.5 text-fg-2">{t(v)}</td></tr>)}</tbody></table>
          <p className="mt-3 text-xs text-fg-3">{t('pages.realNote')}</p>
        </Panel>

        <Panel title={t('pages.distTitle')}>
          <p className="leading-relaxed text-fg-2">{t('pages.distText')}</p>
        </Panel>

        <Panel title={t('pages.offlineTitle')}>
          <p className="leading-relaxed text-fg-2">{t('pages.offlineText')}</p>
        </Panel>

        <Link to="/workspace" className="mt-6 inline-block underline decoration-line-2 underline-offset-4 hover:text-fg-1">{t('common.openWorkspace')}</Link>
      </main>
    </div>
  );
}

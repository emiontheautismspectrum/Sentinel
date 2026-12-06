import { Link } from 'react-router';
import type { DataSource } from '@/entities/territory/model';
import { fmtDateShort } from '@/shared/lib/format';
import { useT } from '@/shared/i18n';

export function SourceBar({ source, from, to }: { source: DataSource; from: string; to: string }) {
  const { t } = useT();
  return (
    <footer className="no-print flex items-center gap-x-4 overflow-hidden whitespace-nowrap border-t border-line bg-bg-0 px-4 py-2 text-xs text-fg-2">
      <span className="shrink-0">{t('workspace.source')} <span className="text-fg-1">{source.name}</span></span>
      <span className="hidden truncate xl:inline">{source.type}</span>
      <span>{t('workspace.imagesFor', { from: fmtDateShort(from), to: fmtDateShort(to) })}</span>
      <Link to="/about" className="ml-auto shrink-0 underline decoration-line-2 underline-offset-4 hover:text-fg-1">{t('workspace.datasetLink')}</Link>
    </footer>
  );
}

import { useLocale, useT } from '@/shared/i18n';
import * as Popover from '@radix-ui/react-popover';
import { Settings2 } from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
import { cn } from '@/shared/lib/cn';
import { Switch } from '@/shared/ui/Switch';
import { Tooltip } from '@/shared/ui/Tooltip';
import { useWorkspace, type Quality } from '@/features/workspace/store';

const qualities: { id: Quality; key: string }[] = [{ id: 'auto', key: 'common.qualityAuto' }, { id: 'high', key: 'common.qualityHigh' }, { id: '2d', key: 'common.quality2d' }];

export function SettingsMenu() {
  const { quality, setQuality, simulateError, setSimulateError, fallbackCompare, setFallbackCompare } = useWorkspace();
  const qc = useQueryClient();
  const { t, locale } = useT();
  const setLocale = useLocale((s) => s.setLocale);
  return (
    <Popover.Root>
      <Tooltip label={t('common.settings')}><Popover.Trigger asChild>
        <button aria-label={t('common.settings')} className="grid size-8 cursor-pointer place-items-center rounded-md text-fg-2 transition-colors duration-150 hover:bg-white/5 hover:text-fg-1"><Settings2 className="size-4" /></button>
      </Popover.Trigger></Tooltip>
      <Popover.Portal>
        <Popover.Content align="end" sideOffset={8} className="z-50 w-72 rounded-lg border border-line-2 bg-bg-1 p-4 text-sm shadow-float">
          <div className="mb-1 font-medium">{t('common.graphicsQuality')}</div>
          <div role="group" aria-label={t('common.graphicsQuality')} className="mb-1 grid grid-cols-3 gap-0.5 rounded-md bg-bg-0 p-0.5">
            {qualities.map((q) => (
              <button key={q.id} aria-pressed={quality === q.id} onClick={() => setQuality(q.id)}
                className={cn('cursor-pointer rounded px-2 py-1 text-xs transition-colors duration-150', quality === q.id ? 'bg-bg-2 text-fg-1' : 'text-fg-2 hover:text-fg-1')}>{t(q.key)}</button>
            ))}
          </div>
          <p className="mb-4 text-xs text-fg-3">{t('common.qualityAutoHint')}</p>
          <div className="mb-1 font-medium">{t('common.language')}</div>
          <div role="group" aria-label={t('common.language')} className="mb-4 grid grid-cols-2 gap-0.5 rounded-md bg-bg-0 p-0.5">
            {(['en', 'ru'] as const).map((l) => (
              <button key={l} lang={l} aria-pressed={locale === l} onClick={() => setLocale(l)}
                className={cn('cursor-pointer rounded px-2 py-1 text-xs transition-colors duration-150', locale === l ? 'bg-bg-2 text-fg-1' : 'text-fg-2 hover:text-fg-1')}>{l === 'en' ? 'English' : 'Русский'}</button>
            ))}
          </div>
          <label className="mb-3 flex cursor-pointer items-start justify-between gap-3">
            <span><span className="block">{t('common.fallbackCompare')}</span><span className="text-xs text-fg-3">{t('common.fallbackCompareHint')}</span></span>
            <Switch checked={fallbackCompare} onCheckedChange={setFallbackCompare} aria-label={t('common.fallbackCompare')} />
          </label>
          <label className="flex cursor-pointer items-start justify-between gap-3">
            <span><span className="block">{t('common.simulateError')}</span><span className="text-xs text-fg-3">{t('common.simulateErrorHint')}</span></span>
            <Switch checked={simulateError} onCheckedChange={(v) => { setSimulateError(v); qc.removeQueries({ queryKey: ['analysis'] }); qc.removeQueries({ queryKey: ['plots'] }); }} aria-label={t('common.simulateError')} />
          </label>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

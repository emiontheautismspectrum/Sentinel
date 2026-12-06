import AxeBuilder from '@axe-core/playwright';
import { expect, test } from '@playwright/test';

// Автоматическая проверка WCAG 2.1 A/AA. Автоматика ловит не всё, но серьёзные нарушения не должны возвращаться.
const pages: [string, string, () => Promise<void> | void][] = [
  ['главная', '/', () => {}],
  ['рабочий экран с результатом', '/workspace?from=2025-06-10&to=2025-08-05&run=1', () => {}],
  ['участки: причина', '/plots?plot=plot-1&tab=cause', () => {}],
  ['участки: норма', '/plots?plot=plot-6&tab=norm', () => {}],
  ['участки: восстановление', '/plots?plot=plot-5&tab=recovery', () => {}],
  ['отчёт без данных', '/report', () => {}],
  ['о проекте', '/about', () => {}],
  ['страница не найдена', '/net-takoy-stranicy', () => {}],
];

for (const [name, url] of pages) {
  test(`доступность: ${name}`, async ({ page }) => {
    await page.goto(url);
    await expect(page.getByRole('heading', { level: 1 }).first()).toBeAttached({ timeout: 15_000 });
    await page.waitForTimeout(name === 'главная' ? 3500 : 2200);
    const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze();
    expect(violations.map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`)).toEqual([]);
  });
}

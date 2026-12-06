import { expect, test } from '@playwright/test';

test.describe('Участки: четыре идеи', () => {
  test('Space Priority + Forest Proof: участок 1 первый, причина — человек, есть доказательства', async ({ page }) => {
    await page.goto('/plots');
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Where to put the money');
    await expect(page.getByRole('heading', { level: 2, name: 'Plot 1' })).toBeVisible();
    await expect(page.getByRole('heading', { name: 'People: grazing and farming pressure' })).toBeVisible();
    await expect(page.getByText('high', { exact: true })).toBeVisible();
    expect(await page.getByRole('heading', { level: 4, name: 'Evidence' }).locator('xpath=following-sibling::ul[1]/li').count()).toBeGreaterThanOrEqual(5);
    await expect(page.getByRole('list', { name: 'Investment queue' }).getByRole('listitem').first()).toContainText('Plot 1');
  });

  test('2021 — засуха: вкладывать не во что', async ({ page }) => {
    await page.goto('/plots?year=2021');
    await expect(page.getByRole('heading', { name: 'Drought', exact: true })).toBeVisible();
    await expect(page.getByText('nothing to invest in')).toBeVisible();
    await expect(page.getByRole('list', { name: 'Investment queue' }).getByText('Invest', { exact: true })).toHaveCount(0);
  });

  test('Forest Recovery: три меры — три разных вердикта', async ({ page }) => {
    for (const [plot, verdict] of [['plot-5', 'It worked'], ['plot-7', 'Partly'], ['plot-6', 'It did not work']]) {
      await page.goto(`/plots?plot=${plot}&tab=recovery`);
      await expect(page.getByRole('heading', { level: 3, name: verdict, exact: true })).toBeVisible();
    }
    await page.goto('/plots?plot=plot-2&tab=recovery');
    await expect(page.getByRole('heading', { level: 3, name: 'No measures recorded' })).toBeVisible();
  });

  test('Terra Signature: два статуса — по своей норме и по средней территории', async ({ page }) => {
    await page.goto('/plots?plot=plot-6&tab=norm');
    await expect(page.getByText('Against its own norm the plot is')).toBeVisible();
    await expect(page.getByText('The assessments diverge')).toBeVisible();
  });

  test('бюджет двигает вложения; выбор участка по карте; адрес хранит состояние', async ({ page }) => {
    await page.goto('/plots?budget=0');
    await expect(page.getByText('0 ha covered')).toBeVisible();
    const slider = page.getByRole('slider', { name: /Budget/ });
    await slider.focus();
    await page.keyboard.press('End');
    await expect(page.getByText('(3 of 3 plots)')).toBeVisible();
    await expect(page).toHaveURL(/budget=\d+/);
    await page.getByRole('button', { name: /^Plot 4:/ }).click();
    await expect(page.getByRole('heading', { level: 2, name: 'Plot 4' })).toBeVisible();
    await expect(page).toHaveURL(/plot=plot-4/);
  });

  test('ошибка загрузки участков показывает повтор и после отключения ошибки данные приходят', async ({ page }) => {
    await page.goto('/workspace');
    await page.getByRole('button', { name: 'Display settings' }).click();
    await page.getByRole('switch', { name: 'Simulate an error' }).click();
    await page.keyboard.press('Escape');
    await page.getByRole('link', { name: 'Plots' }).click();
    await expect(page.getByText('Could not load the plots')).toBeVisible({ timeout: 15_000 });
    await page.getByRole('button', { name: 'Display settings' }).click();
    await page.getByRole('switch', { name: 'Simulate an error' }).click();
    await page.keyboard.press('Escape');
    await page.getByRole('button', { name: 'Retry' }).click();
    await expect(page.getByRole('heading', { level: 1 })).toHaveText('Where to put the money', { timeout: 15_000 });
  });
});

test.describe('Связность и выгрузка', () => {
  test('с рабочего экрана можно перейти к разбору причины на странице участков', async ({ page }) => {
    await page.goto('/workspace?from=2025-06-10&to=2025-08-05&run=1');
    await page.getByRole('link', { name: /open on the Plots page/ }).click();
    await expect(page).toHaveURL(/\/plots\?plot=plot-1&tab=cause/);
    await expect(page.getByRole('heading', { level: 2, name: 'Plot 1' })).toBeVisible();
  });

  test('план вложений скачивается в CSV с заголовком, BOM и участком 1', async ({ page }) => {
    await page.goto('/plots');
    const [dl] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: /Download plan/ }).click()]);
    expect(dl.suggestedFilename()).toBe('uzspace-plan-2025.csv');
    const text = (await (await import('node:fs/promises')).readFile((await dl.path())!, 'utf8'));
    expect(text.charCodeAt(0)).toBe(0xfeff);
    expect(text).toContain('Rank;Plot;Area, ha');
    expect(text).toContain('Plot 1');
    expect(text).toContain('Working assumptions');
  });

  test('карточки главной ведут в нужный раздел', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByRole('tab')).toHaveCount(6);
    await page.getByRole('tab', { name: /Did the measure work/ }).click();
    // Секция модулей привязана к прокрутке: ждём, пока страница доедет до выбранного шага
    await page.waitForTimeout(2000);
    await expect(page.getByRole('tab', { name: /Did the measure work/ })).toHaveAttribute('aria-selected', 'true');
    await page.getByRole('link', { name: 'Open the Plots page' }).click();
    await expect(page).toHaveURL(/\/plots\?plot=plot-5&tab=recovery/);
    await expect(page.getByRole('heading', { level: 3, name: 'It worked', exact: true })).toBeVisible();
  });

  test('у каждой страницы свой заголовок вкладки', async ({ page }) => {
    for (const [url, title] of [['/workspace', 'Workspace'], ['/plots', 'Plots'], ['/about', 'About'], ['/report', 'Report']]) {
      await page.goto(url);
      await expect(page).toHaveTitle(new RegExp(`^${title}`));
    }
  });

  test('расчёт приоритета раскрывается и называет составляющие', async ({ page }) => {
    await page.goto('/plots');
    await page.getByText('Priority calculation').click();
    for (const k of ['Severity', 'Persistence', 'Recoverability', 'Benefit', 'Cost']) await expect(page.getByRole('rowheader', { name: k })).toBeVisible();
  });

  test('подсказки «что проверить на месте» зависят от причины', async ({ page }) => {
    await page.goto('/plots?plot=plot-1&tab=cause');
    await expect(page.getByText('What to check on site')).toBeVisible();
    await expect(page.getByText('Livestock numbers and the grazing schedule')).toBeVisible();
    await page.goto('/plots?year=2021&plot=plot-2&tab=cause');
    await expect(page.getByText('Rainfall and soil moisture')).toBeVisible();
  });
});

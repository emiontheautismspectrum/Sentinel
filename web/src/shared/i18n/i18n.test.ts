import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { getCatalog, translate, translatePlural } from './index';

const en = getCatalog('en');
const ru = getCatalog('ru');
const params = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join(',');

function walk(dir: string, out: string[] = []): string[] {
  for (const f of readdirSync(dir)) {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) walk(p, out); else if (/\.(ts|tsx)$/.test(f)) out.push(p);
  }
  return out;
}
const SRC = join(__dirname, '..', '..');
const posix = (f: string) => f.replaceAll('\\', '/');
const files = walk(SRC).filter((f) => !posix(f).includes('/i18n/') && !/\.test\./.test(f));

describe('каталоги переводов', () => {
  it('русский каталог содержит те же ключи, что английский', () => {
    expect(Object.keys(ru).sort()).toEqual(Object.keys(en).sort());
  });
  it('именованные параметры совпадают в обоих языках', () => {
    for (const k of Object.keys(en)) expect(params(ru[k]), k).toBe(params(en[k]));
  });
  it('нет пустых значений', () => {
    for (const [k, v] of Object.entries(en)) expect(v.trim(), k).not.toBe('');
  });
  it('все ключи, используемые в коде, есть в английском каталоге', () => {
    const missing: string[] = [];
    for (const f of files) {
      const s = readFileSync(f, 'utf8');
      for (const m of s.matchAll(/\b(?:t|tt|tr|tn)\(\s*'([a-z]+\.[A-Za-z0-9_]+)'/g)) if (!(m[1] in en) && !(`${m[1]}.other` in en)) missing.push(`${posix(f).replace(posix(SRC), 'src')}: ${m[1]}`);
    }
    expect(missing).toEqual([]);
  });
  it('в коде интерфейса нет собственных русских строк', () => {
    const found: string[] = [];
    for (const f of files) {
      if (posix(f).includes('/mocks/')) continue;
      readFileSync(f, 'utf8').split(/\r?\n/).forEach((line, i) => {
        const t = line.trim();
        if (t.startsWith('//') || t.startsWith('/*') || t.startsWith('*')) return;
        const code = line.replace(/\/\*.*?\*\//g, '').replace(/\s\/\/.*$/, '');
        if (/[А-Яа-яЁё]/.test(code) && !code.includes("'Русский'")) found.push(`${posix(f).replace(posix(SRC), 'src')}:${i + 1}`);
      });
    }
    expect(found).toEqual([]);
  });
});

describe('подстановка и множественное число', () => {
  it('подставляет параметры и оставляет неизвестные', () => {
    expect(translate('en', 'workspace.diffNote', { from: 'A', to: 'B' })).toBe('Difference = After − Before. Images: A and B');
    expect(translate('en', 'landing.cmpCheck', {})).toContain('{zone}');
  });
  it('английский как запасной язык для отсутствующего ключа', () => {
    expect(translate('ru', 'no.such.key')).toBe('no.such.key');
  });
  it('выбирает форму множественного числа', () => {
    expect(translatePlural('en', 'plots.noPlural', 1)).toBe('plots.noPlural.other');
  });
});

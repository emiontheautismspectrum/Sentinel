import { afterEach, describe, expect, it, vi } from 'vitest';

const load = async (nav: Record<string, unknown>) => {
  vi.resetModules();
  vi.stubGlobal('navigator', { hardwareConcurrency: 8, ...nav });
  vi.stubGlobal('matchMedia', () => ({ matches: false }));
  return import('./device');
};
afterEach(() => vi.unstubAllGlobals());

describe('device tier', () => {
  it('treats a capable device as high', async () => {
    expect((await load({ deviceMemory: 8 })).detectTier()).toBe('high');
  });
  it('treats low memory or few cores as low', async () => {
    expect((await load({ deviceMemory: 4 })).detectTier()).toBe('low');
    expect((await load({ hardwareConcurrency: 4 })).detectTier()).toBe('low');
  });
  it('drops 3D on data saver and very low memory', async () => {
    expect((await load({ connection: { saveData: true } })).detectTier()).toBe('none');
    expect((await load({ deviceMemory: 2 })).detectTier()).toBe('none');
  });
  it('lets the user override detection', async () => {
    const d = await load({ deviceMemory: 2 });
    expect(d.resolveTier('high')).toBe('high');
    expect(d.resolveTier('2d')).toBe('none');
    expect(d.resolveTier('auto')).toBe('none');
  });
});

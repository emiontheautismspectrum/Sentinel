import { installInPageApi } from './inpage';

// В автономном HTML снимки лежат внутри файла. publicDir отключён в vite.standalone.config.ts, поэтому импорт из public разрешён.
const images = import.meta.glob('../../public/demo/*.{png,webp}', { eager: true, query: '?inline', import: 'default' }) as Record<string, string>;
const byName = Object.fromEntries(Object.entries(images).map(([p, v]) => [p.split('/').pop()!, v]));
const inlineImages = (body: unknown) => JSON.parse(JSON.stringify(body).replace(/\/demo\/([\w.-]+\.(?:png|webp))/g, (m, n: string) => byName[n] ?? m));

export const installStandaloneApi = () => installInPageApi(inlineImages);

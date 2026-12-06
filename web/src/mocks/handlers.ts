import { delay, http, HttpResponse } from 'msw';
import { resolveMock } from './api';

export const handlers = [
  http.get('*/api/v1/*', async ({ request }) => {
    const r = resolveMock(new URL(request.url), !!request.headers.get('x-demo-fail'), request.headers.get('accept-language'));
    if (!r) return;
    if (r.delay) await delay(r.delay);
    return HttpResponse.json(r.body as never, { status: r.status });
  }),
];

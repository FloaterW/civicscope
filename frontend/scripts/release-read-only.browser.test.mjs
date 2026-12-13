/** Localhost-only regression for writes that bypass Chromium routing on unload. */
import assert from 'node:assert/strict';
import http from 'node:http';
import { randomUUID } from 'node:crypto';
import { test } from 'node:test';
import { chromium } from 'playwright';
import { installReadOnlyGuard, readWriteJournals } from './release-read-only.mjs';
import { createRequestPacer } from './release-pacing.mjs';

test('read-only guard survives real browser navigation and page teardown', { timeout: 90000 }, async t => {
  const received = [];
  const server = http.createServer(async (request, response) => {
    // Drain only this test's fixed fixture; never persist bodies or headers.
    for await (const chunk of request) { void chunk; /* Discard body. */ }
    received.push({ method: request.method, path: new URL(request.url, 'http://localhost').pathname });
    if (request.method === 'POST') { response.writeHead(204); response.end(); return; }
    if (request.url === '/get-failure') { response.writeHead(503); response.end('expected failure'); return; }
    // Chromium now disables unload by default. Opt in only on this local
    // fixture so the legacy handler is actually exercised alongside pagehide.
    response.writeHead(200, {
      'Content-Type': 'text/html', 'Cache-Control': 'no-store',
      'Permissions-Policy': 'unload=(self)',
    });
    response.end(`<!doctype html><title>Local write guard regression</title><script>
      window.emit = () => fetch('/api/client-errors', {
        method: 'POST', body: 'fixed test fixture', credentials: 'omit', keepalive: true
      }).catch(() => {});
    </script>`);
  });
  let browser;
  try {
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
    const origin = `http://127.0.0.1:${server.address().port}`;
    browser = await chromium.launch({ headless: true });
    const scenarios = [
      'foreground', 'pagehide', 'beforeunload', 'unload', 'immediate-navigation',
      'pagehide-close', 'unload-close', 'pagehide-beacon',
    ];
    for (const scenario of scenarios) await t.test(scenario, { timeout: 10000 }, async () => {
      const context = await browser.newContext({ serviceWorkers: 'block' });
      const key = `__civicscope_release_readonly_${randomUUID()}`;
      const start = received.length;
      try {
        await context.addInitScript(installReadOnlyGuard, { key });
        // Match the production smoke's second-layer blocker. It alone misses
        // pagehide/unload keepalive; the server remains the independent oracle.
        await context.route('**/*', async route => {
          const request = route.request();
          if (new URL(request.url()).origin !== origin || !['GET', 'HEAD', 'OPTIONS'].includes(request.method())) {
            await route.abort('blockedbyclient');
          } else await route.continue();
        });
        const page = await context.newPage();
        await page.goto(`${origin}/probe`);
        assert(await page.evaluate(key => globalThis[key](), key));
        const reads = await page.evaluate(async () => ({
          success: (await fetch('/get-control')).status,
          failure: (await fetch('/get-failure')).status,
        }));
        assert.deepEqual(reads, { success: 200, failure: 503 });
        if (scenario === 'foreground') await page.evaluate(() => emit());
        else if (scenario === 'immediate-navigation') {
          await page.evaluate(() => {
            void emit();
            // This fixture must unload the document to exercise keepalive loss.
            // eslint-disable-next-line @next/next/no-location-assign-relative-destination
            location.href = '/done';
          });
          await page.waitForURL(`${origin}/done`);
        } else {
          await page.evaluate(({ event, beacon }) => addEventListener(event, () => {
            if (beacon) navigator.sendBeacon('/api/client-errors', 'fixed test fixture');
            else void emit();
          }), { event: scenario.split('-')[0], beacon: scenario.endsWith('-beacon') });
          if (scenario.endsWith('-close')) await page.close();
          else await page.goto(`${origin}/done`);
        }
        if (!page.isClosed()) await page.close();
        assert(page.isClosed());
        // Recovery must happen after unload, without running the app again.
        const state = await context.storageState();
        const writes = readWriteJournals(state, { key, baseOrigin: origin });
        assert.equal(writes.length, 1);
        assert.equal(writes[0].method, 'POST');
        assert.equal(writes[0].endpoint, 'client-errors');
        assert.equal(writes[0].transport, scenario.endsWith('-beacon') ? 'beacon' : 'fetch');
        await new Promise(resolve => setTimeout(resolve, 250));
        assert.equal(received.slice(start).filter(item => item.method !== 'GET').length, 0,
          'A write reached the independent local server');
        assert.equal(received.slice(start).filter(item => item.path === '/probe').length, 1,
          'Evidence collection must not reload the application');
      } finally { await context.close(); }
    });
  } finally {
    await browser?.close();
    server.closeAllConnections();
    await new Promise(resolve => server.close(resolve));
  }
});

test('cancelled hydration requests do not exhaust the real 15s archive timeout', { timeout: 45000 }, async () => {
  const received = [], starts = [], skips = [], pending = new Set();
  const server = http.createServer((request, response) => {
    received.push({ method: request.method, path: request.url });
    response.writeHead(200, { 'Content-Type': request.url.startsWith('/api/') ? 'application/json' : 'text/html' });
    response.end(request.url.startsWith('/api/') ? '{"ok":true}' : '<!doctype html><title>Pacing fixture</title>');
  });
  const pacer = createRequestPacer({ intervalMs: 3500,
    onStart: item => starts.push(item), onSkip: item => skips.push(item) });
  let browser, context;
  try {
    await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
    const origin = `http://127.0.0.1:${server.address().port}`;
    browser = await chromium.launch({ headless: true });
    context = await browser.newContext({ serviceWorkers: 'block' });
    const key = `__civicscope_release_readonly_${randomUUID()}`;
    await context.addInitScript(installReadOnlyGuard, { key });
    const page = await context.newPage();
    page.on('request', request => pending.add(request));
    page.on('requestfailed', request => pending.delete(request));
    page.on('requestfinished', request => pending.delete(request));
    await context.route('**/*', async route => {
      const request = route.request(), url = new URL(request.url());
      if (url.origin !== origin || request.method() !== 'GET') return route.abort('blockedbyclient');
      if (url.pathname.startsWith('/api/')) {
        const started = await pacer.schedule({ path: url.pathname }, () => pending.has(request) && !page.isClosed());
        if (!started) return;
      }
      await route.continue();
    });
    await page.goto(origin);
    await page.evaluate(async () => { await fetch('/api/map').then(response => response.json()); });
    await page.evaluate(async () => {
      const obsolete = new AbortController();
      const requests = ['/api/old-summary', '/api/old-compare'].map(url => fetch(url, { signal: obsolete.signal }));
      // Attach rejection handlers before cancellation, as the app does.
      const finished = Promise.allSettled(requests);
      await new Promise(resolve => setTimeout(resolve, 100));
      obsolete.abort();
      await finished;
    });
    const values = await page.evaluate(async () => {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 15000);
      try {
        return await Promise.all(['/api/summary', '/api/compare', '/api/archive'].map(async url => {
          try { return (await fetch(url, { signal: controller.signal })).status; }
          catch { void fetch('/api/client-errors', { method: 'POST', keepalive: true }).catch(() => {}); return 'failed'; }
        }));
      } finally { clearTimeout(timer); }
    });
    assert.deepEqual(values, [200, 200, 200]);
    await page.close();
    await pacer.drain();
    assert.deepEqual(readWriteJournals(await context.storageState(), { key, baseOrigin: origin }), []);
    assert.deepEqual(skips.map(item => item.path), ['/api/old-summary', '/api/old-compare']);
    assert.deepEqual(received.filter(item => item.path.startsWith('/api/')).map(item => item.path),
      ['/api/map', '/api/summary', '/api/compare', '/api/archive']);
    for (let index = 1; index < starts.length; index += 1) {
      const spacing = starts[index].ms - starts[index - 1].ms;
      assert(spacing >= 3500, `Actual request starts were only ${spacing}ms apart`);
    }
    assert.equal(received.filter(item => item.method !== 'GET').length, 0);
  } finally {
    await context?.close();
    await browser?.close();
    await pacer.drain();
    server.closeAllConnections();
    await new Promise(resolve => server.close(resolve));
  }
});

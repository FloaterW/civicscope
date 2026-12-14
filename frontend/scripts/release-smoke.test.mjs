import assert from 'node:assert/strict';
import { test } from 'node:test';
import vm from 'node:vm';
import { installReadOnlyGuard, readWriteJournals } from './release-read-only.mjs';
import { classifyErrors, verifyClassifierOffline, selectedDataReady } from './release-smoke-diagnostics.mjs';
import { parseOptions, matchesRelease, classifyApiTarget, isOptionalTelemetryScript } from './release-smoke-options.mjs';
import { createRequestPacer } from './release-pacing.mjs';

const sha = 'a'.repeat(40);
const args = ['--run', '--base=https://web.example', '--api=https://api.example',
  `--expected-frontend-sha=${sha}`, `--expected-backend-sha=${sha}`];

test('selected data readiness requires the latest comparison and works without a hidden summary', () => {
  const selection = { documentId: 2, geoid: '3520005', apiOrigin: 'https://api.example' };
  const summary = { documentId: 2, method: 'GET', url: 'https://api.example/api/summary?ids=3520005', createdMs: 10, finishedMs: 20, status: 200 };
  const compare = { ...summary, url: 'https://api.example/api/compare?ids=3520005,3524001' };
  assert.equal(selectedDataReady([compare], selection), true);
  assert.equal(selectedDataReady([summary, compare], selection), true);
  assert.equal(selectedDataReady([summary, compare, { ...compare, createdMs: 21, finishedMs: 30 }], selection), true);
  assert.equal(selectedDataReady([summary, { ...summary }], selection), false);
  for (const change of [{ finishedMs: undefined }, { status: 500 }, { createdMs: 50 },
    { url: 'https://old.example/api/compare?ids=3520005' }, { url: 'https://api.example/api/compare?ids=3524001' }]) {
    assert.equal(selectedDataReady([summary, compare, { ...compare, ...change }], selection), false);
  }
  assert.equal(selectedDataReady([summary, compare], { ...selection, documentId: 3 }), false);
  assert.equal(selectedDataReady([summary, compare], { ...selection, year: null }), true);
  assert.equal(selectedDataReady([summary, compare], { ...selection, year: '2025' }), false);
  const year2025 = [summary, compare].map(item => ({ ...item, url: `${item.url}&year=2025` }));
  assert.equal(selectedDataReady(year2025, { ...selection, year: '2025' }), true);
  assert.equal(selectedDataReady(year2025, { ...selection, year: null }), false);
});

test('pacing spaces live starts and skips cancelled entries without reserving slots', async () => {
  let clock = 10000;
  const starts = [], skips = [];
  const pacer = createRequestPacer({ intervalMs: 3500, now: () => clock,
    wait: async ms => { clock += ms; }, onStart: item => starts.push(item), onSkip: item => skips.push(item) });
  assert.equal(await pacer.schedule({ id: 'map' }), true);
  const results = await Promise.all([
    pacer.schedule({ id: 'old-summary' }, () => false),
    pacer.schedule({ id: 'old-compare' }, () => false),
    ...['summary', 'compare', 'archive'].map(id => pacer.schedule({ id })),
  ]);
  await pacer.drain();
  assert.deepEqual(results, [false, false, true, true, true]);
  assert.deepEqual(starts.map(item => [item.id, item.ms]), [
    ['map', 10000], ['summary', 13500], ['compare', 17000], ['archive', 20500],
  ]);
  assert.deepEqual(skips.map(item => item.id), ['old-summary', 'old-compare']);
  assert(starts.at(-1).ms - starts[0].ms < 15000, 'The archive must retain its normal 15s timeout');
});

test('cancelling during the pacing wait leaves the next actual start correctly spaced', async () => {
  let clock = 10000, active = true, cancelInWait = false;
  const starts = [], skips = [];
  const pacer = createRequestPacer({ intervalMs: 3500, now: () => clock,
    wait: async ms => { clock += ms; if (cancelInWait) active = false; },
    onStart: item => starts.push(item), onSkip: item => skips.push(item) });
  await pacer.schedule({ id: 'first' });
  cancelInWait = true;
  assert.equal(await pacer.schedule({ id: 'cancelled' }, () => active), false);
  await pacer.schedule({ id: 'replacement' });
  assert.deepEqual(starts.map(item => item.ms), [10000, 13500]);
  assert.deepEqual(skips.map(item => item.id), ['cancelled']);
});

test('pacing errors remain visible without poisoning subsequent queued work', async () => {
  let clock = 10000;
  const starts = [];
  const pacer = createRequestPacer({ intervalMs: 3500, now: () => clock,
    wait: async ms => { clock += ms; }, onStart: item => starts.push(item) });
  await assert.rejects(pacer.schedule({ id: 'broken' }, () => { throw new Error('fixture'); }), /fixture/);
  assert.equal(await pacer.schedule({ id: 'next' }), true);
  assert.deepEqual(starts.map(item => item.id), ['next']);
});

test('pacing rechecks its deadline after early timer wakeups', async () => {
  let clock = 10000;
  const starts = [], waits = [];
  const pacer = createRequestPacer({ intervalMs: 3500, now: () => clock,
    wait: async ms => { waits.push(ms); clock += ms > 1 ? ms - 1 : ms; },
    onStart: item => starts.push(item) });
  await pacer.schedule({ id: 'first' });
  await pacer.schedule({ id: 'second' });
  await pacer.schedule({ id: 'third' });
  assert.deepEqual(starts.map(item => item.ms), [10000, 13500, 17000]);
  assert.deepEqual(waits, [3500, 1, 3500, 1]);
});

test('cancellation during a corrective timer wait preserves the last actual start', async () => {
  let clock = 10000, active = true;
  const starts = [], skips = [], waits = [];
  const pacer = createRequestPacer({ intervalMs: 3500, now: () => clock,
    wait: async ms => {
      waits.push(ms);
      if (ms > 1) clock += ms - 1;
      else if (ms > 0) { clock += ms; active = false; }
    }, onStart: item => starts.push(item), onSkip: item => skips.push(item) });
  await pacer.schedule({ id: 'first' });
  assert.equal(await pacer.schedule({ id: 'cancelled' }, () => active), false);
  await pacer.schedule({ id: 'replacement' });
  assert.deepEqual(starts.map(item => [item.id, item.ms]), [['first', 10000], ['replacement', 13500]]);
  assert.deepEqual(skips.map(item => item.id), ['cancelled']);
  assert.deepEqual(waits, [3500, 1]);
});

test('running requires explicit origins and full expected identities', () => {
  assert.equal(parseOptions([]).mode, 'help');
  assert.equal(parseOptions(['--check']).mode, 'check');
  assert.throws(() => parseOptions(['--run']));
  assert.throws(() => parseOptions(args.filter(value => !value.startsWith('--expected-backend-sha='))));
  assert.throws(() => parseOptions([...args.slice(0, -1), '--expected-backend-sha=main']));
  assert.throws(() => parseOptions([...args.slice(0, -1), `--expected-backend-sha=${sha}\n`]));
  const parsed = parseOptions(args);
  assert.equal(parsed.frontendSha, sha);
  assert.equal(parsed.base.origin, 'https://web.example');
});

for (const origin of ['https://user:secret@example.test', 'https://example.test/api',
  'https://example.test/?token=private', 'https://example.test/#private', 'http://public.example', 'file:///tmp']) {
  test(`rejects non-origin or nonsecure target ${new URL(origin).protocol}`, () => {
    assert.throws(() => parseOptions(args.map(value => value.startsWith('--base=') ? `--base=${origin}` : value)));
  });
}

test('public pacing cannot be disabled; fast checks require two loopback origins', () => {
  assert.throws(() => parseOptions([...args, '--pace-ms=0']));
  assert.throws(() => parseOptions([...args.map(value => value.startsWith('--base=') ? '--base=http://127.0.0.1:3101' : value), '--pace-ms=0']));
  const local = args.map(value => value.startsWith('--base=') ? '--base=http://127.0.0.1:3101' : value.startsWith('--api=') ? '--api=http://localhost:8000' : value);
  assert.equal(parseOptions([...local, '--pace-ms=0']).paceMs, 0);
  assert.throws(() => parseOptions([...local, '--pace-ms=-1']));
});

test('options are bounded and reject ambiguity', () => {
  for (const bad of ['--unknown=true', '--output=', '--wait-for-release-seconds=1801', '--wait-for-release-seconds=NaN', '--pace-ms=3.5', '--base=https://other.example', '--check']) {
    assert.throws(() => parseOptions([...args, bad]), bad.split('=')[0]);
  }
});

test('a healthy old backend or frontend never satisfies release verification', () => {
  const frontend = { httpStatus: 200, service: 'civicscope-frontend', commit: sha };
  const backend = { httpStatus: 200, service: 'civicscope-api', commit: sha, status: 'ok', database: 'ok' };
  const expected = { frontendSha: sha, backendSha: sha };
  assert.equal(matchesRelease(frontend, backend, expected), true);
  for (const change of [{ commit: null }, { commit: 'b'.repeat(40) }, { status: 'degraded' }, { database: 'unavailable' }, { service: 'another-service' }, { httpStatus: 503 }]) {
    assert.equal(matchesRelease(frontend, { ...backend, ...change }, expected), false);
  }
  assert.equal(matchesRelease({ ...frontend, commit: 'b'.repeat(40) }, backend, expected), false);
  assert.equal(matchesRelease({ ...frontend, httpStatus: 302 }, backend, expected), false);
});

test('27 cancellation and error counterexamples remain strict and nonmutating', () => {
  assert.equal(verifyClassifierOffline(), 27);
});

test('application HTTP errors, page exceptions and attempted writes all fail', () => {
  const events = { base: 'https://web.example', api: 'https://api.example', console: [], requestFailures: [],
    httpErrors: [{ application: true, status: 500, url: 'https://api.example/api/summary' }],
    pageErrors: ['Uncaught application exception'], blockedWrites: [{ method: 'POST', url: 'https://api.example/api/data' }],
    apiResponses: [], browserRequests: [] };
  assert.equal(classifyErrors(events).blockingCount, 3);
  assert.equal(classifyErrors({ ...events, unexpectedApiOrigins: [{ origin: 'https://old.example' }] }).blockingCount, 4);
});

test('malformed URLs and option errors never echo credentials', () => {
  const secret = 'SENTINEL_PRIVATE';
  for (const value of [`--base=https://user:${secret}@[bad`, `--${secret}`]) {
    const input = value.startsWith('--base=') ? args.map(arg => arg.startsWith('--base=') ? value : arg) : [...args, value];
    assert.throws(() => parseOptions(input), error => !String(error.stack).includes(secret) && !JSON.stringify(error).includes(secret));
  }
});

test('browser API traffic must use the verified API origin, including redirected targets', () => {
  const options = parseOptions(args);
  assert.equal(classifyApiTarget('https://api.example/api/map-data', options), 'allowed');
  assert.equal(classifyApiTarget('https://web.example/api/trreb', options), 'allowed');
  assert.equal(classifyApiTarget('https://web.example/api/release', options), 'allowed');
  assert.equal(classifyApiTarget('https://web.example/api/summary', options), 'unexpected-core-origin');
  assert.equal(classifyApiTarget('https://web.example/api/history?type=municipality', options), 'unexpected-core-origin');
  assert.equal(classifyApiTarget('https://api.example/api/history', options), 'allowed');
  assert.equal(classifyApiTarget('https://web.example/api/trreb-archive/history', options), 'allowed');
  assert.equal(classifyApiTarget('https://old.example/api/map-data', options), 'unexpected-core-origin');
  assert.equal(classifyApiTarget('https://old.example/api/trreb', options), 'unexpected-api-origin');
  assert.equal(classifyApiTarget('https://old.example/health', options), 'unexpected-api-origin');
  assert.equal(classifyApiTarget('https://tiles.example/style.json', options), 'other');
});

test('only two same-origin telemetry scripts are excluded from read-only verification', () => {
  const base = new URL('https://web.example');
  for (const path of ['/_vercel/insights/script.js', '/_vercel/speed-insights/script.js']) {
    assert.equal(isOptionalTelemetryScript(new URL(path, base).href, base, 'GET'), true);
    assert.equal(isOptionalTelemetryScript(new URL(path, base).href, base, 'POST'), false);
    assert.equal(isOptionalTelemetryScript(new URL(path, 'https://other.example').href, base, 'GET'), false);
  }
  for (const path of ['/api/client-errors', '/api/trreb', '/_next/application.js', '/_vercel/insights/event']) {
    assert.equal(isOptionalTelemetryScript(new URL(path, base).href, base, 'GET'), false);
  }
});

const journalKey = '__civicscope_release_readonly_test';
const journalOrigin = 'https://web.example';
function guardFixture({ storage = new Map(), failGet = false, failSet = false, limit = 64 } = {}) {
  const calls = [], messages = [];
  const nativeResult = Promise.resolve({ status: 200 });
  const localStorage = {
    getItem: key => { if (failGet) throw new Error('storage unavailable'); return storage.get(key) ?? null; },
    setItem: (key, value) => { if (failSet) throw new Error('quota exceeded'); storage.set(key, value); },
    removeItem: key => storage.delete(key),
  };
  class BrowserRequest extends Request {
    constructor(input, init) { super(typeof input === 'string' ? new URL(input, journalOrigin) : input, init); }
  }
  const sandbox = { config: { key: journalKey, limit }, Request: BrowserRequest, URL,
    location: new URL(journalOrigin), localStorage, console: { error: message => messages.push(message) },
    navigator: { sendBeacon: (...args) => { calls.push(['beacon', ...args]); return true; } },
    fetch: (...args) => { calls.push(['fetch', ...args]); return nativeResult; } };
  vm.runInNewContext(`(${installReadOnlyGuard.toString()})(config)`, sandbox);
  const state = () => ({ origins: [{ origin: journalOrigin, localStorage: [...storage].map(([name, value]) => ({ name, value })) }] });
  return { sandbox, calls, messages, storage, localStorage, nativeResult, state,
    read: () => readWriteJournals(state(), { key: journalKey, baseOrigin: journalOrigin }) };
}

test('pre-native guard preserves real GET, HEAD, OPTIONS and Request semantics', async () => {
  const f = guardFixture();
  const input = new Request(`${journalOrigin}/api/summary`);
  const controller = new AbortController();
  const options = { cache: 'no-cache', headers: { Accept: 'application/json' }, signal: controller.signal };
  assert.equal(f.sandbox.fetch(input, options), f.nativeResult);
  const forwarded = f.calls[0][1];
  assert.equal(forwarded.url, input.url);
  assert.equal(forwarded.method, 'GET');
  assert.equal(forwarded.cache, 'no-cache');
  assert.equal(forwarded.headers.get('Accept'), 'application/json');
  controller.abort();
  assert.equal(forwarded.signal.aborted, true);
  for (const method of ['GET', 'head', 'OPTIONS']) assert.equal(f.sandbox.fetch('/read', { method }), f.nativeResult);
  assert.equal(f.sandbox.fetch(new Request(`${journalOrigin}/write`, { method: 'POST' }), { method: 'GET' }), f.nativeResult);
  assert.equal(f.calls.length, 5);
  assert.deepEqual(f.read(), []);
  assert.equal(f.sandbox[journalKey](), true);
});

test('fetch writes are rejected before native fetch with bounded non-sensitive evidence', async () => {
  const f = guardFixture();
  const secret = 'SENTINEL_PRIVATE';
  for (const [input, init] of [
    [`/api/client-errors?token=${secret}`, { method: 'post', keepalive: true, body: JSON.stringify({ secret }) }],
    [new Request(`${journalOrigin}/write?secret=${secret}`, { method: 'PUT', body: secret }), undefined],
    [new Request(`${journalOrigin}/read`), { method: 'DELETE' }],
    [new Request(`${journalOrigin}/other`), { method: 'PATCH' }],
  ]) await assert.rejects(f.sandbox.fetch(input, init), /blocked a write/);
  assert.equal(f.calls.length, 0);
  assert.equal(f.read().length, 4);
  assert.equal(f.read()[0].endpoint, 'client-errors');
  assert.equal(JSON.stringify(f.state()).includes(secret), false);
  assert.equal(JSON.stringify(f.read()).includes('https:'), false);
});

test('method accessors are normalized once and null cannot fall through as GET', async () => {
  const f = guardFixture();
  let reads = 0;
  assert.equal(f.sandbox.fetch('/read', { get method() { return ++reads === 1 ? 'GET' : 'POST'; } }), f.nativeResult);
  assert.equal(reads, 1);
  assert.equal(f.calls[0][1].method, 'GET');
  await assert.rejects(f.sandbox.fetch('/write', { method: null }), /blocked a write/);
  assert.equal(f.calls.length, 1);
  assert.equal(f.read()[0].method, 'OTHER');
});

test('beacons are blocked and recorded without reading their payload', () => {
  const f = guardFixture();
  assert.equal(f.sandbox.navigator.sendBeacon('/api/client-errors', 'SENTINEL_PRIVATE'), false);
  assert.equal(f.calls.length, 0);
  assert.equal(f.read()[0].transport, 'beacon');
  assert.equal(JSON.stringify(f.state()).includes('SENTINEL_PRIVATE'), false);
});

test('journal survives a new document and collection ignores unrelated storage', async () => {
  const first = guardFixture();
  await assert.rejects(first.sandbox.fetch('/write', { method: 'POST' }));
  const second = guardFixture({ storage: first.storage });
  await assert.rejects(second.sandbox.fetch('/write', { method: 'PATCH' }));
  second.storage.set('user-preference', 'SENTINEL_PRIVATE');
  assert.equal(second.read().length, 2);
  assert.equal(JSON.stringify(second.read()).includes('SENTINEL_PRIVATE'), false);
});

test('unavailable storage cannot call native writes or produce passing evidence', async () => {
  for (const options of [{ failGet: true }, { failSet: true }]) {
    const f = guardFixture(options);
    await assert.rejects(f.sandbox.fetch('/write', { method: 'POST' }));
    assert.equal(f.calls.length, 0);
    assert.equal(f.sandbox[journalKey](), false);
    assert.throws(f.read, /guard/);
    assert(f.messages.every(message => message === 'Release read-only guard evidence is unavailable'));
  }
});

test('recording failure leaves a marker so navigation cannot erase lost evidence', async () => {
  const first = guardFixture();
  first.localStorage.setItem = () => { throw new Error('quota exceeded'); };
  await assert.rejects(first.sandbox.fetch('/write', { method: 'POST' }));
  assert.equal(first.storage.get(`${journalKey}:active`), '1');
  assert.equal(first.storage.has(journalKey), false);
  const second = guardFixture({ storage: first.storage });
  assert.equal(second.sandbox[journalKey](), false);
  assert.throws(second.read, /missing/);
});

test('overflow is bounded and fails verification instead of truncating cleanly', async () => {
  const f = guardFixture({ limit: 2 });
  for (let i = 0; i < 3; i++) await assert.rejects(f.sandbox.fetch('/write', { method: 'POST' }));
  const journal = JSON.parse(f.storage.get(journalKey));
  assert.equal(journal.entries.length, 2);
  assert.equal(journal.overflow, true);
  assert.equal(f.calls.length, 0);
  assert.throws(f.read, /overflowed/);
});

test('missing, corrupt and unsanitized journals fail without echoing their values', () => {
  const secret = 'SENTINEL_PRIVATE';
  const corruptValues = [secret, JSON.stringify({ version: 1, entries: [], overflow: false, secret }),
    JSON.stringify({ version: 1, entries: [{ method: 'POST', transport: 'fetch', endpoint: secret, at: 1 }], overflow: false })];
  for (const value of corruptValues) {
    const f = guardFixture();
    f.storage.set(journalKey, value);
    assert.throws(f.read, error => !String(error).includes(secret));
  }
  assert.throws(() => readWriteJournals({ origins: [] }, { key: journalKey, baseOrigin: journalOrigin }), /missing/);
});

test('replacing the installed fetch guard makes its integrity check fail', () => {
  const f = guardFixture();
  f.sandbox.fetch = () => Promise.resolve();
  assert.equal(f.sandbox[journalKey](), false);
});

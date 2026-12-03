/** Guard accidental writes from this trusted app before browser keepalive handling. */
import assert from 'node:assert/strict';

export const WRITE_JOURNAL_LIMIT = 64;

// Serialized by Playwright: keep this function self-contained. Browser routing
// and CDP URL blocking can both miss keepalive requests after renderer teardown.
export function installReadOnlyGuard({ key, limit = 64 }) {
  const marker = `${key}:active`;
  const nativeFetch = globalThis.fetch;
  const NativeRequest = globalThis.Request;
  let healthy = true;
  const eligible = /^https?:$/.test(location.protocol);
  const allowedMethods = ['GET', 'HEAD', 'OPTIONS'];
  const writeMethods = ['POST', 'PUT', 'PATCH', 'DELETE', 'CONNECT', 'TRACE'];
  const problem = () => {
    healthy = false;
    // Quota errors can prevent growth while allowing removal. Leave the marker
    // so the next document cannot replace missing evidence with a clean journal.
    try { localStorage.removeItem(key); } catch { /* Collection must also fail. */ }
    console.error('Release read-only guard evidence is unavailable');
  };
  const load = () => {
    if (localStorage.getItem(marker) !== '1') throw new Error('Missing guard marker');
    const raw = localStorage.getItem(key);
    if (!raw || raw.length > 16384) throw new Error('Missing guard journal');
    const journal = JSON.parse(raw);
    if (journal.version !== 1 || !Array.isArray(journal.entries) ||
        journal.entries.length > limit || typeof journal.overflow !== 'boolean') {
      throw new Error('Invalid guard journal');
    }
    return journal;
  };
  const save = journal => {
    const raw = JSON.stringify(journal);
    localStorage.setItem(key, raw);
    if (localStorage.getItem(key) !== raw) throw new Error('Guard journal was not persisted');
  };
  const record = (input, method, transport) => {
    let endpoint = 'other';
    try {
      const url = new URL(typeof input === 'object' && input !== null && 'url' in input ? input.url : String(input), location.href);
      if (url.origin === location.origin && url.pathname === '/api/client-errors') endpoint = 'client-errors';
    } catch { /* Never retain arbitrary URLs, query strings or request bodies. */ }
    try {
      const journal = load();
      if (journal.entries.length >= limit) journal.overflow = true;
      else journal.entries.push({ method: writeMethods.includes(method) ? method : 'OTHER', transport, endpoint, at: Date.now() });
      save(journal);
    } catch { problem(); }
  };
  const guardedFetch = function(input, init) {
    // Normalize once with native Fetch semantics. Inspecting init.method and
    // passing init again would let a changing getter dispatch a different method;
    // null is also a supplied method, not a missing dictionary member.
    let request;
    try { request = new NativeRequest(input, init); }
    catch (error) { return Promise.reject(error); }
    const method = request.method.toUpperCase();
    if (allowedMethods.includes(method)) return nativeFetch.call(this, request);
    record(request, method, 'fetch');
    return Promise.reject(new TypeError('Release verification blocked a write before native fetch'));
  };
  globalThis.fetch = guardedFetch;
  let guardedBeacon;
  if (typeof navigator.sendBeacon === 'function') {
    guardedBeacon = function(url) { record(url, 'POST', 'beacon'); return false; };
    navigator.sendBeacon = guardedBeacon;
  }
  Object.defineProperty(globalThis, key, { value: () => healthy && globalThis.fetch === guardedFetch &&
    (!guardedBeacon || navigator.sendBeacon === guardedBeacon) });
  if (eligible) {
    try {
      if (localStorage.getItem(marker) === null && localStorage.getItem(key) === null) {
        localStorage.setItem(marker, '1');
        save({ version: 1, entries: [], overflow: false });
      }
      load();
    } catch { problem(); }
  }
}

/** Read only this run's bounded records, never serialize unrelated browser storage. */
export function readWriteJournals(state, { key, baseOrigin }) {
  const entries = [];
  let foundBase = false;
  assert(Array.isArray(state?.origins), 'Read-only guard storage is unavailable');
  for (const origin of state.origins) {
    const values = origin.localStorage;
    assert(Array.isArray(values), 'Read-only guard storage is malformed');
    const records = values.filter(item => item.name === key);
    const markers = values.filter(item => item.name === `${key}:active`);
    if (!records.length && !markers.length && origin.origin !== baseOrigin) continue;
    assert(records.length === 1 && markers.length === 1 && markers[0].value === '1', 'Read-only guard journal is missing');
    assert(typeof records[0].value === 'string' && records[0].value.length <= 16384, 'Read-only guard journal is oversized');
    let journal;
    try { journal = JSON.parse(records[0].value); } catch { throw new Error('Read-only guard journal is invalid'); }
    assert(journal && Object.keys(journal).sort().join(',') === 'entries,overflow,version' &&
      journal.version === 1 && journal.overflow === false && Array.isArray(journal.entries) &&
      journal.entries.length <= WRITE_JOURNAL_LIMIT, 'Read-only guard journal is invalid or overflowed');
    for (const item of journal.entries) {
      assert(item && Object.keys(item).sort().join(',') === 'at,endpoint,method,transport' &&
        ['POST', 'PUT', 'PATCH', 'DELETE', 'CONNECT', 'TRACE', 'OTHER'].includes(item.method) &&
        ['fetch', 'beacon'].includes(item.transport) && ['client-errors', 'other'].includes(item.endpoint) &&
        Number.isSafeInteger(item.at) && item.at > 0, 'Read-only guard entry is invalid');
      entries.push({ ...item, source: 'pre-native-write-guard' });
    }
    if (origin.origin === baseOrigin) foundBase = true;
  }
  assert(foundBase, 'Read-only guard frontend evidence is missing');
  assert(entries.length <= 1024, 'Read-only guard evidence exceeds its run bound');
  return entries;
}

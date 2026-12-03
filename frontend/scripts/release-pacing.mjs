/** Space actual request starts, without charging cancelled work another slot. */
export function createRequestPacer({ intervalMs, onStart, onSkip = () => {},
  now = Date.now, wait = ms => new Promise(resolve => setTimeout(resolve, ms)) }) {
  let queue = Promise.resolve();
  let lastStart = null;
  return {
    schedule(entry, canStart = () => true) {
      const slot = queue.then(async () => {
        if (!canStart()) { onSkip(entry); return false; }
        await wait(lastStart === null ? 0 : Math.max(0, intervalMs - (now() - lastStart)));
        // A browser fetch can be cancelled while this slot is waiting. It must
        // not delay the current selection or consume its application timeout.
        if (!canStart()) { onSkip(entry); return false; }
        lastStart = now();
        onStart({ ...entry, at: new Date(lastStart).toISOString(), ms: lastStart });
        return true;
      });
      queue = slot.catch(() => {});
      return slot;
    },
    drain() { return queue; },
  };
}

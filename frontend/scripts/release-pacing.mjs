/** Space actual request starts, without charging cancelled work another slot. */
export function createRequestPacer({ intervalMs, onStart, onSkip = () => {},
  now = Date.now, wait = ms => new Promise(resolve => setTimeout(resolve, ms)) }) {
  let queue = Promise.resolve();
  let lastStart = null;
  return {
    schedule(entry, canStart = () => true) {
      const slot = queue.then(async () => {
        if (!canStart()) { onSkip(entry); return false; }
        let remaining;
        // Timers can wake early, notably on Linux. Recheck the deadline rather
        // than assuming a resolved timeout guarantees the minimum spacing.
        while (lastStart !== null && (remaining = intervalMs - (now() - lastStart)) > 0) {
          await wait(remaining);
          // Cancellation during any corrective wait must still release the slot.
          if (!canStart()) { onSkip(entry); return false; }
        }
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

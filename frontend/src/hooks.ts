import { useEffect, useRef, useState } from "react";

/**
 * Seamless background polling.
 *
 * Fetches on mount and then every `intervalMs`. Crucially it NEVER clears the
 * current value while refetching — the old data stays on screen until the new
 * payload has fully arrived, then the whole object is swapped in one atomic
 * setState. No spinners, no layout collapse, no flicker.
 *
 * `deps` lets callers force an immediate refetch (e.g. after a trade) by
 * bumping a key; the interval keeps running across dep changes.
 */
export function useLivePoll<T>(
  fetcher: () => Promise<T>,
  intervalMs = 15000,
  deps: unknown[] = []
): { data: T | null; refresh: () => void } {
  const [data, setData] = useState<T | null>(null);
  const fetcherRef = useRef(fetcher);
  fetcherRef.current = fetcher;
  const inFlight = useRef(false);

  const run = async () => {
    if (inFlight.current) return; // don't stack overlapping requests
    inFlight.current = true;
    try {
      const next = await fetcherRef.current();
      setData(next); // atomic swap only once everything has loaded
    } catch {
      /* keep showing the last good data */
    } finally {
      inFlight.current = false;
    }
  };

  useEffect(() => {
    run();
    const id = setInterval(run, intervalMs);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { data, refresh: run };
}

"use client";

import { useEffect, useState } from "react";

type Loader<T> = (key: string, signal: AbortSignal) => Promise<T>;

interface FetchState<T> {
  key: string | null;
  data?: T;
  error?: string;
}

/**
 * Loads data for `key` with a stable, module-level loader. Re-runs when the key
 * changes, and cancels the previous request.
 *
 * - reload(): starts over and shows the loading state (after an error).
 * - refresh(): fetches again in the background and keeps the current data on
 *   screen until the new data arrives (for live updates). A failed refresh
 *   keeps the old data rather than replacing it with an error.
 *
 * With keepPrevious, a new key keeps showing the last data until its own data
 * arrives (for filters and search, so the list does not blink).
 */
export function useFetch<T>(key: string, loader: Loader<T>, { keepPrevious = false } = {}) {
  const [state, setState] = useState<FetchState<T>>({ key: null });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    loader(key, controller.signal)
      .then((data) => setState({ key, data }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return;
        const message = error instanceof Error ? error.message : "Something went wrong.";
        setState((previous) =>
          previous.key === key && previous.data !== undefined ? previous : { key, error: message },
        );
      });
    return () => controller.abort();
  }, [key, loader, attempt]);

  const stale = keepPrevious && state.key !== null && state.data !== undefined;
  const current = state.key === key || stale ? state : { key, data: undefined, error: undefined };
  return {
    data: current.data,
    error: current.error,
    loading: current.data === undefined && current.error === undefined,
    reload: () => {
      setState({ key: null });
      setAttempt((n) => n + 1);
    },
    refresh: () => setAttempt((n) => n + 1),
  };
}

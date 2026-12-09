import { useEffect, useRef } from 'react';

/**
 * Guards async requests against races: calling `begin()` aborts the previous request and returns a
 * fresh AbortSignal; the in-flight request is also aborted on unmount. Callers must ignore results
 * (and errors) whose signal is aborted, so a stale response can never overwrite newer state.
 */
export function useRequestGuard(): () => AbortSignal {
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  return () => {
    controller.current?.abort();
    controller.current = new AbortController();
    return controller.current.signal;
  };
}

export const isAbortError = (e: unknown): boolean => e instanceof DOMException && e.name === 'AbortError';
export const errorMessage = (e: unknown, fallback: string): string => (e instanceof Error ? e.message : fallback);

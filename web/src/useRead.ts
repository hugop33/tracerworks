import { useCallback, useEffect, useState } from "react";

import { readJson } from "@/api";

/** What a read of a route says: not yet, its data, or why it failed. */
export type Read<T> = { readonly data: T | null; readonly error: string | null };

/** A read, and how a write's answer takes its place: the route as just written. */
export type Reading<T> = Read<T> & { readonly put: (data: T) => void };

/** How often a page shown reads its routes again: the snapshot's own cycle. */
export const READ_AGAIN_MS = 60_000;

/**
 * A route of `serve`, read when the page mounts, then again every
 * `READ_AGAIN_MS` while the page is shown and whenever it is shown again (a
 * phone woken up). The last data read stays while a later read fails: the
 * failure is said beside it. `pending`: an answer that says « not yet » (the
 * snapshot `serve` is still building), read again after `pendingMs`.
 * `put`: a write's answer (`POST /settings` answers `settings.json`), shown
 * at once, as a read of it.
 */
export function useRead<T>(
  name: string,
  pending?: { readonly says: (data: T) => boolean; readonly againMs: number },
): Reading<T> {
  const [read, setRead] = useState<Read<T>>({ data: null, error: null });
  const put = useCallback((data: T) => setRead({ data, error: null }), []);
  const says = pending?.says;
  const againMs = pending?.againMs;
  useEffect(() => {
    let live = true;
    let soon: ReturnType<typeof setTimeout> | undefined;
    const once = () => {
      if (document.visibilityState === "hidden") return;
      readJson<T>(name).then(
        (data) => {
          if (!live) return;
          setRead({ data, error: null });
          if (says !== undefined && says(data)) {
            clearTimeout(soon);
            soon = setTimeout(once, againMs);
          }
        },
        (error: unknown) => live && setRead((was) => ({ data: was.data, error: String(error instanceof Error ? error.message : error) })),
      );
    };
    once();
    const timer = setInterval(once, READ_AGAIN_MS);
    document.addEventListener("visibilitychange", once);
    return () => {
      live = false;
      clearInterval(timer);
      clearTimeout(soon);
      document.removeEventListener("visibilitychange", once);
    };
  }, [name, says, againMs]);
  return { ...read, put };
}

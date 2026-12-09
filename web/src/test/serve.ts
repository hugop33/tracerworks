/**
 * A `serve` for the screens' tests: each route its answer, each request
 * noted (its path and query, its method, its headers and body). jsdom has
 * no `EventSource`: the app reads as it does without a stream — the
 * snapshot, then `local.json` every 5 s.
 */
import { vi } from "vitest";

import { BOARD_T } from "@/factory/testing";

export type Asked = { readonly path: string; readonly method: string; readonly headers: Record<string, string>; readonly body: string | null };
export type Route = (asked: Asked) => Response | Promise<Response>;

export const json = (data: unknown, status = 200) => () => new Response(JSON.stringify(data), { status });
export const refused = (status: number, text: string) => () => new Response(`${text}\n`, { status });
/** A request never answered: the network lost it. */
export const lost = () => new Promise<Response>(() => {});

/** The snapshot as `serve` hands it: served 5 s after its build, so its age is 5 s whatever the clock. */
export const served = <T extends object>(body: T): T & { served_at: number } => ({ served_at: BOARD_T + 5, ...body });

/** `serve`, answering each route; the requests noted in order. A route not listed: 404. */
export function serving(routes: Record<string, Route>): Asked[] {
  const asked: Asked[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const u = new URL(url);
      const a: Asked = {
        path: `${u.pathname}${u.search}`,
        method: init.method ?? "GET",
        headers: Object.fromEntries(new Headers(init.headers).entries()),
        body: typeof init.body === "string" ? init.body : null,
      };
      asked.push(a);
      const route = routes[a.path] ?? routes[u.pathname];
      return route === undefined ? new Response("not found\n", { status: 404 }) : route(a);
    }),
  );
  return asked;
}

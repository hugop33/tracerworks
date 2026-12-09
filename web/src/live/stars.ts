/**
 * THE OPERATOR'S STAR (#1875, #1877), on a queue card or a row of Waiting on
 * GitHub: ⭐ starred, ☆ to click — never an order. A click flips it at once
 * and asks `POST /star`; `pending` holds the clicks the snapshot has not
 * caught up with yet, by number. A failure puts the state back and says why.
 */
import { TEXTS } from "@/texts";

import type { Issue, Project } from "./types";

export type PendingStar = { on: boolean; at: number; error?: string };
/** The clicks of one project, by issue number. */
export type PendingStars = Record<number, PendingStar>;

/** A click held until the snapshot agrees, at most this long; an error is said this long. */
export const STAR_HOLD_S = 150;
export const STAR_ERROR_S = 15;

export const starOn = (i: Pick<Issue, "number" | "is_starred">, pending: PendingStars = {}): boolean => pending[i.number]?.on ?? Boolean(i.is_starred);

/** The request: JSON, and the action's header the server's CSRF guard asks for. */
export function starRequest(number: number, on: boolean, project = ""): RequestInit & { headers: Record<string, string>; body: string } {
  return {
    method: "POST",
    cache: "no-store",
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", "X-Agentctl-Action": "star" },
    body: JSON.stringify(project ? { number, is_starred: on, project } : { number, is_starred: on }),
  };
}

type Answer = { readonly ok: boolean; readonly status: number; text(): Promise<string> };

/** A click: flipped at once (`redraw`), then asked; refused or lost, put back with why. */
export async function starClick(
  pending: PendingStars,
  number: number,
  was: boolean,
  send: (request: ReturnType<typeof starRequest>) => Promise<Answer>,
  redraw: () => void,
  now: number,
  project = "",
): Promise<void> {
  pending[number] = { on: !was, at: now };
  redraw();
  try {
    const answer = await send(starRequest(number, !was, project));
    if (!answer.ok) throw new Error(`HTTP ${answer.status} ${(await answer.text()).trim().slice(0, 120)}`.trim());
  } catch (err) {
    pending[number] = { on: was, at: now, error: TEXTS.star.failed(err instanceof Error ? err.message : String(err)) };
  }
  redraw();
}

/** A fresh snapshot settles the clicks: one it agrees with, or held too long, is dropped; an error stays a while. */
export function settleStars(pending: PendingStars, data: Pick<Project, "queue" | "waiting">, now: number): void {
  const waiting = data.waiting && !Array.isArray(data.waiting) ? Object.values(data.waiting as Record<string, readonly Issue[]>).flat() : [];
  const shown = new Map([...(data.queue ?? []), ...waiting].map((i) => [i.number, Boolean(i.is_starred)]));
  for (const [n, p] of Object.entries(pending)) {
    const agrees = shown.get(Number(n)) === p.on;
    if (p.error ? now - p.at > STAR_ERROR_S : agrees || now - p.at > STAR_HOLD_S) delete pending[Number(n)];
  }
}

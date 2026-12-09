/**
 * FACTORY'S MARKS AND ITS TOP (specs tracerworks-dev#59, #67, #75, ticket
 * #78; #869): a padlock and what it says, a waiting card's line, the next
 * start in the browser's time zone, the line of places said once. The
 * page's proofs (`dashboard.test.mjs`, « chainMark », « waitMark »,
 * « waitsHtml », « nextStart », « devHint »; `test_dashboard_page.py`,
 * « test_hours_follow_the_browsers_time_zone »), found again on the app.
 */
import { refusalShort } from "./kanban";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import App from "@/App";
import { timeOfDay } from "@/live/time";
import type { Project, SnapshotBody } from "@/live/types";
import { settle, show } from "@/test/render";
import { json, lost, served, serving } from "@/test/serve";

import { relaunchOf } from "./kanban";
import { BOARD_T, chantier, queued, twoProjects } from "./testing";

const ZONE = process.env.TZ;
beforeEach(() => window.history.replaceState(null, "", "/app/#/factory"));
afterEach(() => {
  vi.unstubAllGlobals();
  if (ZONE === undefined) delete process.env.TZ;
  else process.env.TZ = ZONE;
});

type Loose = Parameters<typeof twoProjects>[0];
const one = (p: Loose, machine: SnapshotBody["machine"] = {}): SnapshotBody => {
  const two = twoProjects(p, {}, machine);
  return { ...two, projects: two.projects?.slice(0, 1) };
};
async function factory(body: SnapshotBody) {
  serving({ "/snapshot.json": json(served(body)), "/local.json": lost });
  const host = await show(<App />);
  await settle();
  return host;
}
const text = (el: Element | null | undefined) => el?.textContent?.replace(/\s+/g, " ").trim() ?? "";
const lockOf = (host: HTMLElement, card: string) => host.querySelector<HTMLAnchorElement>(`[data-card="${card}"] [data-chain]`);
const EMOJI = /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}]/u;

describe("a chained chantier's card (specs tracerworks-dev#59, #67)", () => {
  test("lucide's lock and its parent spec in every state on the board, built on or held", async () => {
    const PHASES = ["development", "light_check", "merge_queue", "parked", "human"]; // done: off the board (#142)
    const CHAINS = [
      [{ parent: 10, pull: 30, held_for: null }, "#10: built on #10"],
      [{ parent: 10, pull: 30, held_for: 30 }, "#10: waits for #30 to merge"],
    ] as const;
    const workers = PHASES.flatMap((phase, i) => CHAINS.map(([chain], j) => chantier(100 + 10 * i + j, { phase, chain: chain as never })));
    const host = await factory(one({ workers: [...workers, chantier(20), chantier(21, { chain: null })] }));
    PHASES.forEach((phase, i) =>
      CHAINS.forEach(([, tip], j) => {
        const lock = lockOf(host, `owner:${100 + 10 * i + j}`);
        expect(lock?.href, phase).toBe("https://github.com/owner/repo/issues/10");
        expect(lock?.getAttribute("aria-label"), phase).toBe(tip);
        expect(lock?.querySelector("svg.lucide-lock"), phase).not.toBeNull(); // lucide's lock, never the link
        expect(text(lock), phase).toBe("#10");
        expect(lock?.textContent, phase).not.toMatch(EMOJI); // an icon, never an emoji
      }),
    );
    expect(lockOf(host, "owner:20")).toBeNull(); // no parent, no mark
    expect(lockOf(host, "owner:21")).toBeNull();
  });
});

describe("a queued spec held by another chantier (spec tracerworks-dev#75)", () => {
  test("the padlock and the spec it waits for — never the ticket —, the ticket in its tooltip", async () => {
    const host = await factory(
      one({
        queue: [
          // 01/12, #2859: its ticket #2861 waits for #2858, the head ticket of #2857
          queued(2859, { waits: { ticket: 2861, blocker: 2858, spec: 2857 } }),
          // a pull request cited: its chantier's spec on the card
          queued(650, { waits: { ticket: 651, blocker: 817, spec: 501 } }),
          // the spec itself cited: named once
          queued(20, { waits: { ticket: 21, blocker: 10, spec: 10 } }),
          queued(605, { waits: null }),
          queued(606),
        ],
      }),
    );
    const held = lockOf(host, "owner:2859");
    expect(held?.href).toBe("https://github.com/owner/repo/issues/2857");
    expect(held?.getAttribute("aria-label")).toBe("#2857: #2861 waits for #2858 (#2857)");
    expect(text(held)).toBe("#2857");
    expect(text(host.querySelector('[data-card="owner:2859"]'))).not.toContain("#2858"); // the ticket only in the tooltip
    expect(text(lockOf(host, "owner:650"))).toBe("#501");
    expect(lockOf(host, "owner:650")?.getAttribute("aria-label")).toBe("#501: #651 waits for #817 (#501)");
    expect(lockOf(host, "owner:20")?.getAttribute("aria-label")).toBe("#10: #21 waits for #10");
    expect(lockOf(host, "owner:605")).toBeNull(); // nothing waited for, no mark
    expect(lockOf(host, "owner:606")).toBeNull(); // a snapshot from before #75
  });
});

describe("a waiting card (spec tracerworks-dev#75, ticket #78)", () => {
  test("it says in plain text what it waits for, its numbers linked, and the padlock carries the spec waited for", async () => {
    const host = await factory(
      one({
        workers: [
          chantier(2859, { state: "stopped", phase: "parked", phase_text: "parked (set aside for #2857: …)", waits: { ticket: 2861, blocker: 2858, spec: 2857 } as never }),
          // a worker at rest the guard has not set aside yet says it too; the spec itself named once
          chantier(6, { state: "idle", waits: { ticket: 61, blocker: 70, spec: 70 } as never }),
        ],
      }),
    );
    const waits = host.querySelector('[data-card="owner:2859"] [data-waits]');
    expect(text(waits)).toBe("#2861 waits for #2858 (#2857) to merge");
    expect([...(waits?.querySelectorAll("a") ?? [])].map((a) => a.getAttribute("href"))).toEqual(
      [2861, 2858, 2857].map((n) => `https://github.com/owner/repo/issues/${n}`),
    );
    expect(text(host.querySelector('[data-card="owner:2859"]'))).not.toMatch(/at rest/);
    expect(text(lockOf(host, "owner:2859"))).toBe("#2857");
    const resting = host.querySelector('[data-card="owner:6"] [data-waits]');
    expect(text(resting)).toBe("#61 waits for #70 to merge");
    expect(resting?.querySelectorAll("a")).toHaveLength(2);
  });
});

// ---- the next start (#869): its hour in the BROWSER's zone, a countdown on the server's clock ----

const AT = 1_790_414_100;

describe("the next start (#869)", () => {
  test("why it would launch nothing, in yellow; nothing when it would; an empty queue (no next start any more)", async () => {
    const q = [queued(40)];
    let host = await factory(one({ queue: q, relauncher: { next_at: BOARD_T + 60, refusal: "no new worker: 2 workers already running (#1, #2), maximum 2" } }));
    expect(text(host.querySelector("[data-refusal]"))).toBe("no new worker: 2 workers already running, maximum 2");
    expect(host.querySelector("[data-refusal]")?.getAttribute("title")).toBe("no new worker: 2 workers already running (#1, #2), maximum 2");
    host = await factory(one({ queue: q, relauncher: { next_at: BOARD_T + 252, refusal: null } }));
    expect(host.querySelector("[data-refusal]")).toBeNull();
    expect(host.querySelector("[data-next-start]")).toBeNull();
    const empty = await factory(one({ queue: [], relauncher: { next_at: BOARD_T + 60, refusal: null } }));
    expect(text(empty.querySelector("[data-column='queue'] header"))).toContain("queue empty");
  });

  test("several projects: the soonest pass; why only when every project with a queue would refuse", () => {
    const p = (slug: string, queue: number, relauncher: Project["relauncher"]) => ({ slug, queue: Array.from({ length: queue }, (_, i) => queued(i)), relauncher }) as unknown as Project;
    expect(relaunchOf([p("a", 1, { next_at: 300, refusal: "full" }), p("b", 1, { next_at: 200, refusal: null })])).toEqual({ next_at: 200, refusal: null });
    expect(relaunchOf([p("a", 1, { next_at: 300, refusal: "full" }), p("b", 1, { next_at: 200, refusal: "full" })])).toEqual({ next_at: 200, refusal: "full" });
    expect(relaunchOf([p("a", 1, { next_at: 300, refusal: "full" }), p("b", 1, { next_at: null, refusal: "paused" })])).toEqual({ next_at: 300, refusal: "a: full · b: paused" });
    expect(relaunchOf([p("a", 1, { next_at: 300, refusal: "full" }), p("b", 0, { next_at: 100, refusal: null })])).toEqual({ next_at: 300, refusal: "full" }); // a project without a queue is not asked
    expect(relaunchOf([p("a", 1, { next_at: 300, refusal: "full" })])).toEqual({ next_at: 300, refusal: "full" });
  });

  test("its hour follows the browser's time zone, never a fixed one", async () => {
    for (const [zone, expected] of [
      ["America/New_York", "05:15"],
      ["Asia/Tokyo", "18:15"],
    ] as const) {
      process.env.TZ = zone;
      expect(timeOfDay(AT, AT - 252), zone).toBe(expected);
    }
  });
});

describe("the line of places (#2102)", () => {
  test("« 5/6 in flight » alone under IN DEVELOPMENT, said once (03/12: the rest is on the board)", async () => {
    const part = { workers: [chantier(2102, { state: "idle", phase: "merge_queue" }), chantier(2121)], in_flight: 5, in_flight_limit: 6, max_workers: 2 } as unknown as Loose;
    const machine = { in_flight: 5, in_flight_limit: 6, max_workers: 2, sessions: 2 };
    const host = await factory(one(part, machine));
    expect(text(host.querySelector("[data-in-flight]"))).toBe("5/6 in flight");
    const two = await factory(twoProjects(part, { workers: [chantier(30)] }, machine));
    expect(text(two.querySelector("[data-page]")).match(/in flight/g)).toHaveLength(1);
  });

  test.each([
    ["no new worker: 2/2 sessions busy: alpha#2986 · beta#144", "no new worker: 2/2 sessions busy"],
    ["no new worker: 2/2 sessions busy: #2986", "no new worker: 2/2 sessions busy"],
    ["no new worker: 2 workers already running (#1, #2), maximum 2", "no new worker: 2 workers already running, maximum 2"],
    ["available memory 1422 MB < threshold 3500 MB", "available memory 1422 MB < threshold 3500 MB"],
    ["no new worker: 7 in flight, the limit is 7 — waits for a place", "no new worker: 7/7 in flight"],
    ["no new worker: 6 in flight, the limit is 6", "no new worker: 6/6 in flight"],
    ["no new worker: 12 in flight, the limit is 12 — waits for a place: alpha#3012", "no new worker: 12/12 in flight"],
  ])("the refusal without the chantiers it names: %s", (said, short) => {
    expect(refusalShort(said)).toBe(short);
  });
});

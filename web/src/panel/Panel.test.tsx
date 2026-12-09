/**
 * THE PANELS' FIGURES (#859, #860, spec tracerworks-dev#38): a job's
 * chrono, a delivered PR's figures read from the history base — « unknown »,
 * never a zero —, a chantier's rank in its head. The page's proofs
 * (`dashboard.test.mjs`, « jobs », « deliver »), found again on the app.
 */
import { act } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import App from "@/App";
import { BOARD_T, chantier, queued, twoProjects } from "@/factory/testing";
import { jobChrono } from "@/live/time";
import type { SnapshotBody } from "@/live/types";
import { settle, show } from "@/test/render";
import { json, lost, served, serving } from "@/test/serve";

beforeEach(() => window.history.replaceState(null, "", "/app/#/factory"));
afterEach(() => vi.unstubAllGlobals());

const alone = (p: Parameters<typeof twoProjects>[0]): SnapshotBody => {
  const two = twoProjects(p, {});
  return { ...two, projects: two.projects?.slice(0, 1) };
};
async function factory(body: SnapshotBody, routes: Record<string, () => Response | Promise<Response>> = {}) {
  serving({ "/snapshot.json": json(served(body)), "/local.json": lost, ...routes });
  const host = await show(<App />);
  await settle();
  return host;
}
const click = async (el: Element | null | undefined) => {
  if (!el) throw new Error("nothing to click");
  await act(async () => el.dispatchEvent(new MouseEvent("click", { bubbles: true, button: 0 })));
  await settle();
};
const panel = () => document.querySelector<HTMLElement>("[data-panel]") as HTMLElement;
/** A panel's rows, « name value », its words spaced as read. */
const rowsOf = (el: HTMLElement) =>
  [...el.querySelectorAll("dt")].map((dt) => `${dt.textContent} ${dt.nextElementSibling?.textContent?.replace(/\s+/g, " ").trim()}`);

describe("a job's chrono (#859)", () => {
  test("0 while waiting, ticking while running, frozen once finished", () => {
    expect(jobChrono({ state: "waiting" }, 1000)).toBe("0s");
    const running = { state: "running", started_at: 910 };
    expect(jobChrono(running, 1000)).toBe("1m 30s");
    expect(jobChrono(running, 1001)).toBe("1m 31s"); // the panel ticks it each second
    expect(jobChrono({ state: "success", started_at: 0, completed_at: 3725 }, 9999)).toBe("1h 2m 5s");
    expect(jobChrono({ state: "failure", started_at: 0, completed_at: 42 }, 9999)).toBe("42s");
    expect(jobChrono({ state: "skipped", started_at: 5, completed_at: 5 }, 9999)).toBe("0s");
  });
});

const H = 3600;
const delivered = [{ kind: "pr", number: 832, title: "Spec — x", url: "https://github.com/owner/repo/pull/832", at: BOARD_T - 600, prod: { state: "prod", at: BOARD_T - 60 } }];
const chantierPr = {
  number: 832,
  url: "https://github.com/owner/repo/pull/832",
  spec: { number: 830, title: "Spec — x" },
  tokens: { total: 305174449, input: 4062, cache_write: 5995106, cache_read: 297897060, output: 1278221 },
  times: { published: 0, opened: 25 * H, merged: 30 * H, prod: 32 * H },
  ci: { runs: 2, first_green: false, minutes: { github: 2, vps: 19.5 }, failed_tests: ["tests/t.py::test_a"], last_run_url: "https://github.com/owner/repo/actions/runs/9" },
  size: { changed_files: 9, additions: 412, deletions: 37, closed_issues: 2 },
};
const outside = {
  number: 832,
  url: "https://github.com/owner/repo/pull/832",
  spec: null,
  tokens: null,
  times: { published: null, opened: 0, merged: H, prod: null },
  ci: { runs: null, first_green: null, minutes: null, failed_tests: [], last_run_url: null },
  size: { changed_files: null, additions: null, deletions: null, closed_issues: null },
};

async function deliveredPanel(pull: unknown, answer: () => Response | Promise<Response> = json({ error: null, pull })) {
  const host = await factory(alone({ delivered: delivered as never }), { "/delivered.json": answer });
  await click(host.querySelector('[data-delivered="owner:832"]'));
  return panel();
}

describe("a delivered PR's panel (#860)", () => {
  test("a chantier's PR: its tokens stacked and exact, its times, its CI, its size, its links", async () => {
    const p = await deliveredPanel(chantierPr);
    expect(rowsOf(p)).toEqual([
      "input 4 k tokens",
      "cache written 5,995 k tokens",
      "cache read 297,897 k tokens",
      "output 1,278 k tokens",
      "Total 305,174 k tokens",
      "spec → PR 1 d 1 h",
      "PR → merged 5 h 0 min",
      "merged → prod 2 h 0 min",
      "spec → prod 1 d 8 h",
      "CI runs 2 · not green at first try",
      "CI minutes GitHub 2.0 min · VPS 19.5 min",
      "failed tests test_a t.py",
      "files 9",
      "lines +412 −37",
      "issues closed 2",
    ]);
    expect(p.querySelectorAll("[data-token-bar] span")).toHaveLength(4); // one stacked bar, four categories
    for (const href of ["https://github.com/owner/repo/pull/832", "https://github.com/owner/repo/issues/830", "https://github.com/owner/repo/actions/runs/9"])
      expect(p.querySelector(`a[href="${href}"]`), href).not.toBeNull();
    expect(p.textContent).not.toContain("unknown");
  });

  test("a PR outside any chantier: no tokens, no run — « unknown », never a zero", async () => {
    const p = await deliveredPanel(outside);
    const rows = rowsOf(p);
    for (const row of ["Total unknown", "CI runs unknown", "files unknown", "spec → PR unknown", "merged → prod not in prod", "lines unknown", "issues closed unknown"])
      expect(rows, row).toContain(row);
    expect(p.textContent).not.toMatch(/\b0 k tokens|CI runs 0/);
    expect(p.querySelector("[data-token-bar]")).toBeNull(); // no bar without tokens
  });

  test("its state in prod unreadable (spec tracerworks-dev#38): « unknown », as its line's « ? », never « not in prod »", async () => {
    expect(rowsOf(await deliveredPanel({ ...outside, times: { ...outside.times, prod_state: "unknown" } }))).toContain("merged → prod unknown");
  });

  test("a delivered PR of a project without prod: its panel says « no prod »", async () => {
    expect(rowsOf(await deliveredPanel({ ...outside, times: { ...outside.times, prod_state: "none" } }))).toContain("merged → prod no prod");
  });

  test("its failed tests in a log not read yet: « unknown », not « none »", async () => {
    expect(rowsOf(await deliveredPanel({ ...chantierPr, ci: { ...chantierPr.ci, failed_tests: null } }))).toContain("failed tests unknown");
  });

  test("loading, while the history base answers", async () => {
    const p = await deliveredPanel(null, () => new Promise<Response>(() => undefined));
    expect(p.textContent).toContain("loading");
  });
});

describe("a chantier's rank", () => {
  test("no card bears it; the open panel keeps it in its head", async () => {
    const host = await factory(alone({ workers: [chantier(110, { rank: 2 })] }));
    const card = host.querySelector('[data-card="owner:110"]');
    expect(card?.textContent).not.toMatch(/\b\d+(st|nd|rd|th)\b/);
    await click(card);
    expect(panel().querySelector("[data-panel-kind]")?.textContent).toBe("In development · 2nd");
  });
});

describe("a queued spec's panel", () => {
  test("not started yet, and why the next pass would start nothing (no next start any more)", async () => {
    const host = await factory(alone({ queue: [queued(40)], relauncher: { next_at: BOARD_T + 125, refusal: "no new worker: maximum 2" } }));
    await click(host.querySelector('[data-card="owner:40"]'));
    const work = panel().querySelector('[data-section="work"]');
    expect(work?.textContent).toContain("not started yet");
    expect(work?.querySelector("[data-next-start]")).toBeNull();
    expect(work?.textContent).toContain("no new worker: maximum 2");
  });
});

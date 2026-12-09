/**
 * FACTORY ON A MACHINE OF SEVERAL PROJECTS (spec tracerworks-dev#30, #35,
 * #38, #67): the page's proofs of all projects drawn as one workshop
 * (`dashboard.test.mjs`, « MERGE QUEUE in all projects », « DELIVERED »,
 * « all projects: one banner », « one machine line »…), found again on the
 * app drawn from such a snapshot.
 */
import { act } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import App from "@/App";
import { FILTER_KEY } from "@/live/Live";
import type { Project, Runner, SnapshotBody, Worker } from "@/live/types";
import { settle, show } from "@/test/render";
import { json, lost, served, serving } from "@/test/serve";

import { statusLine } from "./kanban";
import { BOARD_T, calmControl, chantier, twoProjects } from "./testing";

beforeEach(() => window.history.replaceState(null, "", "/app/#/factory"));
afterEach(() => vi.unstubAllGlobals());

type Loose = Parameters<typeof twoProjects>[0];

/** A machine of one project, « owner ». */
const alone = (p: Loose): SnapshotBody => {
  const two = twoProjects(p, {});
  return { ...two, projects: two.projects?.slice(0, 1) };
};

async function factory(body: SnapshotBody) {
  serving({ "/snapshot.json": json(served(body)), "/local.json": lost });
  const host = await show(<App />);
  await settle();
  return host;
}

const text = (el: Element | null | undefined) => el?.textContent?.replace(/\s+/g, " ").trim() ?? "";
const click = async (el: Element | null | undefined) => {
  if (!el) throw new Error("nothing to click");
  await act(async () => el.dispatchEvent(new MouseEvent("click", { bubbles: true, button: 0 })));
  await settle();
};
const panel = () => document.querySelector<HTMLElement>("[data-panel]");
const column = (host: HTMLElement, area: string) => host.querySelector<HTMLElement>(`[data-column="${area}"]`) as HTMLElement;
const count = (col: HTMLElement) => text(col.querySelector("h2 b"));
/** A column read top to bottom: a card by its key, anything else by its words. */
const seq = (col: HTMLElement) =>
  [...(col.querySelector("[data-scroll]") as HTMLElement).children].map((c) => {
    const card = c.matches("[data-card]") ? c : c.querySelector("[data-card]");
    return card ? (card as HTMLElement).dataset.card : text(c);
  });
const cards = (col: HTMLElement) => seq(col).filter((x) => /^[a-z]+:/.test(x ?? ""));
const pillOf = (el: Element) => el.querySelector<HTMLElement>("[data-pill]")?.dataset.pill ?? null;
/** A line under its pill: « <pill> <its words> ». */
const pilled = (el: Element | null | undefined) => (el ? `${pillOf(el)} ${text(el).slice((pillOf(el) ?? "").length).trim()}` : "");

// ---- the merge queue (spec tracerworks-dev#35) ---------------------------------------------------

/** A project's merge queue alone: each PR without a worker, its card a PR card. */
const mqProject = ({ testing = null, waiting = [], out = null, workers = [] }: { testing?: number | null; waiting?: number[]; out?: [number, number | null] | null; workers?: Worker[] } = {}): Loose => ({
  workers,
  merge_queue: {
    testing: testing ? { pull: testing, started_at: BOARD_T - 300 } : null,
    waiting: waiting.map((pull) => ({ pull })),
    last_out: out ? { pull: out[0], outcome: "merged", left_at: out[1] } : null,
  },
  control: calmControl({
    pull_requests: [testing, ...waiting]
      .filter((n): n is number => n != null)
      .map((number) => ({ number, title: `PR ${number}`, spec: null, ci: "success", ci_jobs: [], reds: 0, branch: `b${number}` })) as never,
  }),
});

/** A queue at work: a chantier's PR in test, another next, its last exit. */
const queueAtWork = (base: number, leftAt: number): Loose => ({
  workers: [
    chantier(base + 30, { phase: "merge_queue", state: "idle", pull_request: { number: base + 31, ci: "success" } as never }),
    chantier(base + 40, { phase: "merge_queue", state: "idle", pull_request: { number: base + 41, ci: "success" } as never }),
  ],
  merge_queue: { testing: { pull: base + 31, started_at: BOARD_T - 300 }, waiting: [{ pull: base + 41 }], last_out: { pull: base + 51, outcome: "merged", left_at: leftAt } },
  control: calmControl({
    pull_requests: [
      { number: base + 31, title: "in test", spec: base + 30, ci: "success", ci_jobs: [], reds: 0, branch: "c" },
      { number: base + 41, title: "next", spec: base + 40, ci: "success", ci_jobs: [], reds: 0, branch: "d" },
    ] as never,
  }),
});

/** A chantier the merge queue's lock holds (spec tracerworks-dev#67). */
const heldChantier = (spec: number, holder: number, extra: Partial<Worker> = {}) =>
  chantier(spec, {
    phase: "parked",
    state: "parked",
    phase_reason: `waits for #${holder} to merge`,
    phase_text: `parked (waits for #${holder} to merge)`,
    chain: { parent: spec - 2, pull: spec + 1, held_for: holder } as never,
    ...extra,
  });

describe("MERGE QUEUE in all projects (spec tracerworks-dev#35)", () => {
  test("one list — the PRs in test on top, one « next », one « last out »", async () => {
    const host = await factory(twoProjects(queueAtWork(100, BOARD_T - 3600), queueAtWork(200, BOARD_T - 600)));
    const mq = column(host, "mq");
    expect(count(mq)).toBe("4");
    expect(seq(mq).slice(0, 5)).toEqual(["owner:130", "other:230", "next", "owner:140", "other:240"]);
    expect([...mq.querySelectorAll("[data-card]")].map(pillOf)).toEqual(["owner", "other", "owner", "other"]);
    expect(mq.querySelectorAll("[data-card][data-tone='test']")).toHaveLength(2); // each PR in test framed blue
    const out = mq.querySelectorAll("[data-last-out]");
    expect(out).toHaveLength(1);
    expect(pillOf(out[0] as Element)).toBe("other");
    expect(pilled(out[0])).toBe("other last out: #251 merged · 10 min ago");
    expect(seq(mq)[0]).not.toBe("—"); // PRs in test: no dash where they stand
  });

  test("« next » by turns, each queue's order kept; a chantier its queue does not list yet comes after", async () => {
    const late = chantier(150, { phase: "merge_queue", state: "idle", pull_request: null });
    const host = await factory(twoProjects(mqProject({ waiting: [141, 142, 143], workers: [late] }), mqProject({ waiting: [241, 242] })));
    const mq = column(host, "mq");
    expect(cards(mq)).toEqual(["owner:pr141", "other:pr241", "owner:pr142", "other:pr242", "owner:pr143", "owner:150"]);
    expect(count(mq)).toBe("5");
  });

  test("an empty group says « — », as Light check (03/12): in test and next; the latest exit with an hour first", async () => {
    let mq = column(await factory(twoProjects(mqProject({ out: [151, null] }), mqProject({ out: [251, BOARD_T - 7200] }))), "mq");
    expect(seq(mq).filter((x) => x === "—")).toHaveLength(2); // none in test, none next: a dash each, once for all projects
    expect(mq.querySelectorAll("[data-last-out]")).toHaveLength(1);
    expect(pilled(mq.querySelector("[data-last-out]"))).toMatch(/^other last out: #251/); // an exit without an hour comes after
    mq = column(await factory(twoProjects(mqProject({ out: [151, BOARD_T - 60] }), mqProject({ out: [251, BOARD_T - 7200] }))), "mq");
    expect(pilled(mq.querySelector("[data-last-out]"))).toMatch(/^owner last out: #151/); // the latest, whichever project
    mq = column(await factory(twoProjects(mqProject(), mqProject())), "mq");
    expect(seq(mq).filter((x) => x === "—")).toHaveLength(2);
    expect(mq.querySelectorAll("[data-last-out]")).toHaveLength(0);
    expect(count(mq)).toBe("0");
  });

  test("its sentence per project at several, today's for one — a project filtered too", async () => {
    const hint = (host: HTMLElement) => text(column(host, "mq").querySelector("header p"));
    expect(hint(await factory(twoProjects(mqProject(), mqProject())))).toBe("one PR at a time per project, its full suite");
    localStorage.setItem(FILTER_KEY, "other");
    expect(hint(await factory(twoProjects(mqProject(), mqProject())))).toBe("one PR at a time, its full suite");
  });
});

describe("a chantier the lock holds (spec tracerworks-dev#67)", () => {
  test("it comes under « next », in its own section, out of the count, saying whose merge it waits for", async () => {
    const built = chantier(180, { chain: { parent: 178, pull: null, held_for: null } as never });
    const one = queueAtWork(100, BOARD_T - 3600);
    const host = await factory(alone({ ...one, workers: [...(one.workers ?? []), heldChantier(170, 141), built] }));
    const mq = column(host, "mq");
    expect(seq(mq).slice(0, 5)).toEqual(["owner:130", "next", "owner:140", "held", "owner:170"]);
    expect(cards(column(host, "dev"))).toEqual(["owner:180"]); // a chain still built stays in development
    expect(count(mq)).toBe("2"); // the queue's count: a held card is not in it
    const card = mq.querySelector('[data-card="owner:170"]') as HTMLElement;
    expect(text(card)).toContain("parked (waits for #141 to merge)");
    expect(card.querySelector("[data-chain]")?.getAttribute("aria-label")).toBe("#168: waits for #141 to merge");
    await click(card);
    expect(text(panel()?.querySelector('[data-section="mq"]'))).toContain("held: waits for #141 to merge");
    const none = await factory(twoProjects(queueAtWork(100, BOARD_T - 3600), {}));
    expect(seq(column(none, "mq"))).not.toContain("held");
  });

  test("its line says whose merge it waits for even while its session is held; drawn when its queue is unreadable", async () => {
    expect(statusLine({ ...heldChantier(170, 141), session_occupied: true, session_hold_reason: "1 uncommitted file(s)" } as Worker)).toEqual({
      word: "",
      tone: "",
      why: "parked (waits for #141 to merge)",
    });
    let mq = column(await factory(alone({ merge_queue: null, workers: [heldChantier(170, 141)] })), "mq");
    expect(text(mq)).toContain("merge queue unknown");
    expect(cards(mq)).toEqual(["owner:170"]);
    mq = column(await factory(twoProjects({ merge_queue: null, workers: [heldChantier(170, 141)] }, { merge_queue: null, workers: [heldChantier(270, 241)] })), "mq");
    expect(cards(mq)).toEqual(["owner:170", "other:270"]);
    expect(seq(mq).filter((x) => x === "held")).toHaveLength(1);
  });

  test("in all projects, each queue's held cards in one section under « next »", async () => {
    const mq = column(
      await factory(twoProjects(mqProject({ waiting: [141], workers: [heldChantier(170, 141)] }), mqProject({ waiting: [241], workers: [heldChantier(270, 241)] }))),
      "mq",
    );
    expect(seq(mq).filter((x) => x !== "—")).toEqual(["next", "owner:pr141", "other:pr241", "held", "owner:170", "other:270"]);
    expect([...mq.querySelectorAll('[data-card="owner:170"], [data-card="other:270"]')].map(pillOf)).toEqual(["owner", "other"]);
  });
});

// ---- delivered (spec tracerworks-dev#38) ---------------------------------------------------------

const pr = (repo: string, number: number, title: string, at: number, prod?: { state: string; at: number | null }) => ({
  kind: "pr",
  number,
  title,
  url: `https://github.com/${repo}/pull/${number}`,
  at,
  ...(prod ? { prod } : {}),
});
const deploy = (repo: string, run: number, at: number) => ({ kind: "deploy", title: "prod", url: `https://github.com/${repo}/actions/runs/${run}`, at });
const ownerDelivered = [
  pr("owner/repo", 151, "merged one", BOARD_T - 3600, { state: "not_yet", at: null }),
  deploy("owner/repo", 1, BOARD_T - 7200),
  pr("owner/repo", 152, "merged before", BOARD_T - 9000, { state: "prod", at: BOARD_T - 7200 }),
];
/** A Delivered line read: its pill, its mark, its number. */
/** A row of Delivered: its pill, its state's mark (`?` unknown, none for a line without one), its number. */
const rows = (col: HTMLElement) =>
  [...col.querySelectorAll<HTMLElement>("[data-delivered]")].map((r) => {
    const prod = r.querySelector<HTMLElement>("[data-prod]");
    const mark = prod ? (prod.querySelector("[data-mark]")?.getAttribute("data-mark") ?? text(prod)) : "";
    return `${pillOf(r) ?? ""}:${mark}#${r.dataset.delivered?.split(":")[1] ?? ""}`;
  });

describe("DELIVERED in all projects", () => {
  test("two groups, both projects mixed in each, a mark per line; each project's latest deployment at the head", async () => {
    const host = await factory(
      twoProjects(
        { delivered: ownerDelivered as never },
        {
          delivered: [
            pr("other/repo", 7, "other merged", BOARD_T - 1800),
            pr("other/repo", 8, "other shipped", BOARD_T - 5400, { state: "prod", at: BOARD_T - 4000 }),
            deploy("other/repo", 5, BOARD_T - 4000),
            deploy("other/repo", 4, BOARD_T - 90000),
          ] as never,
        },
      ),
    );
    const livre = column(host, "livre");
    expect(count(livre)).toBe("4"); // the merges of the 48 h
    expect([...livre.querySelectorAll("[data-group]")].map((g) => `${g.querySelector("[data-mark]")?.getAttribute("data-mark")} ${text(g)}`)).toEqual([
      "running not in prod yet · 2",
      "done in prod",
    ]);
    expect(rows(livre)).toEqual(["other:?#7", "owner:todo#151", "other:done#8", "owner:done#152"]); // a line without a state: ?
    const lasts = [...livre.querySelectorAll<HTMLElement>("[data-last]")];
    expect(lasts.map((l) => l.dataset.last)).toEqual(["owner", "other"]); // one per project, the machine file's order
    expect(lasts[1]?.querySelector("[data-mark='deploy']")).not.toBeNull();
    await click(lasts[1]);
    expect(panel()?.querySelector('a[href="https://github.com/other/repo/actions/runs/5"]')).not.toBeNull();
    await click(document.querySelector('[data-delivered="other:7"]'));
    expect(text(panel()?.querySelector("h2"))).toMatch(/^\? PR #7/); // its line's mark, never a ✓ for all
  });

  test("a project's data unread: said under its pill, the other's cards kept, the count « ? »", async () => {
    const owner: Loose = {
      queue: [{ number: 101, title: "Spec — first", tickets: [] }, { number: 102, title: "Spec — second", tickets: [] }] as never,
      ...queueAtWork(100, BOARD_T - 3600),
      delivered: ownerDelivered as never,
    };
    const host = await factory(twoProjects(owner, { queue: null, merge_queue: null, delivered: null }));
    for (const area of ["queue", "mq", "livre"]) {
      const col = column(host, area);
      expect(count(col), area).toBe("?");
      const unread = col.querySelector<HTMLElement>('[data-unread="other"]');
      expect(pillOf(unread as Element), area).toBe("other");
      expect(text(unread), area).toMatch(/unknown/);
    }
    expect(cards(column(host, "queue"))).toHaveLength(2); // the owner's queue still there
    expect(text(column(host, "livre"))).toContain("merged one");
    expect(cards(column(host, "mq"))).toEqual(["owner:130", "owner:140"]);
  });
});

describe("the same number in two projects", () => {
  test("two cards, two keys, each opening its own project", async () => {
    const host = await factory(twoProjects({ workers: [chantier(12)] }, { workers: [chantier(12)] }));
    const dev = [...column(host, "dev").querySelectorAll<HTMLElement>("[data-card]")];
    expect(dev.map((c) => c.dataset.card)).toEqual(["owner:12", "other:12"]);
    await click(dev[0]);
    expect(panel()?.querySelector('a[href="https://github.com/owner/repo/issues/12"]')).not.toBeNull();
    await click(dev[1]);
    expect(panel()?.querySelector('a[href="https://github.com/other/repo/issues/12"]')).not.toBeNull();
  });
});

// ---- the banner and the machine line (spec tracerworks-dev#30) -----------------------------------

const runOf = (repo: string, i: number, at: number) => ({
  workflow: "CI",
  title: `run ${i}`,
  url: `https://github.com/${repo}/actions/runs/${i}`,
  conclusion: i % 3 ? "success" : "failure",
  pr: null,
  branch: "main",
  duration: 60,
  finished_at: at,
  runners: ["vps-1"],
});

/** A project that needs the operator: a question, a red without a worker, a runner off line; its jobs waiting, its runs. */
const needy = (slug: string, base: number, { runs = 3, last = BOARD_T - 60, step = 120, runners = null as Runner[] | null } = {}): Loose => ({
  workers: [chantier(base + 1, { state: "asking", asking: "Bash: rm x" })],
  control: {
    pull_requests: [{ number: base + 70, title: "red one", ci: "failure", red_owner: null, red_unowned_since: BOARD_T - 60, ci_jobs: [], reds: 1, branch: "r" }],
    runners: runners ?? [
      { name: "vps-1", status: "online", busy: false, job: null },
      { name: `${slug}-2`, status: "offline", busy: false, job: null },
    ],
    waiting_jobs: [{ pr: base + 70, branch: "r", job: "tests", url: `https://github.com/${slug}/repo/actions/runs/9/job/${base}`, since: BOARD_T - 30 }],
    recent_runs: Array.from({ length: runs }, (_, i) => runOf(`${slug}/repo`, base + i, last - i * step)),
  } as never,
});
const needLines = (host: HTMLElement) =>
  [...host.querySelectorAll<HTMLElement>("[data-banner] [data-need]")].map((n) => `${pillOf(n)} ${text(n.querySelector(".tabular-nums"))}`);

describe("one banner for all projects", () => {
  test("every project's needs in it, each under its pill", async () => {
    let host = await factory(twoProjects(needy("owner", 100), { workers: [chantier(24)] }));
    expect(host.querySelectorAll("[data-banner]")).toHaveLength(1);
    expect(text(host.querySelector("[data-banner]"))).toContain("Needs you · 3");
    host = await factory(twoProjects(needy("owner", 100), needy("other", 200)));
    expect(host.querySelectorAll("[data-banner]")).toHaveLength(1); // one banner, never one a project
    expect(text(host.querySelector("[data-banner]"))).toContain("Needs you · 6");
    expect(needLines(host)).toEqual(["owner #101", "owner PR #170", "owner owner-2", "other #201", "other PR #270", "other other-2"]);
  });

  test("the status's detail says each need under its project's pill, its trigram chosen (#159)", async () => {
    const host = await factory(twoProjects({ ...needy("owner", 100), look: { color: "brick", short: "ow" } }, needy("other", 200)));
    const status = host.querySelector<HTMLElement>("[data-factory-status]");
    await act(async () => {
      status?.dispatchEvent(new MouseEvent("pointerover", { bubbles: true }));
      await new Promise((r) => setTimeout(r, 150)); // its open delay
    });
    const detail = document.querySelector("[data-factory-status-detail]");
    expect(detail).not.toBeNull();
    const pills = [...(detail?.querySelectorAll<HTMLElement>("[data-pill]") ?? [])];
    expect(new Set(pills.map((p) => `${p.dataset.pill}:${text(p)}`))).toEqual(new Set(["owner:ow", "other:other"]));
  });

  test("the memory low is the machine's: said once, without a pill", async () => {
    const body = twoProjects(needy("owner", 100), needy("other", 200), {
      low_memory: { since: BOARD_T - 3600, top: [{ pid: 1, name: "node", mb: 7168, spec: 101 }] } as never,
    });
    const host = await factory(body);
    expect(needLines(host).filter((n) => n.endsWith(" VPS"))).toEqual(["null VPS"]);
    expect(text(host.querySelector("[data-banner]"))).toContain("Needs you · 7");
    expect(text(host.querySelector("[data-banner]")).match(/memory low for/g)).toHaveLength(1);
  });

  test("calm — no banner, the green dot — only when no project needs anything", async () => {
    let host = await factory(twoProjects({ workers: [chantier(12)] }, { workers: [chantier(24)] }));
    expect(host.querySelectorAll("[data-banner]")).toHaveLength(0);
    expect(host.querySelector("[data-factory-dot]")?.getAttribute("data-factory-dot")).toBe("calm");
    host = await factory(twoProjects({ workers: [chantier(12)] }, { workers: [chantier(24, { state: "asking", asking: "may I?" })] }));
    expect(host.querySelector("[data-factory-dot]")?.getAttribute("data-factory-dot")).toBe("needs");
    expect(needLines(host)).toEqual(["other #24"]);
  });

  test("a runner both projects list is the machine's: off line, said once in the banner, without a pill", async () => {
    const offline = [{ name: "vps-1", status: "offline", busy: false, job: null }] as never;
    const host = await factory(twoProjects({ control: calmControl({ runners: offline }) }, { control: calmControl({ runners: offline }) }));
    expect(needLines(host)).toEqual(["null vps-1"]);
    expect(host.querySelectorAll('[data-machine] [data-runner="vps-1"]')).toHaveLength(1);
  });

  test("a GitHub read missed in one project: said under its pill, the other's kept", async () => {
    const owner = needy("owner", 100);
    const other = needy("other", 200);
    const host = await factory(
      twoProjects({ ...owner, control: { ...(owner.control as Project["control"]), pull_requests: null } }, { ...other, control: { ...(other.control as Project["control"]), waiting_jobs: null } }),
    );
    expect(needLines(host)).toContain("owner GitHub"); // its PRs unknown, under its pill
    expect(needLines(host)).toContain("other PR #270"); // the other's red kept
    const line = host.querySelector("[data-machine]") as HTMLElement;
    expect(pilled(line.querySelector(".text-term-red:has([data-pill])"))).toBe("other waiting jobs unknown");
    expect(line.querySelector("[data-jobs-waiting]")?.getAttribute("data-jobs-waiting")).toBe("1"); // the owner's job still counted
  });
});

describe("one machine line for all projects", () => {
  test("each runner once, the jobs waiting added up, the 30 latest runs of every project, the newest first", async () => {
    const owner = needy("owner", 100, { runs: 20, last: BOARD_T - 60, step: 120 });
    const other = needy("other", 200, {
      runs: 20,
      last: BOARD_T - 120,
      step: 120,
      runners: [{ name: "vps-1", status: "online", busy: true, job: { name: "tests (pytest)", pr: 270, branch: "r", started_at: BOARD_T - 90, url: "https://github.com/other/repo/actions/runs/9/job/1" } } as Runner],
    });
    const control = other.control as Project["control"];
    const jobs = [...(control.waiting_jobs ?? []), { pr: 270, branch: "r", job: "lint", url: "https://github.com/other/repo/actions/runs/9/job/2", since: BOARD_T - 20 }];
    const host = await factory(twoProjects(owner, { ...other, control: { ...control, waiting_jobs: jobs } as never }));
    expect(host.querySelectorAll("[data-machine]")).toHaveLength(1);
    const line = host.querySelector("[data-machine]") as HTMLElement;
    const runners = [...line.querySelectorAll<HTMLElement>("[data-runner]")];
    expect(runners.map((r) => [r.dataset.runner, r.querySelector(".bg-term-red") ? "off" : r.querySelector(".bg-term-yellow") ? "busy" : "free"])).toEqual([
      ["vps-1", "busy"],
      ["owner-2", "off"],
    ]); // vps-1 once, busy as one project sees it
    // its name, what it works for and its time in minutes, nothing more (03/12) — #270 is nobody's spec: its PR
    expect(text(runners[0])).toBe("vps-1 PR #270 1 min");
    await click(runners[0]);
    expect(panel()?.querySelector('a[href="https://github.com/other/repo/actions/runs/9/job/1"]')).not.toBeNull(); // with the project whose job it runs
    expect(text(panel())).toContain("tests (pytest)"); // the job's name, in the panel
    const waiting = line.querySelector<HTMLElement>("[data-jobs-waiting]");
    expect(text(waiting)).toBe("jobs waiting: 3");
    await click(waiting);
    expect(panel()?.querySelectorAll("li")).toHaveLength(3);
    expect(panel()?.querySelectorAll("li [data-pill]")).toHaveLength(3); // each job with its pill
    const runs = [...line.querySelectorAll<HTMLElement>("[data-run]")].map((r) => r.dataset.run as string);
    expect(runs).toHaveLength(30);
    const at = (url: string) => [...(owner.control as Project["control"]).recent_runs ?? [], ...control.recent_runs ?? []].find((r) => r.url === url)?.finished_at ?? 0;
    expect(runs.map(at)).toEqual(runs.map(at).sort((a, b) => b - a));
    expect(runs.some((u) => u.includes("owner/repo")) && runs.some((u) => u.includes("other/repo"))).toBe(true);
  });
});

describe("a project's repository (the verdict on #131, question 9)", () => {
  test("one project shown: its repo, linked, at the end of the machine line; all projects: none", async () => {
    let host = await factory(twoProjects({ workers: [chantier(12)] }, { workers: [chantier(24)] }));
    expect(host.querySelector("[data-page] [data-repo]")).toBeNull();
    localStorage.setItem(FILTER_KEY, "other");
    host = await factory(twoProjects({ workers: [chantier(12)] }, { workers: [chantier(24)] }));
    const repo = host.querySelector<HTMLAnchorElement>("[data-page] [data-repo]");
    expect(text(repo)).toBe("other/repo");
    expect(repo?.closest("[data-machine]")).not.toBeNull();
    expect(repo?.querySelector("[data-mark='external']")).not.toBeNull();
    expect(repo?.href).toBe("https://github.com/other/repo");
  });
});

/**
 * WAITING ON GITHUB ON SCREEN (spec tracerworks-dev#147, ticket #151): a
 * kanban again, as on the old page — a column a nature, in its order, its
 * count and its sentence; the rows, their order, the search over every
 * column at once, the star, a spec's panel. The page's proofs
 * (`dashboard.test.mjs`, W1–W5 of the inventory on #131), found again.
 *
 * What only a browser sees — the page still, each column scrolling on its
 * own, the columns in the same place whatever the project — is measured in
 * one (the captures and measures of the PR).
 */
import { act } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import App from "@/App";
import { BOARD_T, project, twoProjects } from "@/factory/testing";
import { FILTER_KEY } from "@/live/Live";
import type { Project, SnapshotBody } from "@/live/types";
import { settle, show } from "@/test/render";
import { json, lost, served, serving } from "@/test/serve";

import { waitingBoard, waitingRows } from "./Github";

beforeEach(() => window.history.replaceState(null, "", "/app/#/github"));
afterEach(() => vi.unstubAllGlobals());

/** A project's issues waiting, as the page's suite built them: two specs (one starred), a bug, a task. */
const waitingOf = (base: number, at = BOARD_T - 3600) => ({
  specs: [
    { number: base + 1, title: "Spec — ready", labels: ["spec", "ready-for-agent"], is_starred: true, created_at: at, open_tickets: 2, tickets: [], waits_launch: false },
    { number: base + 2, title: "Spec — later", labels: ["spec"], is_starred: false, created_at: at - 600, open_tickets: 0, tickets: [], waits_launch: false },
  ],
  bugs: [{ number: base + 3, title: "broken", labels: ["bug", "p1"], is_starred: false, created_at: at - 60 }],
  tasks: [{ number: base + 4, title: "clean", labels: ["task"], is_starred: false, created_at: at - 120 }],
  ideas: [],
  to_sort: [],
});

const alone = (waiting: unknown): SnapshotBody => {
  const two = twoProjects({ waiting: waiting as Project["waiting"] }, {});
  return { ...two, projects: two.projects?.slice(0, 1) };
};

async function github(body: SnapshotBody, routes: Record<string, () => Response | Promise<Response>> = {}) {
  const asked = serving({ "/snapshot.json": json(served(body)), "/local.json": lost, ...routes });
  const host = await show(<App />);
  await settle();
  return { host, asked };
}

const text = (el: Element | null | undefined) => el?.textContent?.replace(/\s+/g, " ").trim();
const rows = (el: Element) => [...el.querySelectorAll<HTMLElement>("[data-issue]")].map((r) => r.dataset.issue);
const column = (host: HTMLElement, nature: string) => host.querySelector<HTMLElement>(`[data-column="${nature}"]`) as HTMLElement;
/** Each column as read: its name, then its count, over its line. */
const heads = (host: HTMLElement) => [...host.querySelectorAll<HTMLElement>("[data-column] h2")].map((h) => [...h.children].map(text).join(" "));
/** A row's head as read, piece by piece: its pill, its number, its priority, its labels, its age (the star has no text). */
const headOf = (row: Element | null) => [...(row?.querySelector(":scope > div")?.children ?? [])].map(text).filter(Boolean);
/** Each column's sentence. */
const hints = (host: HTMLElement) => [...host.querySelectorAll<HTMLElement>("[data-column] [data-column-head] p")].map(text);
/** Each column's rows, by nature. */
const board = (host: HTMLElement) => Object.fromEntries([...host.querySelectorAll<HTMLElement>("[data-column]")].map((c) => [c.dataset.column, rows(c)]));

async function type(host: HTMLElement, v: string) {
  const field = host.querySelector<HTMLInputElement>("#github-search") as HTMLInputElement;
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set;
  await act(async () => {
    setter?.call(field, v);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

describe("a column a nature (W1)", () => {
  test("Specs ready, Bugs, Tasks, Ideas, To sort, in that order: each its count over its line, its sentence; a nature absent says « — », as Factory (03/12)", async () => {
    const { host } = await github(alone(waitingOf(100)));
    expect([...host.querySelectorAll<HTMLElement>("[data-column]")].map((c) => c.dataset.column)).toEqual(["specs", "bugs", "tasks", "ideas", "to_sort"]);
    expect(heads(host)).toEqual(["SPECS READY 2", "BUGS 1", "TASKS 1", "IDEAS 0", "TO SORT 0"]);
    expect(hints(host)).toEqual(["to launch on your word", "something broken", "measures, settings, clean-ups", "not asked for yet", "no nature: to label"]);
    expect(text(column(host, "ideas").querySelector("[data-scroll]"))).toBe("—");
  });

  test("each column holds its nature's rows, the snapshot's order", async () => {
    const { host } = await github(alone(waitingOf(100)));
    expect(board(host)).toEqual({ specs: ["owner:101", "owner:102"], bugs: ["owner:103"], tasks: ["owner:104"], ideas: [], to_sort: [] });
  });

  test("each column its head and its own list, as Factory's: the page never scrolls, a column does", async () => {
    const { host } = await github(alone(waitingOf(100)));
    for (const c of host.querySelectorAll("[data-column]")) {
      expect(c.querySelector(":scope > [data-column-head]")).not.toBeNull();
      expect(c.querySelectorAll(":scope > [data-scroll] [data-issue]")).toHaveLength(c.querySelectorAll("[data-issue]").length);
    }
    expect(host.querySelector("table, [role='tablist']")).toBeNull(); // no table, no tabs any more (#132's)
  });

  test("GitHub unreadable is unknown, never empty: every column says it, the counts « ? »", async () => {
    const { host } = await github(alone(null));
    expect(heads(host)).toEqual(["SPECS READY ?", "BUGS ?", "TASKS ?", "IDEAS ?", "TO SORT ?"]);
    for (const c of host.querySelectorAll("[data-column]")) expect(text(c.querySelector("[data-scroll]"))).toBe("unknown: GitHub unreadable");
    expect(rows(host)).toEqual([]);
  });

  test("switching projects keeps the five columns, their names and sentences; a column empty for the project says « — »", async () => {
    const body = twoProjects({ waiting: waitingOf(100) }, { waiting: { ...waitingOf(200), tasks: [] } });
    const all = (await github(body)).host;
    const names = (host: HTMLElement) => heads(host).map((h) => h?.replace(/ \S+$/, ""));
    localStorage.setItem(FILTER_KEY, "other");
    const other = (await github(body)).host;
    expect(names(other)).toEqual(names(all));
    expect(hints(other)).toEqual(hints(all));
    expect(text(column(other, "tasks").querySelector("[data-scroll]"))).toBe("—");
  });
});

describe("a row (W2, W3)", () => {
  test("its number, the labels its nature does not already say, its title, its age; a spec its tickets", async () => {
    const { host } = await github(alone(waitingOf(100)));
    const spec = host.querySelector("[data-issue='owner:101']");
    expect([...(spec?.querySelectorAll("[data-label]") ?? [])].map(text)).toEqual([]); // spec, ready-for-agent: its column says them
    expect(headOf(spec)).toEqual(["#101", "1 h 0 min"]);
    expect(text(spec?.querySelector(":scope > p"))).toBe("ready");
    expect(text(spec?.querySelector("[data-spec-tickets]"))).toBe("2 tickets");
    expect([...(host.querySelector("[data-issue='owner:103']")?.querySelectorAll("[data-label]") ?? [])].map(text)).toEqual(["p1"]);
    expect(text(host.querySelector("[data-issue='owner:103']"))).toContain("broken");
    expect(text(host.querySelector("[data-issue='owner:102'] [data-spec-tickets]"))).toBe("no ticket");
    expect(host.querySelector("[data-issue='owner:103'] [data-spec-tickets]")).toBeNull(); // a bug has no tickets line
  });

  test("a priority said in yellow, by its triangle", async () => {
    const w = waitingOf(100);
    const { host } = await github(alone({ ...w, bugs: [{ ...w.bugs[0], prioritized: true }] }));
    const priority = host.querySelector("[data-issue='owner:103'] [data-priority]");
    expect(text(priority)).toBe("priority");
    expect(priority?.className).toContain("text-term-yellow");
    expect(priority?.querySelector("svg[data-mark='priority']")).not.toBeNull();
  });

  test("a spec opens its panel; any other issue opens on GitHub", async () => {
    const opened: string[] = [];
    vi.stubGlobal("open", (url: string) => void opened.push(url));
    const { host } = await github(alone(waitingOf(100)));
    await act(async () => host.querySelector("[data-issue='owner:103']")?.dispatchEvent(new MouseEvent("click", { bubbles: true })));
    expect(opened).toEqual(["https://github.com/owner/repo/issues/103"]);
    await act(async () => host.querySelector("[data-issue='owner:101']")?.dispatchEvent(new MouseEvent("click", { bubbles: true })));
    await settle();
    expect(document.querySelector("[data-panel]")?.getAttribute("data-panel")).toBe("spec");
    expect(text(document.querySelector("[data-panel-kind]"))).toContain("waiting");
  });

  test("from the keyboard too: each row takes the focus, Enter opens it as a click does", async () => {
    const opened: string[] = [];
    vi.stubGlobal("open", (url: string) => void opened.push(url));
    const { host } = await github(alone(waitingOf(100)));
    const bug = host.querySelector<HTMLElement>("[data-issue='owner:103']");
    expect(bug?.tabIndex).toBe(0);
    await act(async () => bug?.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })));
    expect(opened).toEqual(["https://github.com/owner/repo/issues/103"]);
    await act(async () => host.querySelector("[data-issue='owner:101']")?.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })));
    await settle();
    expect(document.querySelector("[data-panel]")?.getAttribute("data-panel")).toBe("spec");
  });

  test("one project shown: its repo, linked, in its place at the toolbar's end (the verdict on #131, question 9); several, the place kept empty", async () => {
    const { host } = await github(alone(waitingOf(100)));
    expect(host.querySelector<HTMLAnchorElement>("[data-page='github'] [data-repo-slot] a[data-repo]")?.href).toBe("https://github.com/owner/repo");
    const several = (await github(twoProjects({ waiting: waitingOf(100) }, { waiting: waitingOf(200) }))).host;
    expect(several.querySelector("[data-repo-slot]")).not.toBeNull();
    expect(several.querySelector("[data-repo-slot] a")).toBeNull();
  });

  test("a tranche merged, its PR closed: the next one waits for its launch, in red after its tickets", async () => {
    const w = waitingOf(100);
    const { host } = await github(alone({ ...w, specs: [{ ...w.specs[0], waits_launch: true }] }));
    const line = host.querySelector("[data-issue='owner:101'] [data-spec-tickets]");
    expect(text(line)).toBe("2 tickets · a tranche merged, its PR closed — the next one waits for its launch");
    expect(line?.querySelector(".text-term-red")).not.toBeNull();
  });
});

describe("the search, above the columns", () => {
  test("by number or title, every column at once, the counts following; nothing found is said", async () => {
    const { host } = await github(alone(waitingOf(100)));
    await type(host, "broken");
    expect(board(host)).toEqual({ specs: [], bugs: ["owner:103"], tasks: [], ideas: [], to_sort: [] });
    expect(heads(host)).toEqual(["SPECS READY 0", "BUGS 1", "TASKS 0", "IDEAS 0", "TO SORT 0"]);
    expect(text(host.querySelector("[data-found]"))).toBe("1 issue matches");
    await type(host, "#10");
    expect(board(host)).toEqual({ specs: ["owner:101", "owner:102"], bugs: ["owner:103"], tasks: ["owner:104"], ideas: [], to_sort: [] });
    expect(text(host.querySelector("[data-found]"))).toBe("4 issues match");
    await type(host, "#104");
    expect(rows(host)).toEqual(["owner:104"]);
    await type(host, "nothing like it");
    expect(rows(host)).toEqual([]);
    expect(text(host.querySelector("[role='status'][data-found]"))).toBe("No issue matches “nothing like it”");
    expect(heads(host)).toEqual(["SPECS READY 0", "BUGS 0", "TASKS 0", "IDEAS 0", "TO SORT 0"]);
    await type(host, "");
    expect(rows(host)).toHaveLength(4);
    expect(text(host.querySelector("[data-found]"))).toBe("");
  });

  test("over every project's rows too, each in its column", async () => {
    const { host } = await github(twoProjects({ waiting: waitingOf(100) }, { waiting: waitingOf(200, BOARD_T - 1800) }));
    await type(host, "#20");
    expect(board(host)).toEqual({ specs: ["other:201", "other:202"], bugs: ["other:203"], tasks: ["other:204"], ideas: [], to_sort: [] });
  });
});

describe("the order and several projects (W4, spec tracerworks-dev#30)", () => {
  test("all projects: one board, every project's rows in each column — starred first, then the newest", async () => {
    const { host } = await github(twoProjects({ waiting: waitingOf(100) }, { waiting: waitingOf(200, BOARD_T - 1800) }));
    expect(rows(column(host, "specs"))).toEqual(["other:201", "owner:101", "other:202", "owner:102"]);
    expect(rows(column(host, "bugs"))).toEqual(["other:203", "owner:103"]);
    expect(heads(host)).toEqual(["SPECS READY 4", "BUGS 2", "TASKS 2", "IDEAS 0", "TO SORT 0"]);
    expect(host.querySelector("[data-issue='other:201'] [data-pill='other']")).not.toBeNull();
  });

  test("the same number in two projects: two rows, each to its own repository", async () => {
    const opened: string[] = [];
    vi.stubGlobal("open", (url: string) => void opened.push(url));
    const { host } = await github(twoProjects({ waiting: waitingOf(100) }, { waiting: waitingOf(100, BOARD_T - 1800) }));
    expect(rows(column(host, "bugs"))).toEqual(["other:103", "owner:103"]);
    for (const r of ["owner:103", "other:103"]) await act(async () => host.querySelector(`[data-issue='${r}']`)?.dispatchEvent(new MouseEvent("click", { bubbles: true })));
    expect(opened).toEqual(["https://github.com/owner/repo/issues/103", "https://github.com/other/repo/issues/103"]);
  });

  test("a project's waiting unread: said under its pill in every column, the other's rows kept, the counts « ? »", async () => {
    const { host } = await github(twoProjects({ waiting: waitingOf(100) }, { waiting: null }));
    for (const c of host.querySelectorAll("[data-column]")) expect(c.querySelector("[data-unread='other'] [data-pill='other']")).not.toBeNull();
    expect(heads(host)).toEqual(["SPECS READY ?", "BUGS ?", "TASKS ?", "IDEAS ?", "TO SORT ?"]);
    expect(new Set(rows(host).map((r) => r?.split(":")[0]))).toEqual(new Set(["owner"]));
  });

  test("a project alone: the snapshot's order, no pill", async () => {
    const p = project({ slug: "", waiting: waitingOf(100) });
    expect(waitingRows([p]).map((r) => r.i.number)).toEqual([101, 102, 103, 104]);
    const { host } = await github(alone(waitingOf(100)));
    expect(host.querySelector("[data-issue] [data-pill]")).toBeNull();
  });

  test("the board, pure: a column a nature in order, the starred first then the newest, the search on every column, an unread project « ? »", () => {
    const w = waitingOf(100);
    const a = project({
      slug: "a",
      waiting: { ...w, bugs: [{ ...w.bugs[0], is_starred: false }, { number: 109, title: "older but starred", labels: [], is_starred: true, created_at: 1 }] } as Project["waiting"],
    });
    const b = project({ slug: "b", waiting: waitingOf(200, BOARD_T) });
    const all = waitingBoard([a, b], "");
    expect(all.columns.map((c) => c.key)).toEqual(["specs", "bugs", "tasks", "ideas", "to_sort"]);
    expect(all.columns.map((c) => c.rows.map((r) => `${r.p.slug}:${r.i.number}`))).toEqual([
      ["b:201", "a:101", "b:202", "a:102"],
      ["a:109", "b:203", "a:103"],
      ["b:204", "a:104"],
      [],
      [],
    ]);
    expect(all.columns.map((c) => c.count)).toEqual([4, 3, 2, 0, 0]);
    const found = waitingBoard([a, b], "  BROKEN ");
    expect(found.columns.map((c) => c.rows.map((r) => r.i.number))).toEqual([[], [203, 103], [], [], []]);
    expect(found.found).toBe(2);
    const unread = waitingBoard([a, project({ slug: "c", waiting: null })], "");
    expect(unread.columns.map((c) => c.count)).toEqual(["?", "?", "?", "?", "?"]);
    expect(unread.unread.map((p) => p.slug)).toEqual(["c"]);
    expect(unread.columns[0]?.rows.map((r) => r.i.number)).toEqual([101, 102]);
  });
});

describe("the star (W5, #1875, #1877)", () => {
  test("lucide's star on every row: empty and grey, or filled and yellow", async () => {
    const { host } = await github(alone(waitingOf(100)));
    const on = host.querySelector("[data-issue='owner:101'] [data-star='101']");
    const off = host.querySelector("[data-issue='owner:103'] [data-star='103']");
    expect(on?.className).toContain("text-term-yellow");
    expect(on?.querySelector("svg")?.getAttribute("fill")).toBe("currentColor");
    expect(off?.className).toContain("text-term-grey");
    expect(off?.querySelector("svg")?.getAttribute("fill")).toBe("none");
    expect(host.querySelectorAll("[data-issue] [data-star]")).toHaveLength(4);
  });

  test("a click flips it at once and asks POST /star for its row's project; it never opens the row", async () => {
    const opened: string[] = [];
    vi.stubGlobal("open", (url: string) => void opened.push(url));
    const body = twoProjects({ waiting: waitingOf(100) }, { waiting: waitingOf(200) });
    const asked = serving({ "/snapshot.json": json(served(body)), "/local.json": lost, "/star": json({ ok: true }) });
    const host = await show(<App />);
    await settle();
    const star = host.querySelector("[data-issue='other:203'] [data-star='203']");
    expect(star?.getAttribute("aria-pressed")).toBe("false");
    await act(async () => star?.dispatchEvent(new MouseEvent("click", { bubbles: true })));
    await settle();
    const now = host.querySelector("[data-issue='other:203'] [data-star='203']");
    expect(now?.getAttribute("aria-pressed")).toBe("true");
    expect(now?.querySelector("svg")?.getAttribute("fill")).toBe("currentColor");
    expect(JSON.parse(asked.find((a) => a.path === "/star")?.body ?? "{}")).toEqual({ number: 203, is_starred: true, project: "other" });
    expect(opened).toEqual([]);
    expect(document.querySelector("[data-panel]")).toBeNull();
  });

  test("Enter and Space click it too", async () => {
    const { host, asked } = await github(alone(waitingOf(100)), { "/star": json({ ok: true }) });
    const star = () => host.querySelector("[data-issue='owner:103'] [data-star='103']");
    await act(async () => star()?.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })));
    await settle();
    await act(async () => star()?.dispatchEvent(new KeyboardEvent("keydown", { key: " ", bubbles: true })));
    await settle();
    expect(asked.filter((a) => a.path === "/star")).toHaveLength(2);
  });
});

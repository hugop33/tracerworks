/**
 * FACTORY ON SCREEN (spec tracerworks-dev#130, ticket #132): the app drawn
 * from a snapshot `serve` hands it, as the operator sees it — the top, the
 * banner, the machine line, the five columns, the panels each opens, the
 * star. The page's proofs (`dashboard.test.mjs`), each found again here or
 * in the pure tests beside (`kanban.test.ts`, `live.test.ts`,
 * `source.test.ts`, `gauges.test.ts`).
 */
import { act } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import App from "@/App";
import { HUES } from "@/live/projects";
import SHELL from "@/shell/Shell.tsx?raw";
import type { SnapshotBody } from "@/live/types";
import { settle, show } from "@/test/render";
import { json, lost, refused, served, serving } from "@/test/serve";

import { BOARD_T, calmControl, chantier, queued, twoProjects } from "./testing";

beforeEach(() => window.history.replaceState(null, "", "/app/#/factory"));
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

/** The app on Factory, `serve` answering the snapshot given (and `local.json` never). */
async function factory(body: SnapshotBody, routes: Record<string, () => Response | Promise<Response>> = {}) {
  const asked = serving({ "/snapshot.json": json(served(body)), "/local.json": lost, ...routes });
  const host = await show(<App />);
  await settle();
  return { host, asked };
}

const one = (p: Parameters<typeof twoProjects>[0], machine: SnapshotBody["machine"] = {}): SnapshotBody => {
  const two = twoProjects(p, {}, machine);
  return { ...two, projects: two.projects?.slice(0, 1) };
};

const text = (el: Element | null | undefined) => el?.textContent?.replace(/\s+/g, " ").trim();
/** A column's heading as read: its name, then its count. */
const heading = (h: Element) => [...h.children].map((c) => text(c)).join(" ");
const all = (host: HTMLElement, sel: string) => [...host.querySelectorAll<HTMLElement>(sel)];
const click = async (el: Element | null | undefined) => {
  if (!el) throw new Error("nothing to click");
  await act(async () => el.dispatchEvent(new MouseEvent("click", { bubbles: true, button: 0 })));
  await settle();
};
const panel = () => document.querySelector<HTMLElement>("[data-panel]");

describe("the top of every screen (E1–E8)", () => {
  test("the brand is « tracerworks » after its plane taking off; the four tabs named, then the status word; Factory the screen at /", async () => {
    window.history.replaceState(null, "", "/app/#/");
    const { host } = await factory(one({ workers: [chantier(12)] }));
    const brand = host.querySelector("header [data-brand]");
    expect(text(brand)).toBe("tracerworks"); // the diamond is an icon, never a glyph (#147)
    expect(text(host.querySelector("header [data-factory-status]"))).toBe("nothing to do"); // the status, right of the tabs
    // Material Symbols' flight_takeoff, filled, before the name (#161)
    const icon = brand?.querySelector("svg[data-mark='brand'][data-icon='flight-takeoff']");
    expect(icon?.getAttribute("fill")).toBe("currentColor");
    expect(icon?.getAttribute("viewBox")).toBe("0 -960 960 960");
    expect(icon?.classList.contains("size-4")).toBe(true); // 16 px
    expect(icon?.classList.contains("text-term-blue")).toBe(true);
    expect(brand?.firstElementChild).toBe(icon);
    expect(all(host, "header nav a").map((a) => [text(a), a.getAttribute("href")])).toEqual([
      ["Factory", "#/factory"],
      ["Measures", "#/measures"],
      ["GitHub", "#/github"],
      ["Settings", "#/settings"],
    ]);
    expect(window.location.hash).toBe("#/factory");
    expect(host.querySelector("[data-page='factory']")).not.toBeNull();
  });

  test("the live line: GitHub's age on the server's clock; nothing to click to refresh", async () => {
    const { host } = await factory(one({ workers: [chantier(12)] }));
    expect(text(host.querySelector("[data-live]"))).toBe("GitHub read < 1 min ago");
    expect(all(host, "button").some((b) => /refresh|update/i.test(b.textContent ?? ""))).toBe(false);
  });

  test("a frozen snapshot is red past three cycles; GitHub unreadable and a rebuild failed are said", async () => {
    const body = { ...one({ github: { issues: "unreadable" } }), served_at: BOARD_T + 200, build_error: "gh: 502" };
    const { host } = await factory(body as SnapshotBody);
    const line = host.querySelector("[data-live]");
    expect(text(line)).toContain("3 min");
    expect(line?.querySelector(".text-term-red")).not.toBeNull();
    expect(text(line)).toContain("last rebuild failed");
    expect(text(line)).toContain("GitHub unreadable");
  });

  test("the snapshot unreadable at the opening is said, the screen empty", async () => {
    const { host } = await factory(one({}), { "/snapshot.json": refused(503, "snapshot unavailable") });
    expect(text(host.querySelector("[data-live]"))).toContain("503 snapshot unavailable");
    expect(host.querySelector("[data-board]")).toBeNull();
  });

  test("the last snapshot kept in this browser is shown at once, « data from … ago », until the fresh one", async () => {
    localStorage.setItem("tracerworks.dashboard.snapshot", JSON.stringify({ ...served(one({ workers: [chantier(12)] })), received_at: BOARD_T + 5 }));
    const { host } = await factory(one({ workers: [chantier(12)] }), { "/snapshot.json": lost });
    expect(text(host.querySelector("[data-live]"))).toMatch(/^data from .* ago$/);
    expect(host.querySelector("[data-card='owner:12']")).not.toBeNull();
  });

  test("a paused queue is said at the top of every screen, with the way to the settings (E6)", async () => {
    const { host } = await factory(one({}, { queue_paused: true }));
    expect(text(host.querySelector("[data-paused]"))).toContain("Queue paused");
    await click(host.querySelector("[data-paused] a"));
    expect(window.location.hash).toBe("#/settings");
    expect(host.querySelector("[data-paused]")).not.toBeNull();
  });

  test("the gauges: a name and a bar each; on a phone, the short value under it (E8, E11)", async () => {
    const vps = { memory_available_mb: 7.8 * 1024, memory_total_mb: 11.4 * 1024, cpu_percent: 12, disk_available_kb: 60 * 1024 ** 2, disk_total_kb: 100 * 1024 ** 2 };
    const { host } = await factory(one({}, { vps }));
    const names = all(host, "[data-gauge]").map((g) => g.dataset.gauge);
    expect(names.slice(0, 3)).toEqual(["ram", "cpu", "disk"]);
    expect(text(host.querySelector("[data-gauge='ram'] .sm\\:hidden"))).toBe("3.6/11.4 GB");
  });
});

describe("the banner and the machine line (F1, F2)", () => {
  test("calm: no banner at all, a green box « nothing to do » by the brand says it (#147)", async () => {
    const { host } = await factory(one({ workers: [chantier(12)] }));
    expect(host.querySelector("[data-banner]")).toBeNull();
    expect(text(host)).not.toContain("Nothing for you to do");
    const dot = host.querySelector("header [data-factory-dot]");
    expect(dot?.getAttribute("data-factory-dot")).toBe("calm");
    expect(dot?.getAttribute("aria-label")).toBe("nothing to do");
    expect(text(dot)).toBe("nothing to do");
  });

  test("Factory has no page header: why the pass would start nothing under QUEUE, the chantiers in flight under IN DEVELOPMENT (#147)", async () => {
    const { host } = await factory(one({ workers: [chantier(12)], queue: [queued(40)], relauncher: { next_at: BOARD_T + 125, refusal: "no new worker: 2/2 sessions busy" } }));
    expect(host.querySelector("[data-page='factory'] [data-slot='page-header']")).toBeNull();
    expect(text(host.querySelector("[data-column='queue'] header [data-refusal]"))).toBe("no new worker: 2/2 sessions busy");
    // the refusal in yellow says why: the grey line keeps the column's sentence, said once (03/12)
    const sentence = host.querySelector("[data-column='queue'] header [data-refusal]")?.closest("header")?.querySelector("h2 + p");
    expect(text(sentence)).toBe("start-next's order");
    expect(sentence?.className).toContain("truncate"); // one line: the head never grows
    expect(host.querySelector("[data-next-start]")).toBeNull(); // the next start's hour is gone (03/12)
    expect(text(host.querySelector("[data-column='dev'] header [data-in-flight]"))).toMatch(/in flight/);
  });

  test("a question and a red: « Needs you · 2 », each line opening its chantier's panel", async () => {
    const { host } = await factory(
      one({
        workers: [
          chantier(12, { state: "asking", asking: "which port?" }),
          chantier(24, { phase: "light_check", pull_request: { number: 80, ci: "failure" } }),
        ],
        control: calmControl({ pull_requests: [{ number: 80, title: "PR 80", url: "u80", spec: 24, ci: "failure", reds: 1 }] }),
      }),
    );
    const banner = host.querySelector("[data-banner='needs']");
    expect(text(banner)).toContain("Needs you · 2");
    expect(host.querySelector("[data-factory-dot]")?.getAttribute("data-factory-dot")).toBe("needs");
    const lines = all(host, "[data-need]");
    expect(lines).toHaveLength(2);
    await click(lines[0]?.querySelector("button"));
    expect(panel()?.dataset.panel).toBe("work");
  });

  test("each runner once; jobs waiting open their full list; a run opens its panel", async () => {
    const run = { url: "r1", workflow: "CI", title: "a run", conclusion: "success", pr: 80, duration: 120, finished_at: BOARD_T - 60, runners: ["vps-1"] };
    const job = { job: "tests", pr: 80, since: BOARD_T - 30, url: "j1" };
    const { host } = await factory(one({ control: calmControl({ waiting_jobs: [job], recent_runs: [run] }) }));
    expect(all(host, "[data-runner]").map((r) => text(r))).toEqual(["vps-1 free"]);
    await click(host.querySelector("[data-jobs-waiting]"));
    expect(panel()?.dataset.panel).toBe("list");
    expect(text(panel()?.querySelector("li"))).toContain("tests");
    await click(panel()?.querySelector("li button"));
    expect(panel()?.dataset.panel).toBe("job");
    const mark = host.querySelector<HTMLElement>("[data-runs] button");
    expect(mark?.hasAttribute("data-open")).toBe(false);
    await click(mark);
    expect(panel()?.dataset.panel).toBe("run");
    expect(host.querySelector("[data-runs] button")?.hasAttribute("data-open")).toBe(true); // framed while its panel is open (03/12)
    expect(text(panel())).toContain("2 min");
  });
});

describe("the five columns (F3–F14)", () => {
  test("each column its name, its count, its line; a chantier at work in development, its tickets", async () => {
    const tickets = [
      { number: 31, title: "one", status: "done" as const },
      { number: 32, title: "two", status: "current" as const },
      { number: 33, title: "three", status: "todo" as const },
    ];
    const { host } = await factory(one({ workers: [chantier(12, { tickets, done: 1, total: 3 })], queue: [queued(40)] }));
    expect(all(host, "[data-column] h2").map(heading)).toEqual(["QUEUE 1", "IN DEVELOPMENT 1", "LIGHT CHECK 0", "MERGE QUEUE 0", "DELIVERED · 48 H 0"]);
    const card = host.querySelector("[data-column='dev'] [data-card='owner:12']");
    expect(all(card as HTMLElement, "[data-ticket]").map((t) => t.dataset.status)).toEqual(["done", "current", "todo"]);
    expect(text(card)).toContain("1/3");
  });

  test("The operator's three retouches (03/12): no count in Queue, the PR said once, a group as a section", async () => {
    const tickets = [{ number: 41, title: "one", status: "todo" as const }];
    const parked = chantier(14, { state: "parked", phase: "parked", phase_text: "parked (PR #90 red, not resumed yet)", pull_request: { number: 90, ci: "failure" } });
    const pr = { number: 90, title: "its PR", url: "u", spec: 14, ci: "failure" as const };
    const { host } = await factory(one({ workers: [chantier(12, { tickets: [{ number: 31, title: "a", status: "current" as const }], done: 0, total: 1 }), parked], queue: [queued(40, { tickets })], control: calmControl({ pull_requests: [pr] }) }));
    expect(host.querySelector("[data-card='owner:40'] [data-ticket-count]")).toBeNull(); // nothing done yet in Queue: no « 0/1 »
    expect(text(host.querySelector("[data-card='owner:12'] [data-ticket-count]"))).toBe("0/1"); // in development it says the progress
    const line = text(host.querySelector("[data-card='owner:14'] [data-state-line]"));
    expect(line).toBe("parked (not resumed yet)"); // its PR line under it says « PR #90 »
    expect(text(host.querySelector("[data-card='owner:14']"))).toContain("PR #90");
    expect(host.querySelector("[data-column='dev'] [data-group-label]")?.className).toContain("uppercase");
  });

  test("a card opens its chantier's panel: its column's section first, framed; a ticket opens its own, then its spec's", async () => {
    const tickets = [{ number: 32, title: "two", status: "current" as const, excerpt: "the ticket's body" }];
    const { host } = await factory(one({ workers: [chantier(12, { tickets })] }));
    await click(host.querySelector("[data-card='owner:12']"));
    expect(panel()?.dataset.panel).toBe("work");
    expect(all(panel() as HTMLElement, "[data-section]").map((s) => s.dataset.section)).toEqual(["work", "tickets", "ci", "mq", "story", "spec"]);
    expect(panel()?.querySelector("[data-focus]")?.getAttribute("data-section")).toBe("work");
    await click(panel()?.querySelector("[data-ticket='32']"));
    expect(panel()?.dataset.panel).toBe("ticket");
    expect(text(panel())).toContain("the ticket's body");
    await click(panel()?.querySelector("dd button"));
    expect(panel()?.dataset.panel).toBe("spec");
  });

  test("Escape closes the panel", async () => {
    const { host } = await factory(one({ workers: [chantier(12)] }));
    await click(host.querySelector("[data-card='owner:12']"));
    expect(panel()).not.toBeNull();
    await act(async () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })));
    await settle();
    expect(panel()).toBeNull();
  });

  test("a chain's padlock links its parent on GitHub and never opens the card (F7)", async () => {
    const { host } = await factory(one({ workers: [chantier(12, { chain: { parent: 9 } })] }));
    const lock = host.querySelector<HTMLAnchorElement>("[data-card='owner:12'] [data-chain='9']");
    expect(lock?.href).toBe("https://github.com/owner/repo/issues/9");
    lock?.addEventListener("click", (e) => e.preventDefault());
    await click(lock);
    expect(panel()).toBeNull();
  });

  test("Light check: a chantier in CI and a PR without a worker; its CI one dot a job (F10, F11)", async () => {
    const jobs = [
      { name: "lint", state: "success" },
      { name: "tests", state: "running" },
    ];
    const { host } = await factory(
      one({
        workers: [chantier(12, { phase: "light_check", pull_request: { number: 80, ci: "running" } })],
        control: calmControl({
          pull_requests: [
            { number: 80, title: "PR 80", url: "u80", spec: 12, ci: "running", ci_jobs: jobs },
            { number: 81, title: "a PR alone", url: "u81", ci: "success", ci_jobs: [{ name: "lint", state: "success" }] },
          ],
        }),
      }),
    );
    const check = host.querySelector("[data-column='check']") as HTMLElement;
    expect(all(check, "[data-card]").map((c) => c.dataset.card)).toEqual(["owner:12", "owner:pr81"]);
    expect(check.querySelector("[data-card='owner:12'] [data-ci]")?.getAttribute("data-ci")).toBe("1/2");
    await click(check.querySelector("[data-card='owner:pr81']"));
    expect(panel()?.dataset.panel).toBe("pr");
  });

  test("the merge queue: the PR in test, next in order, the last out (F12)", async () => {
    const { host } = await factory(
      one({
        control: calmControl({
          pull_requests: [
            { number: 80, title: "PR 80", url: "u80", ci: "running" },
            { number: 81, title: "PR 81", url: "u81", ci: "success" },
          ],
        }),
        merge_queue: { testing: { pull: 80, started_at: BOARD_T - 60 }, waiting: [{ pull: 81 }], last_out: { pull: 79, outcome: "merged", left_at: BOARD_T - 600 } },
      }),
    );
    const mq = host.querySelector("[data-column='mq']") as HTMLElement;
    expect(heading(mq.querySelector("h2") as Element)).toBe("MERGE QUEUE 2");
    expect(all(mq, "[data-card]").map((c) => c.dataset.card)).toEqual(["owner:pr80", "owner:pr81"]);
    expect(mq.querySelector<HTMLElement>("[data-card='owner:pr80']")?.dataset.tone).toBe("test"); // framed in our blue, thin
    expect(text(mq.querySelector("[data-last-out]"))).toContain("#79");
  });

  test("Delivered: the head deployment, not in prod yet, then in prod; a delivered PR's figures read when its panel opens (F13, X10)", async () => {
    const delivered = [
      { kind: "deploy", number: 0, title: "deploy", url: "d0", at: BOARD_T - 300, install: true },
      { kind: "pr", number: 80, title: "the PR delivered", url: "u80", at: BOARD_T - 600, prod: { state: "prod" } },
      { kind: "pr", number: 81, title: "waits for prod", url: "u81", at: BOARD_T - 100, prod: { state: "not_yet" } },
    ];
    const figures = { pull: { number: 80, tokens: null, times: {}, ci: { runs: 2, first_green: false }, size: { changed_files: 3, additions: 10, deletions: 2 } } };
    const { host, asked } = await factory(one({ delivered }), { "/delivered.json": json(figures) });
    const col = host.querySelector("[data-column='livre']") as HTMLElement;
    expect(text(col.querySelector("[data-lasts]"))).toContain("installed");
    expect(col.querySelector("[data-lasts] [data-mark='deploy']")).not.toBeNull();
    expect(all(col, "[data-delivered]").map((d) => d.dataset.delivered)).toEqual(["owner:81", "owner:80"]);
    await click(col.querySelector("[data-delivered='owner:80']"));
    expect(asked.map((a) => a.path)).toContain("/delivered.json?pr=80&project=owner"); // read in the project it was opened in (P4)
    expect(text(panel())).toContain("+10");
    expect(text(panel())).toContain("unknown");
  });

  test("the queue: the cards in start-next's order, a priority first (F4)", async () => {
    const { host } = await factory(one({ queue: [queued(40), queued(41, { prioritized: true })], relauncher: { next_at: BOARD_T + 125 } }));
    expect(all(host, "[data-column='queue'] [data-card]").map((c) => c.dataset.card)).toEqual(["owner:41", "owner:40"]); // a priority first, as start-next takes it
    expect(text(host.querySelector("[data-card='owner:41']"))).toContain("priority");
  });

  test("the star flips at once, asks `POST /star` with its action header, and never opens the card (W5)", async () => {
    const { host, asked } = await factory(one({ queue: [queued(40)] }), { "/star": json({ ok: true }) });
    const star = host.querySelector<HTMLButtonElement>("[data-star='40']");
    expect(star?.getAttribute("aria-pressed")).toBe("false");
    await click(star);
    expect(host.querySelector("[data-star='40']")?.getAttribute("aria-pressed")).toBe("true");
    const post = asked.find((a) => a.path === "/star");
    expect(post?.method).toBe("POST");
    expect(new Headers(post?.headers).get("X-Agentctl-Action")).toBe("star"); // as sent: the export renames the lower-case name only
    expect(JSON.parse(post?.body ?? "{}")).toMatchObject({ number: 40, is_starred: true });
    expect(panel()).toBeNull();
  });
});

describe("a machine of several projects (P1, P2, F14)", () => {
  const two = () =>
    twoProjects({ workers: [chantier(12)], queue: [queued(40)] }, { workers: [chantier(24)], queue: null, control: calmControl({ runners: [{ name: "vps-1", status: "online", busy: false }] }) });

  test("one board: each card its project's pill; a runner two projects list said once; a column one could not read said under its pill", async () => {
    const { host } = await factory(two());
    expect(all(host, "[data-column='dev'] [data-card]").map((c) => c.dataset.card)).toEqual(["owner:12", "other:24"]);
    expect(host.querySelector("[data-card='owner:12'] [data-pill='owner']")).not.toBeNull();
    expect(all(host, "[data-runner]")).toHaveLength(1);
    expect(host.querySelector("[data-column='queue'] [data-unread='other']")).not.toBeNull();
    expect(host.querySelector("[data-card='owner:40']")).not.toBeNull();
  });

  test("the filter shows one project, kept in this browser; a filter no project bears is « all »", async () => {
    const { host } = await factory(two());
    await click(host.querySelector("[data-only='other']"));
    expect(localStorage.getItem("tracerworks.dashboard.project")).toBe("other");
    expect(all(host, "[data-column='dev'] [data-card]").map((c) => c.dataset.card)).toEqual(["other:24"]);
    localStorage.setItem("tracerworks.dashboard.project", "gone");
    const again = await show(<App />);
    await settle();
    expect(all(again, "[data-column='dev'] [data-card]")).toHaveLength(2);
  });

  test("the tabs and the project filter are cases of one size; the one chosen filled as the open tab (#158)", async () => {
    const { host } = await factory(two());
    const tab = host.querySelector<HTMLElement>("header nav a[aria-current='page']");
    const item = host.querySelector<HTMLElement>("header [data-only='']");
    expect(item?.dataset.state).toBe("on");
    const classes = (el: HTMLElement | null) => (el?.className ?? "").split(/\s+/);
    // the size of a case: its height, its margins, its border, its radius, its type
    const size = (el: HTMLElement | null) => classes(el).filter((c) => /^(h-|px-|py-|rounded|border$|text-\[|leading-|font-)/.test(c)).sort();
    expect(size(tab)).toContain("px-[10px]");
    expect(size(tab)).toContain("rounded-[5px]");
    expect(size(item)).toEqual(size(tab));
    // the open tab's fill, the chosen item's when on
    for (const c of ["border-strong", "bg-term-tk", "text-foreground"]) {
      expect(classes(tab)).toContain(c);
      expect(classes(item)).toContain(`data-[state=on]:${c}`);
      expect(classes(item)).toContain(`aria-checked:${c}`);
    }
    // each written whole in the source, where Tailwind finds it: a class built by a template has no CSS
    for (const c of ["border-strong", "bg-term-tk", "text-foreground"]) {
      expect(SHELL).toContain(`data-[state=on]:${c}`);
      expect(SHELL).toContain(`aria-checked:${c}`);
    }
    // nothing of the kit's own fill left on the chosen item
    expect(classes(item).filter((c) => /bg-accent|bg-muted/.test(c))).toEqual([]);
  });

  test("a project's colour and trigram chosen in its settings: its pills and its place in the filter (spec #157)", async () => {
    const body = twoProjects({ workers: [chantier(12)], look: { color: "brick", short: "ow" } }, { workers: [chantier(24)] });
    const { host } = await factory(body);
    // the colour as the browser reads it back
    const css = (hue: string) => Object.assign(document.createElement("span").style, { color: hue }).color;
    const pill = host.querySelector<HTMLElement>("[data-card='owner:12'] [data-pill='owner']");
    expect(text(pill)).toBe("ow");
    expect(pill?.title).toBe("owner"); // its slug in its title
    expect(pill?.style.color).toBe(css(HUES[7]));
    const other = host.querySelector<HTMLElement>("[data-card='other:24'] [data-pill='other']");
    expect(text(other)).toBe("other"); // nothing chosen: its slug, its rank's pastel
    expect(other?.style.color).toBe(css(HUES[1]));
    const item = host.querySelector<HTMLElement>("header [data-only='owner']");
    expect(text(item)).toBe("ow");
    expect(item?.querySelector<HTMLElement>("[title='owner']")).not.toBeNull();
    const dot = item?.querySelector<HTMLElement>("span[aria-hidden]");
    expect(dot?.style.background).toBe(Object.assign(document.createElement("span").style, { background: HUES[7] }).background);
  });

  test("a project alone wears no pill", async () => {
    const { host } = await factory(one({ workers: [chantier(12)] }));
    expect(host.querySelector("[data-pill]")).toBeNull();
  });
});

describe("the local reading (D2)", () => {
  test("every 5 s the local reading is laid over the snapshot: a worker more appears", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const body = one({ workers: [chantier(12)] });
    const local = { over: BOARD_T - 1, read_at: BOARD_T + 6, projects: [{ slug: "owner", workers: [chantier(12), chantier(13)] }] };
    const { host, asked } = await factory(body, { "/local.json": json(local) });
    expect(all(host, "[data-column='dev'] [data-card]")).toHaveLength(1);
    await act(async () => vi.advanceTimersByTime(5000));
    await settle();
    expect(asked.map((a) => a.path)).toContain("/local.json");
    expect(all(host, "[data-column='dev'] [data-card]").map((c) => c.dataset.card)).toEqual(["owner:12", "owner:13"]);
  });
});

describe("a chantier just launched (spec tracerworks-dev#165)", () => {
  const unread = { title: null, tickets: null } as const;

  test("not read yet: a skeleton, then its title and tickets in a card that keeps its room; never « unknown »", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const body = one({ workers: [chantier(12, { ...unread, spec_read: "pending" })] });
    const read = chantier(12, { spec_read: "read", tickets: [{ number: 41, title: "one", status: "current" }], current_ticket: { number: 41, title: "one", declared: true } });
    const local = { over: BOARD_T - 1, read_at: BOARD_T + 6, projects: [{ slug: "owner", workers: [read] }] };
    const { host } = await factory(body, { "/local.json": json(local) });
    const card = () => host.querySelector("[data-card='owner:12']");
    expect(all(host, "[data-card='owner:12'] [data-skeleton]").map((s) => s.dataset.skeleton)).toEqual(["title", "ticket", "tickets"]);
    expect(text(card())).not.toMatch(/unknown|unreadable/i);
    await click(card());
    expect(text(panel())).not.toMatch(/title unknown|tickets unknown|unreadable/i);
    await act(async () => vi.advanceTimersByTime(5000));
    await settle();
    expect(card()?.querySelector("[data-skeleton]")).toBeNull();
    expect(text(card())).toContain("chantier 12");
    expect(card()?.querySelector("[data-ticket='41']")).not.toBeNull();
    // the same room as the skeletons': two lines, two lines, a row of tickets
    expect([...(card()?.querySelectorAll("[class*='min-h-']") ?? [])].map((e) => /min-h-\[[^\]]+\]/.exec(e.className)?.[0])).toEqual(["min-h-[2.8em]", "min-h-[2.9em]", "min-h-[30px]"]);
  });

  test("GitHub did not answer: said, no skeleton", async () => {
    const { host } = await factory(one({ workers: [chantier(12, { ...unread, spec_read: "failed" })] }));
    const card = host.querySelector("[data-card='owner:12']");
    expect(card?.querySelector("[data-skeleton]")).toBeNull();
    expect(text(card)).toContain("(GitHub unreadable)");
    expect(text(card)).toContain("tickets unknown (GitHub unreadable)");
  });
});

describe("the stream (spec tracerworks-dev#130)", () => {
  test("a worker's change pushed on /events is on the screen at once — its question in the banner, then gone", async () => {
    const opened: { url: string; send: (type: string, data: unknown) => void }[] = [];
    class Stream {
      readyState = 1;
      onopen: ((e: Event) => void) | null = null;
      onerror: ((e: Event) => void) | null = null;
      private readonly heard = new Map<string, ((e: MessageEvent) => void)[]>();
      constructor(url: string) {
        opened.push({ url, send: (type, data) => (this.heard.get(type) ?? []).forEach((l) => l(new MessageEvent(type, { data: JSON.stringify(data) }))) });
      }
      addEventListener(type: string, l: (e: MessageEvent) => void) {
        this.heard.set(type, [...(this.heard.get(type) ?? []), l]);
      }
      close() {}
    }
    vi.stubGlobal("EventSource", Stream);
    const { host, asked } = await factory(one({ workers: [chantier(12)] }));
    expect(opened.map((o) => new URL(o.url, location.href).pathname)).toEqual(["/events"]);
    expect(host.querySelector("[data-banner]")).toBeNull();
    const local = (w: Parameters<typeof chantier>[1]) => ({ over: BOARD_T - 1, read_at: BOARD_T + 6, projects: [{ slug: "owner", workers: [chantier(12, w)] }] });
    await act(async () => opened[0]?.send("local", local({ state: "asking", asking: "Bash: rm x" })));
    expect(text(host.querySelector("[data-banner]"))).toContain("Needs you · 1");
    expect(text(host.querySelector("[data-banner]"))).toContain("Bash: rm x");
    await act(async () => opened[0]?.send("local", local({ state: "active" })));
    expect(host.querySelector("[data-banner]")).toBeNull();
    expect(asked.map((a) => a.path)).not.toContain("/local.json"); // the stream says it: never asked
  });
});

describe("a panel follows the snapshot (X12)", () => {
  test("a PR's panel reads its CI again from each snapshot; merged (gone from the list), it stays as last seen", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const pr = (ci: "running" | "success") => ({ number: 81, title: "a PR alone", url: "u81", ci });
    let body = one({ control: calmControl({ pull_requests: [pr("running")] }) });
    serving({ "/snapshot.json": () => json(served(body))(), "/local.json": lost });
    const host = await show(<App />);
    await settle();
    await click(host.querySelector("[data-card='owner:pr81']"));
    expect(text(panel())).toContain("CI running");
    body = { ...one({ control: calmControl({ pull_requests: [pr("success")] }) }), built_at: BOARD_T + 60, served_at: BOARD_T + 65 } as SnapshotBody;
    await act(async () => vi.advanceTimersByTime(70_000));
    await settle();
    expect(text(panel())).toContain("CI green");
    body = { ...one({}), built_at: BOARD_T + 120, served_at: BOARD_T + 125 } as SnapshotBody;
    await act(async () => vi.advanceTimersByTime(70_000));
    await settle();
    expect(text(panel())).toContain("CI green");
    expect(text(panel())).toContain("#81");
  });
});

describe("a run's detail (03/12: « de quelle spec, de quelle PR on parle »)", () => {
  test("the mouse over a run says at once its spec, its PR, its result, as a gauge's detail", async () => {
    const run = { url: "r1", workflow: "CI", title: "a commit", conclusion: "failure", pr: 80, duration: 120, finished_at: BOARD_T - 60, runners: ["vps-1"] };
    const { host } = await factory(one({ workers: [chantier(12, { pull_request: { number: 80, ci: "failure" } })], control: calmControl({ recent_runs: [run] }) }));
    const mark = host.querySelector("[data-run='r1']") as HTMLElement;
    expect(document.querySelector("[data-run-detail='r1']")).toBeNull();
    await act(async () => mark.dispatchEvent(new PointerEvent("pointerover", { bubbles: true, pointerType: "mouse" })));
    await settle();
    const detail = document.querySelector("[data-run-detail='r1']");
    expect(text(detail)).toContain("#12 chantier 12"); // its spec, by its PR
    expect(text(detail)).toContain("PR #80");
    expect(text(detail)).toContain("failure");
  });
});

describe("a gauge's detail (E9, E10)", () => {
  test("a touch opens it; it closes by itself 4 s later", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const vps = { memory_available_mb: 7.8 * 1024, memory_total_mb: 11.4 * 1024 };
    const { host } = await factory(one({}, { vps }));
    const ram = host.querySelector("[data-gauge='ram']") as HTMLElement;
    await act(async () => ram.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, pointerType: "touch" })));
    await settle();
    expect(document.querySelector("[data-gauge-detail='ram']")).not.toBeNull();
    await act(async () => vi.advanceTimersByTime(4100));
    await settle();
    expect(document.querySelector("[data-gauge-detail='ram']")).toBeNull();
  });
});

describe("no emoji nor glyph on the screen (spec tracerworks-dev#147)", () => {
  const GLYPHS = /[⭐☆★✓✔✗✘●○◌◎◐◇◆■□▲△▼⚑⚠⊘⇪↗]|\p{Extended_Pictographic}/u;
  const tickets = [
    { number: 41, title: "one", status: "done" },
    { number: 42, title: "two", status: "current" },
    { number: 43, title: "three", status: "todo" },
  ] as const;

  test("a board of every mark — tickets, a question, a red, a priority, a star, Delivered — and a chantier's panel: icons only", async () => {
    const { host } = await factory(
      one({
        workers: [
          chantier(12, { tickets: [...tickets], done: 1, total: 3, alert: "disk full" }),
          chantier(24, { state: "asking", asking: "which port?", phase: "light_check", pull_request: { number: 80, ci: "failure" } }),
        ],
        queue: [queued(40, { prioritized: true, is_starred: true, tickets: [...tickets] })],
        control: calmControl({
          pull_requests: [{ number: 80, title: "PR 80", url: "u80", spec: 24, ci: "failure", reds: 1, ci_jobs: [{ name: "a", state: "running" }, { name: "b", state: "failure" }, { name: "c", state: "success" }] }],
        }),
        delivered: [
          { kind: "deploy", number: 0, title: "deploy", url: "d0", at: BOARD_T - 300, install: true },
          { kind: "pr", number: 81, title: "in prod", url: "u81", at: BOARD_T - 600, prod: { state: "prod" } },
          { kind: "pr", number: 82, title: "not yet", url: "u82", at: BOARD_T - 100, prod: { state: "not_yet" } },
        ],
      }),
    );
    expect(host.querySelectorAll("svg[data-mark]").length).toBeGreaterThan(8);
    expect(text(host)).not.toMatch(GLYPHS);
    await click(host.querySelector("[data-card='owner:12']"));
    expect(text(panel())).not.toMatch(GLYPHS);
    await click(host.querySelector("[data-card='owner:24']"));
    expect(text(panel())).not.toMatch(GLYPHS);
  });

  test("the star is lucide's: empty and grey, or filled and yellow", async () => {
    const { host } = await factory(one({ queue: [queued(40), queued(41, { is_starred: true })] }));
    const off = host.querySelector("[data-star='40']");
    const on = host.querySelector("[data-star='41']");
    expect(off?.className).toContain("text-term-grey");
    expect(off?.querySelector("svg")?.getAttribute("fill")).toBe("none");
    expect(on?.className).toContain("text-term-yellow");
    expect(on?.querySelector("svg")?.getAttribute("fill")).toBe("currentColor");
  });
});

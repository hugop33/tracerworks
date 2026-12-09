/**
 * MEASURES ON SCREEN (spec tracerworks-dev#130, ticket #132, M1–M11 of the
 * inventory on #131): the span, the project asked, the tiles, the sections,
 * the quotas' sentences, the tables kept from Quality, what failed — the
 * app drawn from `measures.json` as `serve` answers it (the repository's
 * fixture). And its still grid (spec tracerworks-dev#147, ticket #150): what
 * jsdom can see of it — every card on the tracks of its row, the same cards
 * in the same places whatever a project holds; the heights themselves are
 * the browser's (`tests/web/test_measures_browser.py`). And Supabase's chart
 * format (03/12: « trop allongés », « un beau rectangle »): eleven charts (04/12),
 * eight tiles, every chart in one grid, two a row, the quotas' too; one plot
 * shape; a quota headed by its figures, a chart by its sentence and, where
 * natural, its figure over the span.
 */
import { act } from "react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import fixture from "../../../tests/fixtures/tracerworks/dashboard/measures.json";

import App from "@/App";
import { BOARD_T, twoProjects } from "@/factory/testing";
import type { SnapshotBody } from "@/live/types";
import { settle, show } from "@/test/render";
import { json, lost, refused, type Route, served, serving } from "@/test/serve";

import { GRID, PLOT, TRACKS } from "./Measures";

beforeEach(() => window.history.replaceState(null, "", "/app/#/measures"));
afterEach(() => vi.unstubAllGlobals());

const alone = (): SnapshotBody => {
  const two = twoProjects({}, {});
  return { ...two, projects: two.projects?.slice(0, 1) };
};

async function measures(routes: Record<string, Route>, body: SnapshotBody = alone()) {
  const asked = serving({ "/snapshot.json": json(served(body)), "/local.json": lost, ...routes });
  const host = await show(<App />);
  await settle();
  return { host, asked };
}

const text = (el: Element | null | undefined) => el?.textContent?.replace(/\s+/g, " ").trim();
const measuresAsked = (asked: { path: string }[]) => asked.map((a) => a.path).filter((p) => p.startsWith("/measures.json"));

describe("the span and the project (M1, M2)", () => {
  test("30 days at first, of a project alone as before; another span asked at once", async () => {
    const { host, asked } = await measures({ "/measures.json": json(fixture) });
    expect(measuresAsked(asked)).toEqual(["/measures.json?days=30"]);
    expect(text(host.querySelector("[data-page='measures']"))).toContain("owner/repo · the last 30 days, from the history base");
    expect(host.querySelector<HTMLAnchorElement>("[data-page='measures'] a[data-repo]")?.href).toBe("https://github.com/owner/repo"); // the verdict on #131, question 9
    const seven = host.querySelector("[data-days='7']") as HTMLElement;
    await act(async () => {
      seven.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, button: 0, pointerType: "mouse" }));
      seven.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 0 }));
      seven.dispatchEvent(new MouseEvent("click", { bubbles: true, button: 0 }));
    });
    await settle();
    expect(measuresAsked(asked)).toEqual(["/measures.json?days=30", "/measures.json?days=7"]);
  });

  test("all projects: the first one's figures, asked at its address, and said", async () => {
    const { host, asked } = await measures({ "/measures.json": json(fixture) }, twoProjects({}, {}));
    expect(measuresAsked(asked)).toEqual(["/measures.json?days=30&project=owner"]);
    expect(text(host.querySelector("[data-page='measures']"))).toContain("the first project; pick one above");
  });
});

describe("what it says (M3–M9)", () => {
  test("the eight tiles, then a section a theme, its charts in order (03/12 and 04/12: eleven charts, eight tiles, two tables)", async () => {
    const { host } = await measures({ "/measures.json": json(fixture) });
    expect([...host.querySelectorAll<HTMLElement>("[data-tile]")].map((t) => t.dataset.tile)).toEqual([
      "Pull requests merged",
      "Deployments",
      "Red CI",
      "CI duration (median)",
      "Night suites",
      "Green at first try",
      "Cost per PR",
      "Lowest free memory",
    ]);
    expect(text(host.querySelector("[data-tile='Pull requests merged']"))).toMatch(/Pull requests merged.*\/day|no data/);
    const sections = [...host.querySelectorAll<HTMLElement>("[data-section]")];
    expect(sections.map((s) => [s.dataset.section, cards(s).map((c) => c.dataset.chart)])).toEqual([
      ["quotas", ["Claude quota · the week", "Actions minutes · the month"]],
      ["ci", ["CI runs per day", "CI duration per day"]],
      ["delivery", ["Merge queue", "Merged and deployed per day", "Merged per day, all projects", "Merged in all"]],
      ["workers", ["Time waiting, by cause", "Cost per PR"]],
      ["machine", ["Free memory, lowest of the day"]],
      ["quality", []],
    ]);
    expect(host.querySelectorAll("[data-section='quality'] table")).toHaveLength(2); // the flaky tests, the alerts
  });

  test("a chart says what it draws in sight, and its figure over the span where one is natural", async () => {
    const { host } = await measures({ "/measures.json": json(fixture) });
    const sentence = (title: string) => text(host.querySelector(`[data-chart='${title}'] [data-sentence]`));
    expect(sentence("Merged and deployed per day")).toBe("the pull requests merged and the deployments of the day, side by side");
    expect(sentence("Free memory, lowest of the day")).toContain("1.5 GB");
    const figure = (title: string) => {
      const f = host.querySelector(`[data-chart='${title}'] [data-figure]`);
      return f ? [text(f.querySelector("h3")), text(f.querySelector(":scope > span"))] : null;
    };
    const runs = ["runs_green", "runs_red", "runs_other"].flatMap((k) => (fixture.series as Record<string, (number | null)[]>)[k] ?? []).reduce<number>((a, v) => a + (v ?? 0), 0);
    expect(figure("CI runs per day")).toEqual(["runs", runs.toLocaleString("en-US")]);
    expect(figure("CI duration per day")).toEqual(["median", `${Math.round(fixture.period.ci_p50 * 10) / 10} min`]);
    // every project's merges: the span's sum, then the total since the first one — its last value, never a sum
    expect(figure("Merged per day, all projects")).toEqual(["in 30 d", fixture.series.merged_all.reduce((a, v) => a + v, 0).toLocaleString("en-US")]);
    expect(figure("Merged in all")).toEqual(["total", fixture.series.merged_total.at(-1)?.toLocaleString("en-US")]);
    expect(figure("Free memory, lowest of the day")?.[0]).toBe("lowest");
    expect(figure("Time waiting, by cause")?.[0]).toBe("total");
    // no figure forced where none is natural: a median of medians, two counts that do not add up
    for (const title of ["Merge queue", "Merged and deployed per day", "Cost per PR"]) expect(figure(title), title).toBeNull();
    // the waits without the permission, always 0 (03/12)
    expect([...host.querySelectorAll("[data-chart='Time waiting, by cause'] [data-part='legend'] li")].map((li) => text(li))).toEqual(["CI", "memory", "question"]);
  });

  test("a quota without a reading says so", async () => {
    const { host } = await measures({ "/measures.json": json({ ...fixture, quotas: { claude: null, actions: null } }) });
    const quotas = text(host.querySelector("[data-section='quotas']"));
    expect(quotas).toContain("unknown: no status line reading for the current week");
    expect(quotas).toContain("unknown: no billing reading this month");
  });

  test("a quota headed by its figures, as Supabase heads a chart: used now, the end at this pace; a week that will run out said in red, an Actions month over its plan in yellow", async () => {
    const end = BOARD_T;
    const start = end - 7 * 86400;
    const slope = { per_day: 12.6, days: 7, window_days: 7, half_life_days: null };
    const quotas = {
      claude: { start, end, seven_day: [[start + 3600, 50]], projected: 130, slope },
      actions: { start, end, points: [[start + 3600, 2000]], included: 3000, projected: 3570, slope },
    };
    const { host } = await measures({ "/measures.json": json({ ...fixture, now: start + 3600, quotas }) });
    const head = (title: string) => host.querySelector(`[data-chart='${title}'] [data-part='head']`);
    // its figures, each a label over its value (the kit's `ChartMetric`), then its alarm
    const figures = (title: string) => [...(head(title)?.children ?? [])].map((m) => (m.matches("[data-say]") ? text(m) : [text(m.querySelector("h3")), text(m.querySelector(":scope > span"))]));
    expect(figures("Claude quota · the week")).toEqual([["Claude quota · the week", "50%"], ["end of week", "≈ 130%"], "quota used up before the reset"]);
    expect(figures("Actions minutes · the month")).toEqual([["Actions minutes · the month", "2,000 min"], ["end of month", "≈ 3,570 min"], "over the plan"]);
    const says = [...host.querySelectorAll<HTMLElement>("[data-section='quotas'] [data-say]")];
    expect(says.map((s) => text(s))).toEqual(["quota used up before the reset", "over the plan"]);
    expect(has(says[0], "text-term-red")).toBe(true);
    expect(has(says[1], "text-term-yellow")).toBe(true);
    // the pace is the end's tooltip, as Supabase puts what a figure means behind its « ? »
    expect(head("Claude quota · the week")?.querySelectorAll("svg.cursor-help")).toHaveLength(2);
  });

  test("the flaky tests ranked: the test, its file, its failures, its last failure linked, why", async () => {
    const { host } = await measures({ "/measures.json": json(fixture) });
    const [first] = fixture.flaky;
    const row = host.querySelector(`[data-test="${first?.test}"]`);
    expect(text(row)).toContain("test_a_user_reads_their_list_its_history_and_its_refusals test_browser_widget_journey.py");
    expect(row?.querySelector("a")?.getAttribute("href")).toBe(first?.last_url);
    expect(text(row)).toContain("fails then passes on the same commit; fails on 2 PRs in 7 d without touching its module");
  });

  test("the alerts: the 12 latest, « and n older » opening them all in a side panel", async () => {
    const alert = (n: number) => ({ key: `k${n}`, text: `alert ${n}`, opened_at: BOARD_T - n * 3600, closed_at: n % 2 ? BOARD_T : null, sent: true, silenced: false });
    const { host } = await measures({ "/measures.json": json({ ...fixture, alerts: Array.from({ length: 15 }, (_, i) => alert(i)) }) });
    expect(host.querySelectorAll("[data-alerts] [data-alert]")).toHaveLength(12);
    const older = host.querySelector("[data-older]");
    expect(text(older)).toBe("and 3 older");
    await act(async () => older?.dispatchEvent(new MouseEvent("click", { bubbles: true })));
    await settle();
    expect(document.querySelectorAll("[data-panel='alerts'] [data-alert]")).toHaveLength(15);
  });
});

describe("what failed (M11)", () => {
  test("loading, then the figures; a read refused said", async () => {
    const { host } = await measures({ "/measures.json": refused(503, "measures unavailable") });
    expect(text(host.querySelector("[role='alert']"))).toBe("measures unreadable: 503 measures unavailable");
    const waiting = await measures({ "/measures.json": lost });
    expect(text(waiting.host.querySelector("[data-page='measures']"))).toContain("loading the measures…");
  });

  test("the server's own error said", async () => {
    const { host } = await measures({ "/measures.json": json({ ...fixture, error: "history base unreadable" }) });
    expect(text(host.querySelector("[role='alert']"))).toBe("measures unreadable: history base unreadable");
  });
});

/** A project that measured nothing yet: every day of the span without a value, no runner, no quota read, no hour, nothing kept. */
const nothing = {
  ...fixture,
  series: Object.fromEntries(Object.keys(fixture.series).map((k) => [k, fixture.days.map(() => null)])),
  runners: {},
  period: { ci_p50: null, ci_p90: null, first_green: null },
  quotas: { claude: null, actions: null },
  hours: { vps: [], memory_total_mb: null },
};

/** The chart cards, never the kit's inner container that carries a `data-chart` of its own (`chart-…`). */
const cards = (host: Element) => [...host.querySelectorAll<HTMLElement>("[data-chart]")].filter((c) => !c.dataset.chart?.startsWith("chart-"));
const classes = (el: Element | null | undefined) => new Set((el?.getAttribute("class") ?? "").split(/\s+/));
const has = (el: Element | null | undefined, wanted: string) => wanted.split(" ").every((c) => classes(el).has(c));
/** A card's plot: its chart, its hole or its loading state, the one height of every plot (`PLOT`). */
const plotOf = (card: Element) => [...(card.querySelector("[data-part='plot']")?.children ?? [])].find((c) => has(c, PLOT));

/**
 * What a screen of Measures is made of, whatever it holds: its sections in
 * order; its tiles; each card, its section, its parts and the room each
 * keeps — the plot's height, the lines kept for a sentence and a legend.
 */
function shape(host: Element) {
  const room = (part: Element) => {
    const kept = [...part.querySelectorAll("*")].flatMap((e) => [...classes(e)].filter((c) => PLOT.split(" ").includes(c) || /^min-h-\[/.test(c)));
    return `${(part as HTMLElement).dataset.part}:${[...new Set(kept)].sort().join(",")}`;
  };
  return {
    sections: [...host.querySelectorAll<HTMLElement>("[data-section]")].map((s) => s.dataset.section),
    tiles: [...host.querySelectorAll<HTMLElement>("[data-tile]")].map((t) => `${t.dataset.tile}:${[...t.querySelectorAll("p")].map((p) => [...classes(p)].filter((c) => c.startsWith("min-h-")).join()).join()}`),
    cards: cards(host).map((c) => [c.closest<HTMLElement>("[data-section]")?.dataset.section, c.dataset.chart, [...c.children].map(room)]),
  };
}

describe("a still grid (ticket #150)", () => {
  test("a chart card lies on three tracks of its row — its head, its plot, its legend; a tile on three — its label, its figure, its line under", async () => {
    const { host } = await measures({ "/measures.json": json(fixture) });
    const all = cards(host);
    expect(all).toHaveLength(11);
    for (const card of all) {
      expect(has(card, TRACKS), card.dataset.chart).toBe(true);
      expect(has(card.parentElement, TRACKS), card.dataset.chart).toBe(true); // the kit's `Chart` around it, a track of the grid too
      expect([...card.children].map((p) => (p as HTMLElement).dataset.part), card.dataset.chart).toEqual(["head", "plot", "legend"]);
      expect(plotOf(card), card.dataset.chart).toBeDefined(); // a chart or its hole, one height
      expect(has(card.parentElement?.parentElement, GRID), card.dataset.chart).toBe(true); // one grid, three a row: the quotas never a strip the page's width
    }
    const tiles = [...host.querySelectorAll("[data-tile]")];
    expect(tiles).toHaveLength(8);
    for (const tile of tiles) {
      expect(has(tile, TRACKS)).toBe(true);
      expect(has(tile.querySelector("p"), "min-h-[32px]")).toBe(true); // two lines kept for the line under the figure
    }
    // the quotas' heads keep their figures' lines and their alarm's, said or not; a legend its line
    for (const title of ["Claude quota · the week", "Actions minutes · the month"]) {
      const head = all.find((c) => c.dataset.chart === title)?.querySelector("[data-part='head']");
      expect([...(head?.children ?? [])].filter((m) => has(m, "[&>span]:min-h-[24px]")), title).toHaveLength(2); // two figures, their lines kept
      expect(has(head?.querySelector("[data-say]"), "min-h-[16px]"), title).toBe(true);
    }
    expect(has(all.find((c) => c.dataset.chart === "CI runs per day")?.querySelector("[data-part='legend'] ul"), "min-h-[16px]")).toBe(true);
  });

  test("switching to a project without figures moves nothing: every section, tile and card in its place, a hole of the plot's height where nothing was read", async () => {
    const byProject: Route = (a) => (a.path.includes("project=other") ? json(nothing)() : json(fixture)());
    const { host } = await measures({ "/measures.json": byProject }, twoProjects({}, {}));
    const read = shape(host);
    expect(cards(host).filter((c) => c.querySelector("[data-hole]"))).toHaveLength(2); // the fixture's own: no quota read
    const other = host.ownerDocument.querySelector("[data-only='other']") as HTMLElement;
    await act(async () => {
      other.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, button: 0, pointerType: "mouse" }));
      other.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, button: 0 }));
      other.dispatchEvent(new MouseEvent("click", { bubbles: true, button: 0 }));
    });
    await settle();
    expect(text(host.querySelector("[data-page='measures'] a[data-repo]"))).toContain("other/repo");
    expect(shape(host)).toEqual(read);
    const holes = cards(host).filter((c) => plotOf(c)?.matches("[data-hole]"));
    expect(holes).toHaveLength(11);
    for (const title of ["Merged per day, all projects", "Merged in all"]) expect(text(host.querySelector(`[data-chart='${title}'] [data-figure] > span`)), title).toBe("—");
    expect(text(host.querySelector("[data-chart='CI runs per day'] [data-hole]"))).toBe("no data yet");
    // a legend keeps its lines, unseen; the tiles say there is nothing
    expect(has(host.querySelector("[data-chart='CI runs per day'] [data-part='legend']"), "invisible")).toBe(true);
    expect(text(host.querySelector("[data-tile='Pull requests merged']"))).toContain("no data");
  });

  test("while its figures are asked, the screen stands as it will be: the kit's skeletons and loading states in place", async () => {
    const { host } = await measures({ "/measures.json": json(fixture) });
    const read = shape(host);
    const waiting = await measures({ "/measures.json": lost });
    expect(shape(waiting.host)).toEqual(read);
    for (const card of cards(waiting.host)) expect(plotOf(card)?.querySelector(".animate-spin"), card.dataset.chart).toBeTruthy();
    expect(waiting.host.querySelectorAll("[data-tile] .animate-pulse")).toHaveLength(8); // the figures, the kit's skeleton
  });
});


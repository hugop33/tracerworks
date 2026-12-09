/**
 * MEASURES, WHAT ITS CHARTS DRAW (#2048, #2050, #2051, #2280; the verdict
 * on #131, question 5): the page's proofs of its hand-drawn SVG
 * (`dashboard.test.mjs`, « quotacharts », « daily », « vps »), found again
 * on the kit's charts as Recharts draws them — its container given a size,
 * which jsdom does not measure. And Supabase's format of a chart
 * (03/12): no axis of days, the kit's dates under the plot its edges.
 */
import dayjs from "dayjs";
import { cloneElement, createElement, type ReactElement } from "react";
import { beforeAll, describe, expect, test, vi } from "vitest";

import fixture from "../../../tests/fixtures/tracerworks/dashboard/measures.json";

import { TooltipProvider } from "ui";

import { show } from "@/test/render";

import { MeasuresBody } from "./Measures";
import type { Measures } from "./figures";

// a browser asking for less motion: the curves drawn at once, never mid-animation (jsdom runs no frame)
vi.hoisted(() => {
  window.matchMedia = ((query: string) => ({
    matches: query.includes("prefers-reduced-motion"),
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  })) as unknown as typeof window.matchMedia;
});

vi.mock("recharts", async (importOriginal) => {
  const R = await importOriginal<typeof import("recharts")>();
  const Sized = ({ children }: { children: ReactElement<{ width?: number; height?: number }> }) =>
    createElement("div", { style: { width: 800, height: 300 } }, cloneElement(children, { width: 800, height: 300 }));
  return { ...R, ResponsiveContainer: Sized };
});

const NOW = (fixture as unknown as Measures).now;
const base = fixture as unknown as Measures;
const slope = { per_day: 12.6, days: 7, window_days: 7, half_life_days: 2 };
const quotas = (start: number) => ({
  claude: { start, end: start + 7 * 86400, seven_day: [[start + 3600, 10] as const, [start + 2 * 86400, 40] as const], projected: 90, slope },
  actions: { start, end: start + 30 * 86400, points: [[start + 3600, 100] as const, [start + 2 * 86400, 1000] as const], included: 3000, projected: 15797, slope },
});
const days = (m: Measures, k: string, values: (number | null)[]) => {
  const n = m.days.length;
  const filled = [...Array<number | null>(n - values.length).fill(null), ...values];
  return { ...m, series: { ...m.series, [k]: filled } };
};

async function charts(m: Measures) {
  const host = await show(
    <TooltipProvider>
      <MeasuresBody m={m} />
    </TooltipProvider>,
  );
  // a still copy of what was drawn: each test's screen is unmounted after it (`render.tsx`), this one is read by several
  const drawn = host.cloneNode(true) as HTMLElement;
  return (title: string) => drawn.querySelector<HTMLElement>(`[data-chart="${title}"]`) as HTMLElement;
}
const ticks = (chart: HTMLElement, axis = 0) =>
  [...(chart.querySelectorAll(".recharts-yAxis")[axis]?.querySelectorAll(".recharts-cartesian-axis-tick-value") ?? [])].map((t) => t.textContent).join("|");
const labels = (chart: HTMLElement) => [...chart.querySelectorAll(".recharts-reference-line .recharts-label")].map((t) => t.textContent);
/** The kit's dates under a plot (`ChartLine`, `ChartBar`): its first row's and its last's. */
const dates = (chart: HTMLElement) => [...chart.querySelectorAll("[data-testid^='chart-'] > div:last-child > span")].map((t) => t.textContent);

// Recharts draws every chart of the screen: a render costs seconds on a busy runner — one render serves most proofs
vi.setConfig({ testTimeout: 30_000, hookTimeout: 60_000 });

/** The screen drawn once: the quotas inside their period, the repository's days. */
let page: (title: string) => HTMLElement;
beforeAll(async () => {
  page = await charts({ ...base, quotas: quotas(NOW - 2.5 * 86400) });
});

/** The left edge of each bar of a series, the `M x,y` of its path. */
const edges = (chart: HTMLElement, series: number) =>
  new Set([...(chart.querySelectorAll(".recharts-bar")[series]?.querySelectorAll("path.recharts-rectangle") ?? [])].map((r) => r.getAttribute("d")?.match(/^M\s*([\d.]+)/)?.[1]));

describe("Supabase's format (03/12: « trop allongés »)", () => {
  test("no axis of days on any chart: the kit's two dates under the plot say its span, once", () => {
    const drawn = [
      "Claude quota · the week",
      "Actions minutes · the month",
      "CI runs per day",
      "CI duration per day",
      "Merge queue",
      "Merged and deployed per day",
      "Merged per day, all projects",
      "Merged in all",
      "Time waiting, by cause",
      "Cost per PR",
      "Free memory, lowest of the day",
    ];
    for (const title of drawn) {
      const chart = page(title);
      expect(chart.querySelector(".recharts-wrapper"), title).not.toBeNull();
      expect(chart.querySelectorAll(".recharts-xAxis"), title).toHaveLength(0);
      expect(dates(chart), title).toHaveLength(2);
    }
    const days = (fixture as unknown as Measures).days;
    expect(dates(page("CI runs per day"))).toEqual([dayjs(days[0]).format("MMM D"), dayjs(days.at(-1)).format("MMM D")]);
  });

  test("a quota's dates are its period's start and its reset — whatever its readings reach", () => {
    const start = NOW - 2.5 * 86400;
    expect(dates(page("Claude quota · the week"))).toEqual([dayjs(start * 1000).format("ddd D, HH:mm"), dayjs((start + 7 * 86400) * 1000).format("ddd D, HH:mm")]);
    expect(dates(page("Actions minutes · the month"))).toEqual([dayjs(start * 1000).format("ddd D, HH:mm"), dayjs((start + 30 * 86400) * 1000).format("ddd D, HH:mm")]);
  });
});

describe("the quotas' charts (#2048)", () => {
  test("the Claude week: its 80 % line named, the present instant drawn while inside the week", () => {
    const chart = page("Claude quota · the week");
    expect(labels(chart)).toEqual(["alert 80%", "now"]);
    expect(ticks(chart)).toBe("0%|25%|50%|75%|100%");
    expect(chart.querySelector('.recharts-area-curve[stroke-dasharray="4 4"]')).not.toBeNull(); // the projection, dashed
  });

  test("Actions may pass its plan: the axis goes past its highest value, the plan's line stays, named", () => {
    const chart = page("Actions minutes · the month");
    expect(ticks(chart)).toBe("0|5 k|10 k|15 k|20 k");
    expect(labels(chart)).toContain("included 3,000");
  });
});

describe("the daily charts", () => {
  test("the runs' green share runs over their bars on its own 0–100 % axis, on the right", () => {
    const chart = page("CI runs per day");
    expect(chart.querySelectorAll(".recharts-yAxis")).toHaveLength(2);
    expect(ticks(chart, 1)).toBe("0%|25%|50%|75%|100%");
    expect(chart.querySelector(".recharts-line-curve")?.getAttribute("d")).toBeTruthy();
    expect(chart.querySelectorAll(".recharts-bar-rectangle").length).toBeGreaterThan(0);
  });

  test("the merges and the deployments side by side, never stacked: two counts that do not add up (03/12)", () => {
    const chart = page("Merged and deployed per day");
    const [merged, deploys] = [edges(chart, 0), edges(chart, 1)];
    expect(merged.size).toBeGreaterThan(0);
    expect(deploys.size).toBeGreaterThan(0);
    expect([...merged].filter((x) => deploys.has(x))).toEqual([]); // a day's two bars, two places
  });

  test("the lowest free memory, its 1.5 GB line named", () => {
    expect(labels(page("Free memory, lowest of the day"))).toEqual(["1.5 GB"]);
  });
});

describe("what another reading draws", () => {
  test("the present instant is drawn only inside the chart; without a memory read, the memory says so", async () => {
    const other = await charts({ ...days(base, "mem_min_gb", []), quotas: quotas(NOW - 40 * 86400) });
    expect(labels(other("Claude quota · the week"))).toEqual(["alert 80%"]);
    expect(other("Free memory, lowest of the day").textContent).toContain("no data yet");
  });

  test("a single reading is a dot, never an invisible line; the share drawn is the server's green one, never one of the page's", async () => {
    const lone = days(base, "mq_minutes", [null, 40, null, 50, 60, null]);
    let other = await charts({ ...lone, series: { ...lone.series, green_share: base.series.green_share?.map(() => null) ?? [] } });
    expect(other("Merge queue").querySelectorAll('circle[r="2.5"]')).toHaveLength(1);
    const runs = other("CI runs per day");
    expect(runs.querySelectorAll(".recharts-bar-rectangle").length).toBeGreaterThan(0); // the runs are there
    expect(runs.querySelector(".recharts-line-curve")?.getAttribute("d") ?? "").toBe(""); // and no share of its own
    other = await charts(days(base, "mq_minutes", [30, 40, null, 50, 60, null]));
    expect(other("Merge queue").querySelectorAll('circle[r="2.5"]')).toHaveLength(0);
  });
});

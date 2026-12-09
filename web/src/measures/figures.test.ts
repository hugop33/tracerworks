/**
 * Measures, its figures (#1821, spec tracerworks-dev#130): the page's
 * proofs (`dashboard.test.mjs`, sections `measures`, `quotacharts`,
 * `daily`, `loadtab`), found again on the app's pure functions.
 */
import { describe, expect, test } from "vitest";

import {
  actionsHead,
  alertSent,
  alertsShown,
  claudeHead,
  dailyRows,
  emptyOf,
  framed,
  type Measures,
  latestOf,
  lowestOf,
  measureTiles,
  niceTicks,
  quotaRows,
  spanOwn,
  TAB_FLOOR_MS,
  TabLoader,
  testName,
  totalOf,
} from "./figures";

const measured = (series: Record<string, (number | null)[]>, days = 4) => ({
  days: Array.from({ length: days }, (_, i) => `2026-10-2${i}`),
  series: { merged: [], deploys: [], ci_p50: [], ci_p90: [], runs_green: [], runs_red: [], runs_other: [], night_ok: [], cost_m: [], mem_min_gb: [], mem_low: [], ...series },
  period: {} as Measures["period"],
});
const tileOf = (m: Parameters<typeof measureTiles>[0], name: string) => measureTiles(m).find((t) => t[0] === name);

describe("the tiles, over the span (#1821, #1822)", () => {
  test("the eight tiles, in their order (03/12)", () => {
    expect(measureTiles(measured({})).map((t) => t[0])).toEqual([
      "Pull requests merged",
      "Deployments",
      "Red CI",
      "CI duration (median)",
      "Night suites",
      "Green at first try",
      "Cost per PR",
      "Lowest free memory",
    ]);
  });

  test("a tile counts the days with data: a gap is left out, never a zero", () => {
    const m = measured({ merged: [null, null, 3, 1], deploys: [null, 0, 2, 0] });
    expect(tileOf(m, "Pull requests merged")).toEqual(["Pull requests merged", "2/day", "4 in 4 d"]);
    expect(tileOf(m, "Deployments")?.slice(1)).toEqual(["2", "in 4 d"]);
  });

  test("a tile without any data says so", () => {
    expect(measureTiles(measured({ merged: [null, null, null, null] })).map((t) => t[1])).toEqual(Array(8).fill("no data"));
  });

  test("the CI tiles: the span's own median and p90, the red share of all runs, the night suites green", () => {
    const m = measured({
      ci_p50: [20, null, 30, 26],
      ci_p90: [40, null, 60, 50],
      runs_green: [3, 0, 4, 1],
      runs_red: [1, 0, 1, 0],
      runs_other: [0, 0, 0, 0],
      night_ok: [1, null, 0, 1],
      mem_min_gb: [2.5, null, 1.2, 3],
      mem_low: [0, 0, 3, 0],
    });
    expect(tileOf({ ...m, period: { ci_p50: 1, ci_p90: 4 } }, "CI duration (median)")?.slice(1)).toEqual(["1 min", "p90 4 min · pull requests"]);
    expect(tileOf(m, "CI duration (median)")?.[1]).toBe("no data");
    expect(tileOf(m, "Red CI")?.slice(1)).toEqual(["20%", "2 of 10 runs"]);
    expect(tileOf(m, "Night suites")?.[1]).toBe("2/3");
    expect(tileOf(m, "Lowest free memory")?.slice(1)).toEqual(["1.2 GB", "3 readings under 1.5 GB"]);
  });

  test("the cost, the first green — nothing recorded said, never a zero", () => {
    const m = measured({ cost_m: [null, 2, 3, 10], first_green: [null, 50, 100, null] });
    expect(tileOf(m, "Cost per PR")?.[1]).toBe("≈ 3 M");
    expect(tileOf(measured({}), "Cost per PR")?.[1]).toBe("no data");
    expect(tileOf({ ...m, period: { first_green: 60 } }, "Green at first try")?.[1]).toBe("60%");
    expect(tileOf(m, "Green at first try")?.[1]).toBe("no data");
  });
});

/**
 * A CHART'S FIGURE OVER THE SPAN (03/12): its total, the span's own
 * figure, its lowest — each read, empty, of one point, with unknown days.
 */
describe("a chart's figure over the span", () => {
  const m = (series: Readonly<Record<string, readonly (number | null)[]>>) => ({ series });
  const min = (v: number) => `${v} min`;
  test.each([
    ["nominal, several parts summed", { a: [1, 2, 3], b: [10, null, 0] }, ["a", "b"], "16"],
    ["a count read as 0 is a 0", { a: [0, 0] }, ["a"], "0"],
    ["empty: no day at all", { a: [] }, ["a"], "—"],
    ["a series never sent", {}, ["a"], "—"],
    ["one point", { a: [null, 7, null] }, ["a"], "7"],
    ["unknown days left out, never zeros", { a: [null, null, 4], b: [null, null, null] }, ["a", "b"], "4"],
    ["thousands", { a: [1200, 300] }, ["a"], "1,500"],
  ] as const)("the total: %s", (_, series, keys, said) => {
    expect(totalOf(m(series), keys)).toBe(said);
  });

  test("the total in its unit", () => {
    expect(totalOf(m({ w: [3600, 7200] }), ["w"], (v) => `${v / 60} h`)).toBe("180 h");
  });

  test.each([
    ["nominal", [2.5, 0.8, 3], "0.8 GB"],
    ["empty", [], "—"],
    ["one point", [null, 1.2], "1.2 GB"],
    ["unknown days left out, never a zero", [null, 2, null, 1.6], "1.6 GB"],
    ["a true zero stays", [0, 2], "0 GB"],
  ] as const)("the lowest: %s", (_, values, said) => {
    expect(lowestOf(m({ mem: values }), "mem", (v) => `${v} GB`)).toBe(said);
  });

  test.each([
    ["the last one, never a sum", [970, 976, 1204], "1,204"],
    ["empty", [], "—"],
    ["a gap at the end left out", [null, 3, null], "3"],
  ] as const)("the latest: %s", (_, values, said) => {
    expect(latestOf(m({ total: values }), "total")).toBe(said);
  });

  test.each([
    ["read", 26.3, "26.3 min"],
    ["unknown (null)", null, "—"],
    ["never sent", undefined, "—"],
    ["zero", 0, "0 min"],
  ] as const)("the span's own figure: %s", (_, v, said) => {
    expect(spanOwn(v, min)).toBe(said);
  });
});

const WEEK_END = 1_790_000_000;
const WEEK_START = WEEK_END - 7 * 86400;
const slope = { per_day: 12.6, days: 7, window_days: 7, half_life_days: 2 };

describe("the quotas (#2048)", () => {
  test("the Claude week's head: used now, its end at this pace — the pace for its tooltip —; used up before the reset said", () => {
    const c = { start: WEEK_START, end: WEEK_END, seven_day: [[WEEK_START + 3600, 10] as const, [WEEK_START + 3 * 86400, 40.4] as const], projected: 90.4, slope };
    expect(claudeHead(c)).toEqual({ now: "40%", end: "≈ 90%", pace: "at the pace of the last 7 days, exponentially weighted (half-life 2 days)", alarm: null });
    expect(claudeHead({ ...c, projected: 130 }).alarm).toBe("quota used up before the reset");
    expect(claudeHead({ ...c, projected: null, slope: null })).toEqual({ now: "40%", end: "—", pace: "projection: no rise read over the last days yet", alarm: null });
    expect(claudeHead({ ...c, seven_day: [] }).now).toBe("—");
  });

  test("the Actions month's head: the minutes billed, its end; over its plan said; without a slope, why there is no projection", () => {
    const a = { start: WEEK_START, end: WEEK_END, points: [[WEEK_START + 3600, 2000] as const], included: 3000, projected: 3570, slope };
    expect(actionsHead(a)).toEqual({
      now: "2,000 min",
      end: "≈ 3,570 min",
      pace: "at the pace of the last 7 days, exponentially weighted (half-life 2 days), for 3,000 included",
      alarm: "over the plan",
    });
    expect(actionsHead({ ...a, projected: 2500 }).alarm).toBeNull();
    expect(actionsHead({ ...a, projected: null })).toMatchObject({ end: "—", pace: "projection: no CI job in the history yet", alarm: null });
  });

  test("a chart framed by its span: an empty row at an edge its readings do not reach, the kit's dates under the plot its edges", () => {
    const rows = [{ timestamp: (WEEK_START + 3600) * 1000, used: 10 }, { timestamp: (WEEK_END - 3600) * 1000, used: 40 }];
    const f = framed(rows, WEEK_START, WEEK_END);
    expect(f.map((r) => r.timestamp)).toEqual([WEEK_START * 1000, (WEEK_START + 3600) * 1000, (WEEK_END - 3600) * 1000, WEEK_END * 1000]);
    expect(f[0]).toEqual({ timestamp: WEEK_START * 1000 }); // an edge draws nothing: no value, a gap
    expect(framed([{ timestamp: WEEK_START * 1000, v: 1 }, { timestamp: WEEK_END * 1000, v: 2 }], WEEK_START, WEEK_END)).toHaveLength(2);
    expect(framed([], WEEK_START, WEEK_END)).toEqual([{ timestamp: WEEK_START * 1000 }, { timestamp: WEEK_END * 1000 }]);
  });

  test("a projection is the same series, dashed, from its last reading to the reset, hour by hour", () => {
    const at = WEEK_END - 3 * 3600;
    const rows = quotaRows([[WEEK_START + 3600, 10], [at, 40]], WEEK_END, 70);
    expect(rows[0]).toEqual({ timestamp: (WEEK_START + 3600) * 1000, used: 10, projection: null });
    expect(rows[1]).toEqual({ timestamp: at * 1000, used: 40, projection: 40 });
    const after = rows.slice(2);
    expect(after.map((r) => r.used)).toEqual(after.map(() => null));
    expect(after.every((r) => (r.timestamp / 1000) % 3600 === 0 || r.timestamp === WEEK_END * 1000)).toBe(true);
    expect(after.at(-1)).toEqual({ timestamp: WEEK_END * 1000, used: null, projection: 70 });
    const ps = after.map((r) => r.projection ?? 0);
    expect(ps).toEqual([...ps].sort((a, b) => a - b));
  });

  test("a quota's projection past 100 % stops at the top; a reading at the end draws none", () => {
    const at = WEEK_END - 2 * 3600;
    const rows = quotaRows([[at, 90]], WEEK_END, 130, 100);
    expect(rows.map((r) => r.projection)).toEqual([90, 100]);
    expect(quotaRows([[WEEK_END, 90]], WEEK_END, 130, 100)).toHaveLength(1);
    expect(quotaRows([[at, 90]], WEEK_END, null)).toEqual([{ timestamp: at * 1000, used: 90, projection: null }]);
  });
});

describe("an axis to a round top", () => {
  test("even ticks from 0 past the highest value, as the page's niceMax", () => {
    expect(niceTicks(15797)).toEqual([0, 5000, 10000, 15000, 20000]);
    expect(niceTicks(11.4)).toEqual([0, 5, 10, 15]);
    expect(niceTicks(3000)).toEqual([0, 1000, 2000, 3000]);
    expect(niceTicks(0)).toEqual([0, 1]);
  });
});

describe("the daily charts", () => {
  test("a day a row, a gap a null; no data at all said so", () => {
    const m = { days: ["2026-11-02", "2026-11-03"], series: { merged: [8, null], deploys: [2, null] } };
    expect(dailyRows(m, ["merged", "deploys"])).toEqual([
      { timestamp: "2026-11-02", merged: 8, deploys: 2 },
      { timestamp: "2026-11-03", merged: null, deploys: null },
    ]);
    expect(emptyOf(m, ["merged"])).toBe(false);
    expect(emptyOf(m, ["nothing"])).toBe(true);
  });
});

describe("kept from Quality", () => {
  test("a test's name, then its file", () => {
    expect(testName("tests/a/test_b.py::test_c")).toEqual({ name: "test_c", file: "test_b.py" });
    expect(testName("tests/a/test_b.py")).toEqual({ name: "tests/a/test_b.py", file: null });
  });

  test("the 12 latest alerts, the rest behind « and n older »; sent, not sent, not sent yet", () => {
    const alert = (n: number) => ({ key: `k${n}`, text: `alert ${n}`, opened_at: n, closed_at: null, sent: n % 2 === 0, silenced: n % 3 === 0 });
    const a = alertsShown(Array.from({ length: 15 }, (_, i) => alert(i)));
    expect(a.shown.map((x) => x.opened_at)).toEqual([14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3]);
    expect(a.older).toBe(3);
    expect(a.all).toHaveLength(15);
    expect([alertSent(alert(2)), alertSent(alert(3)), alertSent(alert(1))]).toEqual(["sent", "not sent", "not sent yet"]);
  });
});

/* #19: a page left on Measures asked for it on each cycle, without waiting for the
   previous answer — and serve ran one 60 s computation per request. */
function tabWorld() {
  const w = { now: 1_000_000, asked: [] as string[], answers: [] as ((v: unknown) => void)[], fails: [] as ((e: Error) => void)[], redraws: 0 };
  const loader = new TabLoader<unknown>(
    (url) =>
      new Promise((resolve, reject) => {
        w.asked.push(url);
        w.answers.push(resolve);
        w.fails.push(reject);
      }),
    () => w.now,
    () => (w.redraws += 1),
  );
  return { w, loader };
}

describe("the screen's read (#19)", () => {
  test("not asked again while its request has not answered; answered, ok or not, the next cycle asks again", async () => {
    const { w, loader } = tabWorld();
    const first = loader.load("measures.json?days=30");
    w.now += 6000;
    void loader.load("measures.json?days=30");
    w.now += 6000;
    void loader.load("measures.json?days=30");
    expect(w.asked).toEqual(["measures.json?days=30"]);
    w.answers[0]?.({ days: 30 });
    await first;
    expect(loader.data).toEqual({ days: 30 });
    w.now += 6000;
    const fourth = loader.load("measures.json?days=30");
    expect(w.asked).toHaveLength(2);
    w.fails[1]?.(new Error("503 measures unavailable"));
    await fourth;
    expect(loader.failed).toBe("503 measures unavailable");
    expect(loader.data).toEqual({ days: 30 });
    w.now += 6000;
    void loader.load("measures.json?days=30");
    expect(w.asked).toHaveLength(3);
  });

  test("the 5 s floor between two requests stays", async () => {
    const { w, loader } = tabWorld();
    const first = loader.load("measures.json?days=30");
    w.answers[0]?.({});
    await first;
    w.now += TAB_FLOOR_MS - 1000;
    await loader.load("measures.json?days=30");
    expect(w.asked).toHaveLength(1);
  });

  test("another span is asked at once, and the answer of before is dropped", async () => {
    const { w, loader } = tabWorld();
    const before = loader.load("measures.json?days=30");
    const now = loader.load("measures.json?days=7");
    expect(w.asked).toEqual(["measures.json?days=30", "measures.json?days=7"]);
    w.answers[1]?.({ days: 7 });
    await now;
    w.answers[0]?.({ days: 30 });
    await before;
    expect(loader.data).toEqual({ days: 7 });
  });

  test("a span changed and changed back: the request of now is still in flight", async () => {
    const { w, loader } = tabWorld();
    const first = loader.load("measures.json?days=30");
    void loader.load("measures.json?days=7");
    void loader.load("measures.json?days=30");
    expect(w.asked).toHaveLength(3);
    w.answers[0]?.({ days: 30 });
    await first;
    w.now += 6000;
    void loader.load("measures.json?days=30");
    expect(w.asked).toHaveLength(3);
  });
});

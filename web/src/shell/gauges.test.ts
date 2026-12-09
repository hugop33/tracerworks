/**
 * The gauges' figures (#822, #848, #862, #864), ported proof by proof from
 * the page's `dashboard.test.mjs` (spec tracerworks-dev#130).
 */
import { describe, expect, test } from "vitest";

import { duration, untilReset } from "@/live/time";

import { actionsGauge, claudeGauge, cpuGauge, detailTip, gauges, TOUCH_TIP_MS, type Gauge } from "./gauges";

const T = 1_790_000_000;
const H = 3600;
const row = (g: Gauge, key: string) => g.rows.find((r) => r[0] === key)?.[1];
const hm = (t: number) => new Date(t * 1000).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
const day = (t: number) => new Date(t * 1000).toLocaleDateString("en-GB", { weekday: "short" });

describe("a gauge's figures", () => {
  test("the time to a reset, compact on the gauge, spelled out in the detail", () => {
    expect(untilReset(2 * H + 14 * 60)).toBe("2h14");
    expect(untilReset(3 * 24 * H + 5 * H + 59 * 60)).toBe("3d5h");
    expect(untilReset(9 * 60 + 30)).toBe("9min");
    expect(duration(2 * H + 14 * 60)).toBe("2 h 14 min");
    expect(duration(3 * 24 * H + 5 * H + 59 * 60)).toBe("3 d 5 h");
    expect(duration(42)).toBe("0 min");
  });

  test("a Claude window read: its percent, its threshold, its reset, its age", () => {
    const g = claudeGauge("claude5h", "Claude 5 h", { used_percent: 62.4, resets_at: T + 2 * H + 14 * 60, seen_at: T - 60 }, T, null);
    expect(g.text).toBe("62% · 2h14");
    expect(g.pct).toBe(62.4);
    expect(row(g, "Used")).toBe("62%");
    expect(row(g, "Threshold")).toBe("90% (turns yellow)");
    expect(row(g, "Resets")).toBe("in 2 h 14 min");
    expect(row(g, "Read")).toBe("1 min ago");
    expect(row(g, "Projected")).toBeUndefined();
  });

  test("the week: its admission cap as threshold, and its projection when it has one", () => {
    const g = claudeGauge("claudeweek", "Claude week", { used_percent: 88, resets_at: T + 80 * H, seen_at: T - 2 * H, projected_percent: 131.2 }, T, null, { cap: 80 });
    expect(g.text).toBe("88% · 3d8h");
    expect(g.tone).toBe("bad");
    expect(row(g, "Threshold")).toBe("80% (no new worker above)");
    expect(row(g, "Projected")).toBe("≈ 131% at the reset");
    expect(row(g, "Read")).toBe("2 h 0 min ago");
    expect(row(g, "Slope")).toBeUndefined();
  });

  test("the detail says the slope a projection follows, over which days, and its half-life (#864)", () => {
    const week = { used_percent: 88, resets_at: T + 80 * H, seen_at: T - 60, projected_percent: 131.2, slope: { per_day: 12.96, days: 7, window_days: 7, half_life_days: 2 } };
    expect(row(claudeGauge("claudeweek", "Claude week", week, T, null), "Slope")).toBe(
      "at the pace of the last 7 days, exponentially weighted (half-life 2 days): 13.0%/day",
    );
    const minutes = {
      used_minutes: 6,
      included_minutes: 3000,
      used_percent: 0.2,
      resets_at: T + 26 * H,
      read_at: T - 600,
      error: null,
      projected_minutes: 3606,
      slope: { per_day: 119.6, days: 1.5, window_days: 7 },
    };
    expect(row(actionsGauge(minutes, T), "Slope")).toBe("at the pace of the last 1.5 days (all the history there is): 120 min/day");
    expect(row(actionsGauge({ ...minutes, slope: { per_day: 40, days: 0.02, window_days: 7 } }, T), "Slope")).toBe(
      "at the pace of the last 1 h (all the history there is): 40 min/day",
    );
  });

  test("an unknown window is « unknown », its reason in the detail, no number", () => {
    const g = claudeGauge("claudeweek", "Claude week", null, T, "no Claude status line received — declared: 78%");
    expect(g.text).toBe("unknown");
    expect(g.pct).toBeNull();
    expect(g.rows).toEqual([["Unknown", "no Claude status line received — declared: 78%"]]);
  });

  const previous = { used_percent: 50.2, seen_at: T - 40 * 60, ended_at: T - 2 * 60, next_resets_at: T + 5 * H - 2 * 60 };

  test("a new window without a reading: when it opened, why nothing is read, the previous one, its end (#862)", () => {
    const g = claudeGauge("claude5h", "Claude 5 h", null, T, null, { previous, running: 0 });
    expect(g.text).toBe(`new window since ${hm(T - 2 * 60)} · no reading yet`);
    expect([g.pct, g.tone]).toEqual([null, "unknown"]);
    expect(row(g, "Unknown")).toBe("no worker running — the quota is read by the workers' status line");
    expect(row(g, "Previous window")).toBe(`50% at ${hm(T - 40 * 60)}`);
    expect(row(g, "Resets")).toBe(`around ${hm(T + 5 * H - 2 * 60)}`);
    expect(g.rows.some((r) => r[0] === "Used")).toBe(false);
  });

  test("a new window while a worker runs: the reason says the reading is still to come", () => {
    expect(row(claudeGauge("claude5h", "Claude 5 h", null, T, null, { previous, running: 2 }), "Unknown")).toBe(
      "no worker has answered since — the quota is read by the workers' status line",
    );
  });

  test("past the window after the reset: neither when the current one opened nor its end", () => {
    const g = claudeGauge("claude5h", "Claude 5 h", null, T, null, { previous: { ...previous, next_resets_at: null } });
    expect(g.text).toBe(`no reading since the reset at ${hm(T - 2 * 60)}`);
    expect(row(g, "Resets")).toBeUndefined();
  });

  test("a previous window older than today carries its day", () => {
    const old = { ...previous, seen_at: T - 3 * 24 * H, ended_at: T - 2 * 24 * H, next_resets_at: T + 5 * 24 * H };
    const g = claudeGauge("claudeweek", "Claude week", null, T, null, { previous: old, note: " — declared: 78%" });
    expect(g.text).toBe(`new window since ${day(T - 2 * 24 * H)} ${hm(T - 2 * 24 * H)} · no reading yet`);
    expect(row(g, "Previous window")).toBe(`50% at ${day(T - 3 * 24 * H)} ${hm(T - 3 * 24 * H)}`);
    expect(row(g, "Unknown")).toMatch(/ — declared: 78%$/);
  });

  test("a fresh reading after a reset is the normal gauge, the previous window gone from it", () => {
    const g = claudeGauge("claude5h", "Claude 5 h", { used_percent: 4, resets_at: T + 4 * H, seen_at: T - 60 }, T, null, { previous });
    expect(g.text).toBe("4% · 4h00");
    expect(row(g, "Previous window")).toBeUndefined();
  });

  test("GitHub Actions: minutes, percent, reset and the month's projection — or « unknown » and why", () => {
    const read = { used_minutes: 1520, included_minutes: 2000, used_percent: 76, resets_at: T + 26 * H, read_at: T - 600, error: null, projected_minutes: 2310.4 };
    const g = actionsGauge(read, T);
    expect(g.text).toBe("1,520/2,000min · 76% · 1d2h");
    expect(row(g, "Used")).toBe("1,520 of 2,000 min (76%)");
    expect(row(g, "Threshold")).toBe("2,000 min included in the plan");
    expect(row(g, "Resets")).toBe("in 1 d 2 h");
    expect(row(g, "Projected")).toBe("≈ 2,310 min at the end of the month — over the plan");
    expect(row(g, "Read")).toBe("10 min ago");
    expect(row(actionsGauge({ ...read, projected_minutes: null }, T), "Projected")).toBeUndefined();
    const refused = actionsGauge({ ...read, used_minutes: null, used_percent: null, error: "GitHub refused (HTTP 403)" }, T);
    expect(refused.text).toBe("unknown");
    expect(refused.rows).toEqual([["Unknown", "GitHub refused (HTTP 403)"]]);
  });

  test("the CPU unknown says why", () => {
    expect(row(cpuGauge(null, null, T), "Unknown")).toBe("measured by the serve service, one minute after it starts");
    expect(cpuGauge(91, T - 60, T).tone).toBe("bad");
  });

  test("the machine's gauges: RAM, CPU and disk say what is taken; the disk red past 90 % or when its clean-up failed; another account's Actions", () => {
    const v = {
      memory_available_mb: 1024,
      memory_total_mb: 4096,
      cpu_percent: 24,
      cpu_at: T - 30,
      disk_available_kb: 25 * 1024 * 1024,
      disk_total_kb: 100 * 1024 * 1024,
      quota: { used_percent: null, cap_percent: 95 },
      claude_quota: { five_hour: null, seven_day: null, error: null },
      actions_quota: null,
      actions_quotas_others: [{ account: "acme", error: "not read yet" }],
      cleanup: { at: "2026-12-02 17:30:05", counts: { removed: 2, processes: 1, worktrees: 0, freed: 120 }, alerts: [] },
    };
    const gs = gauges(v, T - 5, [], T);
    expect(gs.map((g) => g.key)).toEqual(["ram", "cpu", "disk", "claude5h", "claudeweek", "actions", "actions:acme"]);
    const [ram, , disk] = gs as [Gauge, Gauge, Gauge];
    expect([ram.text, ram.tone, row(ram, "Taken"), row(ram, "Free")]).toEqual(["3.0/4.0 GB", "ok", "3.0 of 4.0 GB (75%)", "1.0 GB"]);
    expect([disk.text, disk.tone, row(disk, "Last clean-up")]).toEqual(["75%", "warn", "2026-12-02 17:30:05 UTC · 2 containers, 1 processes, 0 worktrees, 120 MB freed"]);
    expect(gauges({ ...v, disk_available_kb: 5 * 1024 * 1024 }, T, [], T)[2]?.tone).toBe("bad");
    expect(gauges({ ...v, cleanup: { ...v.cleanup, alerts: ["/tmp busy"] } }, T, [], T)[2]?.rows).toContainEqual(["Not cleaned", "/tmp busy"]);
    expect(gauges({ ...v, cleanup: null }, T, [], T)[2]?.rows).toContainEqual(["Last clean-up", "no clean-up pass read"]);
    expect(gauges({ ...v, memory_available_mb: null }, T, [], T)[0]?.text).toBe("unknown");
  });
});

describe("when a detail shows (#848)", () => {
  function tipWorld() {
    const seen: string[] = [];
    const timers = new Map<number, { f: () => void; ms: number }>();
    let n = 0;
    const tip = detailTip({
      show: (key) => seen.push(`show ${key}`),
      hide: () => seen.push("hide"),
      later: (f, ms) => {
        n += 1;
        timers.set(n, { f, ms });
        return n;
      },
      cancel: (id) => timers.delete(id),
    });
    const elapse = () => {
      for (const [id, t] of [...timers]) {
        timers.delete(id);
        t.f();
      }
    };
    return { tip, seen, timers, elapse };
  }

  test("hovering a gauge opens its detail, leaving it closes it", () => {
    const { tip, seen, timers } = tipWorld();
    tip.enter("ram");
    expect(tip.open).toBe("ram");
    tip.leave();
    expect(tip.open).toBeNull();
    expect(seen).toEqual(["show ram", "hide"]);
    expect(timers.size).toBe(0);
  });

  test("a touch shows the detail, and it closes by itself a few seconds later", () => {
    const { tip, seen, timers, elapse } = tipWorld();
    tip.enter("actions", true);
    expect(tip.open).toBe("actions");
    expect([...timers.values()][0]?.ms).toBe(TOUCH_TIP_MS);
    expect(TOUCH_TIP_MS).toBeGreaterThanOrEqual(3000);
    expect(TOUCH_TIP_MS).toBeLessThanOrEqual(6000);
    tip.leave(true);
    expect(tip.open).toBe("actions");
    elapse();
    expect(tip.open).toBeNull();
    expect(seen).toEqual(["show actions", "hide"]);
  });

  test("a second touch restarts the clock, on the gauge touched last", () => {
    const { tip, seen, timers, elapse } = tipWorld();
    tip.enter("ram", true);
    tip.enter("cpu", true);
    expect(timers.size).toBe(1);
    elapse();
    expect(seen).toEqual(["show ram", "show cpu", "hide"]);
  });

  test("workers ran a whole window long and Claude Code sent none: « none since … », said plainly (03/12)", () => {
    const ended = T - 9 * 24 * H;  // the 5-hour window ended nine days ago, workers running since
    const previous = { used_percent: 0, seen_at: ended - 5 * H, ended_at: ended, next_resets_at: null };
    const g = claudeGauge("claude5h", "Claude 5 h", null, T, null, { previous, running: 2, period: 5 * H });
    expect(g.text).toMatch(/^none since \d\d\/\d\d \d\d:\d\d$/);
    expect(row(g, "Unknown")).toMatch(/no 5-hour limit/);
    expect(g.absent).toBe(true); // not drawn in the gauges' row: the account has no 5-hour limit (03/12)
    // no worker running either: still none for a whole window — not drawn, never « ? » (04/12: « claude 5h est revenu »)
    const idle = claudeGauge("claude5h", "Claude 5 h", null, T, null, { previous, running: 0, period: 5 * H });
    expect(idle.absent).toBe(true);
    // a window that ended less than a period ago, nobody running: the old words stay, it may come back
    const recent = { ...previous, ended_at: T - 2 * H, seen_at: T - 3 * H };
    const fresh = claudeGauge("claude5h", "Claude 5 h", null, T, null, { previous: recent, running: 0, period: 5 * H });
    expect(fresh.text).toMatch(/^no reading since the reset at /);
    expect(fresh.absent).toBeUndefined();
  });
});

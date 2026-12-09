/**
 * What the atelier reads and how (spec tracerworks-dev#130), ported proof by
 * proof from the page's `dashboard.test.mjs`: the age on the server's clock,
 * one machine of several projects, the local reading laid over the full
 * snapshot, the stars.
 */
import { describe, expect, test } from "vitest";

import { BOARD_T, chantier, project, queued, twoProjects } from "@/factory/testing";

import { laid, overlay, splitGauges } from "./overlay";
import { HUE_NAMES, HUES, HUE_GROUND_SHARE, hueOf, ofProject, projectsOf, shortOf, shownProjects } from "./projects";
import { starClick, starOn, starRequest, settleStars, type PendingStars } from "./stars";
import { ageLate, ageText, nextLoadIn, rankText, snapshotAge, when } from "./time";
import type { SnapshotBody } from "./types";

describe("the age, on the server's clock (the operator, 30/09)", () => {
  test("the age is counted on the server clock, then second by second", () => {
    // the phone's clock is 5 minutes ahead: it must not age the snapshot
    const d = { built_at: 1000, served_at: 1012, received_at: 1300 + 1000 };
    expect(snapshotAge(d, 2300)).toBe(12);
    expect(snapshotAge(d, 2301)).toBe(13);
    expect(snapshotAge(d, 2350)).toBe(62);
  });

  test("without a stream, the snapshot is asked again just after the next build, or soon while building", () => {
    expect(nextLoadIn(12, false)).toBe(49);
    expect(nextLoadIn(75, false)).toBe(1);
    expect(nextLoadIn(12, true)).toBe(2);
  });

  test("the age reads « < 1 min », then whole minutes, then hours and minutes (spec tracerworks-dev#45)", () => {
    const cases: [number, string][] = [
      [0, "< 1 min"],
      [59, "< 1 min"],
      [59.9, "< 1 min"],
      [60, "1 min"],
      [179, "2 min"],
      [3599, "59 min"],
      [3600, "1 h 00 min"],
      [3900, "1 h 05 min"],
      [26 * 3600 + 61, "26 h 01 min"],
    ];
    for (const [s, text] of cases) expect(ageText(s)).toBe(text);
  });

  test("the age turns red past three cycles: a frozen snapshot shows (tracerworks-dev#44)", () => {
    expect([ageLate(0), ageLate(179), ageLate(180), ageLate(3600)]).toEqual([false, false, true, true]);
  });

  test("a rank reads 1st, 2nd, 3rd, 4th… 11th, 12th, 13th, 21st; none when the snapshot has none", () => {
    expect([1, 2, 3, 4, 11, 12, 13, 21, 22, 23, 101, 111, 112].map(rankText)).toEqual([
      "1st",
      "2nd",
      "3rd",
      "4th",
      "11th",
      "12th",
      "13th",
      "21st",
      "22nd",
      "23rd",
      "101st",
      "111th",
      "112th",
    ]);
    expect([rankText(undefined), rankText(null)]).toEqual(["", ""]);
  });

  test("an hour today, else its date as day/month (never « yesterday »)", () => {
    const at = new Date(2026, 11, 3, 14, 5).getTime() / 1000;
    expect(when(at, at + 60)).toBe("14:05");
    expect(when(at, at + 24 * 3600)).toBe("03/12 14:05");
    expect(when(at, at + 3 * 24 * 3600)).toBe("03/12 14:05");
    expect(when(null, at)).toBe("?");
  });
});

describe("one machine, several projects (spec tracerworks-dev#3)", () => {
  const machine = (): SnapshotBody => ({
    generated_at: 100,
    built_at: 101,
    building: false,
    machine: { max_workers: 3, sessions: 2, in_flight: 3, in_flight_limit: 6, queue_paused: false, vps: { memory_available_mb: 4000 }, low_memory: null, low_memory_minutes: 15 },
    projects: [
      { slug: "owner", repo: "owner/repo", in_flight: 2, in_flight_limit: 6, workers: [chantier(12)], queue: [], control: project().control, delivered: [] },
      { slug: "other", repo: "other/repo", in_flight: 1, in_flight_limit: 6, workers: [chantier(12)], queue: [], control: project().control, delivered: [] },
    ],
  });

  test("each project is drawn as a project snapshot, the machine said in it once", () => {
    const [owner, other] = projectsOf(machine());
    expect([owner?.slug, owner?.repo, other?.slug, other?.repo]).toEqual(["owner", "owner/repo", "other", "other/repo"]);
    for (const p of [owner, other]) {
      expect(p?.vps?.memory_available_mb).toBe(4000);
      expect((p as unknown as { built_at: number }).built_at).toBe(101);
      expect([p?.in_flight, p?.in_flight_limit, p?.sessions_busy, p?.max_workers]).toEqual([3, 6, 2, 3]);
      expect("projects" in (p ?? {}) || "machine" in (p ?? {})).toBe(false);
    }
    expect([owner?.project_in_flight, other?.project_in_flight]).toEqual([2, 1]);
    const [alone] = projectsOf({ repo: "owner/repo", workers: [] });
    expect([alone?.repo, alone?.slug]).toEqual(["owner/repo", ""]);
  });

  test("the filter keeps one project, or every one", () => {
    const projects = projectsOf(machine());
    expect(shownProjects(projects, "").map((p) => p.slug)).toEqual(["owner", "other"]);
    expect(shownProjects(projects, "other").map((p) => p.slug)).toEqual(["other"]);
    expect(shownProjects(projects, "gone").map((p) => p.slug)).toEqual(["owner", "other"]);
  });

  test("a project's figures come from its own address; a project alone asks as before", () => {
    expect(ofProject("delivered.json?pr=7", "other")).toBe("delivered.json?pr=7&project=other");
    expect(ofProject("measures.json", "a b")).toBe("measures.json?project=a%20b");
    expect(ofProject("delivered.json?pr=7", "")).toBe("delivered.json?pr=7");
  });

  test("two hues by their place in the machine file; a ninth starts the palette over; a project alone has none", () => {
    const nine = ["a", "b", "c", "d", "e", "f", "g", "h", "i"].map((slug) => ({ slug }));
    expect(nine.map((p) => hueOf(nine, p.slug))).toEqual([...HUES, HUES[0]]);
    expect(hueOf([{ slug: "owner" }], "owner")).toBeNull();
    expect(hueOf(nine.slice(0, 2), "gone")).toBeNull();
  });

  test("a project's colour and trigram chosen in its settings first (spec #157), its rank's and its slug without", () => {
    const two = [{ slug: "owner", look: { color: "brick", short: "ow" } }, { slug: "other" }];
    expect(HUE_NAMES).toEqual(["blue", "peach", "teal", "pink", "sand", "mint", "slate", "brick"]);
    expect(hueOf(two, "owner")).toBe(HUES[7]);
    expect(hueOf(two, "other")).toBe(HUES[1]);
    expect(hueOf([{ slug: "a", look: { color: "unknown", short: "a" } }, { slug: "b" }], "a")).toBe(HUES[0]);
    expect(hueOf([two[0]!], "owner")).toBeNull(); // a project alone: none
    expect(shortOf(two, "owner")).toBe("ow");
    expect(shortOf(two, "other")).toBe("other");
    expect(shortOf(two, "gone")).toBe("gone");
  });

  // The palette: 8 hues, each readable on its tinted ground (AA, 4.5:1) over the kit's dark
  // page and card grounds, none taken for a state's green, yellow, red or violet.
  const rgb = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  const lum = (c: number[]) => {
    const [r, g, b] = c.map((v) => v / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)) as [number, number, number];
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const contrast = (a: number[], b: number[]) => {
    const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p) as [number, number];
    return (x + 0.05) / (y + 0.05);
  };

  test("the pastels: 8, readable on their ground (AA), away from the states' colours", () => {
    expect(new Set(HUES).size).toBe(8);
    const share = HUE_GROUND_SHARE / 100;
    const states = { green: "#3ecf8e", yellow: "#db8e00", red: "#e5484d", violet: "#8e7cc3" };
    for (const ground of ["#171717", "#1f1f1f"]) {
      const g = rgb(ground);
      for (const hue of HUES) {
        const mixed = rgb(hue).map((v, i) => Math.round(v * share + (g[i] ?? 0) * (1 - share)));
        expect(contrast(rgb(hue), mixed)).toBeGreaterThanOrEqual(4.5);
      }
    }
    for (const hue of HUES)
      for (const state of Object.values(states)) expect(Math.hypot(...rgb(hue).map((v, i) => v - (rgb(state)[i] ?? 0)))).toBeGreaterThanOrEqual(45);
  });
});

describe("the local reading laid over the last full snapshot (spec tracerworks-dev#45)", () => {
  const ids = (body: SnapshotBody) => projectsOf(body).flatMap((p) => p.workers.map((w) => w.spec));

  test("a worker more: its card appears, its spec leaves the queue and Waiting, the counters follow", () => {
    const full = twoProjects({ queue: [queued(30)], waiting: { specs: [queued(30), queued(31)] } }, {});
    const local = {
      over: BOARD_T - 1,
      machine: { in_flight: 3, sessions: 2 },
      projects: [
        { slug: "owner", workers: [chantier(30)], in_flight: 1 },
        { slug: "other", workers: [] },
      ],
    };
    const out = laid(full, local, null);
    expect(ids(out)).toEqual([30]);
    const [owner] = projectsOf(out);
    expect(owner?.queue).toEqual([]);
    expect((owner?.waiting as { specs: unknown[] }).specs.map((s) => (s as { number: number }).number)).toEqual([31]);
    expect([owner?.in_flight, owner?.sessions_busy]).toEqual([3, 2]);
  });

  test("a worker less: its card leaves", () => {
    const full = twoProjects({ workers: [chantier(12)] }, { workers: [chantier(24)] });
    const out = laid(full, { over: BOARD_T - 1, projects: [{ slug: "owner", workers: [] }, { slug: "other", workers: [chantier(24)] }] }, null);
    expect(ids(out)).toEqual([24]);
  });

  test("a project alone: its workers replaced the same way, its gauges read since", () => {
    const full: SnapshotBody = { ...project({ workers: [chantier(12)] }), built_at: BOARD_T, generated_at: BOARD_T - 1, vps: { memory_available_mb: 1024, memory_total_mb: 4096 } };
    const out = laid(full, { over: BOARD_T - 1, in_flight: 0, workers: [] }, { read_at: BOARD_T + 5, vps: { memory_available_mb: 3072, memory_total_mb: 4096 } });
    expect(ids(out)).toEqual([]);
    expect(out.vps).toEqual({ memory_available_mb: 3072, memory_total_mb: 4096, read_at: BOARD_T + 5 });
  });

  test("a worker's PR, its CI and the rest of the snapshot are the full snapshot's, kept", () => {
    const full = twoProjects({ workers: [chantier(12, { pull_request: { number: 121, ci: "running" } })], delivered: [] }, {});
    const out = overlay(full, { over: BOARD_T, projects: [{ slug: "owner", workers: [chantier(12, { pull_request: { number: 121, ci: "running" } })] }] }, null);
    expect(projectsOf(out)[0]?.control).toEqual(projectsOf(full)[0]?.control);
    expect(projectsOf(out)[0]?.delivered).toEqual([]);
  });

  test("a local reading made over an older full snapshot is not laid over a newer one: its PRs would come back", () => {
    const full = twoProjects({ workers: [chantier(12)] }, { workers: [chantier(24)] });
    const none = { projects: [{ slug: "owner", workers: [] }, { slug: "other", workers: [] }] };
    expect(ids(laid(full, { ...none, over: BOARD_T - 60 }, null))).toEqual([12, 24]);
    expect(ids(laid(full, { ...none, over: null }, null))).toEqual([12, 24]);
    expect(ids(laid(full, { ...none, over: BOARD_T + 60 }, null))).toEqual([]);
  });

  test("the gauges are laid whatever the local reading, said read at their reading", () => {
    const full = twoProjects({}, {});
    const out = laid(full, null, { read_at: BOARD_T + 20, vps: { cpu_percent: 40 } });
    expect(out.machine?.vps).toEqual({ cpu_percent: 40, read_at: BOARD_T + 20 });
    expect(laid(full, null, null)).toBe(full);
  });

  test("a local reading read whole (`local.json`) is split as the stream says it: its gauges apart", () => {
    const alone = splitGauges({ over: 1, read_at: 9, workers: [], vps: { cpu_percent: 3 } } as never);
    expect(alone.local).toEqual({ over: 1, read_at: 9, workers: [] });
    expect(alone.gauges).toEqual({ read_at: 9, vps: { cpu_percent: 3 } });
    const several = splitGauges({ over: 1, read_at: 9, machine: { sessions: 2, vps: { cpu_percent: 5 } }, projects: [] } as never);
    expect(several.local.machine).toEqual({ sessions: 2 });
    expect(several.gauges.vps).toEqual({ cpu_percent: 5 });
  });
});

describe("the star (#1875, #1877)", () => {
  type Sent = ReturnType<typeof starRequest>;
  const ok = async () => ({ ok: true, status: 200, text: async () => "" });

  test("starred: on; a snapshot from before #1875: off", () => {
    expect(starOn({ number: 1, is_starred: true })).toBe(true);
    expect(starOn({ number: 3 })).toBe(false);
  });

  test("a click posts the star with the action header, and shows it at once (#1877)", async () => {
    const pending: PendingStars = {};
    const sent: Sent[] = [];
    const drawn: boolean[] = [];
    const card = { number: 42, is_starred: false };
    const clicked = starClick(
      pending,
      42,
      false,
      async (r) => {
        sent.push(r);
        return ok();
      },
      () => drawn.push(starOn(card, pending)),
      1000,
    );
    expect(drawn[0]).toBe(true);
    await clicked;
    expect(sent).toHaveLength(1);
    expect([sent[0]?.method, sent[0]?.headers["X-Agentctl-Action"], sent[0]?.headers["Content-Type"]]).toEqual(["POST", "star", "application/json"]);
    expect(JSON.parse(sent[0]?.body ?? "")).toEqual({ number: 42, is_starred: true });
    expect(starOn(card, pending)).toBe(true);
    settleStars(pending, { queue: [], waiting: { bugs: [{ number: 42, is_starred: false }] } }, 1010);
    expect(starOn(card, pending)).toBe(true);
    settleStars(pending, { queue: [], waiting: { bugs: [{ number: 42, is_starred: true }] } }, 1020);
    expect(pending).toEqual({});
  });

  test("a click that fails puts the state back and says why, a while", async () => {
    const refusals = [async () => ({ ok: false, status: 409, text: async () => "#42 is closed\n" }), async () => Promise.reject(new Error("network down"))];
    for (const send of refusals) {
      const pending: PendingStars = {};
      const card = { number: 42, is_starred: true };
      await starClick(pending, 42, true, send, () => {}, 1000);
      expect(starOn(card, pending)).toBe(true);
      expect(pending[42]?.error).toMatch(/^star not saved: (HTTP 409 #42 is closed|network down)$/);
      settleStars(pending, { queue: [card], waiting: {} }, 1010);
      expect(pending[42]?.error).toBeDefined();
      settleStars(pending, { queue: [card], waiting: {} }, 1016);
      expect(pending[42]).toBeUndefined();
    }
  });

  test("a click held past 150 s without the snapshot agreeing is dropped", () => {
    const pending: PendingStars = { 7: { on: true, at: 1000 } };
    settleStars(pending, { queue: [{ number: 7, is_starred: false }] }, 1100);
    expect(pending[7]).toBeDefined();
    settleStars(pending, { queue: [{ number: 7, is_starred: false }] }, 1151);
    expect(pending[7]).toBeUndefined();
  });

  test("a star of a project is asked for that project", () => {
    expect(JSON.parse(starRequest(42, true, "other").body)).toEqual({ number: 42, is_starred: true, project: "other" });
    expect(JSON.parse(starRequest(42, true).body)).toEqual({ number: 42, is_starred: true });
  });
});

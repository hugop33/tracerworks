/**
 * Factory's rules (#1824), ported proof by proof from the page's
 * `dashboard.test.mjs` (spec tracerworks-dev#130): the column of a
 * chantier, its edge, its state line, the banner, a PR's CI, Delivered, the
 * merge queue's words, the queue's order.
 */
import { describe, expect, test, vi } from "vitest";

import { inMinutes } from "@/live/time";
import type { Delivered, Issue, Job, MergeQueue, Project, PullRequest, Run, Runner, RunnerJob, Worker } from "@/live/types";

import * as K from "./kanban";
import { chantier, project, calmControl } from "./testing";

describe("the sessions and the workers counted", () => {
  test("sessions held by a resting merge-queue worker stay visible outside development", () => {
    const data = project({
      order: [
        { role: "development" },
        { role: "development" },
      ],
      workers: [chantier(2102, { state: "idle", phase: "merge_queue" }), chantier(2121)],
    });
    expect(K.sessionCount(data)).toBe(2);
    expect(K.workingCount(data)).toBe(1);
    expect(K.statusLine(chantier(2102, { phase: "merge_queue", state: "idle", session_occupied: true, session_hold_reason: "1 uncommitted file(s)" }))).toEqual({
      word: "session occupied",
      tone: "",
      why: "1 uncommitted file(s)",
    });
    expect(K.statusLine(chantier(2102, { phase: "merge_queue", state: "parked", session_occupied: false }))).toBeNull();
    expect(K.sessionCount(project({ order: [] }))).toBe(0);
    expect(K.sessionCount(project({ order: null }))).toBeNull();
    expect(K.workingCount(project({ workers: [] }))).toBe(0);
    expect(K.workingCount(project({ workers: [], sessions_readable: false }))).toBeNull();
    const parked = project({ ...data, order: [{ role: "ci" }, { role: "development" }] });
    expect(K.sessionCount(parked)).toBe(1);
    expect(K.queueSays(project({ ...parked, in_flight: 5, in_flight_limit: 6, max_workers: 2 }))).toBe("starts at the next pass");
  });
});

describe("a chantier's column, edge and state line", () => {
  test("each phase has its column, said one by one; a done chantier has none (#142)", () => {
    const at = (phase: string | undefined) => K.columnOf(chantier(1, { phase }));
    expect(at("light_check")).toBe("check");
    expect(at("merge_queue")).toBe("mq");
    for (const phase of ["development", "human", "blocked", "parked", "queued", undefined]) expect(at(phase)).toBe("dev");
    expect(at("done")).toBeNull();
  });

  test("a merged chantier waiting for its cleaning leaves the board and is not counted working (#142)", () => {
    const merged = chantier(2982, { phase: "done", state: "active", phase_text: "done (PR #3008 merged)" });
    const data = project({ workers: [merged, chantier(2121)] });
    for (const col of ["dev", "check", "mq"] as const) expect(K.inColumn(data, col).map((w) => w.spec)).not.toContain(2982);
    expect(K.inColumn(data, "dev").map((w) => w.spec)).toEqual([2121]);
    expect(K.workingCount(data)).toBe(1);
  });

  test("a phase the table does not know is shown in development, and said once in the console", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    try {
      expect(K.columnOf(chantier(1, { phase: "some_new_phase" }))).toBe("dev");
      expect(K.columnOf(chantier(2, { phase: "some_new_phase" }))).toBe("dev");
      expect(warn).toHaveBeenCalledTimes(1);
      expect(String(warn.mock.calls[0]?.[0])).toContain("some_new_phase");
    } finally {
      warn.mockRestore();
    }
  });

  test("a card's edge: green while its worker works, violet when it waits for the operator, red when blocked", () => {
    expect(K.toneOf(chantier(1))).toBe("work");
    expect(K.toneOf(chantier(1, { state: "asking", asking: "may I?" }))).toBe("you");
    expect(K.toneOf(chantier(1, { blocked_by: { number: 9, reason: "which one?" } }))).toBe("you");
    expect(K.toneOf(chantier(1, { phase: "human", state: "idle" }))).toBe("you");
    expect(K.toneOf(chantier(1, { phase: "blocked", state: "dead" }))).toBe("bad");
    expect(K.toneOf(chantier(1, { state: "idle" }))).toBe("");
    expect(K.toneOf(chantier(1, { phase: "light_check" }))).toBe("");
  });

  test("the state line only in development (the ticket worked on) or when something is wrong", () => {
    const working = K.statusLine(chantier(1, { current_ticket: { number: 12, title: "the tiles" } }));
    expect([working?.word, working?.why]).toEqual(["", "#12 the tiles"]);
    expect(K.statusLine(chantier(1, { phase: "light_check", phase_reason: "PR #7, CI running" }))).toBeNull();
    expect(K.statusLine(chantier(1, { phase: "merge_queue", state: "parked" }))).toBeNull();
    const asking = K.statusLine(chantier(1, { phase: "light_check", state: "asking", asking: "Bash: rm x" }));
    expect([asking?.word, asking?.why]).toEqual(["waits for you", "Bash: rm x"]);
    const dead = K.statusLine(chantier(1, { phase: "blocked", state: "dead", phase_reason: "its window has no provider" }));
    expect([dead?.word, dead?.why]).toEqual(["blocked", "its window has no provider"]);
    const parked = K.statusLine(chantier(1, { phase: "parked", state: "parked", phase_text: "parked (set aside for #3)" }));
    expect([parked?.word, parked?.why]).toEqual(["", "parked (set aside for #3)"]);
  });

  test("a chantier the merge queue's lock holds sits in the merge queue, saying whose merge it waits for", () => {
    const held = chantier(1, {
      phase: "parked",
      state: "parked",
      phase_reason: "waits for #812 to merge",
      phase_text: "parked (waits for #812 to merge)",
      chain: { parent: 800, held_for: 812 },
    });
    expect(K.columnOf(held)).toBe("mq");
    expect(K.columnOf({ ...held, chain: { parent: 800, held_for: null } })).toBe("dev");
    expect(K.columnOf(chantier(1, { phase: "parked", state: "parked", chain: null }))).toBe("dev");
    expect(K.toneOf(held)).toBe("");
    expect(K.statusLine(held)).toEqual({ word: "", tone: "", why: "parked (waits for #812 to merge)" });
    expect(K.needsOf(project({ workers: [held], control: calmControl() }))).toEqual([]);
  });

  test("In development: the chantiers that work on top, those that wait for something else under « waiting »", () => {
    const working = chantier(1, { current_ticket: { number: 12, title: "the tiles" } });
    const forMerge = chantier(2859, {
      state: "stopped",
      phase: "parked",
      role: "set_aside",
      phase_text: "parked (set aside for #2857: #2861 waits for #2858 (#2857) to merge)",
      waits: { ticket: 2861, blocker: 2858, spec: 2857 },
    });
    const forRed = chantier(3, { state: "stopped", phase: "parked", phase_text: "parked (set aside for #9)" });
    const red = chantier(4, { state: "parked", phase: "parked", phase_text: "parked (PR #7 red, not resumed yet)" });
    const ended = chantier(5, { state: "stopped", phase: "parked", phase_text: "parked (session ended)" });
    const resting = chantier(6, { state: "idle", phase: "development", waits: { ticket: 61, blocker: 70, spec: 70 } });
    const asking = chantier(7, { state: "asking", asking: "may I?", phase: "human" });
    const human = chantier(8, { state: "idle", phase: "human", blocked_by: { number: 81, reason: "which one?" } });
    const idle = chantier(10, { state: "idle" });
    for (const w of [forMerge, forRed, red, ended, resting]) expect(K.waitsInDev(w)).toBe(true);
    for (const w of [working, asking, human, idle]) expect(K.waitsInDev(w)).toBe(false);
    expect(K.toneOf(asking)).toBe("you");
    const items = [working, forMerge, asking, red, idle].map((x, i) => ({ i, x }));
    const { top, waiting } = K.devSplit(items);
    expect(top.map((i) => i.x.spec)).toEqual([1, 7, 10]);
    expect(waiting.map((i) => i.x.spec)).toEqual([2859, 4]);
  });

  test("a waiting card says in plain text what it waits for, its numbers to link", () => {
    const w = chantier(2859, { state: "stopped", phase: "parked", phase_text: "parked (set aside for #2857: …)", waits: { ticket: 2861, blocker: 2858, spec: 2857 } });
    const line = K.statusLine(w);
    expect(line?.why).toBe("#2861 waits for #2858 (#2857) to merge");
    expect(line?.waits).toEqual({ ticket: 2861, blocker: 2858, spec: 2857 });
    expect(K.statusLine(chantier(6, { state: "idle", waits: { ticket: 61, blocker: 70, spec: 70 } }))?.why).toBe("#61 waits for #70 to merge");
  });

  test("a card says the chantier state in the words of status (#1729); set aside, for whom", () => {
    expect(K.stateOf(chantier(1, { phase: "human", phase_text: "waits for a human (permission: Bash command: rm x)", state: "asking" }))).toEqual({
      mark: "blocked",
      look: "blocked",
      text: "waits for a human (permission: Bash command: rm x)",
    });
    expect(K.stateOf(chantier(1, { phase: "light_check", phase_text: "light check (PR #7)", state: "idle" }))).toEqual({
      mark: "checking",
      look: "ci",
      text: "light check (PR #7)",
    });
    expect(K.stateOf(chantier(1, { phase: null, state: "idle" })).text).toBe("idle");
    expect(K.stateOf(chantier(1, { phase: null, state: "stopped", role: "set_aside", set_aside: { for: 1233 } }))).toEqual({
      mark: "parked",
      look: "parked",
      text: "set aside for #1233",
    });
    expect(K.stateOf(chantier(1, { phase: null, state: "parked", role: "ci" })).text).toBe("parked (CI)");
  });
});

describe("the banner", () => {
  test("nothing to do when nothing waits for the operator", () => {
    expect(K.needsOf(project({ workers: [chantier(1), chantier(2, { phase: "light_check", state: "parked" })], control: calmControl() }))).toEqual([]);
  });

  test("it lists a question, a needs-human, a red CI, a runner off line — one line each", () => {
    const control = calmControl({
      pull_requests: [pull(70, "failure", { title: "red one" }), pull(71, "running", { title: "running" })],
      runners: [
        { name: "vps-1", status: "online", busy: false },
        { name: "vps-2", status: "offline", busy: false },
      ],
    });
    const needs = K.needsOf(
      project({
        workers: [
          chantier(1, { state: "asking", asking: "Bash: rm x" }),
          chantier(2),
          chantier(3, { blocked_by: { number: 30, reason: "which template?" } }),
          chantier(4, { phase: "blocked", state: "dead" }),
        ],
        control,
      }),
    );
    expect(needs.map((n) => [n.num, n.title, n.why, n.tone])).toEqual([
      ["#1", "chantier 1", "Bash: rm x", "you"],
      ["#3", "chantier 3", "#30 : which template?", "you"],
      ["#4", "chantier 4", "blocked", "bad"],
      ["PR #70", "red one", "CI red, no worker", "bad"],
      ["vps-2", "", "runner off line", "bad"],
    ]);
    expect(needs.map((n) => n.open?.kind)).toEqual(["work", "work", "work", "pr", "runner"]);
  });

  const NOW_S = 1790400000;
  const redPull = (number: number, extra: Partial<PullRequest> = {}) =>
    pull(number, "failure", { title: `red ${number}`, red_owner: null, red_unowned_since: NOW_S - 60, ...extra });
  const redWorld = (pulls: PullRequest[], workers: Worker[] = [], extra: Partial<Project> = {}) =>
    project({ generated_at: NOW_S, red_unowned_minutes: 15, workers, control: calmControl({ pull_requests: pulls }), ...extra });
  const onPull = (spec: number, number: number, extra: Partial<Worker> = {}) => chantier(spec, { pull_request: { number, ci: "failure" }, ...extra });

  test("it stays calm for a red its worker, its parking or its re-run holds", () => {
    for (const owner of ["worker", "parked", "machine"])
      expect(K.needsOf(redWorld([redPull(70, { red_owner: owner, red_unowned_since: null })], [onPull(1, 70)]))).toEqual([]);
    expect(K.needsOf(redWorld([redPull(70, { red_owner: "machine", red_unowned_since: null })]))).toEqual([]);
  });

  test("a red nobody holds enters past the threshold, with how long its worker rests", () => {
    const resting = (since: number) => redWorld([redPull(70, { red_unowned_since: NOW_S - since })], [onPull(1, 70, { state: "idle" })]);
    expect(K.needsOf(resting(14 * 60))).toEqual([]);
    const needs = K.needsOf(resting(20 * 60));
    expect(needs.map((n) => [n.num, n.title, n.why, n.tone])).toEqual([["PR #70", "red 70", "CI red, its worker at rest for 20 min", "bad"]]);
    expect(needs[0]?.open?.kind).toBe("pr");
    expect(K.needsOf(resting(135 * 60))[0]?.why).toBe("CI red, its worker at rest for 2 h 15 min");
    const stopped = redWorld([redPull(70, { red_unowned_since: NOW_S - 30 * 60 })], [onPull(1, 70, { state: "stopped", phase: "parked" })]);
    expect(K.needsOf(stopped)[0]?.why).toBe("CI red, its worker stopped for 30 min");
  });

  test("a red without a worker is the operator's at once; the threshold is a setting", () => {
    expect(K.needsOf(redWorld([redPull(70, { red_unowned_since: NOW_S })])).map((n) => [n.num, n.why])).toEqual([["PR #70", "CI red, no worker"]]);
    const world = (minutes: number) =>
      redWorld([redPull(70, { red_unowned_since: NOW_S - 6 * 60 })], [onPull(1, 70, { state: "idle" })], { red_unowned_minutes: minutes });
    expect(K.needsOf(world(5))).toHaveLength(1);
    expect(K.needsOf(world(10))).toHaveLength(0);
  });

  test("a red whose resumes are exhausted enters at once, with the gesture that resumes it", () => {
    const why = "PR #70 red, resumes exhausted — needs someone (tracerworks start 1)";
    const parked = { state: "parked", phase: "parked", phase_reason: why };
    const needs = K.needsOf(redWorld([redPull(70, { red_exhausted: true, red_unowned_since: NOW_S - 60 })], [onPull(1, 70, parked)]));
    expect(needs.map((n) => [n.num, n.why, n.tone])).toEqual([["PR #70", why, "bad"]]);
    expect(K.needsOf(redWorld([redPull(70, { red_exhausted: false, red_unowned_since: NOW_S - 60 })], [onPull(1, 70, parked)]))).toEqual([]);
  });

  test("a red whose worker the banner already lists is not said twice", () => {
    const needs = K.needsOf(redWorld([redPull(70, { red_unowned_since: NOW_S - 3600 })], [onPull(1, 70, { state: "asking", asking: "Bash: rm x" })]));
    expect(needs.map((n) => n.num)).toEqual(["#1"]);
  });

  test("GitHub unreadable is never taken for calm (counter-proof)", () => {
    const needs = K.needsOf(project({ workers: [], control: calmControl({ pull_requests: null, runners: null }) }));
    expect(needs.map((n) => n.why)).toEqual(["pull requests unknown (GitHub unreadable)", "runners unknown (GitHub unreadable)"]);
  });

  test("the memory low for 16 min enters, with its three largest processes and their worker; for 10 min, or not low, calm", () => {
    const low = (minutes: number) =>
      project({
        generated_at: NOW_S,
        low_memory_minutes: 15,
        low_memory: {
          since: NOW_S - minutes * 60,
          top: [
            { name: "pytest", mb: 2048, spec: 12 },
            { name: "node", mb: 1536, spec: null },
            { name: "claude", mb: 1024, spec: 24 },
          ],
        },
      });
    expect(K.needsOf(low(16)).map((n) => [n.num, n.why])).toEqual([["VPS", "memory low for 16 min: pytest 2.0 GB #12 · node 1.5 GB · claude 1.0 GB #24"]]);
    expect(K.needsOf(low(10))).toEqual([]);
    expect(K.needsOf(project({ low_memory: null }))).toEqual([]);
  });
});

const job = (state: string, name = "tests (pytest)"): Job => ({ name, state, runner: state === "running" ? "vps-1" : null });
const pull = (number: number, ci: PullRequest["ci"], extra: Partial<PullRequest> = {}): PullRequest => ({
  number,
  title: `PR ${number}`,
  url: `https://github.com/o/r/pull/${number}`,
  ci,
  reds: 0,
  red_owner: null,
  ...extra,
});

describe("a PR's CI on a card (#2058)", () => {
  test("a red its worker holds: no dots, only the count of reds", () => {
    for (const owner of ["worker", "parked", "machine"]) {
      const out = K.prCi(pull(70, "failure", { ci_jobs: [job("success"), job("failure")], reds: 2, red_owner: owner }));
      expect(out).toEqual({ marks: null, plain: false, reds: { n: 2, before: false } });
    }
    expect(K.prCi(pull(70, "failure", { ci_jobs: [job("failure")], reds: 1, red_owner: "worker" })).reds).toEqual({ n: 1, before: false });
  });

  test("a new CI shows its dots, and the reds before it", () => {
    const out = K.prCi(pull(70, "running", { ci_jobs: [job("success"), job("running")], reds: 2 }));
    expect(out.marks?.dots).toHaveLength(2);
    expect(out.reds).toEqual({ n: 2, before: true });
  });

  test("a red nobody holds keeps its red dots, with its count", () => {
    const out = K.prCi(pull(70, "failure", { ci_jobs: [job("success"), job("failure")], reds: 3 }));
    expect(out.marks?.dots).toEqual(["ok", "ko"]);
    expect(out.reds).toEqual({ n: 3, before: false });
  });

  test("no red: the dots as before, nothing new; no job: the plain CI state", () => {
    const out = K.prCi(pull(70, "running", { ci_jobs: [job("running")] }));
    expect(out.marks?.dots).toHaveLength(1);
    expect(out.reds).toBeNull();
    expect(K.prCi(pull(70, "queued", { ci_jobs: [] }))).toEqual({ marks: null, plain: true, reds: null });
  });

  test("a PR rerun green has no red dot: its jobs are the last attempt's (#2079)", () => {
    const jobs = [...Array.from({ length: 9 }, () => job("success")), job("success", "integration (1/2)"), job("success", "integration (2/2)")];
    const out = K.prCi(pull(70, "success", { ci_jobs: jobs }));
    expect(out.marks?.dots.filter((d) => d === "ko")).toHaveLength(0);
    expect([out.marks?.ok, out.marks?.total]).toEqual([11, 11]);
  });

  test("a dot a job, the count of green ones, skipped jobs left out; each job in the detail", () => {
    const out = K.ciMarks([job("success"), job("success"), job("success"), job("running"), job("waiting"), job("skipped")]);
    expect(out?.dots).toEqual(["ok", "ok", "ok", "run", ""]);
    expect([out?.ok, out?.total]).toEqual([3, 5]);
    expect(out?.tip).toBe(
      "tests (pytest): green\ntests (pytest): green\ntests (pytest): green\ntests (pytest): running · vps-1\ntests (pytest): waiting",
    );
    expect(K.ciMarks([job("failure")])).toMatchObject({ dots: ["ko"], ok: 0, total: 1 });
  });

  test("« 0/1 » while only `changes` exists; no job at all draws nothing", () => {
    expect(K.ciMarks([job("running", "changes (which jobs this change needs)")])).toMatchObject({ ok: 0, total: 1 });
    expect(K.ciMarks([])).toBeNull();
    expect(K.ciMarks(null)).toBeNull();
    expect(K.ciMarks([job("skipped")])).toBeNull();
  });

  test("past 12 jobs the dots fold into one bar by state; at 12 they stay dots", () => {
    expect(K.KANBAN_FOLD).toBe(12);
    expect(K.ciMarks(Array.from({ length: 12 }, () => job("success")))?.folded).toBeNull();
    const twenty = [...Array(9).fill("success"), ...Array(4).fill("running"), "failure", ...Array(6).fill("waiting")].map((s: string) => job(s));
    const out = K.ciMarks(twenty);
    expect(out?.folded).toEqual([
      ["ok", 9],
      ["run", 4],
      ["ko", 1],
      ["", 6],
    ]);
    expect([out?.ok, out?.total]).toEqual([9, 20]);
  });
});

const NOW = 1_792_900_000;
const HOUR = 3600;
const pr = (number: number, hoursAgo: number, state = "prod"): Delivered => ({
  kind: "pr",
  number,
  title: `PR ${number}`,
  url: `u${number}`,
  at: NOW - hoursAgo * HOUR,
  prod: { state },
});
const deploy = (hoursAgo: number): Delivered => ({ kind: "deploy", number: 0, title: "prod", url: `d${hoursAgo}`, at: NOW - hoursAgo * HOUR });
const nums = (ds: readonly Delivered[]) => ds.map((d) => d.number);

describe("Delivered (spec tracerworks-dev#38)", () => {
  test("two groups by their marks: not in prod yet (and unknown) first, then in prod, each by merge date", () => {
    const out = K.deliveredRows([pr(1, 10), deploy(5), pr(2, 4, "not_yet"), pr(3, 1, "unknown"), deploy(20), pr(4, 30)], NOW);
    expect(nums(out.waiting)).toEqual([3, 2]);
    expect(nums(out.shipped)).toEqual([1, 4]);
    expect([out.pending, out.count, out.older]).toEqual([2, 4, 0]);
    expect(out.last?.url).toBe("d5");
  });

  test("a merge under a deployment that does not carry it is still not in prod", () => {
    expect(nums(K.deliveredRows([deploy(0.5), pr(1, 1, "not_yet")], NOW).waiting)).toEqual([1]);
    expect(K.deliveredRows([pr(1, 2, "prod")], NOW).pending).toBe(0);
    const bare: Delivered = { kind: "pr", number: 9, title: "x", url: "u9", at: NOW - HOUR };
    expect(nums(K.deliveredRows([deploy(0.5), bare], NOW).waiting)).toEqual([9]);
  });

  test("48 h of merges; its latest deployment, however old", () => {
    const out = K.deliveredRows([pr(1, 2, "not_yet"), pr(2, 47.9, "not_yet"), pr(3, 48), deploy(60), deploy(70)], NOW);
    expect(nums(out.waiting)).toEqual([1, 2]);
    expect(out.shipped).toEqual([]);
    expect(out.count).toBe(2);
    expect(out.last?.url).toBe("d60");
    expect(K.deliveredRows([pr(1, 1)], NOW).last).toBeNull();
  });

  test("every merge of the 48 hours, those not in prod yet first, none said « older » (spec #147)", () => {
    const many = Array.from({ length: 20 }, (_, i) => pr(i + 1, i + 1, i >= 10 ? "not_yet" : "prod"));
    const out = K.deliveredRows(many, NOW);
    expect(nums(out.waiting)).toEqual([11, 12, 13, 14, 15, 16, 17, 18, 19, 20]);
    expect(nums(out.shipped)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
    expect([out.older, out.count, out.pending]).toEqual([0, 20, 10]);
  });

  test("a project without prod: its merges under « merged », after the others, all of them", () => {
    const none = Array.from({ length: 4 }, (_, i) => pr(100 + i, i + 1, "none"));
    const out = K.deliveredRows([...Array.from({ length: 14 }, (_, i) => pr(i + 1, i + 1, "prod")), ...none], NOW);
    expect(nums(out.merged)).toEqual([100, 101, 102, 103]);
    expect(out.older).toBe(0);
  });

  test("a line reads in specs: a chantier's merge names its spec, a pull request of no chantier « PR #n »", () => {
    expect(K.deliveredName({ ...pr(2870, 1), title: "stats: agents tab (#2860)", spec: 2859, spec_title: "Spec — Stats, Agents" })).toEqual({
      num: "#2859",
      pr: false,
      title: "Stats, Agents",
    });
    expect(K.deliveredName({ ...pr(2871, 1), title: "Spec — Stats, Agents", spec: 2859, spec_title: null }).title).toBe("Stats, Agents");
    expect(K.deliveredName({ ...pr(2866, 1), title: "tracerworks: switch on…", spec: null })).toEqual({ num: "#2866", pr: true, title: "tracerworks: switch on…" });
    expect(K.deliveredName({ ...pr(812, 1), title: "PR 812" })).toMatchObject({ num: "#812", pr: true });
    expect(K.deliveredName({ ...deploy(1), number: 300, title: "Deploy" })).toEqual({ num: "#300", pr: false, title: "Deploy" });
  });
});

describe("a chantier's panel (#1819) and the merge queue's words", () => {
  test("the section of the card's column comes first; the others keep their fixed order", () => {
    expect(K.SECTIONS).toEqual(["work", "tickets", "ci", "mq", "story", "spec"]);
    expect(K.sectionsFor("queue", false)).toEqual(["tickets", "work", "ci", "mq", "story", "spec"]);
    expect(K.sectionsFor("dev", false)).toEqual(["work", "tickets", "ci", "mq", "story", "spec"]);
    expect(K.sectionsFor("check", false)).toEqual(["ci", "work", "tickets", "mq", "story", "spec"]);
    expect(K.sectionsFor("mq", true)).toEqual(["ci", "work", "tickets", "mq", "story", "spec"]);
    expect(K.sectionsFor("mq", false)).toEqual(["mq", "work", "tickets", "ci", "story", "spec"]);
    for (const col of ["queue", "dev", "check", "mq"] as const)
      for (const inTest of [true, false]) {
        const order = K.sectionsFor(col, inTest);
        expect(new Set(order).size).toBe(6);
        expect(order.slice(1)).toEqual(K.SECTIONS.filter((k) => k !== order[0]));
      }
  });

  const queue = (testing: number | null, ...waiting: number[]): MergeQueue => ({
    testing: testing ? { pull: testing } : null,
    waiting: waiting.map((p) => ({ pull: p })),
  });

  test("a pull request's place: in test, its place in line, or not in it", () => {
    const q = queue(10, 11, 12, 13);
    expect([10, 11, 12, 13, 14, null].map((n) => K.queuePlace(q, n))).toEqual(["test", 0, 1, 2, null, null]);
    expect(K.queuePlace(null, 10)).toBeNull();
  });

  test("its place said in words: in test, the PRs ahead, or next", () => {
    expect(K.queueLine(queue(10, 11, 12), 10)).toBe("in test: its full suite runs");
    expect(K.queueLine(queue(10, 11, 12), 11)).toBe("2nd in line: tested after the PR in test");
    expect(K.queueLine(queue(10, 11, 12), 12)).toBe("3rd in line: tested after the 1 PR ahead and the PR in test");
    expect(K.queueLine(queue(null, 11, 12, 13), 13)).toBe("3rd in line: tested after the 2 PRs ahead");
    expect(K.queueLine(queue(null, 11), 11)).toBe("1st in line: tested after nothing — next to be tested");
    expect(K.queueLine(queue(10), 99)).toBe("not in the merge queue");
  });

  test("entered on an earlier head's green (#1844) or file tree (spec tracerworks-dev#81); rechecked by the light lane (#69); a run cancelled (#2109)", () => {
    const q: MergeQueue = { testing: { pull: 10, reused_from: "abcdef0123456789" }, waiting: [{ pull: 11, reused_from: "0123456789abcdef" }] };
    expect(K.queueLine(q, 10)).toBe("in test: its full suite runs — entered on the light lane of abcdef01 (same code diff)");
    expect(K.queueLine(q, 11)).toBe("2nd in line: tested after the PR in test — entered on the light lane of 01234567 (same code diff)");
    expect(K.queueLine({ testing: { pull: 10, reused_from: "abcdef0123456789", reused_by: "same file tree" }, waiting: [] }, 10)).toBe(
      "in test: its full suite runs — entered on the light lane of abcdef01 (same file tree)",
    );
    expect(K.queueLine({ testing: { pull: 10, light: { by: [3, 4] } }, waiting: [] }, 10)).toBe(
      "in test: rechecked by the light lane — the base moved by light PRs (#3, #4), no second full suite",
    );
    const run = "https://github.com/o/r/actions/runs/41044208987";
    const c: MergeQueue = { testing: { pull: 10, cancelled: null }, waiting: [{ pull: 11, cancelled: { url: run } }, { pull: 12, cancelled: null }] };
    expect(K.queueLine(c, 11)).toBe("2nd in line: tested after the PR in test — its run 41044208987 cancelled: the queue reruns everything at its turn");
    expect(K.queueLine(c, 12)).toBe("3rd in line: tested after the 1 PR ahead and the PR in test");
    expect(K.queueLine(c, 10)).toBe("in test: its full suite runs");
  });
});

describe("the queue and Waiting on GitHub", () => {
  const spec = (number: number, extra: Partial<Issue> = {}): Issue => ({ number, title: `spec ${number}`, ...extra });

  test("the queue says it starts at the next pass under the limit, else waits for a place, or a session", () => {
    expect(K.queueSays(project({ in_flight: 2, in_flight_limit: 6, max_workers: 2, sessions_busy: 1 }))).toBe("starts at the next pass");
    expect(K.queueSays(project({ in_flight: 6, in_flight_limit: 6, max_workers: 2, sessions_busy: 1 }))).toBe("waits for a place: 6 in flight, the limit reached");
    expect(K.queueSays(project({ in_flight: 2, in_flight_limit: 6, max_workers: 2, sessions_busy: 2 }))).toBe("waits for a session: 2/2 busy");
    expect(K.queueSays(project({ in_flight: null, in_flight_limit: 6 }))).toBe("");
  });

  test("the specs waiting for a place head the queue in their rank, then priority, then the rest", () => {
    const q = [spec(1), spec(2, { prioritized: true }), spec(3, { place_wait: { rank: 2, since: 0 } }), spec(4, { place_wait: { rank: 1, since: 0 } })];
    expect(K.queueOrder(q).map((s) => s.number)).toEqual([4, 3, 2, 1]);
  });

  test("a spec waiting for a place says it, its rank and since when; the others nothing", () => {
    expect(K.placeWaitText(spec(1, { place_wait: { rank: 1, since: NOW - 40 * 60 } }), NOW)).toBe("waits for a place · 1st · 40 min");
    expect(K.placeWaitText(spec(1), NOW)).toBe("");
  });

  test("the queues of several projects as the relauncher would take them: priority, the fewest in flight, the machine file's order", () => {
    const merged = K.queueMerged([
      { queue: [spec(1), spec(2)], load: 2 },
      { queue: [spec(10), spec(11, { prioritized: true })], load: 1 },
    ]);
    expect(merged.map((o) => [o.at, o.spec.number])).toEqual([
      [1, 11],
      [0, 1],
      [1, 10],
      [0, 2],
    ]);
  });

  test("a column a nature, in order, each with its count and its line; absent: empty; unreadable: unknown", () => {
    const cols = K.waitingColumns({ specs: [spec(1)], bugs: [spec(2), spec(3)] });
    expect(cols?.map((c) => [c.key, c.name, c.items.length])).toEqual([
      ["specs", "Specs ready", 1],
      ["bugs", "Bugs", 2],
      ["tasks", "Tasks", 0],
      ["ideas", "Ideas", 0],
      ["to_sort", "To sort", 0],
    ]);
    expect(cols?.[0]?.hint).toBe("to launch on your word");
    expect(K.waitingColumns(null)).toBeNull();
    expect(K.waitingColumns([])).toBeNull();
  });

  test("a row shows the labels its column does not already say, as the project file names them", () => {
    const said = ["bug", "idea", "ready-for-agent", "spec", "task", "ticket"];
    expect(K.usefulLabels(["spec", "ready-for-agent", "effort-medium", "bug", "needs-human"], said)).toEqual(["effort-medium", "needs-human"]);
    expect(K.usefulLabels(["kind:spec", "go", "p1"], ["go", "kind:spec"])).toEqual(["p1"]); // another project's names
    expect(K.usefulLabels(["spec", "p1"], null)).toEqual(["spec", "p1"]); // a snapshot from before: every label shown
    expect(K.usefulLabels(null, said)).toEqual([]);
  });
});

describe("a worker's level (#2252)", () => {
  const side = (asked: string | null, seen: string | null, extra = {}) => ({ asked, seen, differs: false, ...extra });

  test("asked and sent alike: one value; a gap: both, red", () => {
    const same = { model: side("opus", "opus"), effort: side("high", "high") };
    expect(K.levelText(same)).toBe("opus · high");
    expect(K.levelGap(same)).toBe(false);
    const gap = { model: side("opus", "claude-opus-5-5"), effort: { ...side("high", "medium"), differs: true } };
    expect(K.levelText(gap)).toBe("opus · high asked — ≠ claude-opus-5-5 · medium sent");
    expect(K.levelGap(gap)).toBe(true);
  });

  test("unknown or unsent is said, and where each value comes from", () => {
    expect(K.levelText({ model: side(null, null), effort: side(null, null) })).toBe("unknown");
    expect(K.levelText({ model: side("opus", null), effort: side("high", null) })).toBe("opus · high asked (sent: ? · ?)");
    expect(K.levelText({})).toBe("unknown");
    expect(K.levelWhy({ model: side("sonnet", null, { label: "model-sonnet" }), effort: side("high", null, { anomaly: "effort-ultra unknown" }) })).toBe(
      "label model-sonnet · high: effort-ultra unknown",
    );
  });
});

describe("a machine of several projects, its rules (spec tracerworks-dev#30, #35)", () => {
  const two = (a: Partial<Project>, b: Partial<Project>) => [project({ slug: "owner", repo: "owner/repo", ...a }), project({ slug: "other", repo: "other/repo", ...b })];
  const queue = (testing: number | null, waiting: number[], out: [number, number | null] | null = null): MergeQueue =>
    ({
      testing: testing ? { pull: testing, started_at: 0 } : null,
      waiting: waiting.map((pull) => ({ pull })),
      last_out: out ? { pull: out[0], outcome: "merged", left_at: out[1] } : null,
    }) as MergeQueue;
  const key = (c: K.MqCard) => `${c.p.slug}:${c.kind === "work" ? c.w.spec : c.kind === "pr" ? c.pr.number : c.pull}`;

  test("the merge queue: every queue's PR in test on top, « next » by turns — each queue's order kept, the machine file at a tie", () => {
    const col = K.mqColumn(two({ merge_queue: queue(130, [141, 142, 143]) }, { merge_queue: queue(230, [241, 242]) }));
    expect(col.testing.map(key)).toEqual(["owner:130", "other:230"]);
    expect(col.next.map(key)).toEqual(["owner:141", "other:241", "owner:142", "other:242", "owner:143"]);
    expect(col.unknown).toBe(false);
  });

  test("the merge queue: the latest exit, an exit with an hour before one without; none read, nothing known", () => {
    const out = (a: [number, number | null] | null, b: [number, number | null] | null) =>
      K.mqColumn(two({ merge_queue: queue(null, [], a) }, { merge_queue: queue(null, [], b) })).out;
    expect(out([151, 100], [251, 200])?.exit.pull).toBe(251);
    expect(out([151, null], [251, 50])?.exit.pull).toBe(251);
    expect(out([151, 300], [251, 50])?.p.slug).toBe("owner");
    expect(out(null, null)).toBeNull();
    const none = K.mqColumn(two({ merge_queue: null }, { merge_queue: null }));
    expect([none.unknown, none.unread.length]).toEqual([true, 2]);
    expect(K.mqColumn(two({ merge_queue: null }, { merge_queue: queue(230, []) })).unread.map((p) => p.slug)).toEqual(["owner"]);
  });

  test("the runners: each once; off line if one project sees it so, else busy as one sees it", () => {
    const r = (name: string, status: string, busy = false) => ({ name, status, busy, job: null }) as Runner;
    const seen = (a: Runner[], b: Runner[]) =>
      K.runnersOf(two({ control: calmControl({ runners: a }) }, { control: calmControl({ runners: b }) })).map(({ p, runner }) => [runner.name, p.slug, runner.status, runner.busy]);
    expect(seen([r("vps-1", "online")], [r("vps-1", "online", true)])).toEqual([["vps-1", "other", "online", true]]);
    expect(seen([r("vps-1", "offline")], [r("vps-1", "online", true)])).toEqual([["vps-1", "owner", "offline", false]]);
    expect(seen([r("vps-1", "online", true)], [r("vps-1", "offline")])).toEqual([["vps-1", "other", "offline", false]]);
    expect(seen([r("vps-1", "online")], [r("other-2", "online")])).toEqual([
      ["vps-1", "owner", "online", false],
      ["other-2", "other", "online", false],
    ]);
  });

  test("the banner: a runner both projects list, off line, once and without a pill; one project's own, under its pill", () => {
    const r = (name: string, status: string) => ({ name, status, busy: false, job: null }) as Runner;
    const lines = K.bannerOf(
      two({ control: calmControl({ runners: [r("vps-1", "offline"), r("owner-2", "offline")] }) }, { control: calmControl({ runners: [r("vps-1", "offline")] }) }),
    ).map((n) => `${n.project ?? "-"} ${n.num}`);
    expect(lines).toEqual(["owner owner-2", "- vps-1"]);
  });

  test("the runs: a project alone, as GitHub lists them; several, every project's, the newest first, the 30 latest", () => {
    const run = (repo: string, i: number, at: number | null) => ({ workflow: "CI", url: `${repo}/${i}`, finished_at: at }) as Run;
    const runsOf = (repo: string, n: number, last: number) => Array.from({ length: n }, (_, i) => run(repo, i, last - i * 10));
    const alone = K.latestRuns([project({ slug: "owner", control: calmControl({ recent_runs: [run("o", 1, 5), run("o", 2, 50)] }) })]);
    expect(alone.map(({ r }) => r.url)).toEqual(["o/1", "o/2"]); // its own order kept
    const both = K.latestRuns(two({ control: calmControl({ recent_runs: runsOf("o", 20, 1000) }) }, { control: calmControl({ recent_runs: runsOf("x", 20, 995) }) }));
    expect(both).toHaveLength(K.RUNS_SHOWN);
    const ats = both.map(({ r }) => r.finished_at ?? 0);
    expect(ats).toEqual([...ats].sort((a, b) => b - a));
    expect(both.slice(0, 2).map(({ p }) => p.slug)).toEqual(["owner", "other"]);
  });
});

describe("a runner's job, by the spec it works for (03/12: « le # de la spec, le temps en min »)", () => {
  const job = (x: Partial<RunnerJob>): RunnerJob => ({ name: "integration tranche 1/2", ...x });
  const pr = (number: number, spec: number | null, branch: string | null = null): PullRequest =>
    ({ number, spec, branch, title: `Spec — chantier ${spec}`, url: "", ci: "running" }) as PullRequest;
  test.each([
    ["the worker whose PR it runs", project({ workers: [chantier(2978, { pull_request: { number: 2996, ci: "running" } })] }), job({ pr: 2996, branch: "x" }), "#2978"],
    ["the worker whose branch it runs, its PR unknown", project({ workers: [chantier(12, { branch: "agent/12-x" })] }), job({ branch: "agent/12-x" }), "#12"],
    ["a PR of the factory without a worker", project({ control: calmControl({ pull_requests: [pr(40, 31)] }) }), job({ pr: 40 }), "#31"],
    ["a PR by its branch", project({ control: calmControl({ pull_requests: [pr(41, 32, "agent/32-y")] }) }), job({ branch: "agent/32-y" }), "#32"],
    ["a PR of nobody's spec", project({ control: calmControl({ pull_requests: [pr(7, null)] }) }), job({ pr: 7, branch: "session/x" }), "PR #7"],
    ["another worker's PR is not its", project({ workers: [chantier(5, { pull_request: { number: 8, ci: "running" }, branch: null })] }), job({ pr: 9 }), "PR #9"],
    ["a branch alone", project(), job({ branch: "main" }), "main"],
    ["neither PR nor branch, a worker without a branch beside", project({ workers: [chantier(5, { branch: null })] }), job({}), "?"],
  ])("%s", (_, p, j, want) => expect(K.jobForText(K.jobFor(p, j))).toBe(want));

  test("the spec's title comes with it, for the panel", () => {
    expect(K.jobFor(project({ workers: [chantier(3, { branch: "b" })] }), job({ branch: "b" }))).toEqual({ spec: 3, title: "Spec — chantier 3" });
  });

  test.each([
    [0, "0 min"],
    [59, "0 min"],
    [60, "1 min"],
    [7260, "121 min"],
    [-30, "0 min"],
  ])("%i s → %s, in minutes however long", (s, want) => expect(inMinutes(s)).toBe(want));
});

describe("a state line beside its card's PR line (03/12: said once)", () => {
  test.each([
    ["parked (PR #3019 red, not resumed yet)", 3019, "parked (not resumed yet)"],
    ["light check (PR #2996, its session closed)", 2996, "light check (its session closed)"],
    ["parked (PR #3019 red)", 3019, "parked"],
    ["parked (PR #3019 red, not resumed yet)", 3020, "parked (PR #3019 red, not resumed yet)"],
    ["parked (PR #3019 red, not resumed yet)", null, "parked (PR #3019 red, not resumed yet)"],
    ["waits for PR #3019 to merge", 3019, "waits for PR #3019 to merge"],
    ["parked (PR #30190 red, not resumed yet)", 3019, "parked (PR #30190 red, not resumed yet)"],
  ])("%s, its card showing PR %s → %s", (text, pr, want) => expect(K.withoutPr(text, pr)).toBe(want));
});

describe("one height per group of a column (03/12: no big holes)", () => {
  test.each([
    ["dev", ["card", "card", "label", "card"], ["dev:0", "dev:0", null, "dev:1"]],
    ["checkmq", ["card", "label", "card", "card", "label", "card"], ["checkmq:0", null, "checkmq:1", "checkmq:1", null, "checkmq:2"]],
    ["queue", ["card", "card"], ["queue:0", "queue:0"]],
    ["dev", [], []],
    ["dev", ["label", "card"], [null, "dev:1"]],
  ] as const)("%s %j → %j", (column, items, want) => expect(K.evenKeys(column, items)).toEqual(want));
});


describe("a later group never shorter than its column's first (03/12: one size, no holes)", () => {
  test.each([
    ["a shorter card waiting takes the size of those at work", { "dev:0": 131, "dev:1": 110 }, { "dev:0": 131, "dev:1": 131 }],
    ["a taller one waiting keeps its own, never stretching those at work", { "dev:0": 131, "dev:1": 150 }, { "dev:0": 131, "dev:1": 150 }],
    ["Light check and Merge queue share their first; next at least it", { "checkmq:0": 90, "checkmq:1": 70, "checkmq:2": 95 }, { "checkmq:0": 90, "checkmq:1": 90, "checkmq:2": 95 }],
    ["a column without a first group: each its own", { "dev:1": 110 }, { "dev:1": 110 }],
    ["columns apart", { "queue:0": 100, "dev:0": 131, "dev:1": 90 }, { "queue:0": 100, "dev:0": 131, "dev:1": 131 }],
  ])("%s", (_, tallest, want) => expect(K.groupHeights(tallest)).toEqual(want));
});

describe("a chantier's title, by what was read of its spec (spec tracerworks-dev#165)", () => {
  test.each([
    ["read", { title: "Spec — A title", spec_read: "read" }, "A title"],
    ["awaited: nothing said", { title: null, spec_read: "pending" }, ""],
    ["GitHub did not answer", { title: null, spec_read: "failed" }, "(GitHub unreadable)"],
    ["read, no longer open, never seen with a title", { title: null, spec_read: "read" }, "(title unknown)"],
    ["a snapshot from before", { title: "Spec — Old" }, "Old"],
  ] as const)("%s", (_, w, want) => expect(K.titleOf(w)).toBe(want));
});

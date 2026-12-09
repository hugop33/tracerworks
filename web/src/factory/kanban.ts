/**
 * FACTORY AS A LIGHT KANBAN (#1824, spec tracerworks-dev#130): which column
 * a chantier sits in, what its card says, what the banner lists, how a PR's
 * CI reads, how the queue and Delivered stack. Every state is
 * `snapshot.py`'s: this only sorts and words it. Pure — the screen draws
 * what these return.
 */
import type { MarkName } from "@/kit/Mark";
import { minutesText, rankText, waitedFor } from "@/live/time";
import type {
  Delivered,
  Issue,
  Job,
  LevelSide,
  MergeQueue,
  Project,
  PullRequest,
  QueueExit,
  Relauncher,
  Run,
  Runner,
  RunnerJob,
  SpecRead,
  Waiting,
  Worker,
} from "@/live/types";
import type { Column, PanelOpen } from "@/panel/open";
import { TEXTS } from "@/texts";

const K = TEXTS.factory;

/** A chantier the merge queue's lock holds (spec tracerworks-dev#67): nothing left to build, it waits for a merge. */
export const heldByLock = (w: Worker): boolean => w.phase === "parked" && w.chain != null && w.chain.held_for != null;

/** A column of the board a chantier with a worker sits in; the queue is the snapshot's own list. */
export type BoardColumn = Exclude<Column, "queue">;

/**
 * Each phase of `chantier_state.Phase` and its column, said one by one
 * (#142): `done` has none — a merged chantier leaves the board at once,
 * Delivered and the merge queue's « last out » say it; `queued` with a
 * worker is one just started.
 */
const COLUMN_OF_PHASE: Readonly<Record<string, BoardColumn | null>> = {
  queued: "dev",
  development: "dev",
  light_check: "check",
  merge_queue: "mq",
  human: "dev",
  blocked: "dev",
  parked: "dev",
  done: null,
};

const toldUnknown = new Set<string>();

/** A chantier with a worker, by its phase; null: off the board (done). A phase the table does not know is shown in development, and said once in the console, never hidden. */
export function columnOf(w: Worker): BoardColumn | null {
  if (heldByLock(w)) return "mq";
  const phase = w.phase;
  if (phase == null) return "dev";
  if (Object.hasOwn(COLUMN_OF_PHASE, phase)) return COLUMN_OF_PHASE[phase] ?? null;
  if (!toldUnknown.has(phase)) {
    toldUnknown.add(phase);
    console.warn(`factory: phase "${phase}" has no column; shown in development`);
  }
  return "dev";
}

export type Tone = "you" | "bad" | "work" | "";

/** Its card's edge: green while its worker works, violet when it waits for the operator, red when blocked. */
export const toneOf = (w: Worker): Tone =>
  w.state === "asking" || w.blocked_by || w.phase === "human"
    ? "you"
    : w.phase === "blocked" || w.state === "dead"
      ? "bad"
      : w.state === "active" && columnOf(w) === "dev"
        ? "work"
        : "";

/**
 * In development, what waits for something other than its worker (spec
 * tracerworks-dev#75): parked on a red or a conflict, or at rest while every
 * ticket waits for another chantier. Under « waiting », at the bottom; one
 * that waits for the operator, or is blocked, keeps its place and colour.
 */
export const waitsInDev = (w: Worker): boolean => columnOf(w) === "dev" && toneOf(w) === "" && (w.phase === "parked" || w.waits != null);

export function devSplit<T extends { readonly x: Worker }>(items: readonly T[]): { readonly top: T[]; readonly waiting: T[] } {
  return { top: items.filter((i) => !waitsInDev(i.x)), waiting: items.filter((i) => waitsInDev(i.x)) };
}

/** A title without its « Spec — ». */
export const cleanTitle = (t: string | null | undefined): string => String(t ?? K.titleUnknown).replace(/^Spec\s*—\s*/, "");

/** A chantier's spec not read yet, its title and tickets awaited: a skeleton, never « unknown » (spec tracerworks-dev#165). */
export const isPending = (w: { readonly spec_read?: SpecRead }): boolean => w.spec_read === "pending";

/** A chantier's title; GitHub's failure said only when it failed; nothing while it is awaited. */
export const titleOf = (w: { readonly title?: string | null; readonly spec_read?: SpecRead }): string =>
  w.title != null ? cleanTitle(w.title) : isPending(w) ? "" : w.spec_read === "failed" ? K.titleUnreadable : K.titleUnknown;

/** Its « why » in the panel: the question or the needs-human issue only (its flag, a mark beside it, never a glyph). */
export const whyOf = (w: Worker): string =>
  w.state === "asking" ? w.asking || "?" : w.blocked_by ? `#${w.blocked_by.number} : ${w.blocked_by.reason ?? K.needsHumanUnreadable}` : "";

/** What it waits for, in plain text: the question, the needs-human issue, else the phase's reason. */
export const reasonOf = (w: Worker): string => whyOf(w) || w.phase_reason || "";

export type StatusLine = {
  readonly word: string;
  readonly tone: Tone;
  readonly why: string;
  /** What it waits for, its numbers to link. */
  readonly waits?: { readonly ticket: number; readonly blocker: number; readonly spec?: number | null };
};

/**
 * Its state line, only in development (the ticket worked on), held by the
 * lock (whose merge it waits for) or when something is wrong: elsewhere the
 * column says it.
 */
export function statusLine(w: Worker): StatusLine | null {
  const tone = toneOf(w);
  if (tone === "you" || tone === "bad") return { word: K.tone[tone], tone, why: reasonOf(w) };
  if (heldByLock(w)) return { word: "", tone: "", why: w.phase_text || K.state[w.state] || w.state || "" };
  const x = w.waits;
  if (x && columnOf(w) === "dev") return { word: "", tone, why: `${K.ticketWaits(x.ticket, x.blocker, x.spec)} ${K.toMerge}`, waits: x };
  if (w.session_occupied && (columnOf(w) !== "dev" || (w.state !== "active" && w.session_hold_reason)))
    return { word: K.sessionOccupied, tone: "", why: w.session_hold_reason || "" };
  if (columnOf(w) !== "dev") return null;
  const c = w.current_ticket;
  if (tone === "work") return { word: "", tone, why: c ? `#${c.number} ${c.title}` : w.phase_reason || "" };
  return { word: "", tone, why: w.phase_text || K.state[w.state] || w.state || "" };
}

/** One state per chantier (#1729): the snapshot's `phase_text`, its mark (`kit/Mark.tsx`) and colour by its phase. */
const PHASE: Readonly<Record<string, readonly [MarkName, string]>> = {
  queued: ["todo", "idle"],
  development: ["current", "active"],
  light_check: ["checking", "ci"],
  merge_queue: ["queued", "ci"],
  human: ["blocked", "blocked"],
  blocked: ["blocked", "dead"],
  parked: ["parked", "parked"],
  done: ["done", "done"],
};
const STATE_MARK: Readonly<Record<string, MarkName>> = {
  active: "current",
  ci: "checking",
  blocked: "blocked",
  asking: "question",
  done: "done",
  idle: "idle",
  stopped: "todo",
  dead: "failed",
  parked: "parked",
};

export type StateMark = { readonly mark: MarkName | null; readonly look: string; readonly text: string };

/** A worker's state as its panel says it; set aside (#1269): for whom. */
export function stateOf(w: Worker): StateMark {
  const phase = w.phase ? PHASE[w.phase] : undefined;
  if (phase) return { mark: phase[0], look: phase[1], text: w.phase_text ?? "" };
  if (w.role === "set_aside") return { mark: "parked", look: "parked", text: K.setAsideFor(w.set_aside?.for) };
  return { mark: STATE_MARK[w.state] ?? null, look: w.state, text: K.state[w.state] ?? w.state };
}

/** The pull request of a chantier: its spec's, or the one its worker reads. */
export const prOf = (p: Project, w: Worker): PullRequest | undefined =>
  (p.control?.pull_requests ?? []).find((x) => x.spec === w.spec || (w.pull_request != null && x.number === w.pull_request.number));

export type Need = {
  readonly key: string;
  readonly num: string;
  readonly title: string;
  readonly why: string;
  readonly tone: "you" | "bad";
  readonly open: PanelOpen | null;
};

/**
 * Why a PR's red CI waits for the operator (#2057), else nothing: nobody
 * holds it and it has no worker, or its worker rests past
 * `red_unowned_minutes` — unless the banner already says that worker; its
 * resumes exhausted (spec tracerworks-dev#91), at once. A red its worker
 * fixes is the ordinary state of a chantier.
 */
export function redWhy(p: PullRequest, data: Project, listed: readonly Need[]): string {
  if (p.ci !== "failure" || p.red_owner) return "";
  const w = data.workers.find((x) => x.pull_request != null && x.pull_request.number === p.number);
  if (!w) return K.redNoWorker;
  if (listed.some((n) => n.key === `w${w.spec}`)) return "";
  if (p.red_exhausted) return w.phase_reason || K.redUnheld; // told twice, never again: at once, its gesture
  if (p.red_unowned_since == null) return K.redUnheld; // its red's end unread: never taken for calm
  const m = Math.floor(Math.max(0, (data.generated_at ?? 0) - p.red_unowned_since) / 60);
  if (m < (data.red_unowned_minutes ?? 0)) return "";
  return K.redAtRest(w.state === "stopped" ? K.stopped : K.atRest, minutesText(m));
}

export const runnerNeed = (r: Runner, project: string): Need => ({
  key: `r${r.name}`,
  num: r.name,
  title: "",
  why: K.offline,
  tone: "bad",
  open: { kind: "runner", runner: r, project },
});

/** The memory low past `low_memory_minutes` (#2096), with the largest processes now and their worker; else nothing. */
export function lowMemoryWhy(data: Project): string {
  const low = data.low_memory;
  if (!low) return "";
  const m = Math.floor(Math.max(0, (data.generated_at ?? 0) - low.since) / 60);
  if (m <= (data.low_memory_minutes ?? 0)) return "";
  const top = (low.top ?? []).map((p) => `${p.name} ${(p.mb / 1024).toFixed(1)} GB${p.spec == null ? "" : ` #${p.spec}`}`);
  return K.lowMemory(minutesText(m), top.join(" · "));
}

/** What the machine itself needs, said once on a machine of several projects: the memory low. */
export const machineNeeds = (data: Project): Need[] => {
  const low = lowMemoryWhy(data);
  return low ? [{ key: "mem", num: "VPS", title: "", why: low, tone: "bad", open: null }] : [];
};

/**
 * The banner: what needs the operator, one line each — a question, a
 * needs-human, a blocked worker, a red CI, a runner off line; GitHub
 * unreadable is said, never taken for calm. `machine`: the machine's needs
 * too (said once on a machine of several projects, spec tracerworks-dev#30).
 */
export function needsOf(data: Project, machine = true): Need[] {
  const out: Need[] = [];
  const c = data.control;
  for (const w of data.workers) {
    const tone = toneOf(w);
    if (tone === "you" || tone === "bad")
      out.push({
        key: `w${w.spec}`,
        num: `#${w.spec}`,
        title: titleOf(w),
        why: reasonOf(w) || K.tone[tone],
        tone,
        open: { kind: "work", spec: w.spec, col: columnOf(w) ?? "dev", project: data.slug },
      });
  }
  if (c.pull_requests === null) out.push({ key: "prs", num: "GitHub", title: "", why: K.prsUnknown, tone: "bad", open: null });
  for (const p of c.pull_requests ?? []) {
    const why = redWhy(p, data, out);
    if (why) out.push({ key: `p${p.number}`, num: `PR #${p.number}`, title: p.title, why, tone: "bad", open: { kind: "pr", pr: p, project: data.slug } });
  }
  if (c.runners === null) out.push({ key: "runners", num: "GitHub", title: "", why: K.runnersUnknown, tone: "bad", open: null });
  for (const r of (c.runners ?? []).filter((x) => x.status !== "online")) out.push(runnerNeed(r, data.slug));
  return machine ? [...out, ...machineNeeds(data)] : out;
}

/** A line of the banner, with the project it is drawn under (none: the machine's). */
export type NeedLine = Need & { readonly project: string | null };

/**
 * One banner for the projects shown (spec tracerworks-dev#30): every
 * project's needs, each under its pill; the machine's (the memory low, a
 * runner two projects list) once, without one; calm only when no project
 * needs anything.
 */
export function bannerOf(ps: readonly Project[]): NeedLine[] {
  const [first] = ps;
  if (!first) return [];
  if (ps.length === 1) return needsOf(first).map((n) => ({ ...n, project: n.key === "mem" ? null : first.slug }));
  const listed = ps.flatMap((p) => (p.control?.runners ?? []).map((r) => r.name));
  const shared = new Set(listed.filter((name, i) => listed.indexOf(name) !== i));
  const ofMachine = (n: Need) => n.open?.kind === "runner" && shared.has(n.open.runner.name);
  return [
    ...ps.flatMap((p) =>
      needsOf(p, false)
        .filter((n) => !ofMachine(n))
        .map((n) => ({ ...n, project: p.slug })),
    ),
    ...runnersOf(ps)
      .filter(({ runner }) => shared.has(runner.name) && runner.status !== "online")
      .map(({ p, runner }) => ({ ...runnerNeed(runner, p.slug), project: null })),
    ...machineNeeds(first).map((n) => ({ ...n, project: null })),
  ];
}

/** The machine's runners, each once (spec tracerworks-dev#30): off line if one project sees it so, else busy with the job one sees. */
export function runnersOf(ps: readonly Project[]): { readonly p: Project; readonly runner: Runner }[] {
  const seen = new Map<string, { p: Project; r: Runner }>();
  for (const p of ps)
    for (const r of p.control?.runners ?? []) {
      const was = seen.get(r.name);
      const off = (x: { r: Runner }) => x.r.status !== "online";
      const mine = { p, r };
      if (!was || (!off(was) && (off(mine) || (r.busy && !was.r.busy)))) seen.set(r.name, mine);
    }
  return [...seen.values()].map(({ p, r }) => ({ p, runner: r }));
}

/**
 * What a busy runner's job, or a run, works for (03/12: « le # de la spec »): the
 * spec whose PR or branch it runs, as its project knows them; else its PR;
 * else its branch; null when the job says neither.
 */
export function jobFor(
  p: Project,
  job: Pick<RunnerJob, "pr" | "branch">,
): { readonly spec: number; readonly title: string | null } | { readonly pr: number } | { readonly branch: string } | null {
  const runs = (pr?: number | null, branch?: string | null) =>
    (job.pr != null && pr === job.pr) || (job.branch != null && branch != null && branch === job.branch);
  const w = p.workers.find((x) => runs(x.pull_request?.number, x.branch));
  if (w) return { spec: w.spec, title: w.title ?? null };
  const pr = (p.control?.pull_requests ?? []).find((x) => runs(x.number, x.branch));
  if (pr?.spec != null) return { spec: pr.spec, title: pr.title };
  if (job.pr != null) return { pr: job.pr };
  return job.branch ? { branch: job.branch } : null;
}

/**
 * A state line said above the card's PR line drops what that line says
 * (03/12): « parked (PR #3019 red, not resumed yet) » → « parked (not
 * resumed yet) »; another PR's number, or a card without a PR, keeps it all.
 */
export function withoutPr(text: string, pr: number | null | undefined): string {
  if (pr == null) return text;
  const said = `PR #${pr}(?:\\s+(?:red|green|running|queued))?`;
  return text
    .replace(new RegExp(`\\(${said},\\s*`), "(")
    .replace(new RegExp(`,?\\s*${said}(?=\\))`), "")
    .replace(/\s*\(\s*\)/, "")
    .trim();
}

/**
 * The height group of each card of a column (03/12): the cards before
 * its first label share `<column>:0`, those after the n-th label
 * `<column>:n`; a label has none.
 */
export function evenKeys(column: string, items: readonly ("card" | "label")[]): (string | null)[] {
  let part = 0;
  return items.map((x) => {
    if (x === "label") {
      part += 1;
      return null;
    }
    return `${column}:${part}`;
  });
}

/**
 * Each group's card height (03/12: one size, no holes): a column's
 * first group (`<column>:0`) its tallest card's; a later group — « waiting »,
 * « next » — its own tallest, never shorter than its column's first, so a
 * shorter card waiting keeps the size of the ones at work, and a taller one
 * never stretches them.
 */
export function groupHeights(tallest: Readonly<Record<string, number>>): Record<string, number> {
  return Object.fromEntries(
    Object.entries(tallest).map(([key, h]) => {
      const column = key.slice(0, key.lastIndexOf(":"));
      return [key, Math.max(h, tallest[`${column}:0`] ?? 0)];
    }),
  );
}

/** `jobFor` in a word: « #2978 », « PR #2996 », a branch, « ? ». */
export function jobForText(f: ReturnType<typeof jobFor>): string {
  if (!f) return "?";
  if ("spec" in f) return `#${f.spec}`;
  if ("pr" in f) return `PR #${f.pr}`;
  return f.branch;
}

/** How many runs the machine line shows. */
export const RUNS_SHOWN = 30;

/** The machine line's runs: a project alone, its own as GitHub lists them; several, every project's, the newest first — the latest {@link RUNS_SHOWN}. */
export function latestRuns(ps: readonly Project[]): { readonly p: Project; readonly r: Run }[] {
  const ran = ps.flatMap((p) => (p.control?.recent_runs ?? []).map((r) => ({ p, r })));
  return (ps.length === 1 ? ran : [...ran].sort((a, b) => (b.r.finished_at ?? 0) - (a.r.finished_at ?? 0))).slice(0, RUNS_SHOWN);
}

/** A job's dot: green, running blue, red; waiting and cancelled grey. */
export type Dot = "ok" | "run" | "ko" | "";
const DOT: Readonly<Record<string, Dot>> = { success: "ok", running: "run", failure: "ko" };
export const dotOf = (state: string): Dot => DOT[state] ?? "";

/** Past this many jobs, the dots fold into one bar by state: the card never overflows. */
export const KANBAN_FOLD = 12;

export type CiMarks = {
  readonly dots: readonly Dot[];
  /** Past `KANBAN_FOLD` jobs: one bar by state, each its count. */
  readonly folded: readonly (readonly [Dot, number])[] | null;
  readonly ok: number;
  readonly total: number;
  /** Each job, its state, its machine. */
  readonly tip: string;
};

/** A PR's CI: a dot a job (skipped ones left out) and the count of green ones — « 0/1 » while only `changes` exists. */
export function ciMarks(jobs: readonly Job[] | null | undefined): CiMarks | null {
  const js = (jobs ?? []).filter((j) => j.state !== "skipped");
  if (!js.length) return null;
  const ok = js.filter((j) => j.state === "success").length;
  const tip = js.map((j) => `${j.name}: ${K.jobState[j.state] || j.state}${j.runner ? ` · ${j.runner}` : ""}`).join("\n");
  const kinds: Dot[] = ["ok", "run", "ko", ""];
  const counts = kinds.map((k) => [k, js.filter((j) => dotOf(j.state) === k).length] as const).filter(([, n]) => n);
  return { dots: js.map((j) => dotOf(j.state)), folded: js.length > KANBAN_FOLD ? counts : null, ok, total: js.length, tip };
}

export type PrCi = {
  readonly marks: CiMarks | null;
  /** No job: its plain CI state is said instead. */
  readonly plain: boolean;
  readonly reds: { readonly n: number; readonly before: boolean } | null;
};

/**
 * A PR's CI on a card (#2058): a red someone holds is the ordinary state of
 * a worker that fixes — no dots, only its count of reds; else its dots (or
 * its plain state), and the reds counted: « before » while a new CI runs or
 * once green.
 */
export function prCi(p: PullRequest): PrCi {
  const n = p.reds ?? 0;
  const red = p.ci === "failure";
  if (red && p.red_owner) return { marks: null, plain: false, reds: { n: Math.max(n, 1), before: false } };
  const marks = ciMarks(p.ci_jobs);
  return { marks, plain: marks === null, reds: n ? { n, before: !red } : null };
}

/** A merged PR's own state in prod (spec tracerworks-dev#38) — never deduced from its place in the list. */
export const prodOf = (d: Delivered): keyof typeof K.prod =>
  d.prod && d.prod.state in K.prod ? (d.prod.state as keyof typeof K.prod) : "unknown";

export const DELIVERED_S = 48 * 3600;
/** Every merge of the 48 hours (03/12: « tout, 100 % ») — the column scrolls; no « n older » any more. */
export const DELIVERED_ROWS = Number.POSITIVE_INFINITY;

export type DeliveredRows = {
  readonly count: number;
  readonly pending: number;
  readonly waiting: Delivered[];
  readonly shipped: Delivered[];
  readonly merged: Delivered[];
  readonly older: number;
  readonly last: Delivered | null;
};

/**
 * Delivered (spec tracerworks-dev#38): the merges of the 48 h in two groups
 * — not in prod yet (unknown with them), then in prod — each newest first;
 * a project without prod: a third, « merged ». 16 rows at most, then how
 * many older ones. The latest deployment, however old, is the head line's.
 */
export function deliveredRows(list: readonly Delivered[], now: number): DeliveredRows {
  const prs = list.filter((d) => d.kind === "pr" && now - d.at < DELIVERED_S).sort((a, b) => b.at - a.at);
  const [last] = list.filter((d) => d.kind !== "pr").sort((a, b) => b.at - a.at);
  const of = (states: readonly string[]) => prs.filter((d) => states.includes(prodOf(d)));
  const pending = of(["not_yet", "unknown"]);
  const waiting = pending.slice(0, DELIVERED_ROWS);
  const shipped = of(["prod"]).slice(0, DELIVERED_ROWS - waiting.length);
  const merged = of(["none"]).slice(0, DELIVERED_ROWS - waiting.length - shipped.length);
  return {
    count: prs.length,
    pending: pending.length,
    waiting,
    shipped,
    merged,
    older: prs.length - waiting.length - shipped.length - merged.length,
    last: last ?? null,
  };
}

/** A line of Delivered reads in specs (spec tracerworks-dev#75): a chantier's merge names its spec; another PR keeps « PR #n ». */
export function deliveredName(d: Delivered): { readonly num: string; readonly pr: boolean; readonly title: string } {
  if (d.kind === "pr" && d.spec != null) return { num: `#${d.spec}`, pr: false, title: cleanTitle(d.spec_title ?? d.title) };
  return { num: `#${d.number}`, pr: d.kind === "pr", title: d.title };
}

/** A chantier's panel (#1819): its six sections in one order, its card's column's first. */
export const SECTIONS = ["work", "tickets", "ci", "mq", "story", "spec"] as const;
export type Section = (typeof SECTIONS)[number];

export function sectionsFor(col: Column, inTest: boolean): Section[] {
  const focus: Section = ({ queue: "tickets", dev: "work", check: "ci", mq: inTest ? "ci" : "mq" } as const)[col];
  return [focus, ...SECTIONS.filter((k) => k !== focus)];
}

/** Where its pull request is in the merge queue: in test, its place in line (0 next), or not in it. */
export function queuePlace(q: MergeQueue | null | undefined, pull: number | null): "test" | number | null {
  if (!q || pull == null) return null;
  if (q.testing && q.testing.pull === pull) return "test";
  const i = q.waiting.findIndex((x) => x.pull === pull);
  return i < 0 ? null : i;
}

/** Its place in words: in test (or rechecked by the light lane), its place in line, or not in it. */
export function queueLine(q: MergeQueue | null | undefined, pull: number | null): string {
  const at = queuePlace(q, pull);
  const M = TEXTS.panel.mq;
  if (at === null || !q) return M.out;
  const stay = at === "test" ? q.testing : q.waiting[at];
  if (!stay) return M.out;
  const reused = stay.reused_from ? M.reused(stay.reused_from, stay.reused_by) : "";
  if (at === "test") return (stay.light ? M.light(stay.light.by) : M.testing) + reused;
  const cancelled = stay.cancelled ? M.cancelled(stay.cancelled.url) : "";
  return M.waiting(rankText(at + (q.testing ? 2 : 1)), at, Boolean(q.testing)) + reused + cancelled;
}

export const NATURES = ["specs", "bugs", "tasks", "ideas", "to_sort"] as const;

export type WaitingColumn = { readonly key: (typeof NATURES)[number]; readonly name: string; readonly hint: string; readonly items: readonly Issue[] };

/** Waiting on GitHub (#1820): a column a nature, in its order; null while unknown (GitHub unreadable, or a snapshot from before #857). */
export function waitingColumns(w: Project["waiting"]): WaitingColumn[] | null {
  if (w == null || Array.isArray(w)) return null;
  const by = w as Waiting;
  return NATURES.map((key) => ({ key, name: TEXTS.github.natures[key], hint: TEXTS.github.natureHints[key], items: by[key] ?? [] }));
}

/** The labels worth showing on a row: none its place already says — its nature, the ready label —, as the snapshot names them (the project file's). */
export const usefulLabels = (labels: readonly string[] | null | undefined, said: readonly string[] | null | undefined): string[] =>
  (labels ?? []).filter((l) => !(said ?? []).includes(l));

/** The sessions occupied: the machine's count, else the workers in development of the order. */
export const sessionCount = (d: Project): number | null =>
  d.sessions_busy != null ? d.sessions_busy : Array.isArray(d.order) ? d.order.filter((o) => o.role === "development").length : null;

/** The workers working now, on the board (a merged one waiting for its cleaning is not, #142); unknown while the sessions are unreadable. */
export const workingCount = (d: Project): number | null =>
  d.sessions_readable === false ? null : Array.isArray(d.workers) ? d.workers.filter((w) => w.state === "active" && columnOf(w) !== null).length : null;

/** What the queue's head may hope (#1823): a place under the limit in flight, or none; unknown: nothing said. */
export function queueSays(d: Project): string {
  if (d.in_flight == null || d.in_flight_limit == null) return "";
  if (d.in_flight >= d.in_flight_limit) return K.waitsPlace(d.in_flight);
  const busy = sessionCount(d);
  if (busy == null) return "";
  return d.max_workers != null && busy >= d.max_workers ? K.waitsSession(busy, d.max_workers) : K.startsNext;
}

/** The queue as start-next takes it: the specs waiting for a place (#2118) in their rank, then priority, then the rest. */
export const queueOrder = (q: readonly Issue[]): Issue[] =>
  [...q].sort(
    (a, b) =>
      (a.place_wait ? a.place_wait.rank : Infinity) - (b.place_wait ? b.place_wait.rank : Infinity) ||
      (b.prioritized ? 1 : 0) - (a.prioritized ? 1 : 0),
  );

/**
 * The queues of several projects (spec tracerworks-dev#30) as the
 * relauncher would take them (`cli.py`'s `_fair`): each project's in its own
 * order, and between their heads `priority` first, then the project with
 * the fewest chantiers in flight — each start adds one —, then the machine
 * file's order.
 */
export function queueMerged(lines: readonly { readonly queue: readonly Issue[] | null; readonly load?: number | null }[]): { at: number; spec: Issue }[] {
  const left = lines.map((l, at) => ({ at, load: l.load ?? Infinity, specs: queueOrder(l.queue ?? []) }));
  const out: { at: number; spec: Issue }[] = [];
  const head = (l: (typeof left)[number]) => l.specs[0] as Issue;
  const fair = (a: (typeof left)[number], b: (typeof left)[number]) =>
    (head(b).prioritized ? 1 : 0) - (head(a).prioritized ? 1 : 0) || (a.load === b.load ? 0 : a.load < b.load ? -1 : 1) || a.at - b.at;
  for (let heads = left.filter((l) => l.specs.length); heads.length; heads = left.filter((l) => l.specs.length)) {
    const best = heads.reduce((a, b) => (fair(b, a) < 0 ? b : a));
    out.push({ at: best.at, spec: best.specs.shift() as Issue });
    best.load += 1;
  }
  return out;
}

/** The next start of several projects: the soonest pass; why it would launch nothing only if every project with a queue would refuse. */
export function relaunchOf(ps: readonly Project[]): Relauncher | null {
  const [only] = ps;
  if (ps.length === 1 && only) return only.relauncher ?? null;
  const rs = ps.filter((p) => (p.queue ?? []).length).map((p) => [p.slug, p.relauncher ?? {}] as const);
  const ats = rs.map(([, r]) => r.next_at).filter((t): t is number => t != null);
  const said = [...new Set(rs.map(([, r]) => r.refusal))];
  const refusal =
    !rs.length || rs.some(([, r]) => !r.refusal) ? null : said.length === 1 ? (said[0] ?? null) : rs.map(([slug, r]) => `${slug}: ${r.refusal}`).join(" · ");
  return { next_at: ats.length ? Math.min(...ats) : null, refusal };
}

/** A spec whose start was refused for want of a place: its rank among them, and for how long. */
export const placeWaitText = (s: { readonly place_wait?: { readonly rank: number; readonly since: number } | null }, now: number): string =>
  s.place_wait ? K.placeWait(rankText(s.place_wait.rank), waitedFor(now - s.place_wait.since)) : "";

/** A worker's model and effort (#2252): asked at its last start, sent as its log says; a gap is red. */
const side = (d: LevelSide | null | undefined, k: "asked" | "seen") => (d && d[k]) || "?";
export const levelGap = (w: Pick<Worker, "model" | "effort">): boolean => Boolean(w.model?.differs || w.effort?.differs);

export function levelText(w: Pick<Worker, "model" | "effort">): string {
  const m = w.model ?? {};
  const e = w.effort ?? {};
  const asked = `${side(m, "asked")} · ${side(e, "asked")}`;
  const seen = `${side(m, "seen")} · ${side(e, "seen")}`;
  if (m.asked == null && e.asked == null) return m.seen == null && e.seen == null ? TEXTS.unknown : K.level.seenOnly(seen);
  if (levelGap(w)) return K.level.gap(asked, seen);
  if (m.seen == null || e.seen == null) return K.level.notSeen(asked, seen);
  return asked;
}

/** Where each asked value comes from: its label, the default, or why the default stood. */
export const levelWhy = (w: Pick<Worker, "model" | "effort">): string =>
  [w.model, w.effort]
    .filter((d): d is LevelSide => d != null && d.asked != null)
    .map((d) => (d.anomaly ? `${d.asked}: ${d.anomaly}` : d.label ? `${K.level.label} ${d.label}` : `${d.asked}: ${K.level.byDefault}`))
    .join(" · ");

/** A project's chantiers in a column. */
export const inColumn = (p: Project, col: BoardColumn): Worker[] => p.workers.filter((w) => columnOf(w) === col);

/** A PR without a worker, out of the merge queue: in Light check. */
export function alonePrs(p: Project): PullRequest[] {
  const q = p.merge_queue ?? { testing: null, waiting: [] };
  const queued = new Set([q.testing?.pull, ...q.waiting.map((x) => x.pull)]);
  return (p.control?.pull_requests ?? []).filter((pr) => !queued.has(pr.number) && !p.workers.some((w) => prOf(p, w) === pr));
}

/** By rank, then by project in the machine file's order; a project alone, in its own order. */
export function byRank<T extends { readonly i: number; readonly x: { readonly rank?: number | null } }>(several: boolean, items: readonly T[]): T[] {
  if (!several) return [...items];
  const r = (t: T) => t.x.rank ?? Infinity;
  return [...items].sort((a, b) => (r(a) === r(b) ? 0 : r(a) < r(b) ? -1 : 1) || a.i - b.i);
}

/** One item of a column: what to draw, the project it is drawn with. */
export type Item<T> = { readonly p: Project; readonly i: number; readonly x: T };

export const ofEach = <T>(ps: readonly Project[], list: (p: Project) => readonly T[]): Item<T>[] =>
  ps.flatMap((p, i) => list(p).map((x) => ({ p, i, x })));

/** A card of the merge queue: a chantier, a PR without a worker, or only its number. */
export type MqCard =
  | { readonly kind: "work"; readonly p: Project; readonly w: Worker }
  | { readonly kind: "pr"; readonly p: Project; readonly pr: PullRequest }
  | { readonly kind: "number"; readonly p: Project; readonly pull: number };

export type MqColumn = {
  /** Projects whose merge queue could not be read. */
  readonly unread: readonly Project[];
  readonly testing: readonly MqCard[];
  readonly next: readonly MqCard[];
  readonly held: readonly MqCard[];
  readonly out: { readonly p: Project; readonly exit: QueueExit } | null;
  /** Every project's queue unread: no list at all. */
  readonly unknown: boolean;
};

function mqParts(p: Project) {
  const q = p.merge_queue as MergeQueue;
  const prs = p.control?.pull_requests ?? [];
  const drawn = new Set<number>();
  const card = (pull: number): MqCard => {
    const w = p.workers.find((x) => (x.pull_request != null && x.pull_request.number === pull) || prOf(p, x)?.number === pull);
    if (w) drawn.add(w.spec);
    const pr = prs.find((x) => x.number === pull);
    return w ? { kind: "work", p, w } : pr ? { kind: "pr", p, pr } : { kind: "number", p, pull };
  };
  const testing = q.testing ? card(q.testing.pull) : null;
  const waiting = q.waiting.map((x) => card(x.pull));
  const later: MqCard[] = inColumn(p, "mq")
    .filter((w) => !drawn.has(w.spec) && !heldByLock(w))
    .map((w) => ({ kind: "work", p, w }));
  return { testing, waiting, later, out: q.last_out ?? null };
}

/** A project's chantiers the lock holds: drawn whether its queue reads or not — it is not in it. */
const heldCards = (p: Project): MqCard[] => inColumn(p, "mq").filter(heldByLock).map((w) => ({ kind: "work", p, w }));

/**
 * The merge queue, for one project or several (spec tracerworks-dev#35):
 * the PRs in test on top in the machine file's order, then one « next » by
 * turns by place in its queue, the chantiers no queue lists yet after; then
 * one « held »; then the latest exit of them all, an exit with an hour first.
 */
export function mqColumn(ps: readonly Project[]): MqColumn {
  const read = ps.filter((p) => p.merge_queue != null);
  const unread = ps.filter((p) => p.merge_queue == null);
  const held = ps.flatMap(heldCards);
  if (!read.length) return { unread, testing: [], next: [], held, out: null, unknown: true };
  const parts = read.map((p) => ({ p, ...mqParts(p) }));
  const testing = parts.flatMap((x) => (x.testing ? [x.testing] : []));
  const deepest = Math.max(0, ...parts.map((x) => x.waiting.length));
  const next = [
    ...Array.from({ length: deepest }, (_, at) => parts.flatMap((x) => (x.waiting[at] ? [x.waiting[at]] : []))).flat(),
    ...parts.flatMap((x) => x.later),
  ];
  const hour = (x: { out: QueueExit | null }) => x.out?.left_at;
  const [last] = parts
    .filter((x) => x.out)
    .sort((a, b) => Number(hour(a) == null) - Number(hour(b) == null) || (hour(b) ?? 0) - (hour(a) ?? 0));
  return { unread, testing, next, held, out: last && last.out ? { p: last.p, exit: last.out } : null, unknown: false };
}

/** The merge queue's count: in test and waiting; unknown when one project's is. */
export const total = (ns: readonly (number | null)[]): number | null => (ns.some((n) => n == null) ? null : (ns as number[]).reduce((a, b) => a + b, 0));


/** Which edges of a scrolled list fade (spec tracerworks-dev#147): where content goes on beyond it. */
export function fadeEdges(scrollTop: number, clientHeight: number, scrollHeight: number): { readonly top: boolean; readonly bottom: boolean } {
  const more = scrollHeight - clientHeight > 1;
  return { top: more && scrollTop > 1, bottom: more && scrollTop + clientHeight < scrollHeight - 1 };
}


/**
 * Why the next pass would start nothing, without the chantiers it names — the
 * board shows them (03/12: « pas besoin d'alerter sur quelque chose qui
 * se voit directement »): « no new worker: 2/2 sessions busy: alpha#2986 ·
 * beta#144 » → « no new worker: 2/2 sessions busy »; « (#1, #2) » goes too; the
 * in-flight limit said as « 7/7 in flight ».
 */
export function refusalShort(text: string): string {
  return (
    text
      .replace(/:\s*[a-z0-9-]*#\d+(?:\s*·\s*[a-z0-9-]*#\d+)*\s*$/i, "")
      .replace(/\s*\((?:[a-z0-9-]*#\d+)(?:,\s*[a-z0-9-]*#\d+)*\)/gi, "")
      // one line in its column (03/12): « 7 in flight, the limit is 7 — waits for a place » → « 7/7 in flight »
      .replace(/(\d+) in flight, the limit is (\d+)(?:\s*—\s*waits for a place)?/i, "$1/$2 in flight")
      .trim()
  );
}

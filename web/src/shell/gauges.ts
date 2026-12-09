/**
 * THE MACHINE'S GAUGES (#822, #823, #848): a name and a bar on every screen
 * (spec tracerworks-dev#130, the verdict's 3); `text`, the short value a
 * phone shows under it; `rows`, the whole reading — value, threshold,
 * reset, projection, age, or why it is unknown — its detail lays out.
 * Never a number the snapshot does not carry.
 */
import { duration, int, timeOfDay, untilReset } from "@/live/time";
import type { ActionsQuota, ClaudeWindow, Cleanup, PreviousWindow, Slope, Vps, Worker } from "@/live/types";
import { TEXTS } from "@/texts";

const G = TEXTS.gauge;
const T = G.tip;

/** Green, yellow from 90 %, red at its cap; unknown: no bar. */
export type GaugeTone = "ok" | "warn" | "bad" | "unknown";

export type Gauge = {
  readonly key: string;
  readonly label: string;
  readonly pct: number | null;
  readonly tone: GaugeTone;
  readonly text: string;
  readonly rows: readonly (readonly [string, string])[];
  /** a window this account does not have (no 5-hour limit since 24/11): not drawn */
  readonly absent?: boolean;
};

const lastDays = (s: Slope) => G.lastDays(s.days, s.window_days, s.half_life_days ?? null);
const weekSlope = (s: Slope | null | undefined): [string, string][] => (s ? [[T.slope, G.slope(`${s.per_day.toFixed(1)}%`, lastDays(s))]] : []);
const minutesSlope = (s: Slope | null | undefined): [string, string][] => (s ? [[T.slope, G.slope(`${int(s.per_day)} min`, lastDays(s))]] : []);
const readRow = (at: number | null | undefined, now: number): [string, string] => [T.read, at == null ? "?" : TEXTS.time.ago(duration(now - at))];

function quotaGauge(key: string, label: string, pct: number | null, text: string, rows: readonly (readonly [string, string])[], cap = 101): Gauge {
  return { key, label, pct, tone: pct == null ? "unknown" : pct >= cap ? "bad" : pct >= 90 ? "warn" : "ok", text: pct == null ? TEXTS.unknown : text, rows };
}

const unknownGauge = (key: string, label: string, why: string | null | undefined): Gauge => quotaGauge(key, label, null, "", [[T.why, why || TEXTS.unknown]]);

/** A window past its reset with no reading since (#862): when the new one opened, why it is not read, the previous one, its end. */
function newWindowGauge(key: string, label: string, p: PreviousWindow, now: number, running: number, note: string, period: number | null): Gauge {
  // a whole window gone by without a reading: there is no such window now — Claude Code sends none for this
  // account (03/12) —, whether workers ran or not (04/12: with none running it came back as « ? »)
  if (period != null && now - p.ended_at > period) {
    const since = dayHour(p.ended_at);
    return { ...quotaGauge(key, label, null, "", [[T.why, G.noWindowWhy(since)], [T.previous, G.percentAt(Math.round(p.used_percent), since)]]), text: G.noWindow(since), absent: true };
  }
  return {
    ...quotaGauge(key, label, null, "", [
      [T.why, (running ? G.noAnswerYet : G.noWorkerReads) + note],
      [T.previous, G.percentAt(Math.round(p.used_percent), timeOfDay(p.seen_at, now))],
      ...(p.next_resets_at == null ? [] : [[T.resets, G.around(timeOfDay(p.next_resets_at, now))] as const]),
    ]),
    text: (p.next_resets_at == null ? G.staleWindow : G.newWindow)(timeOfDay(p.ended_at, now)),
  };
}

/** « 24/11 09:50 », this browser's zone. */
function dayHour(t: number): string {
  const d = new Date(t * 1000);
  return `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")} ${d.toTimeString().slice(0, 5)}`;
}

export function claudeGauge(
  key: string,
  label: string,
  w: ClaudeWindow | null | undefined,
  now: number,
  why: string | null | undefined,
  { cap = 101, previous = null, running = 0, note = "", period = null }: { cap?: number; previous?: PreviousWindow | null; running?: number; note?: string; period?: number | null } = {},
): Gauge {
  if (!w && previous) return newWindowGauge(key, label, previous, now, running, note, period);
  if (!w) return unknownGauge(key, label, why);
  const pct = Math.round(w.used_percent);
  const reset = w.resets_at - now;
  return quotaGauge(
    key,
    label,
    w.used_percent,
    `${pct}% · ${untilReset(reset)}`,
    [
      [T.used, `${pct}%`],
      [T.threshold, cap <= 100 ? G.noNewWorker(cap) : G.turnsYellow(90)],
      [T.resets, TEXTS.time.inSpan(duration(reset))],
      ...(w.projected_percent == null ? [] : [[T.projected, G.projectedPercent(Math.round(w.projected_percent))] as const]),
      ...weekSlope(w.slope),
      readRow(w.seen_at, now),
    ],
    cap,
  );
}

/** `key`, `label`: another owner account's, on a machine of several (spec tracerworks-dev#3). */
export function actionsGauge(a: ActionsQuota | null | undefined, now: number, key = "actions", label: string = G.actions): Gauge {
  if (!a || a.used_percent == null || a.used_minutes == null || a.included_minutes == null || a.resets_at == null)
    return unknownGauge(key, label, a?.error);
  const pct = Math.round(a.used_percent);
  const reset = a.resets_at - now;
  return quotaGauge(key, label, a.used_percent, `${int(a.used_minutes)}/${int(a.included_minutes)}min · ${pct}% · ${untilReset(reset)}`, [
    [T.used, G.minutesOf(int(a.used_minutes), int(a.included_minutes), pct)],
    [T.threshold, G.includedMinutes(int(a.included_minutes))],
    [T.resets, TEXTS.time.inSpan(duration(reset))],
    ...(a.projected_minutes == null ? [] : [[T.projected, G.projectedMinutes(int(a.projected_minutes), a.projected_minutes > a.included_minutes)] as const]),
    ...minutesSlope(a.slope),
    readRow(a.read_at, now),
  ]);
}

/** The CPU, measured by serve's history cycle (#836): busy share over the last minute. */
export const cpuGauge = (pct: number | null | undefined, at: number | null | undefined, now: number): Gauge =>
  pct == null
    ? unknownGauge("cpu", G.cpu, G.cpuWhy)
    : quotaGauge("cpu", G.cpu, pct, `${Math.round(pct)}%`, [[T.busy, G.cpuBusy(Math.round(pct))], [T.threshold, G.turnsYellow(90)], readRow(at, now)], 90);

/** The VPS cleaner's last pass (#1726): what it did, and only what it could not do. */
function cleanupRows(c: Cleanup | null | undefined): [string, string][] {
  if (!c) return [[T.cleanup, G.noCleanup]];
  const n = (k: string) => c.counts[k] ?? 0;
  return [[T.cleanup, G.cleanupSaid(c.at, n("removed"), n("processes"), n("worktrees"), n("freed"))], ...c.alerts.map((a) => [T.notCleaned, a] as [string, string])];
}

/** Every gauge of the machine, in order: RAM, CPU, disk, the two Claude windows, Actions (and another account's). */
export function gauges(v: Vps, readAt: number | null | undefined, workers: readonly Worker[], now: number): Gauge[] {
  const ram = v.memory_available_mb;
  const total = v.memory_total_mb;
  const q = v.quota ?? {};
  const c = v.claude_quota ?? {};
  const prev = c.previous ?? {};
  const running = workers.filter((w) => w.provider === "claude" && w.state === "active").length;
  const gb = (mb: number) => (mb / 1024).toFixed(1);
  const diskPct = v.disk_total_kb && v.disk_available_kb != null ? 100 - (v.disk_available_kb / v.disk_total_kb) * 100 : null;
  const declared = q.used_percent == null ? "" : G.declared(q.used_percent);
  return [
    // RAM, CPU and disk all say what is TAKEN (the operator, 30/09): every bar fills as it is used
    ram != null && total
      ? {
          ...quotaGauge("ram", G.ram, ((total - ram) / total) * 100, `${gb(total - ram)}/${gb(total)}${G.gb}`, [
            [T.taken, `${G.ofGb(gb(total - ram), gb(total))} (${Math.round(((total - ram) / total) * 100)}%)`],
            [T.free, `${gb(ram)}${G.gb}`],
            readRow(readAt, now),
          ]),
          tone: "ok",
        }
      : unknownGauge("ram", G.ram, TEXTS.unreadable),
    cpuGauge(v.cpu_percent, v.cpu_at, now),
    diskPct == null
      ? unknownGauge("disk", G.disk, TEXTS.unreadable)
      : {
          ...quotaGauge("disk", G.disk, diskPct, `${Math.round(diskPct)}%`, [
            [T.taken, `${Math.round(diskPct)}%`],
            [T.free, `${gb((v.disk_available_kb ?? 0) / 1024)}${G.gb}`],
            [T.threshold, G.alertAt(90)],
            ...cleanupRows(v.cleanup),
            readRow(readAt, now),
          ]),
          tone: diskPct > 90 || (v.cleanup && v.cleanup.alerts.length) ? "bad" : "warn",
        },
    ...[claudeGauge("claude5h", G.fiveHours, c.five_hour, now, c.error, { previous: prev.five_hour ?? null, running, period: 5 * 3600 })].filter((g) => !g.absent),
    claudeGauge("claudeweek", G.week, c.seven_day, now, (c.error || TEXTS.unknown) + declared, {
      cap: q.cap_percent ?? 101,
      previous: prev.seven_day ?? null,
      running,
      note: declared,
    }),
    actionsGauge(v.actions_quota, now),
    ...(v.actions_quotas_others ?? []).map((a) => actionsGauge(a, now, `actions:${a.account ?? ""}`, `${G.actions} ${a.account ?? ""}`)),
  ];
}

/** How long a touched detail stays (#848): it closes by itself, nothing to arm. */
export const TOUCH_TIP_MS = 4000;

/**
 * When a detail shows (#848): on hover, until the pointer leaves; on a touch
 * screen a tap shows it and it closes by itself; a second tap restarts the
 * clock, on the one tapped last.
 */
export function detailTip<Id>({
  show,
  hide,
  later,
  cancel,
}: {
  show: (key: string) => void;
  hide: () => void;
  later: (f: () => void, ms: number) => Id;
  cancel: (id: Id) => void;
}) {
  let open: string | null = null;
  let timer: Id | null = null;
  const stop = () => {
    if (timer != null) cancel(timer);
    timer = null;
  };
  return {
    get open() {
      return open;
    },
    enter(key: string, touch = false) {
      stop();
      open = key;
      show(key);
      if (touch)
        timer = later(() => {
          timer = null;
          open = null;
          hide();
        }, TOUCH_TIP_MS);
    },
    leave(touch = false) {
      if (touch || open == null) return;
      stop();
      open = null;
      hide();
    },
  };
}

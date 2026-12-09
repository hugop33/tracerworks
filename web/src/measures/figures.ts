/**
 * MEASURES, WHAT THE SCREEN DRAWS (#1821, spec tracerworks-dev#130): the
 * tiles over the span, the quotas' sentences, each chart's rows — pure,
 * from `measures.json` as `serve` answers it (`trends.py`, unchanged). A
 * gap is a gap, never a zero. And the read of the screen's figures: at most
 * every 5 s, never twice in flight (#19).
 */
import { int } from "@/live/time";
import type { Slope } from "@/live/types";
import { TEXTS } from "@/texts";

const M = TEXTS.measures;
const HOUR_S = 3600;

/** A quota's period in progress: its readings, its projection to the reset (#2048). */
export type ClaudeWeek = {
  readonly start: number;
  readonly end: number;
  readonly seven_day: readonly (readonly [number, number])[];
  readonly projected: number | null;
  readonly slope: Slope | null;
};
export type ActionsMonth = {
  readonly start: number;
  readonly end: number;
  readonly points: readonly (readonly [number, number])[];
  readonly included: number;
  readonly projected: number | null;
  readonly slope: Slope | null;
};
export type Flaky = { readonly test: string; readonly failures: number; readonly last_at: number; readonly last_url: string; readonly rules: readonly string[] };
export type Alert = {
  readonly key: string;
  readonly text: string;
  readonly opened_at: number;
  readonly closed_at: number | null;
  readonly sent: boolean;
  readonly silenced: boolean;
};

/** `measures.json` (`trends.py`): a value a day of the span, `null` a day without one. */
export type Measures = {
  readonly error?: string | null;
  readonly now: number;
  readonly span: number;
  readonly days: readonly string[];
  readonly series: Readonly<Record<string, readonly (number | null)[]>>;
  readonly period?: { readonly ci_p50?: number | null; readonly ci_p90?: number | null; readonly first_green?: number | null } | null;
  readonly runners: Readonly<Record<string, readonly (number | null)[]>>;
  readonly quotas?: { readonly claude?: ClaudeWeek | null; readonly actions?: ActionsMonth | null } | null;
  /** The last 7 days hour by hour (#2051): `[t, memory available MB, CPU %, disk %]`, null where unread. */
  readonly hours?: { readonly vps?: readonly (readonly [number, number | null, number | null, number | null])[]; readonly memory_total_mb?: number | null } | null;
  readonly flaky: readonly Flaky[];
  readonly alerts: readonly Alert[];
};

type Series = readonly (number | null | undefined)[] | undefined;
export const present = (a: Series): number[] => (a ?? []).filter((v): v is number => v != null);
export const sumOf = (a: Series): number => present(a).reduce((x, y) => x + y, 0);
export function medianOf(a: Series): number | null {
  const s = present(a).sort((x, y) => x - y);
  if (!s.length) return null;
  const mid = s.length >> 1;
  return s.length % 2 ? (s[mid] as number) : ((s[mid - 1] as number) + (s[mid] as number)) / 2;
}
export const one = (v: number): string => (Math.round(v * 10) / 10).toString();

/** The eight tiles over the span (#1821, #1822; 03/12): each from its daily series, a gap left out; what nothing measures says so. */
export function measureTiles(m: Pick<Measures, "days" | "series" | "period">): (readonly [string, string, string])[] {
  const S = m.series;
  const T = M.tile;
  const n = m.days.length;
  const none = M.noData;
  const perDay = (k: string) => (present(S[k]).length ? `${one(sumOf(S[k]) / present(S[k]).length)}${M.perDay}` : none);
  const runs = sumOf(S.runs_green) + sumOf(S.runs_red) + sumOf(S.runs_other);
  const nights = present(S.night_ok);
  const lowest = present(S.mem_min_gb);
  // the span's own figures (#1834's review), never a median of daily medians
  const P = m.period ?? {};
  const p50 = P.ci_p50 ?? null;
  const p90 = P.ci_p90 ?? null;
  const cost = medianOf(S.cost_m);
  return [
    [T.merged, perDay("merged"), M.inSpan(sumOf(S.merged), n)],
    [T.deploys, present(S.deploys).length ? String(sumOf(S.deploys)) : none, M.inDays(n)],
    [T.red, runs ? `${Math.round((100 * sumOf(S.runs_red)) / runs)}%` : none, M.redOf(sumOf(S.runs_red), runs)],
    [T.ciDuration, p50 == null ? none : `${one(p50)} min`, p90 == null ? M.prsOnly : M.p90(one(p90))],
    [T.nights, nights.length ? `${nights.filter((v) => v === 1).length}/${nights.length}` : none, M.nightsSub],
    [T.firstGreen, P.first_green == null ? none : `${Math.round(P.first_green)}%`, M.firstGreenSub],
    [T.cost, cost == null ? none : `≈ ${one(cost)} M`, M.costSub],
    [T.memory, lowest.length ? `${one(Math.min(...lowest))} GB` : none, M.lowReadings(sumOf(S.mem_low))],
  ];
}

/**
 * A CHART'S FIGURE OVER THE SPAN, where one is natural (03/12: « pas
 * forcément des grands chiffres »): its total, the span's own figure, its
 * lowest — said « — » when nothing was read, never a zero (a
 * count read as 0 is a 0).
 */
type Fmt = (v: number) => string;

/** The total of a chart's series, all its parts summed. */
export function totalOf(m: Pick<Measures, "series">, keys: readonly string[], fmt: Fmt = int): string {
  const read = keys.flatMap((k) => present(m.series[k]));
  return read.length ? fmt(read.reduce((a, b) => a + b, 0)) : M.none;
}

/** The last value read: a running total's, never a sum. */
export function latestOf(m: Pick<Measures, "series">, key: string): string {
  const last = present(m.series[key]).at(-1);
  return last == null ? M.none : int(last);
}

/** The lowest value of the span. */
export function lowestOf(m: Pick<Measures, "series">, key: string, fmt: Fmt): string {
  const read = present(m.series[key]);
  return read.length ? fmt(Math.min(...read)) : M.none;
}

/** A figure the server computed over the span itself (`period`: the CI's median, the first green). */
export const spanOwn = (v: number | null | undefined, fmt: Fmt): string => (v == null ? M.none : fmt(v));

/** The days a slope was read over, as the gauges say it (#864). */
const daysOf = (s: Slope | null | undefined) => (s ? TEXTS.gauge.lastDays(s.days, s.window_days, s.half_life_days ?? null) : "");

/**
 * A quota's head, as Supabase heads a chart with its figures (`ChartMetric`,
 * the design system's `chart-composed-demo`): what is used now, the end of
 * the period at this pace — its pace, or why there is none, in its tooltip —
 * and the alarm, said: red when the Claude week runs out before the reset,
 * yellow when the Actions month passes its plan.
 */
export type QuotaHead = { readonly now: string; readonly end: string; readonly pace: string; readonly alarm: string | null };

const lastOf = (points: readonly (readonly [number, number])[]) => points[points.length - 1]?.[1] ?? null;

/** The Claude week's head (#2048): the week used, its end at this pace. */
export function claudeHead(c: ClaudeWeek): QuotaHead {
  const used = lastOf(c.seven_day);
  return {
    now: used == null ? M.none : `${Math.round(used)}%`,
    end: c.projected == null ? M.none : `≈ ${Math.round(c.projected)}%`,
    pace: c.projected == null ? M.weekNoSlope : M.weekPace(daysOf(c.slope)),
    alarm: c.projected != null && c.projected >= 100 ? M.exhausted : null,
  };
}

/** The Actions month's head (#2048): the minutes billed, the month's end at this pace. */
export function actionsHead(a: ActionsMonth): QuotaHead {
  const used = lastOf(a.points);
  return {
    now: used == null ? M.none : `${int(used)} min`,
    end: a.projected == null ? M.none : `≈ ${int(a.projected)} min`,
    pace: a.projected == null ? M.monthNoSlope : M.monthPace(int(a.included), daysOf(a.slope)),
    alarm: a.projected != null && a.projected > a.included ? M.overrun : null,
  };
}

/** A row of a chart on the time axis: its instant in ms (`timestamp`, the kit's), each series' value. */
export type TimeRow = { readonly timestamp: number; readonly [k: string]: number | null };

/**
 * A quota's chart rows (#2048): its readings, then its projection dashed
 * from the last one to the reset — hour by hour, for the kit's curves are
 * steps —, the projection stopped at the top of its axis.
 */
export function quotaRows(points: readonly (readonly [number, number])[], end: number, projected: number | null, top: number | null = null): TimeRow[] {
  const rows: TimeRow[] = points.map(([t, v]) => ({ timestamp: t * 1000, used: v, projection: null }));
  const last = points[points.length - 1];
  if (!last || projected == null || end <= last[0]) return rows;
  const [lt, lv] = last;
  rows[rows.length - 1] = { timestamp: lt * 1000, used: lv, projection: lv };
  const at = (t: number) => lv + ((projected - lv) * (t - lt)) / (end - lt);
  // on the round hours, then the reset itself: the projection ends where it says
  const ts: number[] = [];
  for (let t = Math.floor(lt / HOUR_S) * HOUR_S + HOUR_S; t < end; t += HOUR_S) ts.push(t);
  ts.push(end);
  for (const t of ts) {
    const v = at(t);
    rows.push({ timestamp: t * 1000, used: null, projection: top != null ? Math.min(v, top) : v });
    if (top != null && v >= top) break;
  }
  return rows;
}

/** An axis to a round top: 4 or 5 even ticks from 0 (the page's `niceMax`), never a tick the chart hides. */
export function niceTicks(max: number): number[] {
  if (!(max > 0)) return [0, 1];
  const p = 10 ** Math.floor(Math.log10(max / 4));
  const step = ([1, 2, 2.5, 5, 10].map((k) => k * p).find((k) => k * 4 >= max * (1 - 1e-9)) ?? 10 * p);
  const top = Math.ceil(max / step - 1e-9) * step;
  return Array.from({ length: Math.round(top / step) + 1 }, (_, i) => i * step);
}

/**
 * A chart's rows framed by its span: an empty row at its start and at its
 * end when its readings do not reach them, so that the kit's dates under the
 * plot — its first row's and its last's — are the span's edges.
 */
export function framed(rows: readonly TimeRow[], start: number, end: number): TimeRow[] {
  const empty = (t: number): TimeRow => ({ timestamp: t * 1000 });
  const first = rows[0]?.timestamp ?? Infinity;
  const last = rows[rows.length - 1]?.timestamp ?? -Infinity;
  return [...(first > start * 1000 ? [empty(start)] : []), ...rows, ...(last < end * 1000 ? [empty(end)] : [])];
}

/** A chart's series: its key in `series`, its name, its colour. */
export type Part = { readonly k: string; readonly name: string; readonly color: string };

/** A daily chart's rows: a day each (`timestamp`, the kit's), each part's value — null a gap. */
export function dailyRows(m: Pick<Measures, "days" | "series">, keys: readonly string[]): Record<string, string | number | null>[] {
  return m.days.map((d, i) => Object.fromEntries([["timestamp", d], ...keys.map((k) => [k, m.series[k]?.[i] ?? null])]));
}

/** Nothing to draw: no part has a value. */
export const emptyOf = (m: Pick<Measures, "series">, keys: readonly string[]): boolean => !keys.some((k) => present(m.series[k]).length);

/** The latest alerts first, the 12 latest shown (the verdict's 6), the rest behind « and n older ». */
export const ALERTS_SHOWN = 12;
export function alertsShown(alerts: readonly Alert[]): { readonly shown: Alert[]; readonly older: number; readonly all: Alert[] } {
  const all = [...alerts].sort((a, b) => b.opened_at - a.opened_at);
  return { shown: all.slice(0, ALERTS_SHOWN), older: Math.max(0, all.length - ALERTS_SHOWN), all };
}

/** An alert's « sent », « not sent », « not sent yet ». */
export const alertSent = (a: Alert): string => (a.sent ? M.alerts.sent : a.silenced ? M.alerts.silenced : M.alerts.notSentYet);

/** A test's name, then its file (`file::name`). */
export function testName(t: string): { readonly name: string; readonly file: string | null } {
  const [file, name] = t.split("::");
  return name ? { name, file: (file ?? "").split("/").pop() ?? null } : { name: file ?? t, file: null };
}

/**
 * THE SCREEN'S READ (#19: a page left on Measures piled up one 60 s
 * computation per cycle on `serve`): at most every 5 s, never asked again
 * while its last request has not answered, ok or not. The address asked
 * changed meanwhile (a span, a project) is asked at once, and the answer of
 * before dropped.
 */
export const TAB_FLOOR_MS = 5000;

export class TabLoader<T> {
  data: T | null = null;
  failed: string | null = null;
  private at = Number.NEGATIVE_INFINITY;
  private asked: { readonly url: string } | null = null;
  private want: string | null = null;

  constructor(
    private readonly read: (url: string) => Promise<T>,
    private readonly now: () => number,
    private readonly redraw: () => void,
  ) {}

  /** The address shown now: another one forgets what the last one said and is asked at once. */
  async load(url: string): Promise<void> {
    if (url !== this.want) {
      this.want = url;
      this.data = null;
      this.failed = null;
      this.at = Number.NEGATIVE_INFINITY;
    }
    if ((this.asked && this.asked.url === url) || this.now() - this.at < TAB_FLOOR_MS) return;
    const mine = { url };
    this.at = this.now();
    this.asked = mine;
    try {
      const data = await this.read(url);
      if (url === this.want) {
        this.data = data;
        this.failed = null;
      }
    } catch (err) {
      if (url === this.want) this.failed = err instanceof Error ? err.message : String(err);
    } finally {
      if (this.asked === mine) this.asked = null;
    }
    this.redraw();
  }
}

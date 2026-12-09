/**
 * TIMES AND NUMBERS AS THE ATELIER WRITES THEM (spec tracerworks-dev#130,
 * from the page at `/`): English, « 3 d 5 h », « 2h14 », « Sep 30 14:05 »,
 * « 1,520 ». The age of the snapshot is counted on the SERVER's clock
 * (the operator, 30/09: a phone's may be off).
 */
import { TEXTS } from "@/texts";

/** The server's cycle: a snapshot every 60 s at most. */
export const CYCLE_S = 60;
/** How soon the snapshot is read again while `serve` builds one (its first, or the next one said building). */
export const PENDING_S = 2;

/** Now, in seconds, on this browser's clock. */
export const nowS = (): number => Date.now() / 1000;

/** A span: « 3 d 5 h », « 2 h 14 min », « 0 min ». */
export function duration(seconds: number): string {
  const m = Math.max(0, Math.floor(seconds / 60));
  const h = Math.floor(m / 60);
  const d = Math.floor(h / 24);
  return d ? `${d} d ${h % 24} h` : h ? `${h} h ${m % 60} min` : `${m} min`;
}

/** The time to a reset, compact, on a gauge: « 3d5h », « 2h14 », « 9min ». */
export function untilReset(seconds: number): string {
  const m = Math.max(0, Math.floor(seconds / 60));
  const h = Math.floor(m / 60);
  const d = Math.floor(h / 24);
  if (d) return `${d}d${h % 24}h`;
  if (h) return `${h}h${String(m % 60).padStart(2, "0")}`;
  return `${m}min`;
}

/** A job's chrono (#859): 0 while it waits, ticking while it runs, frozen once finished. */
export function jobChrono(j: { readonly state: string; readonly started_at?: number | null; readonly completed_at?: number | null }, now: number): string {
  if (j.state === "waiting") return clock(0);
  if (j.state === "running") return j.started_at == null ? "?" : clock(now - j.started_at);
  return j.started_at == null || j.completed_at == null ? "—" : clock(j.completed_at - j.started_at);
}

/** A chrono to the second (#859, #869): « 1h 2m 3s », « 4m 5s », « 6s ». */
export function clock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor(s / 60) % 60;
  return h ? `${h}h ${m}m ${s % 60}s` : m ? `${m}m ${s % 60}s` : `${s}s`;
}

/** « 4 min ago », « 12 s ago »; « ? » when unknown. */
export function ago(t: number | null | undefined, now: number): string {
  if (t == null) return "?";
  const s = Math.max(0, now - t);
  return TEXTS.time.ago(s < 60 ? `${Math.floor(s)} s` : duration(s));
}

/** A whole number with its thousands: « 1,520 ». */
export const int = (n: number): string => Math.round(n).toLocaleString("en-US");

/** Tokens in thousands, everywhere (the operator, 01/10): « 297,897 k tokens ». */
export const tokens = (n: number | null | undefined): string => TEXTS.time.tokens(n == null ? "?" : `${int(n / 1e3)} k`);

/** A rank: 1st, 2nd, 3rd, 4th… 11th, 12th, 13th, 21st; nothing without one. */
export function rankText(n: number | null | undefined): string {
  if (n == null) return "";
  const teen = n % 100 >= 11 && n % 100 <= 13;
  return `${n}${teen ? "th" : (["th", "st", "nd", "rd"][n % 10] ?? "th")}`;
}

/** Minutes, then hours and minutes: « 16 min », « 1 h 5 min ». */
export const minutesText = (m: number): string => (m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`);

/** A time in minutes only, however long (03/12: a runner's job, « le temps en min c'est tout »): « 121 min ». */
export const inMinutes = (s: number): string => `${Math.max(0, Math.floor(s / 60))} min`;

/** How long a spec has waited for a place: « 40 min », « 3h », « 2 d ». */
export const waitedFor = (s: number): string =>
  s < 3600 ? `${Math.floor(s / 60)} min` : s < 86400 ? `${Math.floor(s / 3600)}h` : `${Math.floor(s / 86400)} d`;

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"] as const;

/** A day and its month: « Sep 30 ». */
export function dayMonth(t: number): string {
  const d = new Date(t * 1000);
  return `${MONTHS[d.getMonth()]} ${d.getDate()}`;
}

/** A time of day in this browser's zone; with its weekday when it is not today's (a week's window). */
export function timeOfDay(t: number, now: number): string {
  const d = new Date(t * 1000);
  const hm = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  return d.toDateString() === new Date(now * 1000).toDateString()
    ? hm
    : `${d.toLocaleDateString("en-GB", { weekday: "short" })} ${hm}`;
}

/** When something happened: « 14:05 » today, else its date « 02/12 14:05 » (03/12: the date, never « yesterday »). */
export function when(t: number | null | undefined, now: number): string {
  if (t == null) return "?";
  const d = new Date(t * 1000);
  const hm = d.toTimeString().slice(0, 5);
  const today = new Date(now * 1000);
  const days = Math.round((new Date(today.toDateString()).getTime() - new Date(d.toDateString()).getTime()) / 864e5);
  // the date, never « yesterday » nor « Dec 1 » (03/12): « 13:48 » today, « 02/12 20:46 » before
  return days === 0 ? hm : `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")} ${hm}`;
}

/** The snapshot's age on the server's clock: its age when served, plus the time since received here. */
export function snapshotAge(
  d: { readonly built_at?: number | null; readonly served_at?: number | null; readonly received_at?: number },
  now: number,
): number {
  const built = d.built_at ?? now;
  if (d.served_at != null && d.received_at != null) return Math.max(0, d.served_at - built + (now - d.received_at));
  return Math.max(0, now - built);
}

/** When to read the snapshot again without a stream: just after the next build, soon while building. */
export const nextLoadIn = (age: number, building: boolean): number => (building ? PENDING_S : Math.max(1, CYCLE_S + 1 - age));

/** The age: « < 1 min », whole minutes, then « 1 h 05 min » (spec tracerworks-dev#45). */
export function ageText(seconds: number): string {
  const m = Math.floor(seconds / 60);
  if (m < 1) return TEXTS.time.underMinute;
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, "0")} min`;
}

/** Past three cycles the snapshot is frozen, not late (tracerworks-dev#44). */
export const ageLate = (seconds: number): boolean => seconds >= 3 * CYCLE_S;

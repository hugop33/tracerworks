import type { ProjectPart, Setting, SettingsJson, Snapshot } from "@/api";
import { TEXTS } from "@/texts";

/**
 * THE SETTINGS TABLE (spec tracerworks-dev#123, preview k1), pure: the
 * machine, then one row per project the machine serves — as an earlier app's
 * console lists its organisations —, each opening its page.
 */

/** A state, always said with a word; the dot paints it. */
export type State = { readonly ok: boolean; readonly said: string };

export type TableRow = {
  /** `machine`, or a project's slug. */
  readonly slug: string;
  readonly name: string;
  /** Under the name: what the machine is, a project's repository. */
  readonly sub: string;
  /** None: the snapshot not read yet. */
  readonly state: State | null;
  /** « 3 / 7 »; none: unknown. */
  readonly inFlight: string | null;
  readonly settings: number;
  readonly changed: number;
  /** When a setting was last changed here (seconds); none: never, or no history yet. */
  readonly lastChange: number | null;
  /** The route its page is at. */
  readonly to: string;
};

export const MACHINE = "machine";

/** Its settings and those changed here; its last change, the history's (ticket #129), a setting taken back included. */
function counted(settings: readonly Setting[], last: number | null | undefined) {
  const set = settings.filter((s) => s.set);
  return { settings: settings.filter((s) => s.kind !== "fixed").length, changed: set.length, lastChange: last ?? null };
}

function inFlight(part: { readonly in_flight?: number | null; readonly in_flight_limit?: number | null } | undefined) {
  if (part?.in_flight == null || part.in_flight_limit == null) return null;
  return `${part.in_flight} / ${part.in_flight_limit}`;
}

/** Each project's part of the snapshot: by its slug, or the snapshot itself for a machine of one. */
function partOf(snapshot: Snapshot, slug: string, alone: boolean): ProjectPart | undefined {
  if (snapshot.projects !== undefined) return snapshot.projects.find((p) => p.slug === slug);
  return alone ? snapshot : undefined;
}

export function settingsTable(data: SettingsJson, read: Snapshot | null): TableRow[] {
  // the envelope `serve` answers while it builds its first snapshot: nothing known yet
  const snapshot = read?.built_at === null ? null : read;
  const machine = snapshot?.machine ?? snapshot ?? undefined;
  const paused = machine?.queue_paused === true;
  const running: State = paused ? { ok: false, said: TEXTS.settings.paused } : { ok: true, said: TEXTS.settings.running };
  const alone = data.projects.length === 1;
  return [
    {
      slug: MACHINE,
      name: TEXTS.settings.machine,
      sub: TEXTS.settings.machineSub,
      state: snapshot === null ? null : running,
      inFlight: inFlight(machine),
      ...counted(data.settings, data.last_change),
      to: `/settings/${MACHINE}`,
    },
    ...data.projects.map((project) => {
      const part = snapshot === null ? undefined : partOf(snapshot, project.slug, alone);
      const state =
        snapshot === null
          ? null
          : !paused && part?.sessions_readable === false
            ? { ok: false, said: TEXTS.settings.sessionsUnreadable }
            : running;
      return {
        slug: project.slug,
        name: project.slug,
        sub: part?.repo ?? "",
        state,
        inFlight: inFlight(part),
        ...counted(project.settings, project.last_change),
        to: `/settings/${project.slug}`,
      };
    }),
  ];
}

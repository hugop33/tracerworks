/**
 * ONE MACHINE, SEVERAL PROJECTS (spec tracerworks-dev#3): the snapshot is
 * then `{machine, projects}`; each project is drawn as one project's
 * snapshot always was, the machine's figures and limits in it. A project's
 * own snapshot (no machine file) is a machine of one.
 */
import type { MachinePart, Project, ProjectLook, SnapshotBody } from "./types";

/** Each project of the snapshot, the machine's figures in each. */
export function projectsOf(body: SnapshotBody): Project[] {
  const { projects, machine, ...top } = body;
  if (!Array.isArray(projects)) return [{ ...top, slug: top.slug ?? "", repo: top.repo ?? "", sessions_busy: null } as Project];
  const m: MachinePart = machine ?? {};
  return projects.map(
    (p) =>
      ({
        ...top,
        max_workers: m.max_workers,
        vps: m.vps,
        queue_paused: m.queue_paused,
        low_memory: m.low_memory,
        low_memory_minutes: m.low_memory_minutes,
        ...p,
        slug: p.slug ?? "",
        repo: p.repo ?? "",
        // the machine's limit in flight and its sessions: every project's chantiers count; its own, for the queue's order
        in_flight: m.in_flight,
        in_flight_limit: m.in_flight_limit,
        sessions_busy: m.sessions,
        project_in_flight: p.in_flight,
      }) as Project,
  );
}

/** The projects drawn: the one the filter keeps, or every one (a filter no project answers: every one). */
export function shownProjects<P extends { readonly slug: string }>(projects: readonly P[], only: string): readonly P[] {
  return only && projects.some((p) => p.slug === only) ? projects.filter((p) => p.slug === only) : projects;
}

/**
 * A project's pastel (spec tracerworks-dev#38): its place in the machine
 * file, the palette starting over past its 8 — a project added after the
 * others never changes theirs. A pill is never a state: none of the states'
 * colours. A project alone has none.
 */
export const HUES = ["#9fc8f2", "#f3bfa3", "#8fd3d8", "#eeaacb", "#ece3b0", "#a7dcc4", "#b9c7d6", "#d4b0a4"] as const;

/** The share of its pastel in a pill's ground, over the card's. */
export const HUE_GROUND_SHARE = 16;

/** Each pastel's name (spec tracerworks-dev#157), as a project's settings choose it: `tracerworks/look.py`'s `PALETTE`. */
export const HUE_NAMES = ["blue", "peach", "teal", "pink", "sand", "mint", "slate", "brick"] as const;

/** A project as its look is read: its slug, and its colour and trigram resolved by the server (spec tracerworks-dev#157). */
type Looked = { readonly slug: string; readonly look?: ProjectLook | null };

/** A project's pastel: the one chosen in its settings, else its place's (a server before the setting); none for a project alone. */
export function hueOf(projects: readonly Looked[], slug: string): string | null {
  if (projects.length < 2) return null;
  const at = projects.findIndex((p) => p.slug === slug);
  if (at < 0) return null;
  const named = HUE_NAMES.indexOf(projects[at]?.look?.color as (typeof HUE_NAMES)[number]);
  return HUES[named >= 0 ? named : at % HUES.length] ?? null;
}

/** What a project's pill says: its trigram chosen in its settings, else its slug. */
export function shortOf(projects: readonly Looked[], slug: string): string {
  return projects.find((p) => p.slug === slug)?.look?.short || slug;
}

/** A project's own figures on the server: `?project=<slug>`; nothing added for a project alone. */
export function ofProject(url: string, slug: string): string {
  return slug ? `${url}${url.includes("?") ? "&" : "?"}project=${encodeURIComponent(slug)}` : url;
}

/**
 * The tests' snapshots, built as the page's suite built them
 * (`dashboard.test.mjs`): a chantier in development, a calm project, two
 * projects on one machine. Never imported by the app.
 */
import type { Control, Issue, Project, SnapshotBody, Worker } from "@/live/types";

type Loose<T> = { -readonly [K in keyof T]?: T[K] | undefined };

/** A chantier at work in development, its title « Spec — chantier n ». */
export function chantier(spec: number, extra: Loose<Worker> = {}): Worker {
  return {
    spec,
    title: `Spec — chantier ${spec}`,
    state: "active",
    phase: "development",
    phase_text: "in development",
    phase_reason: null,
    asking: null,
    blocked_by: null,
    current_ticket: null,
    tickets: [],
    ...extra,
  } as Worker;
}

/** GitHub read, nothing waiting: one runner on line. */
export function calmControl(extra: Loose<Control> = {}): Control {
  return {
    pull_requests: [],
    runners: [{ name: "vps-1", status: "online", busy: false }],
    waiting_jobs: [],
    recent_runs: [],
    ...extra,
  } as Control;
}

/** A project as `projectsOf` gives it, calm by default. */
export function project(extra: Loose<Project> = {}): Project {
  return {
    slug: "",
    repo: "owner/repo",
    generated_at: 1_790_000_000,
    workers: [],
    queue: [],
    waiting: { specs: [], bugs: [], tasks: [], ideas: [], to_sort: [] },
    control: calmControl(),
    merge_queue: { testing: null, waiting: [], last_out: null },
    delivered: [],
    relauncher: null,
    order: [],
    github: { issues: "ok" },
    said_labels: ["bug", "idea", "ready-for-agent", "spec", "task", "ticket"],
    ...extra,
  } as Project;
}

/** A spec in the queue. */
export const queued = (number: number, extra: Loose<Issue> = {}): Issue => ({ number, title: `Spec — spec ${number}`, tickets: [], ...extra }) as Issue;

/** The time the board's tests are drawn at. */
export const BOARD_T = 1_790_000_000;

/** A machine of two projects, each its part. */
export function twoProjects(a: Loose<Project>, b: Loose<Project>, machine: SnapshotBody["machine"] = {}): SnapshotBody {
  const part = (slug: string, p: Loose<Project>) => ({ ...project({ slug, repo: `${slug}/repo`, ...p }) });
  return {
    generated_at: BOARD_T - 1,
    built_at: BOARD_T,
    building: false,
    machine: { max_workers: 2, sessions: 1, in_flight: 2, in_flight_limit: 6, queue_paused: false, vps: {}, low_memory: null, low_memory_minutes: 15, ...machine },
    projects: [part("owner", a), part("other", b)],
  } as SnapshotBody;
}

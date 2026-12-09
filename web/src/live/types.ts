/**
 * WHAT `serve` SAYS OF THE FACTORY (spec tracerworks-dev#130): the snapshot
 * (`snapshot.json`, `snapshot.py`), the local reading laid over it
 * (`local.json` and the `local` channel of `/events`, spec
 * tracerworks-dev#45) and the gauges (`gauges` channel). Only the fields the
 * app reads, as `serve` writes them: a field renamed there is a red build
 * here, never `undefined` on screen. Times are seconds since the epoch.
 */

export type TicketStatus = "done" | "current" | "todo";

export type Ticket = {
  readonly number: number;
  readonly title: string;
  readonly status: TicketStatus;
  readonly excerpt?: string | null;
};

/** A worker's model or effort (#2252): asked at its last start, sent as its log says. */
export type LevelSide = {
  readonly asked?: string | null;
  readonly seen?: string | null;
  readonly differs?: boolean;
  readonly label?: string | null;
  readonly anomaly?: string | null;
  readonly source?: string | null;
};

/** A chained chantier (spec tracerworks-dev#59): its parent spec; `held_for`, the PR whose merge the lock waits for. */
export type Chain = { readonly parent: number; readonly held_for?: number | null };

/** A ticket waiting for another chantier (spec tracerworks-dev#75). */
export type Waits = { readonly ticket: number; readonly blocker: number; readonly spec?: number | null };

/** A spec whose start was refused for want of a place (#2118): its rank among them, since when. */
export type PlaceWait = { readonly rank: number; readonly since: number };

export type CiState = "running" | "queued" | "success" | "failure" | "none" | "merged";

/** A CI job as GitHub lists it (#859). */
export type Job = {
  readonly name: string;
  readonly state: string;
  readonly runner?: string | null;
  readonly machine?: "vps" | "github" | null;
  readonly url?: string;
  readonly started_at?: number | null;
  readonly completed_at?: number | null;
};

/** What a worker's own reading knows of its pull request. */
export type PullRequestRef = { readonly number: number; readonly ci: CiState };

/** The ticket worked on: declared by the worker (its label), or deduced. */
export type CurrentTicket = { readonly number: number; readonly title: string; readonly declared?: boolean };

/** A chantier's spec on GitHub: read, not read yet (just launched), or GitHub did not answer (spec tracerworks-dev#165). */
export type SpecRead = "read" | "pending" | "failed";

/** A chantier with a worker. */
export type Worker = {
  readonly spec: number;
  /** Absent: read (a snapshot from before #165). */
  readonly spec_read?: SpecRead;
  /** its CI mode (spec tracerworks-dev#147): the spec's carried label, or the project's default */
  readonly ci_mode?: { readonly label: string; readonly source: "label" | "default" } | null;
  readonly title?: string | null;
  readonly state: string;
  readonly phase?: string | null;
  readonly phase_text?: string | null;
  readonly phase_reason?: string | null;
  readonly phase_since?: number | null;
  readonly role?: string | null;
  readonly set_aside?: { readonly for?: number | null } | null;
  readonly asking?: string | null;
  readonly blocked_by?: { readonly number: number; readonly reason?: string | null } | null;
  readonly chain?: Chain | null;
  readonly waits?: Waits | null;
  readonly place_wait?: PlaceWait | null;
  /** Its rank in the factory's order (#1823). */
  readonly rank?: number | null;
  /** null: not read yet (`spec_read`), else GitHub unreadable. */
  readonly tickets: readonly Ticket[] | null;
  readonly done?: number;
  readonly total?: number;
  readonly current_ticket?: CurrentTicket | null;
  readonly pull_request?: PullRequestRef | null;
  readonly session_occupied?: boolean;
  readonly session_hold_reason?: string | null;
  readonly alert?: string | null;
  readonly model?: LevelSide | null;
  readonly effort?: LevelSide | null;
  readonly provider?: string | null;
  readonly last_activity?: number | null;
  readonly tokens?: number | null;
  readonly branch?: string | null;
  readonly started_at?: number | null;
  readonly history?: readonly string[] | null;
  readonly labels?: readonly string[] | null;
  readonly excerpt?: string | null;
};

/** An open issue: a spec in the queue, or one waiting on GitHub (#1820). */
export type Issue = {
  readonly number: number;
  readonly title?: string | null;
  readonly labels?: readonly string[] | null;
  readonly is_starred?: boolean;
  readonly prioritized?: boolean;
  readonly created_at?: number | null;
  readonly open_tickets?: number | null;
  readonly waits_launch?: boolean;
  readonly tickets?: readonly Ticket[] | null;
  readonly done?: number;
  readonly total?: number;
  readonly excerpt?: string | null;
  readonly waits?: Waits | null;
  readonly place_wait?: PlaceWait | null;
};

export type Nature = "specs" | "bugs" | "tasks" | "ideas" | "to_sort";

/** Waiting on GitHub, by nature; an array (a snapshot from before #857), or null: unknown. */
export type Waiting = Partial<Record<Nature, readonly Issue[]>>;

export type PullRequest = {
  readonly number: number;
  readonly title: string;
  readonly url: string;
  readonly branch?: string | null;
  readonly spec?: number | null;
  readonly ci: CiState;
  readonly ci_since?: number | null;
  readonly ci_url?: string | null;
  /** null: unreadable; absent: not read. */
  readonly ci_jobs?: readonly Job[] | null;
  readonly reds?: number | null;
  readonly red_owner?: string | null;
  readonly red_exhausted?: boolean;
  readonly red_unowned_since?: number | null;
  readonly auto_merge?: boolean;
};

export type RunnerJob = {
  readonly name: string;
  readonly pr?: number | null;
  readonly branch?: string | null;
  readonly started_at?: number | null;
  readonly url?: string | null;
};

export type Runner = {
  readonly name: string;
  readonly status: string;
  readonly busy: boolean;
  readonly job?: RunnerJob | null;
};

export type WaitingJob = {
  readonly job: string;
  readonly pr?: number | null;
  readonly branch?: string | null;
  readonly since?: number | null;
  readonly url: string;
};

export type Run = {
  readonly url: string;
  readonly workflow: string;
  readonly title: string;
  readonly conclusion?: string | null;
  readonly pr?: number | null;
  readonly branch?: string | null;
  readonly duration?: number | null;
  readonly finished_at?: number | null;
  readonly runners?: readonly string[] | null;
};

/** The pull requests, runners, jobs and runs of a project; null: GitHub unreadable. */
export type Control = {
  readonly pull_requests: readonly PullRequest[] | null;
  readonly runners: readonly Runner[] | null;
  readonly waiting_jobs: readonly WaitingJob[] | null;
  readonly recent_runs?: readonly Run[] | null;
};

/** A pull request's stay in the merge queue (spec tracerworks-dev#67). */
export type QueueStay = {
  readonly pull: number;
  readonly light?: { readonly by: readonly number[] } | null;
  readonly reused_from?: string | null;
  readonly reused_by?: string | null;
  readonly cancelled?: { readonly url: string } | null;
  readonly started_at?: number | null;
  readonly run_url?: string | null;
};

export type QueueExit = { readonly pull: number; readonly outcome: string; readonly left_at?: number | null };

export type MergeQueue = {
  readonly testing: QueueStay | null;
  readonly waiting: readonly QueueStay[];
  readonly last_out?: QueueExit | null;
};

export type ProdState = "prod" | "not_yet" | "unknown" | "none";

/** A merge or a deployment of the last days (spec tracerworks-dev#38). */
export type Delivered = {
  readonly kind: string;
  readonly number: number;
  readonly title: string;
  readonly url: string;
  readonly at: number;
  readonly spec?: number | null;
  readonly spec_title?: string | null;
  readonly prod?: { readonly state: string } | null;
  readonly install?: boolean;
};

export type Relauncher = { readonly next_at?: number | null; readonly refusal?: string | null };

export type LowMemory = {
  readonly since: number;
  readonly top?: readonly { readonly name: string; readonly mb: number; readonly spec?: number | null }[] | null;
};

export type Slope = {
  readonly per_day: number;
  readonly days: number;
  readonly window_days: number;
  readonly half_life_days?: number | null;
};

export type ClaudeWindow = {
  readonly used_percent: number;
  readonly resets_at: number;
  readonly seen_at?: number | null;
  readonly projected_percent?: number | null;
  readonly slope?: Slope | null;
};

/** A window past its reset with no reading since (#862). */
export type PreviousWindow = {
  readonly used_percent: number;
  readonly seen_at: number;
  readonly ended_at: number;
  readonly next_resets_at?: number | null;
};

export type ActionsQuota = {
  readonly account?: string;
  readonly used_minutes?: number | null;
  readonly included_minutes?: number | null;
  readonly used_percent?: number | null;
  readonly resets_at?: number | null;
  readonly read_at?: number | null;
  readonly error?: string | null;
  readonly projected_minutes?: number | null;
  readonly slope?: Slope | null;
};

export type Cleanup = {
  readonly at: string;
  readonly counts: Readonly<Record<string, number>>;
  readonly alerts: readonly string[];
};

/** The machine's gauges (#822). */
export type Vps = {
  readonly memory_available_mb?: number | null;
  readonly memory_total_mb?: number | null;
  readonly cpu_percent?: number | null;
  readonly cpu_at?: number | null;
  readonly disk_available_kb?: number | null;
  readonly disk_total_kb?: number | null;
  readonly quota?: { readonly used_percent?: number | null; readonly cap_percent?: number | null } | null;
  readonly claude_quota?: {
    readonly five_hour?: ClaudeWindow | null;
    readonly seven_day?: ClaudeWindow | null;
    readonly previous?: { readonly five_hour?: PreviousWindow | null; readonly seven_day?: PreviousWindow | null } | null;
    readonly error?: string | null;
  } | null;
  readonly actions_quota?: ActionsQuota | null;
  readonly actions_quotas_others?: readonly ActionsQuota[] | null;
  readonly cleanup?: Cleanup | null;
  /** When the local reading read them (spec tracerworks-dev#45). */
  readonly read_at?: number | null;
};

/** One project as the app draws it: a project's own snapshot, the machine's figures in it. */
/** A project's colour (a pastel's name) and trigram, resolved by the server (spec tracerworks-dev#157). */
export type ProjectLook = { readonly color: string; readonly short: string };

export type Project = {
  readonly slug: string;
  readonly repo: string;
  /** Its look, chosen in its settings or its defaults; absent from a server before them. */
  readonly look?: ProjectLook | null;
  readonly generated_at?: number | null;
  readonly workers: readonly Worker[];
  /** null: GitHub unreadable. */
  readonly queue: readonly Issue[] | null;
  readonly waiting?: Waiting | readonly unknown[] | null;
  readonly control: Control;
  readonly merge_queue?: MergeQueue | null;
  readonly delivered: readonly Delivered[] | null;
  readonly relauncher?: Relauncher | null;
  /** The labels a row's place already says (its nature, the ready label), from the project file. */
  readonly said_labels?: readonly string[] | null;
  /** the project's CI modes, its carried labels — the first is its default */
  readonly ci_modes?: readonly string[] | null;
  readonly order?: readonly { readonly role?: string }[] | null;
  readonly sessions_readable?: boolean;
  readonly machine_reruns?: readonly { readonly pull: number; readonly text: string }[] | null;
  readonly red_unowned_minutes?: number | null;
  readonly github?: { readonly issues?: string } | null;
  /** The machine's, in each project (`projectsOf`). */
  readonly in_flight?: number | null;
  readonly in_flight_limit?: number | null;
  readonly max_workers?: number | null;
  readonly sessions_busy?: number | null;
  /** The project's own chantiers in flight: the queue's order between projects. */
  readonly project_in_flight?: number | null;
  readonly vps?: Vps | null;
  readonly queue_paused?: boolean;
  readonly low_memory?: LowMemory | null;
  readonly low_memory_minutes?: number | null;
};

/** What a project's part of the snapshot says, as served (`projects[]`, or the body itself for a project alone). */
export type ProjectPart = Omit<Project, "slug" | "repo"> & { readonly slug?: string; readonly repo?: string };

export type MachinePart = {
  readonly max_workers?: number | null;
  readonly sessions?: number | null;
  readonly in_flight?: number | null;
  readonly in_flight_limit?: number | null;
  readonly queue_paused?: boolean;
  readonly vps?: Vps | null;
  readonly low_memory?: LowMemory | null;
  readonly low_memory_minutes?: number | null;
};

/**
 * `GET /snapshot.json`: a machine of several projects says `machine` once and
 * `projects`; a machine of one project is that project's snapshot itself.
 * `built_at` null: `serve` is building its first one.
 */
export type SnapshotBody = Partial<ProjectPart> & {
  readonly built_at?: number | null;
  readonly building?: boolean;
  readonly build_error?: string | null;
  readonly served_at?: number | null;
  readonly machine?: MachinePart;
  readonly projects?: readonly ProjectPart[];
  /** When this browser received it (seconds, its own clock). */
  readonly received_at?: number;
};

/** The local reading (spec tracerworks-dev#45), its gauges aside. `over`: the full snapshot it stands on. */
export type LocalReading = Partial<ProjectPart> & {
  readonly over?: number | null;
  readonly read_at?: number | null;
  readonly machine?: MachinePart;
  readonly projects?: readonly Partial<ProjectPart>[];
};

/** The `gauges` channel: the machine's gauges, read at `read_at`. */
export type GaugesReading = { readonly read_at?: number | null; readonly vps?: Vps | null };

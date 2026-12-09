/**
 * WHAT `serve` ANSWERS, read by the app (spec tracerworks-dev#123): the same
 * JSON routes as the page at `/` — `settings.json`, `snapshot.json` —,
 * beside the app's `/app/`, under the same password. Each read has its
 * deadline (tracerworks-dev#114): a request the network lost is said, never
 * waited for.
 */

/**
 * What a setting is: a switch, a whole number, one of its `choices` — or a
 * line of a file the tab shows locked, never sent (spec tracerworks-dev#123).
 */
export type Kind = "bool" | "int" | "choice" | "list" | "fixed" | "colour" | "text";

/** When a value set takes effect: within a minute, for the workers started after, at the next refresh. */
export type Holds = "pass" | "launch" | "serve";

/** One setting, as `GET /settings.json` says it (#2190, spec tracerworks-dev#64 and #123). */
export type Setting = {
  readonly key: string;
  readonly block: string;
  readonly label: string;
  /** Its phrase, under the label; may be empty. */
  readonly description: string;
  readonly kind: Kind;
  readonly unit: string;
  readonly holds: Holds | null;
  readonly choices?: readonly string[] | null;
  readonly value: unknown;
  readonly default: unknown;
  readonly minimum: number | null;
  readonly maximum: number | null;
  /** Changed here: the state file holds a value of its own. */
  readonly set: boolean;
  /** A project's: where its default comes from — its file, or what the machine sets for every project. */
  readonly default_source?: "project file" | "machine";
  /** A list (ticket #128): may it be left empty; are its items regular expressions. */
  readonly empty_ok?: boolean;
  readonly patterns?: boolean;
  /** When it was changed here (seconds), once the history of changes exists. */
  readonly set_at?: number | null;
};

/** A block of settings: its section on the page. `locked`: the files' lines alone, no control. */
export type Block = {
  readonly key: string;
  readonly label: string;
  readonly description: string;
  readonly locked: boolean;
};

/** A project served, its settings over its project file's. */
export type ProjectSettings = {
  readonly slug: string;
  /** Its last change here, any setting (seconds; the history's, ticket #129); none: never. */
  readonly last_change?: number | null;
  readonly repo?: string | null;
  /** Its project file in its repository. */
  readonly file?: string | null;
  readonly blocks: readonly Block[];
  readonly settings: readonly Setting[];
};

/** `GET /settings.json`: the machine's settings, then each project's. */
export type SettingsJson = {
  /** The machine's last change here (seconds; the history's, ticket #129); none: never. */
  readonly last_change?: number | null;
  readonly blocks: readonly Block[];
  readonly settings: readonly Setting[];
  readonly projects: readonly ProjectSettings[];
  /** Projects the state file sets that the machine does not serve: set aside. */
  readonly ignored?: readonly string[];
};

/** The part of a project's snapshot the app reads. */
export type ProjectPart = {
  readonly slug?: string;
  readonly repo?: string;
  /** None: the history base unreadable — unknown. */
  readonly in_flight?: number | null;
  readonly in_flight_limit?: number | null;
  readonly sessions_readable?: boolean;
  /** A machine of one project says it here (not under `machine`). */
  readonly queue_paused?: boolean;
};

/**
 * `GET /snapshot.json`, the part the app reads: a machine of several
 * projects says `machine` once and `projects`; a machine of one project is
 * that project's snapshot itself.
 */
export type Snapshot = ProjectPart & {
  /** When it was built; none: `serve` is building its first one, nothing is known yet. */
  readonly built_at?: number | null;
  readonly building?: boolean;
  readonly machine?: {
    readonly in_flight?: number | null;
    readonly in_flight_limit?: number | null;
    readonly queue_paused?: boolean;
  };
  readonly projects?: readonly ProjectPart[];
};

/** How long a read waits before it is said lost. */
export const READ_DEADLINE_MS = 20_000;

/** A route of `serve`, beside the app: `/app/` → `/<route>`, whatever prefix a proxy adds. */
export function routeOf(name: string): string {
  return new URL(`../${name}`, document.baseURI).href;
}

/** How long a figure `serve` computes (Measures, a delivery) may take: kept 60 s there (#19). */
export const COMPUTED_DEADLINE_MS = 60_000;

/**
 * One JSON route, read within its deadline; a refusal or a loss throws,
 * said. The deadline is raced, not only signalled (tracerworks-dev#114): a
 * request the network lost — or a body that stops halfway — fails at it, let
 * go even if the fetch ignores its signal.
 */
export async function readJson<T>(name: string, deadline = READ_DEADLINE_MS): Promise<T> {
  const controller = new AbortController();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const late = new Promise<never>((_, reject) => {
    timer = setTimeout(() => {
      controller.abort();
      reject(new Error(`no answer within ${Math.round(deadline / 1000)} s`));
    }, deadline);
  });
  const read = (async () => {
    const answer = await fetch(routeOf(name), { signal: controller.signal, cache: "no-store" });
    if (!answer.ok) throw new Error(`${answer.status} ${(await answer.text()).trim()}`);
    return (await answer.json()) as T;
  })();
  try {
    return await Promise.race([read, late]);
  } catch (error) {
    if (controller.signal.aborted) throw new Error(`no answer within ${Math.round(deadline / 1000)} s`);
    throw error;
  } finally {
    clearTimeout(timer);
    read.catch(() => undefined); // a read let go fails later, unheard
  }
}

/** The action header `POST /settings` asks for: a page of another site cannot send it. */
export const SETTINGS_ACTION = "settings";

/**
 * `POST /settings`: the values changed (`null`, back to the file's), of the
 * machine or of `project`. The answer is `settings.json` as written; a
 * refusal throws `serve`'s own reason (« … must be a whole number from 0 to
 * 10, not 11 »).
 */
/** Why a request failed, in words: `serve`'s refusal, or the error itself. */
export function reasonOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export async function postSettings(
  changes: Readonly<Record<string, unknown>>,
  project: string | null,
  deadline = READ_DEADLINE_MS,
): Promise<SettingsJson> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), deadline);
  try {
    const answer = await fetch(routeOf("settings"), {
      method: "POST",
      signal: controller.signal,
      headers: { "Content-Type": "application/json", "X-Agentctl-Action": SETTINGS_ACTION },
      body: JSON.stringify(project === null ? changes : { project, ...changes }),
    });
    if (!answer.ok) throw new Error((await answer.text()).trim() || `${answer.status}`);
    return (await answer.json()) as SettingsJson;
  } catch (error) {
    if (controller.signal.aborted) throw new Error(`no answer within ${Math.round(deadline / 1000)} s`);
    throw error;
  } finally {
    clearTimeout(timer);
  }
}

/**
 * WHAT THE ATELIER READS, AND WHEN (spec tracerworks-dev#130): the app opens
 * `/events` (spec tracerworks-dev#117) and keeps the last state of each
 * channel — `snapshot` (a new one built: read `snapshot.json`), `local` (the
 * workers, the queue, the merge queue: laid over the snapshot), `gauges`.
 * `snapshot.json` serves at the opening and as the fallback: without a
 * stream (refused, lost), the snapshot is read on the server's 60-second
 * cycle and the local reading (`local.json`) every 5 s, as the page at `/`
 * did. A hidden tab asks nothing and holds no stream; back, at once.
 *
 * The last snapshot received is kept in THIS browser: the app opens on it at
 * once, said with its age (« data from … ago »), the fresh one replacing it.
 */
import { readJson } from "@/api";

import { splitGauges } from "./overlay";
import { CYCLE_S, nextLoadIn, nowS, PENDING_S, snapshotAge } from "./time";
import type { GaugesReading, LocalReading, SnapshotBody, Vps } from "./types";

export const SNAPSHOT_KEY = "tracerworks.dashboard.snapshot";
/** The local reading without a stream (spec tracerworks-dev#45). */
export const LOCAL_EVERY_MS = 5000;
/** After a failed read, again in 10 s rather than a whole cycle. */
export const RETRY_S = 10;
/** A stream refused or lost for good: tried again a minute later, the cycle reading meanwhile. */
export const REOPEN_MS = 60_000;

export type LiveState = {
  /** The last full snapshot, as served, and when this browser received it. */
  readonly raw: SnapshotBody | null;
  readonly local: LocalReading | null;
  readonly gauges: GaugesReading | null;
  /** The last read of the snapshot failed: why. */
  readonly failed: string | null;
  readonly localFailed: string | null;
  /** The snapshot shown is the one kept in this browser, not read yet. */
  readonly remembered: boolean;
  /** `serve` builds its first snapshot. */
  readonly building: boolean;
  readonly streaming: boolean;
};

/** What the source needs of the browser: replaced in the tests. */
export type World = {
  readonly read: <T>(name: string) => Promise<T>;
  readonly stream: (() => EventSourceLike) | null;
  readonly storage: Pick<Storage, "getItem" | "setItem">;
  readonly hidden: () => boolean;
  readonly now: () => number;
  readonly setTimeout: (f: () => void, ms: number) => unknown;
  readonly clearTimeout: (id: unknown) => void;
};

export type EventSourceLike = {
  readonly readyState: number;
  onopen: ((e: Event) => void) | null;
  onerror: ((e: Event) => void) | null;
  addEventListener(type: string, listener: (e: MessageEvent) => void): void;
  close(): void;
};

const CLOSED = 2;

export function browserWorld(eventsUrl: string): World {
  return {
    read: (name) => readJson(name),
    stream: typeof EventSource === "undefined" ? null : () => new EventSource(eventsUrl),
    storage: localStorage,
    hidden: () => document.visibilityState === "hidden",
    now: nowS,
    setTimeout: (f, ms) => window.setTimeout(f, ms),
    clearTimeout: (id) => window.clearTimeout(id as number),
  };
}

function remembered(storage: World["storage"]): SnapshotBody | null {
  try {
    const d = JSON.parse(storage.getItem(SNAPSHOT_KEY) ?? "null") as SnapshotBody | null;
    return d && d.built_at != null && (d.workers || d.projects) ? d : null;
  } catch {
    return null;
  }
}

const reason = (err: unknown) => (err instanceof Error ? err.message : String(err));

export class LiveSource {
  private state: LiveState;
  private readonly listeners = new Set<() => void>();
  private es: EventSourceLike | null = null;
  private snapshotTimer: unknown = null;
  private localTimer: unknown = null;
  private reopenTimer: unknown = null;
  private reading = false;
  /** A read asked while one was in flight: done right after it (a snapshot said meanwhile is never missed). */
  private again = false;
  private readingLocal = false;
  private stopped = false;

  constructor(private readonly world: World) {
    const kept = remembered(world.storage);
    this.state = { raw: kept, local: null, gauges: null, failed: null, localFailed: null, remembered: kept !== null, building: false, streaming: false };
  }

  readonly get = (): LiveState => this.state;

  readonly subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  private set(change: Partial<LiveState>) {
    this.state = { ...this.state, ...change };
    for (const l of this.listeners) l();
  }

  /** Read at once, and open the stream. */
  start(): void {
    this.stopped = false;
    void this.readSnapshot();
    this.open();
    this.tickLocal();
  }

  stop(): void {
    this.stopped = true;
    this.close();
    for (const t of [this.snapshotTimer, this.localTimer, this.reopenTimer]) if (t != null) this.world.clearTimeout(t);
    this.snapshotTimer = this.localTimer = this.reopenTimer = null;
  }

  /** The tab hidden: no stream, nothing asked. Shown again: the stream, and the snapshot if its cycle passed. */
  visibility(): void {
    if (this.world.hidden()) {
      this.close();
      return;
    }
    this.open();
    void this.readLocal();
    if (!this.reading && this.world.now() * 1000 >= this.dueAt) void this.readSnapshot();
  }

  /** The network back (a laptop out of sleep): ask at once, not at the next cycle (tracerworks-dev#114). */
  online(): void {
    void this.readSnapshot();
    void this.readLocal();
    this.open();
  }

  private dueAt = 0;

  private schedule(seconds: number) {
    if (this.snapshotTimer != null) this.world.clearTimeout(this.snapshotTimer);
    this.dueAt = (this.world.now() + seconds) * 1000;
    this.snapshotTimer = this.world.setTimeout(() => {
      this.snapshotTimer = null;
      if (!this.world.hidden()) void this.readSnapshot();
    }, seconds * 1000);
  }

  /** `snapshot.json`: at the opening, on each `snapshot` event, and on the cycle when no stream says it. */
  async readSnapshot(): Promise<void> {
    if (this.stopped) return;
    if (this.reading) {
      this.again = true;
      return;
    }
    this.reading = true;
    try {
      const body = await this.world.read<SnapshotBody>("snapshot.json");
      const received = { ...body, received_at: this.world.now() };
      if (body.built_at != null) {
        try {
          this.world.storage.setItem(SNAPSHOT_KEY, JSON.stringify(received));
        } catch {
          /* full: the app still works */
        }
        this.set({ raw: received, failed: null, remembered: false, building: false });
      } else this.set({ failed: null, building: true });
      // a stream says the next one; without, the cycle (a watchdog, with one)
      this.schedule(
        body.built_at == null ? PENDING_S : this.state.streaming ? 3 * CYCLE_S : nextLoadIn(snapshotAge(received, received.received_at), Boolean(body.building)),
      );
    } catch (err) {
      this.set({ failed: reason(err) });
      this.schedule(RETRY_S);
    } finally {
      this.reading = false;
      if (this.again) {
        this.again = false;
        void this.readSnapshot();
      }
    }
  }

  /** `local.json`, without a stream: every 5 s while shown. */
  async readLocal(): Promise<void> {
    if (this.readingLocal || this.state.streaming || this.stopped || this.world.hidden()) return;
    this.readingLocal = true;
    try {
      const reading = await this.world.read<LocalReading & { vps?: Vps | null }>("local.json");
      const { local, gauges } = splitGauges(reading);
      this.set({ local, gauges, localFailed: null });
    } catch (err) {
      this.set({ localFailed: reason(err) });
    } finally {
      this.readingLocal = false;
    }
  }

  private tickLocal() {
    this.localTimer = this.world.setTimeout(() => {
      void this.readLocal();
      if (!this.stopped) this.tickLocal();
    }, LOCAL_EVERY_MS);
  }

  private open() {
    if (this.es || this.stopped || this.world.hidden() || !this.world.stream) return;
    if (this.reopenTimer != null) this.world.clearTimeout(this.reopenTimer);
    this.reopenTimer = null;
    const es = this.world.stream();
    this.es = es;
    es.onopen = () => this.set({ streaming: true });
    es.onerror = () => {
      if (es.readyState !== CLOSED) return; // it reconnects by itself, and sends each channel again
      this.close();
      this.reopenTimer = this.world.setTimeout(() => {
        this.reopenTimer = null;
        this.open();
      }, REOPEN_MS);
    };
    es.addEventListener("snapshot", (e) => {
      const said = JSON.parse(String(e.data)) as { built_at?: number | null };
      const raw = this.state.raw;
      if (this.state.remembered || !raw || said.built_at !== raw.built_at) void this.readSnapshot();
      else this.schedule(3 * CYCLE_S);
    });
    es.addEventListener("local", (e) => {
      const said = JSON.parse(String(e.data)) as LocalReading & { failed?: string };
      if (said.failed != null) this.set({ localFailed: said.failed });
      else this.set({ local: said, localFailed: null });
    });
    es.addEventListener("gauges", (e) => this.set({ gauges: JSON.parse(String(e.data)) as GaugesReading }));
  }

  private close() {
    if (this.es) this.es.close();
    this.es = null;
    if (this.state.streaming) this.set({ streaming: false });
  }
}

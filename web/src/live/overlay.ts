/**
 * THE LOCAL READING LAID OVER THE LAST FULL SNAPSHOT (spec
 * tracerworks-dev#45): each project's workers, its order and its merge queue
 * replaced, a spec now held by a worker out of the queue and of Waiting; the
 * machine's counters replaced, its gauges read since (the `gauges` channel,
 * spec tracerworks-dev#117); everything else kept. The server gives the
 * workers whole — their phase, their PR.
 */
import type { GaugesReading, Issue, LocalReading, MachinePart, ProjectPart, SnapshotBody, Vps, Waiting } from "./types";

const LOCAL_PART = ["workers", "sessions_readable", "merge_queue", "order", "in_flight", "in_flight_limit", "place_waits", "order_lines"] as const;
const LOCAL_MACHINE = ["max_workers", "sessions", "in_flight", "in_flight_limit", "low_memory"] as const;

function picked<K extends string>(from: object | null | undefined, keys: readonly K[]): Partial<Record<K, unknown>> {
  const out: Partial<Record<K, unknown>> = {};
  if (!from) return out;
  for (const k of keys) if (k in from) out[k] = (from as Record<string, unknown>)[k];
  return out;
}

function overlayPart<P extends Partial<ProjectPart>>(part: P, local: Partial<ProjectPart> | undefined): P {
  if (!local) return part;
  const out = { ...part, ...picked(local, LOCAL_PART) } as P & { queue?: readonly Issue[] | null; waiting?: unknown };
  const held = new Set((local.workers ?? []).map((w) => w.spec));
  const free = (list: readonly Issue[] | null | undefined) => (list ? list.filter((s) => !held.has(s.number)) : list);
  if (out.queue) out.queue = free(out.queue) ?? null;
  if (out.waiting && !Array.isArray(out.waiting))
    out.waiting = Object.fromEntries(Object.entries(out.waiting as Waiting).map(([group, list]) => [group, free(list)]));
  return out;
}

/** The gauges read on the machine, said read at their reading's time. */
const overlayVps = (vps: Vps | null | undefined, gauges: GaugesReading | null): Vps | null | undefined =>
  gauges?.vps ? { ...(vps ?? {}), ...gauges.vps, read_at: gauges.read_at ?? null } : vps;

/** The local reading and the gauges over the full snapshot. */
export function overlay(full: SnapshotBody, local: LocalReading | null, gauges: GaugesReading | null): SnapshotBody {
  if (!Array.isArray(full.projects)) {
    const part = overlayPart(full, local ?? undefined);
    return { ...part, ...picked(local, ["max_workers", "low_memory"]), vps: overlayVps(full.vps, gauges) } as SnapshotBody;
  }
  const m: MachinePart = full.machine ?? {};
  const lm: MachinePart = local?.machine ?? {};
  const bySlug = new Map((local?.projects ?? []).map((p) => [p.slug, p]));
  return {
    ...full,
    machine: { ...m, ...(local ? picked(lm, LOCAL_MACHINE) : {}), vps: overlayVps(m.vps, gauges) } as MachinePart,
    projects: full.projects.map((p) => overlayPart(p, local ? bySlug.get(p.slug) : undefined)),
  };
}

/**
 * A local reading stands on the server's last full snapshot (`over`, its
 * start): laid over that one, or an older one; over a newer one it would
 * bring back the PRs and CIs of before — left out until the next. The
 * gauges are laid whatever: they are the machine's, now.
 */
export function laid(full: SnapshotBody, local: LocalReading | null, gauges: GaugesReading | null): SnapshotBody {
  const base = full.generated_at ?? full.built_at;
  const fits = local != null && local.over != null && base != null && local.over >= base;
  return fits || gauges ? overlay(full, fits ? local : null, gauges) : full;
}

/**
 * A local reading read whole (`local.json`, without a stream): its gauges
 * apart, as the `local` and `gauges` channels say them (`events.py`'s
 * `split_gauges`).
 */
export function splitGauges(reading: LocalReading & { readonly vps?: Vps | null }): {
  readonly local: LocalReading;
  readonly gauges: GaugesReading;
} {
  const { vps, ...local } = reading;
  let gauges = vps;
  const machine = local.machine;
  if (machine) {
    gauges = machine.vps ?? gauges;
    const { vps: _gone, ...rest } = machine;
    return { local: { ...local, machine: rest }, gauges: { read_at: reading.read_at ?? null, vps: gauges ?? null } };
  }
  return { local, gauges: { read_at: reading.read_at ?? null, vps: gauges ?? null } };
}

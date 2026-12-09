/**
 * What the atelier reads, and when (spec tracerworks-dev#130): the stream
 * `/events` and its three channels, `snapshot.json` at the opening and as
 * the fallback, `local.json` every 5 s without a stream, nothing while
 * hidden — and every read's deadline (tracerworks-dev#114). Ported from the
 * page's cycle proofs (`dashboard.test.mjs`).
 */
import { afterEach, describe, expect, test, vi } from "vitest";

import { readJson } from "@/api";
import { BOARD_T, chantier, twoProjects } from "@/factory/testing";

import { LiveSource, LOCAL_EVERY_MS, REOPEN_MS, SNAPSHOT_KEY, type EventSourceLike, type World } from "./source";

class FakeStream implements EventSourceLike {
  readyState = 0;
  onopen: ((e: Event) => void) | null = null;
  onerror: ((e: Event) => void) | null = null;
  closed = false;
  private readonly listeners = new Map<string, ((e: MessageEvent) => void)[]>();
  addEventListener(type: string, listener: (e: MessageEvent) => void) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]);
  }
  close() {
    this.closed = true;
    this.readyState = 2;
  }
  opened() {
    this.readyState = 1;
    this.onopen?.(new Event("open"));
  }
  send(type: string, data: unknown) {
    for (const l of this.listeners.get(type) ?? []) l(new MessageEvent(type, { data: JSON.stringify(data) }));
  }
  refused() {
    this.readyState = 2;
    this.onerror?.(new Event("error"));
  }
}

type Pending = { name: string; resolve: (v: unknown) => void; reject: (e: Error) => void };

function world({ hidden = false, kept = null as unknown, stream = true } = {}) {
  const asked: Pending[] = [];
  const timers = new Map<number, { f: () => void; ms: number }>();
  const streams: FakeStream[] = [];
  const store = new Map<string, string>(kept ? [[SNAPSHOT_KEY, JSON.stringify(kept)]] : []);
  let n = 0;
  const w = {
    hidden,
    clock: BOARD_T + 5,
  };
  const env: World = {
    read: <T>(name: string) => new Promise<T>((resolve, reject) => asked.push({ name, resolve: resolve as (v: unknown) => void, reject })),
    stream: stream
      ? () => {
          const s = new FakeStream();
          streams.push(s);
          return s;
        }
      : null,
    storage: { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => void store.set(k, v) },
    hidden: () => w.hidden,
    now: () => w.clock,
    setTimeout: (f, ms) => {
      n += 1;
      timers.set(n, { f, ms });
      return n;
    },
    clearTimeout: (id) => void timers.delete(id as number),
  };
  const source = new LiveSource(env);
  const names = () => asked.map((a) => a.name);
  const answer = async (name: string, body: unknown) => {
    const at = asked.findIndex((a) => a.name === name);
    const [pending] = asked.splice(at, 1);
    pending?.resolve(body);
    await Promise.resolve();
    await Promise.resolve();
  };
  const fail = async (name: string, why: string) => {
    const at = asked.findIndex((a) => a.name === name);
    const [pending] = asked.splice(at, 1);
    pending?.reject(new Error(why));
    await new Promise((r) => setTimeout(r, 0));
  };
  const fire = (ms: number) => {
    for (const [id, t] of [...timers]) if (t.ms === ms) {
      timers.delete(id);
      t.f();
    }
  };
  return { w, source, asked, names, answer, fail, timers, fire, streams, store };
}

const full = () => twoProjects({ workers: [chantier(12)] }, { workers: [chantier(24)] });

describe("the stream and its channels", () => {
  test("at the opening: the snapshot is read and the stream opened; a new snapshot said is read", async () => {
    const t = world();
    t.source.start();
    expect(t.names()).toEqual(["snapshot.json"]);
    expect(t.streams).toHaveLength(1);
    await t.answer("snapshot.json", full());
    expect(t.source.get().raw?.built_at).toBe(BOARD_T);
    t.streams[0]?.opened();
    expect(t.source.get().streaming).toBe(true);
    t.streams[0]?.send("snapshot", { built_at: BOARD_T, etag: '"a"' });
    expect(t.names()).toEqual([]);
    t.streams[0]?.send("snapshot", { built_at: BOARD_T + 30, etag: '"b"' });
    expect(t.names()).toEqual(["snapshot.json"]);
  });

  test("a new snapshot said while one is read is read right after it, never left to the watchdog", async () => {
    const t = world();
    t.source.start();
    t.streams[0]?.opened();
    t.streams[0]?.send("snapshot", { built_at: BOARD_T + 30, etag: '"b"' }); // said while the opening's read is in flight
    expect(t.names()).toEqual(["snapshot.json"]); // never two reads at once
    await t.answer("snapshot.json", full());
    expect(t.names()).toEqual(["snapshot.json"]); // the one said, asked at once
    await t.answer("snapshot.json", { ...full(), built_at: BOARD_T + 30 });
    expect(t.source.get().raw?.built_at).toBe(BOARD_T + 30);
    expect(t.names()).toEqual([]);
  });

  test("the local reading and the gauges arrive on their channels; a reading failed is said, the last one kept", async () => {
    const t = world();
    t.source.start();
    await t.answer("snapshot.json", full());
    t.streams[0]?.opened();
    t.streams[0]?.send("local", { over: BOARD_T - 1, projects: [{ slug: "owner", workers: [] }] });
    expect(t.source.get().local?.over).toBe(BOARD_T - 1);
    t.streams[0]?.send("gauges", { read_at: BOARD_T + 20, vps: { cpu_percent: 12 } });
    expect(t.source.get().gauges?.vps?.cpu_percent).toBe(12);
    t.streams[0]?.send("local", { failed: "tmux gone" });
    expect(t.source.get().localFailed).toBe("tmux gone");
    expect(t.source.get().local?.over).toBe(BOARD_T - 1);
  });

  test("with a stream, local.json is never asked; without one, every 5 s — never the full snapshot", async () => {
    const t = world();
    t.source.start();
    await t.answer("snapshot.json", full());
    t.streams[0]?.opened();
    t.fire(LOCAL_EVERY_MS);
    expect(t.names()).toEqual([]);
    t.streams[0]?.refused();
    expect(t.source.get().streaming).toBe(false);
    t.fire(LOCAL_EVERY_MS);
    expect(t.names()).toEqual(["local.json"]);
    await t.answer("local.json", { over: BOARD_T - 1, read_at: BOARD_T + 3, workers: [], machine: { vps: { cpu_percent: 7 } }, projects: [] });
    expect(t.source.get().gauges).toEqual({ read_at: BOARD_T + 3, vps: { cpu_percent: 7 } });
  });

  test("a stream refused (too many) is tried again a minute later", () => {
    const t = world();
    t.source.start();
    t.streams[0]?.refused();
    expect(t.streams[0]?.closed).toBe(true);
    t.fire(REOPEN_MS);
    expect(t.streams).toHaveLength(2);
  });

  test("a hidden tab holds no stream and asks nothing; back on the tab, the stream and the local reading at once", async () => {
    const t = world({ hidden: true });
    t.source.start();
    expect(t.streams).toHaveLength(0);
    t.fire(LOCAL_EVERY_MS);
    expect(t.names()).toEqual(["snapshot.json"]);
    await t.answer("snapshot.json", full());
    t.w.hidden = false;
    t.source.visibility();
    expect(t.streams).toHaveLength(1);
    expect(t.names()).toContain("local.json");
    t.w.hidden = true;
    t.source.visibility();
    expect(t.streams[0]?.closed).toBe(true);
  });
});

describe("the snapshot read (tracerworks-dev#114)", () => {
  test("the last snapshot kept in this browser is shown at once, said remembered until the fresh one", async () => {
    const t = world({ kept: { ...full(), received_at: 1 } });
    expect(t.source.get().remembered).toBe(true);
    expect(t.source.get().raw?.built_at).toBe(BOARD_T);
    t.source.start();
    await t.answer("snapshot.json", { ...full(), built_at: BOARD_T + 60 });
    expect(t.source.get().remembered).toBe(false);
    expect(JSON.parse(t.store.get(SNAPSHOT_KEY) ?? "{}").built_at).toBe(BOARD_T + 60);
  });

  test("while serve builds its first one: nothing known, asked again 2 s later", async () => {
    const t = world();
    t.source.start();
    await t.answer("snapshot.json", { built_at: null, building: true });
    expect([t.source.get().raw, t.source.get().building]).toEqual([null, true]);
    t.fire(2000);
    expect(t.names()).toEqual(["snapshot.json"]);
  });

  test("a snapshot read lost frees the cycle: said, asked again 10 s later", async () => {
    const t = world();
    t.source.start();
    await t.fail("snapshot.json", "no answer within 20 s");
    expect(t.source.get().failed).toBe("no answer within 20 s");
    t.fire(10_000);
    expect(t.names()).toEqual(["snapshot.json"]);
  });

  test("the network back asks the snapshot and the local reading at once", async () => {
    const t = world({ stream: false });
    t.source.start();
    await t.fail("snapshot.json", "no answer within 20 s");
    t.source.online();
    expect(t.names().sort()).toEqual(["local.json", "snapshot.json"]);
  });

  test("a local reading failed: said, the snapshot kept", async () => {
    const t = world({ stream: false });
    t.source.start();
    await t.answer("snapshot.json", full());
    t.fire(LOCAL_EVERY_MS);
    await t.fail("local.json", "503 local reading unavailable: tmux gone");
    expect(t.source.get().localFailed).toBe("503 local reading unavailable: tmux gone");
    expect(t.source.get().raw?.built_at).toBe(BOARD_T);
  });
});

describe("every read has its deadline (tracerworks-dev#114)", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  test("a read the network lost fails at its deadline, its request let go, even if it ignores its signal", async () => {
    vi.useFakeTimers();
    let signal: AbortSignal | undefined;
    vi.stubGlobal("fetch", (_url: string, init: RequestInit) => {
      signal = init.signal ?? undefined;
      return new Promise(() => {});
    });
    const read = readJson("snapshot.json").then(
      () => "answered",
      (e: Error) => e.message,
    );
    expect(signal?.aborted).toBe(false);
    await vi.advanceTimersByTimeAsync(20_000);
    expect(await read).toBe("no answer within 20 s");
    expect(signal?.aborted).toBe(true);
  });

  test("a body that stops halfway fails at the deadline too; a computed read waits 60 s", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", async () => ({ ok: true, json: () => new Promise(() => {}) }));
    const read = readJson("measures.json?days=30", 60_000).then(
      () => "answered",
      (e: Error) => e.message,
    );
    await vi.advanceTimersByTimeAsync(59_000);
    await vi.advanceTimersByTimeAsync(1_000);
    expect(await read).toBe("no answer within 60 s");
  });

  test("a read in time is its JSON; a refusal says its status", async () => {
    vi.stubGlobal("fetch", async () => ({ ok: true, json: async () => ({ built_at: 1 }) }));
    expect(await readJson("snapshot.json")).toEqual({ built_at: 1 });
    vi.stubGlobal("fetch", async () => ({ ok: false, status: 503, text: async () => " first build under way \n" }));
    expect(await readJson("snapshot.json").catch((e: Error) => e.message)).toBe("503 first build under way");
  });
});

/**
 * The Settings table (spec tracerworks-dev#123, ticket #124, preview k1):
 * the machine, then one row per project — its state, its chantiers in
 * flight, how many settings it has and how many are changed here —, from
 * today's `settings.json` and the snapshot, as `serve` answers them.
 */
import { describe, expect, it } from "vitest";

import type { SettingsJson, Snapshot } from "@/api";

import settingsJson from "./fixtures/settings.json";
import { settingsTable } from "./table";

const SETTINGS = settingsJson as SettingsJson;

/** A machine of several projects' snapshot: `machine` said once, then each project. */
const MACHINE: Snapshot = {
  machine: { in_flight: 3, in_flight_limit: 7, queue_paused: false },
  projects: [
    { slug: "app", repo: "owner/app", in_flight: 3, in_flight_limit: 7, sessions_readable: true },
    { slug: "tool", repo: "owner/tool", in_flight: 0, in_flight_limit: 1, sessions_readable: true },
  ],
};

describe("the Settings table", () => {
  it("lists the machine, then each project the machine serves, each opening its page", () => {
    const rows = settingsTable(SETTINGS, MACHINE);
    expect(rows.map((r) => [r.slug, r.name, r.sub, r.to])).toEqual([
      ["machine", "Machine", "This machine, shared by every project", "/settings/machine"],
      ["app", "app", "owner/app", "/settings/app"],
      ["tool", "tool", "owner/tool", "/settings/tool"],
    ]);
  });

  it("counts each one's settings and those changed here", () => {
    const rows = settingsTable(SETTINGS, MACHINE);
    expect(rows.map((r) => [r.slug, r.settings, r.changed])).toEqual([
      ["machine", 19, 1],
      ["app", 39, 1],
      ["tool", 39, 0],
    ]);
  });

  it("says the chantiers in flight against each one's limit", () => {
    expect(settingsTable(SETTINGS, MACHINE).map((r) => r.inFlight)).toEqual(["3 / 7", "3 / 7", "0 / 1"]);
  });

  it("says each one running, or paused when the machine's queue is", () => {
    expect(settingsTable(SETTINGS, MACHINE).map((r) => r.state)).toEqual([
      { ok: true, said: "Running" },
      { ok: true, said: "Running" },
      { ok: true, said: "Running" },
    ]);
    const paused = { ...MACHINE, machine: { ...MACHINE.machine, queue_paused: true } };
    expect(settingsTable(SETTINGS, paused).map((r) => r.state?.said)).toEqual(["Paused", "Paused", "Paused"]);
  });

  it("says a project whose sessions could not be read", () => {
    const unread: Snapshot = {
      ...MACHINE,
      projects: [MACHINE.projects?.[0] ?? {}, { slug: "tool", repo: "owner/tool", sessions_readable: false }],
    };
    expect(settingsTable(SETTINGS, unread)[2]?.state).toEqual({ ok: false, said: "Sessions unreadable" });
  });

  it("reads the snapshot of a machine of one project, which names no slug", () => {
    const one: SettingsJson = { ...SETTINGS, projects: SETTINGS.projects.slice(0, 1) };
    const snapshot: Snapshot = { repo: "owner/app", in_flight: 1, in_flight_limit: 2, queue_paused: false };
    expect(settingsTable(one, snapshot).map((r) => [r.slug, r.sub, r.inFlight])).toEqual([
      ["machine", "This machine, shared by every project", "1 / 2"],
      ["app", "owner/app", "1 / 2"],
    ]);
  });

  it("leaves what the snapshot says unknown until it is read, or when the base is unreadable", () => {
    const rows = settingsTable(SETTINGS, null);
    expect(rows.map((r) => [r.sub, r.state, r.inFlight])).toEqual([
      ["This machine, shared by every project", null, null],
      ["", null, null],
      ["", null, null],
    ]);
    const unknown: Snapshot = { ...MACHINE, machine: { ...MACHINE.machine, in_flight: null, in_flight_limit: null } };
    expect(settingsTable(SETTINGS, unknown)[0]?.inFlight).toBeNull();
  });

  it("leaves the snapshot unknown while serve builds its first one", () => {
    const building: Snapshot = { built_at: null, building: true };
    expect(settingsTable(SETTINGS, building).map((r) => [r.state, r.inFlight])).toEqual([
      [null, null],
      [null, null],
      [null, null],
    ]);
    expect(settingsTable(SETTINGS, { ...MACHINE, built_at: 1000 })[0]?.inFlight).toBe("3 / 7");
  });

  it("has its last change from the history, each scope its own (ticket #129)", () => {
    expect(settingsTable(SETTINGS, MACHINE).map((r) => r.lastChange)).toEqual([null, null, null]);
    const recorded: SettingsJson = {
      ...SETTINGS,
      last_change: 500,
      projects: SETTINGS.projects.map((p) => (p.slug === "app" ? { ...p, last_change: 900 } : p)),
    };
    expect(settingsTable(recorded, MACHINE).map((r) => r.lastChange)).toEqual([500, 900, null]);
  });
});

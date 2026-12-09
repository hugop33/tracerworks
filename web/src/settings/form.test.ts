import { describe, expect, it } from "vitest";

import type { Setting, SettingsJson } from "@/api";
import { changesOf, fieldName, initialValues, scopeOf, shown } from "@/settings/form";

import settingsJson from "./fixtures/settings.json";

const data = settingsJson as unknown as SettingsJson;

function setting(over: Partial<Setting>): Setting {
  return {
    key: "merge_queue.flaky_max_tests",
    block: "merge_queue",
    label: "Flaky tests rerun at most",
    description: "",
    kind: "int",
    unit: "tests",
    holds: "pass",
    value: 3,
    default: 3,
    minimum: 0,
    maximum: 10,
    set: false,
    ...over,
  };
}

describe("a page's scope", () => {
  it("is the machine, or a project by its slug, with its blocks and its settings", () => {
    const machine = scopeOf(data, "machine");
    expect(machine?.project).toBeNull();
    expect(machine?.blocks.map((b) => b.key)).toEqual(["launches", "memory", "quotas", "alerts", "history", "machine_file"]);
    const app = scopeOf(data, "app");
    expect(app?.project).toBe("app");
    expect(app?.repo).toBe("owner/app");
    expect(app?.blocks.map((b) => [b.key, b.locked])).toEqual([
      ["launches", false],
      ["workers", false],
      ["waits", false],
      ["merge_queue", false],
      ["alerts", false],
      ["display", false],
      ["project_file", true],
      ["security", true],
    ]);
    expect(app?.siblings.map((s) => s.slug)).toEqual(["machine", "tool"]);
    expect(scopeOf(data, "gone")).toBeNull();
  });
});

describe("a card's form", () => {
  it("holds each value as its control does: a switch, the text of a number", () => {
    const rows = [setting({ value: 5 }), setting({ key: "merge_queue.reuse", kind: "bool", value: true })];
    expect(initialValues(rows)).toEqual({ merge_queue__flaky_max_tests: "5", merge_queue__reuse: true });
    expect(fieldName("chains.early_start")).toBe("chains__early_start");
  });

  it("sends only the values changed, each as its kind", () => {
    const rows = [
      setting({ value: 5 }),
      setting({ key: "merge_queue.reuse", kind: "bool", value: true }),
      setting({ key: "chains.early_start", kind: "bool", value: false }),
      setting({ key: "github.repo", kind: "fixed", value: "owner/app" }),
    ];
    const values = { ...initialValues(rows), merge_queue__flaky_max_tests: "0", merge_queue__reuse: false };
    expect(changesOf(rows, values, new Set())).toEqual({
      changes: { "merge_queue.flaky_max_tests": 0, "merge_queue.reuse": false },
    });
    expect(changesOf(rows, initialValues(rows), new Set())).toEqual({ changes: {} });
  });

  it("sends null for a value taken back to its file's", () => {
    const rows = [setting({ value: 5, default: 3, set: true })];
    const back = { merge_queue__flaky_max_tests: "3" };
    expect(changesOf(rows, back, new Set(["merge_queue.flaky_max_tests"]))).toEqual({
      changes: { "merge_queue.flaky_max_tests": null },
    });
    // taken back, then typed again: the value typed
    const typed = { merge_queue__flaky_max_tests: "4" };
    expect(changesOf(rows, typed, new Set(["merge_queue.flaky_max_tests"]))).toEqual({
      changes: { "merge_queue.flaky_max_tests": 4 },
    });
  });

  it("says a number that is not a whole one, and sends nothing", () => {
    const rows = [setting({})];
    for (const text of ["", "2.5", "x", " "]) {
      expect(changesOf(rows, { merge_queue__flaky_max_tests: text }, new Set())).toEqual({
        error: "Flaky tests rerun at most: a whole number",
      });
    }
  });

  it("never sends a locked line", () => {
    const rows = [setting({ key: "github.repo", kind: "fixed", value: "owner/app" })];
    expect(changesOf(rows, { github__repo: "owner/other" }, new Set(["github.repo"]))).toEqual({ changes: {} });
  });
});

describe("a value said", () => {
  it("in words, with its unit", () => {
    expect(shown(setting({}), 3)).toBe("3 tests");
    expect(shown(setting({ kind: "bool" }), true)).toBe("On");
    expect(shown(setting({ kind: "bool" }), false)).toBe("Off");
    expect(shown(setting({ unit: "" }), 7)).toBe("7");
    expect(shown(setting({ unit: "%" }), 80)).toBe("80 %");
    expect(shown(setting({ kind: "choice", unit: "" }), "opus")).toBe("opus");
  });
});

describe("every behaviour settable (ticket #127)", () => {
  const app = scopeOf(data, "app")!;
  const launches = app.settings.filter((s) => s.block === "launches");
  const row = (key: string) => app.settings.find((s) => s.key === key)!;

  it("sends a choice as its word, among its project's", () => {
    expect(row("workers.model").choices).toEqual(["big", "small"]);
    const values = { ...initialValues(launches), [fieldName("workers.model")]: "small" };
    expect(changesOf(launches, values, new Set())).toEqual({ changes: { "workers.model": "small" } });
  });

  it("leaves a limit unset alone, and says it as none", () => {
    expect(changesOf(launches, initialValues(launches), new Set())).toEqual({ changes: {} });
    expect(shown(row("workers.in_flight"), null)).toBe("none");
  });

  it("has a page per block: launches, workers, waits, merge queue, alerts", () => {
    const counted = (block: string) => app.settings.filter((s) => s.block === block).length;
    expect([counted("launches"), counted("workers"), counted("waits"), counted("merge_queue"), counted("alerts")]).toEqual([
      4, 5, 12, 7, 9,
    ]);
  });
});

import { describe, expect, it } from "vitest";

import type { SettingsJson } from "@/api";
import { searchSettings } from "@/settings/search";

import settingsJson from "./fixtures/settings.json";

const DATA = settingsJson as unknown as SettingsJson;
const found = (query: string) => searchSettings(DATA, query).map((m) => m.id);

describe("the search of every setting (ticket #129, preview k7)", () => {
  it("finds by title, by phrase and by key, the machine's and each project's", () => {
    expect(found("sessions at most")).toEqual(["machine max_workers"]);
    expect(found("merge_queue.flaky_max_tests")).toEqual(["app merge_queue.flaky_max_tests", "tool merge_queue.flaky_max_tests"]);
    expect(found("swap included")).toEqual(["app workers.memory_max", "tool workers.memory_max"]);
    expect(found("Repository")).toContain("app github.repo"); // the files' lines too
  });

  it("takes every word, in any case, with or without accents", () => {
    expect(found("TELEGRAM")).toEqual(found("telegram"));
    expect(found("prímer   rules")).toEqual(["app workers.primer_rules", "tool workers.primer_rules"]);
    expect(found("primer nothing-such")).toEqual([]);
    expect(found("   ")).toEqual([]);
  });

  it("says each one's path and value, and opens its page at its height", () => {
    const [flaky] = searchSettings(DATA, "merge_queue.flaky_max_tests");
    expect([flaky?.where, flaky?.value, flaky?.to]).toEqual([
      "app › Merge queue",
      "5 tests",
      "/settings/app?setting=merge_queue.flaky_max_tests",
    ]);
    const [rules] = searchSettings(DATA, "primer rules");
    expect([rules?.where, rules?.value]).toEqual(["app › Workers", "4 items"]);
    const [telegram] = searchSettings(DATA, "telegram");
    expect([telegram?.where, telegram?.value]).toEqual(["Machine › Alerts", "Off"]);
  });
});

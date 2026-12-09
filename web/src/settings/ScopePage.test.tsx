/**
 * A settings page, rendered (spec tracerworks-dev#123, ticket #126): from
 * `settings.json` to its forms; a card sends its changed values alone, by
 * `POST /settings` with its action header; « Cancel » gives the values
 * back; a refusal is said under the card; the files' lines stay locked.
 */
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "@/App";
import type { SettingsJson } from "@/api";
import { settle, show } from "@/test/render";
import { READ_AGAIN_MS } from "@/useRead";

import settingsJson from "./fixtures/settings.json";

const DATA = settingsJson as unknown as SettingsJson;

type Sent = { readonly body: unknown; readonly headers: Record<string, string> };

/**
 * `serve`, as the page reads and writes it: `settings.json` (`data`, or what
 * it gives at each reading), and `POST /settings` answered by `answer`.
 */
function serving(
  answer: (body: Record<string, unknown>) => Response = () => json(DATA),
  data: SettingsJson | (() => SettingsJson) = DATA,
) {
  const sent: Sent[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const path = new URL(url).pathname;
      if (path === "/settings" && init?.method === "POST") {
        const body = JSON.parse(String(init.body)) as Record<string, unknown>;
        sent.push({ body, headers: init.headers as Record<string, string> });
        return answer(body);
      }
      if (path === "/settings.json") return json(typeof data === "function" ? data() : data);
      return new Response("not found\n", { status: 404 });
    }),
  );
  return sent;
}

function json(data: unknown): Response {
  return new Response(JSON.stringify(data), { status: 200 });
}

/** `DATA` with one project's setting written by the state file. */
function written(slug: string, key: string, value: unknown): SettingsJson {
  return {
    ...DATA,
    projects: DATA.projects.map((p) =>
      p.slug !== slug
        ? p
        : { ...p, settings: p.settings.map((s) => (s.key === key ? { ...s, value, set: true } : s)) },
    ),
  };
}

async function open(slug: string): Promise<HTMLElement> {
  window.history.replaceState(null, "", `/app/#/settings/${slug}`);
  const host = await show(<App />);
  await settle();
  return host;
}

const row = (host: HTMLElement, key: string) => host.querySelector<HTMLElement>(`[data-setting="${key}"]`)!;
const input = (host: HTMLElement, key: string) => row(host, key).querySelector<HTMLInputElement>("input")!;
const card = (host: HTMLElement, block: string) => host.querySelector<HTMLElement>(`[data-block="${block}"] [data-card]`)!;
const button = (scope: HTMLElement, text: string) =>
  [...scope.querySelectorAll<HTMLButtonElement>("button")].find((b) => b.textContent?.trim() === text);

async function type(field: HTMLInputElement, text: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
  await act(async () => {
    setter.call(field, text);
    field.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

async function click(element: HTMLElement | undefined) {
  expect(element).toBeDefined();
  await act(async () => element!.click());
  await settle();
}

beforeEach(() => window.history.replaceState(null, "", "/app/#/settings"));
afterEach(() => vi.unstubAllGlobals());

describe("a project's page", () => {
  it("draws settings.json: a section per block, the files' lines locked", async () => {
    serving();
    const host = await open("app");
    const blocks = [...host.querySelectorAll("[data-block]")].map((b) => b.getAttribute("data-block"));
    expect(blocks).toEqual(["launches", "workers", "waits", "merge_queue", "alerts", "display", "project_file", "security"]);
    expect(host.textContent).toContain("owner/app, its own settings over its tracerworks.toml");
    expect(input(host, "merge_queue.flaky_max_tests").value).toBe("5");
    expect(row(host, "merge_queue.flaky_max_tests").textContent).toContain("tests");
    const changed = row(host, "merge_queue.flaky_max_tests").querySelector("[data-changed-here]");
    expect(changed?.textContent).toContain("changed here");
    expect(changed?.textContent).toContain("project file: 3 tests");
    expect(row(host, "chains.early_start").querySelector("[data-changed-here]")).toBeNull();
    expect(row(host, "chains.early_start").querySelector('[role="switch"]')?.getAttribute("aria-checked")).toBe("false");
    // the files' lines: read only, no footer
    expect(input(host, "github.repo").readOnly).toBe(true);
    expect(input(host, "github.repo").value).toBe("owner/app");
    expect(button(card(host, "project_file"), "Save changes")).toBeUndefined();
    expect(button(card(host, "security"), "Save changes")).toBeUndefined();
    const file = host.querySelector<HTMLAnchorElement>('[data-block="project_file"] a');
    expect(file?.href).toBe("https://github.com/owner/app/blob/main/tracerworks.toml");
    // nothing changed: nothing to save
    expect(button(card(host, "merge_queue"), "Save changes")?.disabled).toBe(true);
    expect(button(card(host, "merge_queue"), "Cancel")).toBeUndefined();
  });

  it("sends the card's changed values alone, then says they are saved", async () => {
    const sent = serving(() => json(written("app", "merge_queue.reuse", false)));
    const host = await open("app");
    await click(row(host, "merge_queue.reuse").querySelector<HTMLElement>('[role="switch"]')!);
    await type(input(host, "merge_queue.flaky_max_tests"), "5");  // typed back to its value
    await click(button(card(host, "merge_queue"), "Save changes"));
    expect(sent).toHaveLength(1);
    expect(sent[0]!.body).toEqual({ project: "app", "merge_queue.reuse": false });
    expect(sent[0]!.headers["X-Agentctl-Action"]).toBe("settings");
    expect(card(host, "merge_queue").textContent).toContain("Saved, in force within a minute");
    // the value from the server: changed here now
    expect(row(host, "merge_queue.reuse").querySelector("[data-changed-here]")?.textContent).toContain(
      "project file: On",
    );
    expect(button(card(host, "merge_queue"), "Save changes")?.disabled).toBe(true);
  });

  it("gives the values back on Cancel", async () => {
    const sent = serving();
    const host = await open("app");
    await type(input(host, "merge_queue.flaky_max_tests"), "9");
    expect(button(card(host, "merge_queue"), "Save changes")?.disabled).toBe(false);
    await click(button(card(host, "merge_queue"), "Cancel"));
    expect(input(host, "merge_queue.flaky_max_tests").value).toBe("5");
    expect(button(card(host, "merge_queue"), "Save changes")?.disabled).toBe(true);
    expect(sent).toEqual([]);
  });

  it("says a refusal under the card, the value typed kept", async () => {
    const reason = "merge_queue.flaky_max_tests must be a whole number from 0 to 10, not 11";
    serving(() => new Response(`${reason}\n`, { status: 400 }));
    const host = await open("app");
    await type(input(host, "merge_queue.flaky_max_tests"), "11");
    await click(button(card(host, "merge_queue"), "Save changes"));
    const said = host.querySelector('[data-block="merge_queue"] [data-refused]');
    expect(said?.textContent).toBe(reason);
    expect(said?.getAttribute("role")).toBe("alert");
    expect(input(host, "merge_queue.flaky_max_tests").value).toBe("11");
    expect(host.querySelector('[data-block="launches"] [data-refused]')).toBeNull();
  });

  it("says a number that is not a whole one, and sends nothing", async () => {
    const sent = serving();
    const host = await open("app");
    await type(input(host, "merge_queue.flaky_max_tests"), "");
    await click(button(card(host, "merge_queue"), "Save changes"));
    expect(host.querySelector('[data-block="merge_queue"] [data-refused]')?.textContent).toBe(
      "Flaky tests rerun at most: a whole number",
    );
    expect(sent).toEqual([]);
  });

  it("takes a value back to its project file's: null sent", async () => {
    const sent = serving();
    const host = await open("app");
    await click(button(row(host, "merge_queue.flaky_max_tests"), "use the project file"));
    expect(input(host, "merge_queue.flaky_max_tests").value).toBe("3");
    await click(button(card(host, "merge_queue"), "Save changes"));
    expect(sent.map((s) => s.body)).toEqual([{ project: "app", "merge_queue.flaky_max_tests": null }]);
  });
});

describe("a project's Display (spec tracerworks-dev#157)", () => {
  const swatch = (host: HTMLElement, name: string) => row(host, "display.color").querySelector<HTMLElement>(`[data-swatch="${name}"]`)!;

  it("its colour among the 8 pastels, its trigram with its rule under the field: both sent", async () => {
    const sent = serving();
    const host = await open("app");
    expect([...row(host, "display.color").querySelectorAll("[data-swatch]")].map((s) => s.getAttribute("data-swatch"))).toEqual([
      "blue",
      "peach",
      "teal",
      "pink",
      "sand",
      "mint",
      "slate",
      "brick",
    ]);
    expect(swatch(host, "blue").getAttribute("aria-checked")).toBe("true"); // its rank's, nothing chosen
    expect(swatch(host, "brick").getAttribute("aria-label")).toBe("brick");
    expect(row(host, "display.short").querySelector("[data-rule]")?.textContent).toContain("2 to 4 lowercase letters or digits");
    await click(swatch(host, "brick"));
    expect(swatch(host, "brick").getAttribute("aria-checked")).toBe("true");
    await type(input(host, "display.short"), "ap");
    await click(button(card(host, "display"), "Save changes"));
    expect(sent.map((s) => s.body)).toEqual([{ project: "app", "display.color": "brick", "display.short": "ap" }]);
  });

  it("the colour shown, its rank's, is pinned by a click on its swatch: sent, so it stays when the projects move", async () => {
    const sent = serving();
    const host = await open("app");
    expect(button(card(host, "display"), "Save changes")?.disabled).toBe(true);
    await click(swatch(host, "blue")); // already shown: chosen now
    expect(swatch(host, "blue").getAttribute("aria-checked")).toBe("true");
    await click(button(card(host, "display"), "Save changes"));
    expect(sent.map((s) => s.body)).toEqual([{ project: "app", "display.color": "blue" }]);
  });

  it("says the server's refusal under the card", async () => {
    const reason = "display.short: 'to' is taken by the project tool";
    serving(() => new Response(`${reason}\n`, { status: 400 }));
    const host = await open("app");
    await type(input(host, "display.short"), "to");
    await click(button(card(host, "display"), "Save changes"));
    expect(host.querySelector('[data-block="display"] [data-refused]')?.textContent).toBe(reason);
    expect(input(host, "display.short").value).toBe("to");
  });
});

describe("a new reading while a card is edited", () => {
  it("takes the values set elsewhere meanwhile, keeps what is typed, and sends it alone", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let data = DATA;
      const sent = serving(() => json(DATA), () => data);
      const host = await open("app");
      await type(input(host, "merge_queue.flaky_max_tests"), "8");
      // another operator, or another tab, turns the reuse off meanwhile
      data = written("app", "merge_queue.reuse", false);
      await act(async () => vi.advanceTimersByTime(READ_AGAIN_MS));
      await settle();
      const reuse = row(host, "merge_queue.reuse").querySelector('[role="switch"]');
      expect(reuse?.getAttribute("aria-checked")).toBe("false");
      expect(input(host, "merge_queue.flaky_max_tests").value).toBe("8");
      await click(button(card(host, "merge_queue"), "Save changes"));
      // the reuse as set elsewhere stays: never sent back as it was drawn
      expect(sent.map((s) => s.body)).toEqual([{ project: "app", "merge_queue.flaky_max_tests": 8 }]);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("the machine's page", () => {
  it("draws its blocks, then its machine file's lines; its default to take back", async () => {
    const sent = serving();
    const host = await open("machine");
    const blocks = [...host.querySelectorAll("[data-block]")].map((b) => b.getAttribute("data-block"));
    expect(blocks).toEqual(["launches", "memory", "quotas", "alerts", "history", "machine_file"]);
    expect(host.textContent).toContain("What every project shares: sessions, memory, quotas and alerts");
    expect(host.querySelector('[data-block="machine_file"]')?.textContent).toContain("Set in machine.toml");
    const telegram = row(host, "alerts.telegram").querySelector("[data-changed-here]");
    expect(telegram?.textContent).toContain("default: On");
    await click(button(row(host, "alerts.telegram"), "use the default"));
    await click(button(card(host, "alerts"), "Save changes"));
    expect(sent.map((s) => s.body)).toEqual([{ "alerts.telegram": null }]);
  });

  it("lists its neighbours in the breadcrumb's menu", async () => {
    serving();
    const host = await open("machine");
    expect(host.querySelector("[data-crumb-menu]")?.textContent).toBe("Machine");
  });
});

describe("a value the machine sets for every project (ticket #127)", () => {
  it("is said as the machine's, and taken back to it", async () => {
    const data: SettingsJson = {
      ...DATA,
      projects: DATA.projects.map((p) =>
        p.slug !== "app"
          ? p
          : {
              ...p,
              settings: p.settings.map((s) =>
                s.key === "alerts.waiting" ? { ...s, value: true, default: false, set: true, default_source: "machine" as const } : s,
              ),
            },
      ),
    };
    const sent = serving(() => json(data), data);
    const host = await open("app");
    const waiting = row(host, "alerts.waiting").querySelector("[data-changed-here]");
    expect(waiting?.textContent).toContain("the machine: Off");
    await click(button(row(host, "alerts.waiting"), "use the machine's"));
    await click(button(card(host, "alerts"), "Save changes"));
    expect(sent.map((s) => s.body)).toEqual([{ project: "app", "alerts.waiting": null }]);
  });
});

describe("a list's panel (ticket #128)", () => {
  const RULES = DATA.projects[0]!.settings.find((s) => s.key === "workers.primer_rules")!.value as string[];
  const sheet = () => document.body.querySelector<HTMLElement>("[data-list-sheet]");
  const items = () => [...(sheet()?.querySelectorAll<HTMLInputElement>("[data-item] input") ?? [])];
  const dialog = () => [...document.body.querySelectorAll<HTMLElement>('[role="dialog"]')].find((d) => d !== sheet());

  async function edit(host: HTMLElement, key: string) {
    await click(button(row(host, key), "Edit"));
    expect(sheet()?.dataset.listSheet).toBe(key);
  }

  it("opens on its count, adds and removes items, and sends the list whole", async () => {
    const sent = serving();
    const host = await open("app");
    expect(row(host, "workers.primer_rules").querySelector("[data-count]")?.textContent).toBe(`${RULES.length} items`);
    await edit(host, "workers.primer_rules");
    expect(sheet()?.textContent).toContain("Primer rules");
    expect(items().map((i) => i.value)).toEqual(RULES);
    expect(button(sheet()!, "Save changes")?.disabled).toBe(true);

    await click(button(items()[0]!.closest("[data-item]")!, "Remove"));
    await click(button(sheet()!, "Add"));
    await type(items().at(-1)!, 'nouvelle règle : « #3 », "citée"');
    await click(button(sheet()!, "Add")); // left blank: not sent
    await click(button(sheet()!, "Save changes"));

    expect(sent.map((s) => s.body)).toEqual([
      { project: "app", "workers.primer_rules": [...RULES.slice(1), 'nouvelle règle : « #3 », "citée"'] },
    ]);
    expect(sent[0]!.headers["X-Agentctl-Action"]).toBe("settings");
    expect(sheet()).toBeNull();
  });

  it("closes at once when nothing changed", async () => {
    serving();
    const host = await open("app");
    await edit(host, "workers.test_commands");
    await click(button(sheet()!, "Cancel"));
    expect(sheet()).toBeNull();
    expect(dialog()).toBeUndefined();
  });

  it("asks before abandoning its changes: Keep editing keeps them, Discard sends nothing", async () => {
    const sent = serving();
    const host = await open("app");
    await edit(host, "workers.test_commands");
    await click(button(sheet()!, "Add"));
    await type(items().at(-1)!, "npm test");
    await click(button(sheet()!, "Cancel"));
    expect(dialog()?.textContent).toContain("Discard changes?");

    await click(button(dialog()!, "Keep editing"));
    expect(dialog()).toBeUndefined();
    expect(items().at(-1)?.value).toBe("npm test");

    await act(async () => {
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    });
    await settle();
    expect(dialog()?.textContent).toContain("Discard changes?");
    await click(button(dialog()!, "Discard changes"));
    expect(sheet()).toBeNull();
    expect(sent).toEqual([]);

    await edit(host, "workers.test_commands"); // opened again: its items as read
    expect(items().map((i) => i.value)).toEqual(["node --test", "pytest"]);
  });

  it("says a pattern refused in the panel, the list kept as typed", async () => {
    const reason = "waits.decision: '(' is no regular expression (missing ), unterminated subpattern at position 0)";
    serving(() => new Response(`${reason}\n`, { status: 400 }));
    const host = await open("app");
    await edit(host, "waits.decision");
    expect(sheet()?.textContent).toContain("regular expression");
    await type(items()[0]!, "(");
    await click(button(sheet()!, "Save changes"));
    const said = sheet()?.querySelector('[role="alert"]');
    expect(said?.textContent).toBe(reason);
    expect(items()[0]?.value).toBe("(");
  });

  it("is taken back to its project file by its card", async () => {
    const data = written("app", "workers.test_commands", ["pytest -x"]);
    const sent = serving(() => json(data), data);
    const host = await open("app");
    const changed = row(host, "workers.test_commands").querySelector("[data-changed-here]");
    expect(changed?.textContent).toContain("project file: 2 items");
    await click(button(row(host, "workers.test_commands"), "use the project file"));
    await click(button(card(host, "workers"), "Save changes"));
    expect(sent.map((s) => s.body)).toEqual([{ project: "app", "workers.test_commands": null }]);
  });
});

describe("a setting changed here, from the history (ticket #129)", () => {
  it("says how long ago on its line", async () => {
    const now = Date.now() / 1000;
    const data: SettingsJson = {
      ...DATA,
      projects: DATA.projects.map((p) =>
        p.slug !== "app"
          ? p
          : {
              ...p,
              settings: p.settings.map((s) =>
                s.key === "merge_queue.flaky_max_tests" ? { ...s, set_at: Math.round(now - 3 * 3600) } : s,
              ),
            },
      ),
    };
    serving(() => json(data), data);
    const host = await open("app");
    const changed = row(host, "merge_queue.flaky_max_tests").querySelector("[data-changed-here]");
    expect(changed?.textContent).toContain("changed here 3 h ago");
  });

  it("says « changed here » alone while the history has no line for it", async () => {
    serving();
    const host = await open("app");
    const changed = row(host, "merge_queue.flaky_max_tests").querySelector("[data-changed-here]");
    expect(changed?.textContent).toContain("changed here");
    expect(changed?.textContent).not.toContain("ago");
  });
});

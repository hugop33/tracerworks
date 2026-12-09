/**
 * The Settings screen, rendered (spec tracerworks-dev#123, ticket #124): the
 * rows come from `settings.json` and `snapshot.json` as `serve` answers them,
 * the whole row opens its page, and a read that fails is said.
 */
import { act } from "react";
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";

import App from "@/App";
import { PENDING_S } from "@/live/time";
import { settle, show } from "@/test/render";

import settingsJson from "./fixtures/settings.json";

const SNAPSHOT = {
  built_at: 1000,
  machine: { in_flight: 3, in_flight_limit: 7, queue_paused: false },
  projects: [
    { slug: "app", repo: "owner/app", in_flight: 3, in_flight_limit: 7, sessions_readable: true },
    { slug: "tool", repo: "owner/tool", in_flight: 0, in_flight_limit: 1, sessions_readable: true },
  ],
};

type Routes = Record<string, () => Response>;

function answering(routes: Routes) {
  const asked: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      const path = new URL(url).pathname;
      asked.push(path);
      const route = routes[path];
      return route === undefined ? new Response("not found\n", { status: 404 }) : route();
    }),
  );
  return asked;
}

const json = (data: unknown) => () => new Response(JSON.stringify(data), { status: 200 });

beforeEach(() => {
  // The app as `serve` hands it: under `/app/`, on its Settings route.
  window.history.replaceState(null, "", "/app/#/settings");
});
afterEach(() => vi.unstubAllGlobals());

describe("the Settings screen", () => {
  it("reads the routes beside the app and shows the machine, then each project", async () => {
    const asked = answering({ "/settings.json": json(settingsJson), "/snapshot.json": json(SNAPSHOT) });
    const host = await show(<App />);
    await settle();
    expect(asked.sort()).toEqual(["/settings.json", "/snapshot.json"]);
    const rows = [...host.querySelectorAll("[data-scope]")];
    expect(rows.map((row) => row.getAttribute("data-scope"))).toEqual(["machine", "app", "tool"]);
    const cells = (scope: string, cell: string) => host.querySelector(`[data-scope="${scope}"] [data-cell="${cell}"]`)?.textContent;
    expect(cells("machine", "state")).toBe("Running");
    expect(cells("machine", "in-flight")).toBe("3 / 7");
    expect(cells("machine", "settings")).toBe("19");
    expect(cells("machine", "changed")).toBe("1 changed");
    expect(cells("tool", "changed")).toBe("None");
    expect(cells("app", "last-change")).toBe("—");
    expect(host.querySelector('[data-scope="app"]')?.textContent).toContain("owner/app");
  });

  it("reads the snapshot again until serve has built its first one", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      let built = false;
      const asked = answering({
        "/settings.json": json(settingsJson),
        "/snapshot.json": () =>
          json(built ? { ...SNAPSHOT, built_at: 1000, building: false } : { built_at: null, building: true })(),
      });
      const host = await show(<App />);
      await settle();
      expect(host.querySelector('[data-scope="machine"] [data-cell="in-flight"]')?.textContent).toBe("—");
      built = true;
      await act(async () => vi.advanceTimersByTime(PENDING_S * 1000));
      await settle();
      expect(asked.filter((path) => path === "/snapshot.json")).toHaveLength(2);
      expect(host.querySelector('[data-scope="machine"] [data-cell="in-flight"]')?.textContent).toBe("3 / 7");
    } finally {
      vi.useRealTimers();
    }
  });

  it("opens a project's page from anywhere on its row", async () => {
    answering({ "/settings.json": json(settingsJson), "/snapshot.json": json(SNAPSHOT) });
    const host = await show(<App />);
    await settle();
    const cell = host.querySelector('[data-scope="tool"] [data-cell="settings"]') as HTMLElement;
    await act(async () => cell.dispatchEvent(new MouseEvent("click", { bubbles: true, button: 0 })));
    expect(window.location.hash).toBe("#/settings/tool");
  });

  it("says a settings route that refuses, and a snapshot that fails without hiding the table", async () => {
    answering({
      "/settings.json": () => new Response("settings unreadable: state.yaml:3\n", { status: 503 }),
      "/snapshot.json": json(SNAPSHOT),
    });
    const refused = await show(<App />);
    await settle();
    expect(refused.querySelector('[role="alert"]')?.textContent).toBe(
      "The settings could not be read: 503 settings unreadable: state.yaml:3",
    );

    answering({
      "/settings.json": json(settingsJson),
      "/snapshot.json": () => new Response("snapshot unavailable\n", { status: 503 }),
    });
    localStorage.clear(); // a browser that never read one: no snapshot kept to show
    const partial = await show(<App />);
    await settle();
    expect(partial.querySelectorAll("[data-scope]")).toHaveLength(3);
    expect(partial.querySelector('[data-scope="machine"] [data-cell="state"]')?.textContent).toBe("—");
    expect(partial.querySelector('[role="alert"]')?.textContent).toContain("The factory's state could not be read");
  });

  it("names the atelier's tabs: the four in the app", async () => {
    answering({ "/settings.json": json(settingsJson), "/snapshot.json": json(SNAPSHOT) });
    const host = await show(<App />);
    const links = [...host.querySelectorAll("header nav a")].map((a) => [a.textContent, a.getAttribute("href")]);
    expect(links).toEqual([
      ["Factory", "#/factory"],
      ["Measures", "#/measures"],
      ["GitHub", "#/github"],
      ["Settings", "#/settings"],
    ]);
    expect(host.querySelector('header nav [aria-current="page"]')?.textContent).toBe("Settings");
  });
});

describe("the search of every setting (ticket #129, preview k7)", () => {
  async function typed(host: HTMLElement, text: string) {
    const field = host.querySelector<HTMLInputElement>("#settings-search")!;
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
    await act(async () => {
      setter.call(field, text);
      field.dispatchEvent(new Event("input", { bubbles: true }));
    });
  }

  it("shows each setting found, its path and value, in place of the table", async () => {
    answering({ "/settings.json": json(settingsJson), "/snapshot.json": json(SNAPSHOT) });
    const host = await show(<App />);
    await settle();
    await typed(host, "flaky tests rerun");
    expect(host.querySelector("[data-scope]")).toBeNull();
    const found = [...host.querySelectorAll<HTMLElement>("[data-match]")];
    expect(found.map((row) => row.dataset.match)).toEqual([
      "app merge_queue.flaky_max_tests",
      "tool merge_queue.flaky_max_tests",
    ]);
    const cell = (n: number, name: string) => found[n]!.querySelector(`[data-cell="${name}"]`)?.textContent;
    expect([cell(0, "where"), cell(0, "value")]).toEqual(["app › Merge queue", "5 tests"]);
    expect([cell(1, "where"), cell(1, "value")]).toEqual(["tool › Merge queue", "0 tests"]);

    await typed(host, "nothing such");
    expect(host.textContent).toContain("No setting matches “nothing such”");
    await typed(host, "");
    expect(host.querySelectorAll("[data-scope]")).toHaveLength(3);
  });

  it("opens the setting's page from anywhere on its row, at its height", async () => {
    answering({ "/settings.json": json(settingsJson), "/snapshot.json": json(SNAPSHOT) });
    const scrolled: string[] = [];
    // jsdom draws nothing: the page's call, recorded
    Object.defineProperty(HTMLElement.prototype, "scrollIntoView", {
      configurable: true,
      value(this: HTMLElement) {
        scrolled.push(this.dataset.setting ?? "");
      },
    });
    onTestFinished(() => {
      delete (HTMLElement.prototype as Partial<HTMLElement>).scrollIntoView;
    });
    const host = await show(<App />);
    await settle();
    await typed(host, "Waits for a human after");
    const [row] = [...host.querySelectorAll<HTMLElement>('[data-match="app waits.human_minutes"] td')];
    await act(async () => row!.dispatchEvent(new MouseEvent("click", { bubbles: true, button: 0 })));
    await settle();
    expect(window.location.hash).toBe("#/settings/app?setting=waits.human_minutes");
    expect(scrolled).toEqual(["waits.human_minutes"]);
    const sought = [...host.querySelectorAll<HTMLElement>("[data-sought]")].map((r) => r.dataset.setting);
    expect(sought).toEqual(["waits.human_minutes"]);
  });
});

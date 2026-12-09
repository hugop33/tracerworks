/**
 * The row that opens a page: what each gesture on a row asks, against the
 * pure rule with fake events (taken from an earlier app's own test).
 */
import { describe, expect, it } from "vitest";

import { rowIntent, rowNavigation, type RowEvent, type RowIntent } from "./rowNavigation";

/** A row, a cell inside it, and an element outside it (a menu's portal). */
const cell = { name: "cell" };
const portal = { name: "portal" };
const row = { contains: (other: unknown) => other === row || other === cell };

const click = (button: number, keys: Partial<RowEvent> = {}, target: unknown = cell): RowEvent => ({
  button,
  metaKey: false,
  ctrlKey: false,
  target,
  currentTarget: row,
  ...keys,
});
const press = (key: string, keys: Partial<RowEvent> = {}, target: unknown = row): RowEvent => ({
  key,
  metaKey: false,
  ctrlKey: false,
  target,
  currentTarget: row,
  ...keys,
});

const CASES: readonly (readonly [string, RowEvent, RowIntent])[] = [
  ["a left click opens the page", click(0), "open"],
  ["Cmd + click opens a new tab", click(0, { metaKey: true }), "tab"],
  ["Ctrl + click opens a new tab", click(0, { ctrlKey: true }), "tab"],
  ["the middle button opens a new tab", click(1), "tab"],
  ["the right button does nothing", click(2), null],
  ["Enter opens the page", press("Enter"), "open"],
  ["Space opens the page", press(" "), "open"],
  ["Cmd + Enter opens a new tab", press("Enter", { metaKey: true }), "tab"],
  ["Ctrl + Space opens a new tab", press(" ", { ctrlKey: true }), "tab"],
  ["another key does nothing", press("a"), null],
  ["Tab does nothing", press("Tab"), null],
  ["Enter on a control inside the row is the control's", press("Enter", {}, cell), null],
  ["a click from a menu opened in a portal does nothing", click(0, {}, portal), null],
];

describe("what a gesture on a row asks", () => {
  it.each(CASES)("%s", (_said, event, intent) => expect(rowIntent(event)).toBe(intent));
});

describe("the row's props", () => {
  const fake = (event: RowEvent) => {
    let prevented = false;
    return Object.assign({}, event, { preventDefault: () => (prevented = true), prevented: () => prevented });
  };

  it("open goes to the page in this tab, the tab opens its address, and both prevent the default", () => {
    const opened: string[] = [];
    const tabbed: string[] = [];
    const props = rowNavigation("/settings/alpha", (to) => opened.push(to), (to) => tabbed.push(to));
    expect(props.tabIndex).toBe(0);
    const left = fake(click(0));
    props.onClick(left as never);
    const middle = fake(click(1));
    props.onAuxClick(middle as never);
    expect(opened).toEqual(["/settings/alpha"]);
    expect(tabbed).toEqual(["/settings/alpha"]);
    expect(left.prevented() && middle.prevented()).toBe(true);
  });

  it("a gesture that asks nothing is left alone", () => {
    const props = rowNavigation("/x", () => expect.fail("opened"), () => expect.fail("tabbed"));
    const typed = fake(press("a"));
    props.onKeyDown(typed as never);
    expect(typed.prevented()).toBe(false);
  });

  it("a new tab opens the route under the app's hash", () => {
    const opened: unknown[][] = [];
    const real = window.open;
    window.open = ((...args: unknown[]) => {
      opened.push(args);
      return null;
    }) as typeof window.open;
    try {
      rowNavigation("/settings/twd", () => expect.fail("opened here")).onClick(fake(click(0, { metaKey: true })) as never);
    } finally {
      window.open = real;
    }
    expect(opened).toEqual([["#/settings/twd", "_blank", "noopener"]]);
  });
});

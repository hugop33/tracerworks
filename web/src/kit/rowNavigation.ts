import type { KeyboardEvent, MouseEvent } from "react";

/**
 * THE ROW THAT OPENS A PAGE (taken from an earlier app built on the kit: the kit's
 * « Row-level navigation », Studio's `createNavigationHandler`, its behaviour
 * copied): the whole row opens its page — a click, or Enter or Space on the
 * focused row; Cmd/Ctrl + click, the middle button and Cmd/Ctrl + Enter open
 * it in a new tab. The row carries `tabIndex={0}`, the kit's `focus-inset`
 * ring, `cursor-pointer`, a `RowOpen` in its last cell and no other link nor
 * button: one place to aim at.
 */

/** What an event on a row asks: the page, the page in a new tab, nothing. */
export type RowIntent = "open" | "tab" | null;

/** The part of a mouse or keyboard event the rule reads. */
export interface RowEvent {
  readonly key?: string;
  readonly button?: number;
  readonly metaKey: boolean;
  readonly ctrlKey: boolean;
  /** Where the event happened. */
  readonly target: unknown;
  /** The row: it holds `target` when the gesture is the row's own. */
  readonly currentTarget: unknown;
}

const MIDDLE_BUTTON = 1;

/**
 * The rule, pure. A key counts on the row itself only (Enter on a control
 * inside the row is that control's); a click counts from inside the row's
 * own elements only — a menu opened from the row lives in a portal, and
 * React would bubble its clicks up to the row.
 */
export function rowIntent(event: RowEvent): RowIntent {
  const modified = event.metaKey || event.ctrlKey;
  if (event.key !== undefined) {
    if (event.target !== event.currentTarget) return null;
    if (event.key !== "Enter" && event.key !== " ") return null;
    return modified ? "tab" : "open";
  }
  const row = event.currentTarget as { contains?: (other: unknown) => boolean } | null;
  if (typeof row?.contains !== "function" || !row.contains(event.target)) return null;
  if (event.button === MIDDLE_BUTTON) return "tab";
  if (event.button !== 0) return null;
  return modified ? "tab" : "open";
}

/**
 * A new tab on the same page of the app. The app routes by the address's
 * hash (`/app/#/settings/alpha`): the route `to` is opened as `#<to>`, which
 * the browser resolves against the app's own address.
 */
function openTab(to: string): void {
  window.open(`#${to}`, "_blank", "noopener");
}

/**
 * The props of a row that opens `to`: `open` goes there in this tab (the
 * router's `navigate`); a new tab opens `to` itself.
 */
export function rowNavigation(
  to: string,
  open: (to: string) => void,
  tab: (to: string) => void = openTab,
) {
  const handle = (event: MouseEvent | KeyboardEvent) => {
    const intent = rowIntent(event);
    if (intent === null) return;
    event.preventDefault();
    if (intent === "tab") tab(to);
    else open(to);
  };
  return { onClick: handle, onAuxClick: handle, onKeyDown: handle, tabIndex: 0 } as const;
}

/**
 * A card's row of tickets (the operator, 16/10): the page's five proofs of
 * `centreRow` and `fadeRow` (`dashboard.test.mjs`), on the pure rules the
 * row's effect runs — `TicketRow` measures, `rowLeft` and `edgesOf` decide.
 */
import { describe, expect, test } from "vitest";

import type { Ticket } from "@/live/types";

import { edgesOf, rowLeft, workedOn } from "./row";

const STEP = 48; // a block of 44 px and its gap
type Row = { tks: Ticket[]; scrollLeft: number; readonly clientWidth: number; centred: string | null; edges: { left: boolean; right: boolean } };

const ticketRow = (statuses: Ticket["status"][], width: number): Row => ({
  tks: statuses.map((status, i) => ({ number: i + 1, title: `t${i + 1}`, status }) as Ticket),
  scrollLeft: 0,
  clientWidth: width,
  centred: null,
  edges: { left: false, right: false },
});

/** What the row's effect does at each draw, on a row laid out at x = 0. */
function fit(row: Row) {
  const box = { scrollLeft: row.scrollLeft, scrollWidth: row.tks.length * STEP, clientWidth: row.clientWidth };
  const at = workedOn(row.tks);
  const key = at ? String(at.number) : "";
  const i = at ? row.tks.indexOf(at) : -1;
  const ticket = i >= 0 ? { left: i * STEP - row.scrollLeft, width: STEP } : null;
  row.scrollLeft = rowLeft(box, { left: 0, width: row.clientWidth }, ticket, row.centred !== key);
  row.centred = key;
  row.edges = edgesOf({ ...box, scrollLeft: row.scrollLeft });
}
const firstShown = (row: Row) => Math.round(row.scrollLeft / STEP);

describe("the row of tickets", () => {
  test("the ticket worked on is put in the middle of the row, both edges fading", () => {
    const row = ticketRow(["done", "done", "done", "done", "done", "current", "todo", "todo", "todo"], 5 * STEP);
    fit(row);
    expect(firstShown(row)).toBe(3); // the 6th of 9 sits third of five
    expect(row.edges).toEqual({ left: true, right: true });
  });

  test("at the start of the row, the first ticket stays first: only the right edge fades", () => {
    const row = ticketRow(["current", "todo", "todo", "todo", "todo", "todo", "todo", "todo", "todo"], 5 * STEP);
    fit(row);
    expect(row.scrollLeft).toBe(0);
    expect(row.edges).toEqual({ left: false, right: true });
  });

  test("without a current ticket, the first to do is centred; near the end, held at the end", () => {
    const row = ticketRow(["done", "done", "done", "done", "done", "done", "done", "done", "todo"], 5 * STEP);
    fit(row);
    expect(row.scrollLeft).toBe(9 * STEP - 5 * STEP);
    expect(row.edges).toEqual({ left: true, right: false });
  });

  test("the hand moves the row: a refresh leaves it; the next ticket centres it again", () => {
    const row = ticketRow(["done", "done", "done", "done", "done", "current", "todo", "todo", "todo"], 5 * STEP);
    fit(row);
    row.scrollLeft = 0;
    fit(row);
    expect(row.scrollLeft).toBe(0); // same ticket worked on: the row stays where it was moved
    row.tks[5] = { ...(row.tks[5] as Ticket), status: "done" };
    row.tks[6] = { ...(row.tks[6] as Ticket), status: "current" };
    fit(row);
    expect(firstShown(row)).toBe(4);
  });

  test("a row that holds all its tickets does not fade", () => {
    const row = ticketRow(["done", "current", "todo"], 5 * STEP);
    fit(row);
    expect(row.scrollLeft).toBe(0);
    expect(row.edges).toEqual({ left: false, right: false });
  });

  test("all done: no ticket worked on, the row left where it is", () => {
    expect(workedOn([{ number: 1, title: "a", status: "done" } as Ticket])).toBeUndefined();
    expect(rowLeft({ scrollLeft: 30, scrollWidth: 500, clientWidth: 200 }, { left: 0, width: 200 }, null, true)).toBe(30);
  });
});

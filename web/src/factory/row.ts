/**
 * A CARD'S ROW OF TICKETS, WHERE IT STANDS (the operator, 16/10; the page's
 * `centreRow` and `fadeRow`, now pure): the ticket worked on — the current
 * one, else the first to do — in the middle of the row, held at its edges;
 * only when that ticket changed, so a row the hand moved stays where it was
 * left; an edge with more beyond it fades.
 */
import type { Ticket } from "@/live/types";

/** What the row measures: how far it scrolled, how wide it is, how wide its tickets are. */
export type RowBox = { readonly scrollLeft: number; readonly scrollWidth: number; readonly clientWidth: number };
/** A box on screen, the row's and the ticket's. */
export type Span = { readonly left: number; readonly width: number };

/** The ticket worked on: the current one, else the first to do; none when all are done. */
export const workedOn = (tickets: readonly Ticket[] | null | undefined): Ticket | undefined =>
  tickets?.find((t) => t.status === "current") ?? tickets?.find((t) => t.status === "todo");

/**
 * Where the row scrolls to: the ticket worked on in its middle, never past
 * either end; where it is when that ticket did not change (`changed` false:
 * a refresh, the hand's place kept).
 */
export function rowLeft(box: RowBox, row: Span, ticket: Span | null, changed: boolean): number {
  if (!ticket || !changed) return box.scrollLeft;
  const by = ticket.left + ticket.width / 2 - (row.left + row.width / 2);
  return Math.max(0, Math.min(box.scrollWidth - box.clientWidth, box.scrollLeft + by));
}

/** Its edges: one with more beyond it fades; a row holding all its tickets, neither. */
export const edgesOf = (box: RowBox): { readonly left: boolean; readonly right: boolean } => ({
  left: box.scrollLeft > 1,
  right: box.scrollLeft + box.clientWidth < box.scrollWidth - 1,
});

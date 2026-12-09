/**
 * A BOARD OF COLUMNS ON A COMPUTER (spec tracerworks-dev#147, 03/12: « je
 * veux que le site soit statique »), shared by Factory and Waiting on GitHub:
 *
 * - a column as on the old page (`.st h3`, `.hint`): its name in capitals and
 *   its count, its sentence under it, a thin line under the whole head, then its list — the
 *   head of one height whatever the project shown, the list's edges on the
 *   rule's;
 * - in five columns the board goes down to the window's bottom and the page
 *   never moves: each list scrolls on its own, and fades at the edge where it
 *   goes on.
 */
import { type ReactNode, type RefObject, useLayoutEffect } from "react";
import { cn } from "ui";

import { fadeEdges } from "./kanban";

/**
 * A column's list that runs past its height fades at the edge where it goes on
 * (03/12): at its top, at the bottom; in the middle, both; at its end,
 * at the top; a list that holds, none. The rule is `fadeEdges`.
 */
export function fades(list: HTMLElement) {
  const { top, bottom } = fadeEdges(list.scrollTop, list.clientHeight, list.scrollHeight);
  list.toggleAttribute("data-more-t", top);
  list.toggleAttribute("data-more-b", bottom);
}

/**
 * A column: its head (`data-column-head`) — its name and count, its sentence,
 * what it says of itself (`sub`), a thin line under them —, then its list
 * (`data-scroll`), which scrolls on its own in five columns.
 */
export function KanbanColumn({
  area,
  name,
  count,
  hint,
  sub,
  even,
  head,
  list,
  children,
}: {
  readonly area: string;
  readonly name: string;
  readonly count: number | string;
  readonly hint: string;
  readonly sub?: ReactNode;
  /** The group whose cards share one height (Factory's). */
  readonly even?: string;
  /** The head's height in five columns (Factory `min-[1280px]:h-[68px]`: its tallest head, three lines, and its padding): one whatever the project shown. */
  readonly head: string;
  /** The list's own classes (the space between its cards). */
  readonly list?: string;
  readonly children: ReactNode;
}) {
  return (
    // in five columns, one closed table: a thin line between two columns (03/12: « un seul tableau fermé »)
    <section data-column={area} data-even={even} className="flex min-h-0 min-w-0 flex-col min-[1280px]:border-l min-[1280px]:px-[10px] min-[1280px]:pt-[10px] min-[1280px]:pb-[8px] min-[1280px]:first:border-l-0">
      {/* one height whatever the project shown (03/12: « statique quand je change de projet ») */}
      {/* the thin line under the whole head, its sentence and what it says included (03/12: « le trait en dessous ») */}
      <header data-column-head="" className={cn(head, "border-b pb-[8px] min-[1280px]:shrink-0 min-[1280px]:overflow-hidden")}>
        <h2 className="mb-[3px] flex items-baseline justify-between text-[11px] leading-[16px] font-semibold tracking-[.09em] text-foreground">
          <span>{name}</span>
          <b className="tracking-normal text-foreground">{count}</b>
        </h2>
        {/* one readable grey for the head (03/12: « en gris on voit pas assez bien ») */}
        {/* with a line under it, one line: the head never grows (03/12) */}
        <p title={hint} className={cn("text-[11px] text-foreground-light", sub ? "truncate" : "line-clamp-2")}>{hint}</p>
        {sub ? <div className="mt-[4px]">{sub}</div> : null}
      </header>
      <div data-scroll="" className={cn("mt-[10px] min-h-0 min-[1280px]:flex-1 min-[1280px]:overflow-y-auto", list)} onScroll={(e) => fades(e.currentTarget)}>
        {children}
      </div>
    </section>
  );
}

/** The grid of a board: five equal columns from 1280 px, framed as one closed table, then three, two, one. */
export const BOARD_GRID = "grid grid-cols-1 gap-x-[22px] gap-y-[18px] min-[760px]:grid-cols-2 min-[1140px]:grid-cols-3 min-[1280px]:grid-cols-[repeat(5,minmax(0,1fr))] min-[1280px]:gap-x-0 min-[1280px]:rounded-[6px] min-[1280px]:border";

/**
 * In five columns the board goes down to the window's bottom (#1279) and the
 * page is locked (`html[data-board-fit]`, `ecarts.css`): only the columns
 * scroll. Measured at each draw; `measure` (Factory's even cards) runs in
 * between, and a re-measure never moves a list someone scrolled.
 */
export function useFitBoard(board: RefObject<HTMLDivElement | null>, measure?: (el: HTMLElement, columns: number) => void) {
  useLayoutEffect(() => {
    const el = board.current;
    if (!el) return;
    const fit = () => {
      const columns = getComputedStyle(el).gridTemplateColumns.split(" ").length;
      // five columns (a computer): the board goes to the window's bottom and the page never moves — only the columns
      // scroll (03/12: « le site statique ») ; a lower floor than before, so a short window does not scroll either
      const fitted = columns === 5;
      document.documentElement.toggleAttribute("data-board-fit", fitted);
      el.style.height = fitted ? `${Math.max(240, innerHeight - (el.getBoundingClientRect().top + scrollY) - 18)}px` : "";
      const lists = [...el.querySelectorAll<HTMLElement>("[data-scroll]")];
      const kept = lists.map((l) => l.scrollTop); // a re-measure never moves a list someone scrolled
      measure?.(el, columns);
      lists.forEach((l, i) => {
        l.scrollTop = kept[i] ?? 0;
        fades(l);
      });
    };
    fit();
    addEventListener("resize", fit);
    return () => {
      removeEventListener("resize", fit);
      document.documentElement.removeAttribute("data-board-fit");
    };
  });
}

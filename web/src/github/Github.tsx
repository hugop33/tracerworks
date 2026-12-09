/**
 * WAITING ON GITHUB (#1820; a kanban again, spec tracerworks-dev#147,
 * 03/12): as on the old page, a column a nature — Specs ready, Bugs, Tasks,
 * Ideas, To sort —, each with its count and its sentence, its issues as rows
 * split by thin lines (`.ghrow`): the pill, the number, the star, the
 * priority, the labels its column does not already say, the age, the title on
 * two lines; a spec, its tickets. A spec opens its panel; any other issue
 * opens on GitHub. The search by number or title, above the columns, filters
 * them all at once.
 *
 * Factory's board (`factory/columns.tsx`): on a computer the page never
 * moves, each column scrolls on its own; switching projects changes what the
 * columns hold, never where they are.
 *
 * Its order, the page's: a project alone, the snapshot's (starred first, then
 * the newest); several, starred first, then the newest (numbers of two
 * repositories do not compare), then the machine file's order.
 */
import { type ReactNode, useRef, useState } from "react";
import { Badge, cn } from "ui";

import { BOARD_GRID, KanbanColumn, useFitBoard } from "@/factory/columns";
import { cleanTitle, NATURES, usefulLabels, waitingColumns } from "@/factory/kanban";
import { Pill, RepoLink, StarButton } from "@/factory/parts";
import { BLUE_TEXT } from "@/kit/blue";
import Mark from "@/kit/Mark";
import { rowNavigation } from "@/kit/rowNavigation";
import { ToolbarSearch } from "@/kit/templates/Toolbar";
import { issueUrl } from "@/live/github";
import { useLive } from "@/live/Live";
import { duration } from "@/live/time";
import type { Issue, Nature, Project } from "@/live/types";
import { TEXTS } from "@/texts";

const G = TEXTS.github;
export type Row = { readonly p: Project; readonly at: number; readonly nature: Nature; readonly i: Issue };

/** Every row of the projects read, nature by nature, each nature in the page's order. */
export function waitingRows(ps: readonly Project[]): Row[] {
  const read = ps.map((p, at) => ({ p, at, cols: waitingColumns(p.waiting) }));
  const newest = (a: Row, b: Row) =>
    Number(Boolean(b.i.is_starred)) - Number(Boolean(a.i.is_starred)) || (b.i.created_at ?? -Infinity) - (a.i.created_at ?? -Infinity) || a.at - b.at;
  return NATURES.flatMap((nature, n) => {
    const rows = read.flatMap(({ p, at, cols }) => (cols?.[n]?.items ?? []).map((i) => ({ p, at, nature, i })));
    return ps.length > 1 ? rows.sort(newest) : rows;
  });
}

const matches = (r: Row, q: string) => !q || `#${r.i.number} ${r.i.title ?? ""}`.toLowerCase().includes(q);

/** A column of the board: its nature, the rows the search keeps, their count — « ? » while a project's GitHub is unreadable. */
export type NatureColumn = { readonly key: Nature; readonly rows: readonly Row[]; readonly count: number | "?" };

/**
 * The board: a column a nature, in the page's order, each holding the rows
 * the search keeps (by number or title, every column at once) and counting
 * them; a project unread makes every count « ? » — unknown, never empty.
 */
export function waitingBoard(
  ps: readonly Project[],
  query: string,
): { readonly columns: readonly NatureColumn[]; readonly unread: readonly Project[]; readonly found: number } {
  const q = query.trim().toLowerCase();
  const unread = ps.filter((p) => waitingColumns(p.waiting) === null);
  const kept = waitingRows(ps).filter((r) => matches(r, q));
  const columns = NATURES.map((key) => {
    const rows = kept.filter((r) => r.nature === key);
    return { key, rows, count: unread.length ? ("?" as const) : rows.length };
  });
  return { columns, unread, found: kept.length };
}

const onGitHub = (url: string) => void window.open(url, "_blank", "noopener,noreferrer");

const Empty = ({ children }: { readonly children: ReactNode }) => <p className="text-[11px] text-foreground-lighter">{children}</p>;

/**
 * An issue's row, the old page's `.ghrow`: 11.5 px, a thin line under it, its
 * head (pill, number, star, priority, labels, age), its title on two lines;
 * a spec, its tickets and the launch its next tranche waits for. The whole
 * row opens it — a click, or Enter or Space on the focused row; a new tab:
 * GitHub.
 */
function IssueRow({ r, several, now }: { readonly r: Row; readonly several: boolean; readonly now: number }) {
  const { open } = useLive();
  const { p, nature, i } = r;
  const spec = nature === "specs";
  const url = issueUrl(p.repo, i.number);
  const labels = usefulLabels(i.labels, p.said_labels);
  return (
    <div
      data-issue={`${p.slug}:${i.number}`}
      role={spec ? "button" : "link"}
      className="block w-full min-w-0 cursor-pointer border-b border-term-row px-[2px] pt-[6px] pb-[7px] text-[11.5px] hover:bg-card focus-inset"
      {...rowNavigation(url, () => (spec ? open({ kind: "spec", issue: i, where: TEXTS.panel.where.waiting, project: p.slug }) : onGitHub(url)), onGitHub)}
    >
      <div className="flex min-w-0 items-center gap-[6px] text-foreground-lighter">
        {several ? <Pill slug={p.slug} /> : null}
        <span className={cn("shrink-0 font-bold", BLUE_TEXT)}>#{i.number}</span>
        <StarButton issue={i} project={p.slug} />
        {i.prioritized ? (
          <span data-priority="" className="inline-flex shrink-0 items-center gap-1 text-term-yellow">
            <Mark name="priority" />
            {TEXTS.factory.priority}
          </span>
        ) : null}
        {labels.length ? (
          // a narrow column: a label too long ends in « … », whole on hover
          <span className="flex min-w-0 gap-[6px] overflow-hidden">
            {labels.map((l) => (
              <Badge
                key={l}
                data-label={l}
                title={l}
                className="min-w-0 shrink border-border bg-transparent px-[5px] py-0 text-[11px] leading-[14px] font-normal tracking-normal text-foreground-lighter normal-case"
              >
                <span className="truncate">{l}</span>
              </Badge>
            ))}
          </span>
        ) : null}
        <span className="ml-auto shrink-0 pl-[6px] tabular-nums">{i.created_at ? duration(now - i.created_at) : ""}</span>
      </div>
      {/* a path or a test's name longer than the column breaks instead of being cut */}
      <p className="mt-px line-clamp-2 leading-[1.4] break-words text-foreground">{cleanTitle(i.title)}</p>
      {spec ? (
        <p data-spec-tickets="" className="text-foreground-lighter">
          {i.open_tickets ? G.openTickets(i.open_tickets) : G.noTicket}
          {i.waits_launch ? (
            <>
              {" · "}
              <span className="text-term-red">{G.waitsLaunch}</span>
            </>
          ) : null}
        </p>
      ) : null}
    </div>
  );
}

export default function Github() {
  const { shown: ps, projects, serverNow } = useLive();
  const [query, setQuery] = useState("");
  const board = useRef<HTMLDivElement>(null);
  useFitBoard(board);
  if (!ps.length) return null;
  // a pill on every row of a machine of several, a filter on one project too: a row never changes with the filter
  const several = projects.length > 1;
  const only = ps.length === 1 ? ps[0] : null;
  const { columns, unread, found } = waitingBoard(ps, query);
  const q = query.trim();
  const now = serverNow();
  return (
    <div data-page="github" className="space-y-[12px] px-[18px] pt-[12px] pb-[18px]">
      <h1 className="sr-only">{G.title}</h1>
      {/* the search above the columns, the repository of a project alone at its right end: one line, whatever the project */}
      <div data-toolbar="" className="flex min-h-[26px] flex-wrap items-center gap-x-[14px] gap-y-2">
        <div className="min-w-0 flex-1 lg:flex-none">
          <ToolbarSearch id="github-search" label={G.search} value={query} onChange={setQuery} />
        </div>
        <span role="status" data-found="" className="text-[11px] text-foreground-lighter">
          {q ? (found ? G.found(found) : G.noMatch(q)) : ""}
        </span>
        <span data-repo-slot="" className="ml-auto min-w-0 truncate text-[11px] text-foreground-lighter">
          {only ? <RepoLink repo={only.repo} /> : null}
        </span>
      </div>
      <div ref={board} data-board="" className={BOARD_GRID}>
        {columns.map((c) => (
          <KanbanColumn key={c.key} area={c.key} name={G.natures[c.key].toUpperCase()} count={c.count} hint={G.natureHints[c.key]} head="min-[1280px]:h-[46px]">
            {unread.map((p) => (
              <p key={p.slug} data-unread={p.slug} className="flex items-center gap-1.5 pb-[6px] text-[11px] text-term-red">
                {several ? <Pill slug={p.slug} /> : <Mark name="failed" />}
                {G.unknown}
              </p>
            ))}
            {c.rows.map((r) => (
              <IssueRow key={`${r.p.slug}:${r.i.number}`} r={r} several={several} now={now} />
            ))}
            {!c.rows.length && unread.length < ps.length ? <Empty>—</Empty> : null}
          </KanbanColumn>
        ))}
      </div>
    </div>
  );
}

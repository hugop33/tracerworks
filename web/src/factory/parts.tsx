/**
 * THE SMALL PIECES THE CARDS AND THE PANELS SHARE (spec tracerworks-dev#130):
 * a project's pill, a chain's padlock, the star, a row of tickets, a PR's CI.
 * Each the kit's (`Badge`, `Tooltip`) or a line of text; no colour of its
 * own but the states' and the projects' pastels.
 */
import { Lock, Star } from "lucide-react";
import { type ReactNode, useLayoutEffect, useRef } from "react";
import { cn, Skeleton, Tooltip, TooltipContent, TooltipTrigger } from "ui";

import Mark from "@/kit/Mark";
import { useLive } from "@/live/Live";
import { issueUrl, repoUrl } from "@/live/github";
import { HUE_GROUND_SHARE, hueOf, shortOf } from "@/live/projects";
import { starOn } from "@/live/stars";
import type { Issue, PullRequest, Relauncher, SpecRead, Ticket, Worker } from "@/live/types";
import { TEXTS } from "@/texts";

import { ciMarks, isPending, prCi, refusalShort } from "./kanban";
import { CI_WORD_LOOK, DOT_LOOK } from "./look";
import { edgesOf, rowLeft, workedOn } from "./row";

const K = TEXTS.factory;

/**
 * A project's pill on a machine of several (spec tracerworks-dev#38): its
 * pastel, its trigram — each chosen in its settings, else its rank's and
 * its slug (spec tracerworks-dev#157) —, its slug in its title; nothing for
 * a project alone.
 */
export function Pill({ slug }: { readonly slug: string | null | undefined }) {
  const { projects } = useLive();
  const hue = slug ? hueOf(projects, slug) : null;
  if (!slug || !hue) return null;
  return (
    <span
      data-pill={slug}
      title={slug}
      className="inline-flex shrink-0 items-center rounded-full border px-1.5 text-[11px] leading-4"
      style={{
        color: hue,
        background: `color-mix(in srgb, ${hue} ${HUE_GROUND_SHARE}%, var(--background-surface-100, #1f1f1f))`,
        borderColor: `color-mix(in srgb, ${hue} 35%, transparent)`,
      }}
    >
      {shortOf(projects, slug)}
    </span>
  );
}


/**
 * A chained chantier (spec tracerworks-dev#59, #67) or a spec waiting for
 * another (#75): lucide's padlock and the spec, linked to GitHub — its click
 * never opens the card.
 */
export function LockMark({ repo, spec, tip }: { readonly repo: string; readonly spec: number; readonly tip: string }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <a
          data-chain={spec}
          aria-label={`#${spec}: ${tip}`}
          href={issueUrl(repo, spec)}
          target="_blank"
          rel="noopener noreferrer"
          onClick={(e) => e.stopPropagation()}
          className="inline-flex shrink-0 items-center gap-0.5 text-foreground-light hover:text-foreground"
        >
          <Lock aria-hidden className="size-3" strokeWidth={1.5} />#{spec}
        </a>
      </TooltipTrigger>
      <TooltipContent>{tip}</TooltipContent>
    </Tooltip>
  );
}

/** A chantier's padlock: its parent (built on, or held by the lock); else the spec one of its tickets waits for. */
export function ChainMark({ w, repo }: { readonly w: Pick<Worker, "chain" | "waits">; readonly repo: string }) {
  const c = w.chain;
  if (c) return <LockMark repo={repo} spec={c.parent} tip={c.held_for != null ? K.chainHeld(c.held_for) : K.chainBuiltOn(c.parent)} />;
  const x = w.waits;
  const spec = x ? (x.spec ?? x.blocker) : null;
  return x && spec != null ? <LockMark repo={repo} spec={spec} tip={K.ticketWaits(x.ticket, x.blocker, x.spec)} /> : null;
}

/** What it waits for, its numbers linked: « #2861 waits for #2858 (#2857) to merge ». */
export function WaitsLine({ waits, repo }: { readonly waits: { ticket: number; blocker: number; spec?: number | null }; readonly repo: string }) {
  const link = (n: number) => (
    <a href={issueUrl(repo, n)} target="_blank" rel="noopener noreferrer" onClick={(e) => e.stopPropagation()} className="hover:text-foreground">
      #{n}
    </a>
  );
  return (
    <span data-waits="">
      {link(waits.ticket)} {K.waitsFor} {link(waits.blocker)}
      {waits.spec != null && waits.spec !== waits.blocker ? <> ({link(waits.spec)})</> : null} {K.toMerge}
    </span>
  );
}

/**
 * The operator's star (#1875): lucide's `star` (spec tracerworks-dev#147),
 * its outline grey and its inside empty at rest, brighter on hover; filled
 * and outlined in yellow when set. A click flips it at once (#1877), never
 * opens the card nor its GitHub link; Enter and Space click it too. A
 * failure says why.
 */
export function StarButton({ issue, project }: { readonly issue: Pick<Issue, "number" | "is_starred">; readonly project: string }) {
  const { stars, star } = useLive();
  const pending = stars(project);
  const on = starOn(issue, pending);
  const error = pending[issue.number]?.error;
  const click = (e: { preventDefault(): void; stopPropagation(): void }) => {
    e.preventDefault();
    e.stopPropagation();
    star(project, issue.number, on);
  };
  return (
    <>
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            data-star={issue.number}
            aria-pressed={on}
            aria-label={on ? TEXTS.star.on : TEXTS.star.off}
            onClick={click}
            onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && click(e)}
            className={on ? "shrink-0 text-term-yellow" : "shrink-0 text-term-grey hover:text-foreground-light focus-visible:text-foreground-light"}
          >
            <Star aria-hidden className="size-[12px]" fill={on ? "currentColor" : "none"} strokeWidth={1.75} />
          </button>
        </TooltipTrigger>
        <TooltipContent>{on ? TEXTS.star.on : TEXTS.star.off}</TooltipContent>
      </Tooltip>
      {error ? (
        <span data-star-error="" className="truncate text-destructive" title={error}>
          {error}
        </span>
      ) : null}
    </>
  );
}

/** A ticket's mark (`kit/Mark.tsx`) and its block (the old page's `.tk`): done dark green, the one worked on light green on green, to do light. */
export const TICKET_MARK = { done: "done", current: "current", todo: "todo" } as const;
/** The empty circle drawn smaller than the check, so the three read at one size (03/12). */
const TICKET_MARK_SIZE = { done: "size-[10px]", current: "size-[7px]", todo: "size-[8px]" } as const;
const TICKET_LOOK = {
  done: "border-border bg-term-tk text-term-green2",
  current: "border-term-green bg-term-tk-on text-term-green",
  todo: "border-border bg-term-tk text-foreground",
} as const;

/**
 * A card's row of tickets (the operator, 16/10): one block a ticket, of one
 * size — the row slides instead of squeezing them. When the ticket worked on
 * changes (the current one, else the first to do) the row puts it in the
 * middle, held at the edges; between two changes it stays where the hand
 * left it. An edge with more beyond it fades.
 */
/** A card's tickets; `count`, « done/total », off in Queue where nothing is done yet (03/12). */
export function TicketRow({ of, project, onOpen, count = true }: { readonly of: Pick<Issue, "tickets" | "done" | "total"> & { readonly spec_read?: SpecRead }; readonly project: string; readonly onOpen?: (t: Ticket) => void; readonly count?: boolean }) {
  const row = useRef<HTMLDivElement>(null);
  const centred = useRef<string | null>(null);
  const tickets = of.tickets;
  const at = workedOn(tickets);
  const key = at ? String(at.number) : "";
  useLayoutEffect(() => {
    const el = row.current;
    if (!el) return;
    const target = key ? el.querySelector<HTMLElement>(`[data-ticket="${key}"]`) : null;
    el.scrollLeft = rowLeft(el, el.getBoundingClientRect(), target?.getBoundingClientRect() ?? null, centred.current !== key);
    centred.current = key;
    fade(el);
  });
  // the height of a row of tickets: the card keeps its size when they come
  if (isPending(of) && !tickets?.length) return <Skeleton data-skeleton="tickets" className="h-[26px] w-full" />;
  if (tickets === null) return <p className="text-foreground-lighter">{K.ticketsUnknown}</p>;
  if (!tickets?.length) return <p className="text-foreground-lighter">{K.ticketsNotYet}</p>;
  return (
    <div className="flex items-center gap-2" data-tickets={project}>
      <div
        ref={row}
        onScroll={(e) => fade(e.currentTarget)}
        className="flex min-w-0 flex-1 gap-[3px] overflow-x-auto [scrollbar-width:none] data-[more-l]:[mask-image:linear-gradient(to_right,transparent,black_16px)] data-[more-r]:[mask-image:linear-gradient(to_left,transparent,black_16px)] data-[more-l]:data-[more-r]:[mask-image:linear-gradient(to_right,transparent,black_16px,black_calc(100%-16px),transparent)]"
      >
        {tickets.map((t) => (
          <Tooltip key={t.number}>
            <TooltipTrigger asChild>
              <button
                type="button"
                data-ticket={t.number}
                data-status={t.status}
                onClick={(e) => {
                  if (!onOpen) return;
                  e.stopPropagation();
                  onOpen(t);
                }}
                className={`inline-flex h-[26px] w-[46px] shrink-0 items-center justify-center gap-[3px] rounded-[4px] border text-[11px] leading-none ${TICKET_LOOK[t.status]}`}
              >
                <Mark name={TICKET_MARK[t.status]} className={cn("block shrink-0", TICKET_MARK_SIZE[t.status])} />
                <small className="text-[11px] leading-none text-foreground-lighter">{t.number}</small>
              </button>
            </TooltipTrigger>
            <TooltipContent>
              #{t.number} {t.title} — {K.ticket[t.status]}
            </TooltipContent>
          </Tooltip>
        ))}
      </div>
      {count ? (
        <span data-ticket-count="" className="shrink-0 text-[11px] text-foreground-lighter">
          {of.done ?? 0}/{of.total ?? tickets.length}
        </span>
      ) : null}
    </div>
  );
}

/** An edge with more beyond it fades. */
function fade(row: HTMLElement) {
  const edges = edgesOf(row);
  row.toggleAttribute("data-more-l", edges.left);
  row.toggleAttribute("data-more-r", edges.right);
}

/** A PR's CI state in words: CI green, CI red, waiting for a runner… */
export const ciWord = (ci: string): string => K.ci[ci] ?? ci;
export function CiWord({ ci }: { readonly ci: string }) {
  return <span className={CI_WORD_LOOK[ci] ?? "text-foreground-lighter"}>{ciWord(ci)}</span>;
}

/** A PR's CI on a card (#2058): its dots (a bar past 12 jobs), its count of green ones, its reds; or its plain state. */
export function CiMarks({ pr }: { readonly pr: PullRequest }) {
  const ci = prCi(pr);
  const marks = ci.marks;
  return (
    // its pieces are its line's: in a narrow column the reds alone go under, never cut (03/12)
    <span data-ci-marks="" className="contents whitespace-nowrap">
      {marks ? <JobDots marks={marks} /> : ci.plain ? <CiWord ci={pr.ci} /> : null}
      {ci.reds ? (
        <span data-reds="" className="inline-flex shrink-0 items-center gap-1 text-term-red">
          <Mark name="failed" />
          {K.reds(ci.reds.n, ci.reds.before)}
        </span>
      ) : null}
    </span>
  );
}

function JobDots({ marks }: { readonly marks: NonNullable<ReturnType<typeof ciMarks>> }) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span data-ci={`${marks.ok}/${marks.total}`} className="inline-flex items-center gap-1.5">
          {marks.folded ? (
            <span data-cibar="" className="flex h-[6px] w-[84px] gap-px overflow-hidden rounded-[3px]">
              {marks.folded.map(([k, n]) => (
                <i key={k} data-dot={k} className={DOT_LOOK[k]} style={{ flex: n }} />
              ))}
            </span>
          ) : (
            <span data-dots="" className="inline-flex gap-[2px]">
              {marks.dots.map((k, i) => (
                <i key={i} data-dot={k} className={`size-[6px] shrink-0 rounded-full ${DOT_LOOK[k]}`} />
              ))}
            </span>
          )}
          <span className="text-foreground-lighter">
            {marks.ok}/{marks.total}
          </span>
        </span>
      </TooltipTrigger>
      <TooltipContent className="whitespace-pre-line">{marks.tip}</TooltipContent>
    </Tooltip>
  );
}

/** Rows of a detail: a name, its value. */
export function Rows({ rows }: { readonly rows: readonly (readonly [string, ReactNode] | null | false)[] }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
      {rows
        .filter((r): r is readonly [string, ReactNode] => Boolean(r))
        .map(([k, v]) => (
          <div key={k} className="contents">
            <dt className="text-foreground-lighter">{k}</dt>
            <dd className="min-w-0 break-words text-foreground-light">{v}</dd>
          </div>
        ))}
    </dl>
  );
}

/** The start of an issue's body; unreadable or empty, said. */
export function Excerpt({ text }: { readonly text: string | null | undefined }) {
  const P = TEXTS.panel;
  if (text == null) return <p className="text-sm text-foreground-lighter">{P.excerptUnreadable}</p>;
  if (!text) return <p className="text-sm text-foreground-lighter">{P.emptyBody}</p>;
  return <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-words font-sans text-xs text-foreground-light">{text} …</pre>;
}

/**
 * Under QUEUE's hint: why the next pass would launch nothing, in yellow — or
 * « queue empty ». The next start's hour and countdown are gone (03/12:
 * « on peut enlever next start »).
 */
export function NextStart({ r, queue }: { readonly r: Relauncher | null | undefined; readonly queue: readonly unknown[] | null | undefined }) {
  if (!queue || !queue.length) return <p className="text-[11px] text-foreground-lighter">{K.queueEmpty}</p>;
  // one line, without the chantiers it names — they are on the board (03/12); the whole sentence on hover
  return r?.refusal ? (
    <p data-refusal="" title={r.refusal} className="truncate text-[11px] text-term-yellow">
      {refusalShort(r.refusal)}
    </p>
  ) : null;
}

/** A project's repository, linked (the verdict on #131, question 9): said in a page's description when one project is shown. */
export function RepoLink({ repo }: { readonly repo: string }) {
  return (
    <a data-repo={repo} href={repoUrl(repo)} target="_blank" rel="noopener noreferrer" className="hover:text-foreground hover:underline">
      {repo} <Mark name="external" />
    </a>
  );
}

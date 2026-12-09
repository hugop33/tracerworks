/**
 * FACTORY (spec tracerworks-dev#130, the verdict on #131; in « terminal
 * sobre », #147): the banner of what needs the operator — only when
 * something does —, the machine's line, then five equal columns of the
 * kit's cards: Queue, In development, Light check, Merge queue, Delivered
 * (#1824). No page header, as on the old page: the next start is said under
 * QUEUE, the chantiers in flight under IN DEVELOPMENT. A departure from the
 * kit's templates (none is a board of columns): its `Card`s, at the old
 * page's sizes (`.kcard`).
 *
 * Every project shown is drawn in one board (spec tracerworks-dev#30): each
 * card with its own project's figures, its pill on a machine of several.
 */
import { type ReactNode, useRef } from "react";
import { Card, cn, HoverCard, HoverCardContent, HoverCardTrigger, Skeleton } from "ui";
import { Admonition } from "ui-patterns/Admonition";

import { BLUE_TEXT } from "@/kit/blue";
import Mark from "@/kit/Mark";
import { useLive } from "@/live/Live";
import { ago, duration, inMinutes, when } from "@/live/time";
import type { Delivered, Issue, Project, PullRequest, Run, Runner, Worker } from "@/live/types";
import type { PanelOpen } from "@/panel/open";
import { TEXTS } from "@/texts";

import {
  alonePrs,
  bannerOf,
  byRank,
  cleanTitle,
  isPending,
  titleOf,
  type BoardColumn,
  columnOf,
  deliveredName,
  deliveredRows,
  devSplit,
  inColumn,
  levelGap,
  levelText,
  mqColumn,
  type MqCard,
  type NeedLine,
  ofEach,
  placeWaitText,
  prodOf,
  prOf,
  queueMerged,
  queueSays,
  relaunchOf,
  latestRuns,
  evenKeys,
  groupHeights,
  jobFor,
  jobForText,
  withoutPr,
  runnersOf,
  statusLine,
  toneOf,
  total,
  type Tone,
} from "./kanban";
import { BOARD_GRID, KanbanColumn, useFitBoard } from "./columns";
import { cardEdge, runLook, runnerLight } from "./look";
import { ChainMark, CiMarks, CiWord, NextStart, Pill, RepoLink, StarButton, TicketRow, WaitsLine } from "./parts";

const K = TEXTS.factory;
const P = TEXTS.panel;

/** Several projects on the machine: a pill on each card, each project's key in it. */
function useSeveral() {
  return useLive().projects.length > 1;
}

/**
 * A card of the board: the kit's `Card`, clickable, opening its panel — at
 * the old page's size (`.kcard`: 11.5 px, 7 px 9 px, a radius of 8 px), one
 * thin border its state's colour (`cardEdge`), no shadow.
 */
function BoardCard({ id, tone = "", onOpen, children, inTest }: { readonly id: string; readonly tone?: Tone; readonly onOpen: () => void; readonly children: ReactNode; readonly inTest?: boolean }) {
  return (
    <Card
      data-card={id}
      role="button"
      tabIndex={0}
      onClick={onOpen}
      onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && e.target === e.currentTarget && (e.preventDefault(), onOpen())}
      data-tone={tone || (inTest ? "test" : undefined)}
      className={cn("group flex cursor-pointer flex-col rounded-[8px] border bg-card px-[9px] py-[7px] text-[11.5px] leading-[1.45] shadow-none", cardEdge(tone, inTest))}
    >
      {children}
    </Card>
  );
}

function CardHead({ children, time }: { readonly children: ReactNode; readonly time?: string }) {
  return (
    <div className="flex min-w-0 items-center gap-[6px] text-foreground-lighter">
      {children}
      <span className="ml-auto shrink-0 tabular-nums">{time}</span>
    </div>
  );
}

const Title = ({ children, className }: { readonly children: ReactNode; readonly className?: string }) => <p className={cn("mt-px mb-[2px] line-clamp-2 leading-[1.4] text-foreground", className)}>{children}</p>;
/** A card's number: the old page's blue, bold. */
const Id = ({ children }: { readonly children: ReactNode }) => <span className={cn("shrink-0 whitespace-nowrap font-bold", BLUE_TEXT)}>{children}</span>;

/** A worker's model and effort (#2252): a gap between asked and sent, red. */
function Level({ w }: { readonly w: Worker }) {
  if (!w.model && !w.effort && !w.ci_mode) return null;
  const gap = levelGap(w);
  const ci = w.ci_mode;
  return (
    <span className="min-w-0 truncate">
      {w.model || w.effort ? (
        <span title={`${levelText(w)} — ${K.level.tip}`} className={cn(gap && "text-term-red")}>
          {gap ? `≠ ${levelText(w)}` : levelText(w)}
        </span>
      ) : null}
      {/* its CI mode (spec tracerworks-dev#147): hybrid, vps or github */}
      {ci ? <span data-ci-mode={ci.label} title={K.ciMode.tip(ci.label, ci.source)}>{` · ${K.ciMode.word(ci.label)}`}</span> : null}
    </span>
  );
}

/** A PR's line on a card: its number (its panel), its CI. */
function PrLine({ p, w, project }: { readonly p: PullRequest | undefined; readonly w?: Worker; readonly project: string }) {
  const { open } = useLive();
  if (p)
    return (
      <div className="flex min-w-0 flex-wrap items-center gap-x-[6px] gap-y-[2px] text-foreground-lighter">
        <button
          type="button"
          className={cn("shrink-0 hover:underline", BLUE_TEXT)}
          onClick={(e) => {
            e.stopPropagation();
            open({ kind: "pr", pr: p, project });
          }}
        >
          PR #{p.number}
        </button>
        <CiMarks pr={p} />
      </div>
    );
  if (!w?.pull_request) return null;
  return (
    <div className="flex items-center gap-[6px]">
      <span className={BLUE_TEXT}>PR #{w.pull_request.number}</span>
      <CiWord ci={w.pull_request.ci} />
    </div>
  );
}

/** A chantier's card (#1824): its edge, its number and chain, its level, its phase's time, its title, its state line, its tickets, its PR. */
function ChantierCard({ p, w, col = columnOf(w) ?? "dev", inTest }: { readonly p: Project; readonly w: Worker; readonly col?: BoardColumn; readonly inTest?: boolean }) {
  const { open, serverNow } = useLive();
  const several = useSeveral();
  const line = statusLine(w);
  const now = serverNow();
  const pending = isPending(w);
  // a card drawn before its spec was read keeps its two lines of title and of
  // ticket once they come, however short: its height never moves (#165)
  const awaited = useRef(pending);
  awaited.current ||= pending;
  const held = awaited.current;
  return (
    <BoardCard id={`${p.slug}:${w.spec}`} tone={toneOf(w)} inTest={inTest} onOpen={() => open({ kind: "work", spec: w.spec, col, project: p.slug })}>
      <CardHead time={w.phase_since ? duration(now - w.phase_since) : undefined}>
        {several ? <Pill slug={p.slug} /> : null}
        <Id>#{w.spec}</Id>
        <ChainMark w={w} repo={p.repo} />
        <Level w={w} />
      </CardHead>
      {pending && w.title == null ? <Skeleton data-skeleton="title" className="mt-px mb-[2px] h-[2.8em] w-full" /> : <Title className={held ? "min-h-[2.8em]" : undefined}>{titleOf(w)}</Title>}
      {pending && line && !line.why ? (
        <Skeleton data-skeleton="ticket" className="h-[2.9em] w-full" />
      ) : line ? (
        // the ticket worked on, on two lines: one cut it too short (03/12)
        <p className={cn("flex min-w-0 items-start gap-[8px] text-foreground-lighter", held && "min-h-[2.9em]")} data-state-line="">
          {line.word ? <span className={cn("shrink-0 font-semibold", line.tone === "you" ? "text-term-violet" : "text-term-red")}>{line.word}</span> : null}
          {line.tone === "you" && line.why ? <Mark name="question" /> : null}
          <span className={cn("min-w-0", line.waits ? "truncate" : "line-clamp-2", line.tone === "bad" && "text-term-red")}>{line.waits ? <WaitsLine waits={line.waits} repo={p.repo} /> : withoutPr(line.why, prOf(p, w)?.number)}</span>
        </p>
      ) : null}
      {w.alert ? (
        <p className="flex min-w-0 items-center gap-1 text-term-red">
          <Mark name="alert" />
          <span className="truncate">{w.alert}</span>
        </p>
      ) : null}
      {w.place_wait ? (
        <p className="truncate text-term-yellow" title={K.placeWaitTip}>
          {placeWaitText(w, now)}
        </p>
      ) : null}
      {/* its tickets and its PR at the card's foot, 4 px below what is above, always (03/12): a group's cards share one height, the room left goes above them */}
      <div data-card-foot="" className={cn("mt-auto flex flex-col gap-[4px] pt-[4px]", held && "min-h-[30px]")}>
        {columnOf(w) === "dev" ? <TicketRow of={w} project={p.slug} onOpen={(t) => open({ kind: "ticket", ticket: t, of: w, project: p.slug })} /> : null}
        <PrLine p={prOf(p, w)} w={w} project={p.slug} />
      </div>
    </BoardCard>
  );
}

function QueueCard({ p, s }: { readonly p: Project; readonly s: Issue }) {
  const { open, serverNow } = useLive();
  const several = useSeveral();
  const now = serverNow();
  return (
    <BoardCard id={`${p.slug}:${s.number}`} onOpen={() => open({ kind: "work", spec: s.number, col: "queue", project: p.slug })}>
      <CardHead time={s.created_at ? duration(now - s.created_at) : undefined}>
        {several ? <Pill slug={p.slug} /> : null}
        <Id>#{s.number}</Id>
        <ChainMark w={s} repo={p.repo} />
        <StarButton issue={s} project={p.slug} />
        {s.prioritized ? (
          // a narrow column cuts its word, never the card's time (03/12: nothing cut)
          <span data-priority="" title={K.priority} className="inline-flex min-w-0 items-center gap-1 text-term-yellow">
            <Mark name="priority" />
            <span className="truncate">{K.priority}</span>
          </span>
        ) : null}
      </CardHead>
      <Title>{cleanTitle(s.title)}</Title>
      {s.place_wait ? (
        <p className="truncate text-term-yellow" title={K.placeWaitTip}>
          {placeWaitText(s, now)}
        </p>
      ) : null}
      <div data-card-foot="" className="mt-auto pt-[4px]">
        <TicketRow of={s} project={p.slug} count={false} onOpen={(t) => open({ kind: "ticket", ticket: t, of: s, project: p.slug })} />
      </div>
    </BoardCard>
  );
}

/** A PR without a worker (Light check, or the merge queue). */
function PrCard({ p, pr, inTest }: { readonly p: Project; readonly pr: PullRequest; readonly inTest?: boolean }) {
  const { open, serverNow } = useLive();
  const several = useSeveral();
  return (
    <BoardCard id={`${p.slug}:pr${pr.number}`} inTest={inTest} onOpen={() => open({ kind: "pr", pr, project: p.slug })}>
      <CardHead time={pr.ci_since ? duration(serverNow() - pr.ci_since) : undefined}>
        {several ? <Pill slug={p.slug} /> : null}
        <Id>PR #{pr.number}</Id>
        <span className="truncate whitespace-nowrap">{K.noWorker}</span>
      </CardHead>
      <Title>{pr.title}</Title>
      <div className="mt-auto flex min-w-0 flex-wrap items-center gap-x-[6px] gap-y-[2px] pt-[4px] text-foreground-lighter">
        <CiMarks pr={pr} />
      </div>
    </BoardCard>
  );
}

/** An empty column or group: a dash, as Light check — never « none » (03/12); what is unknown says so. */
const Empty = ({ children = "—" }: { readonly children?: ReactNode }) => <p className="text-[11px] text-foreground-lighter">{children}</p>;
/** A group inside a column (« waiting », « next », « held »): in capitals over a thin line, as a section starts (03/12). */
const Label = ({ children }: { readonly children: ReactNode }) => (
  <p data-group-label="" className="mt-[12px] mb-[6px] flex items-center gap-[8px] text-[11px] font-semibold tracking-[.09em] text-foreground-light uppercase after:h-px after:flex-1 after:bg-border">
    {children}
  </p>
);
const Unread = ({ p, text }: { readonly p: Project; readonly text: string }) => (
  <p data-unread={p.slug} className="flex items-center gap-1.5 text-[11px] text-term-red">
    <Pill slug={p.slug} /> {text}
  </p>
);

/**
 * A column, as on the old page (`.st h3`, `.hint`, `.next`): its name in
 * capitals and its count over a thin line, its sentence under it, then what
 * it says of itself (the next start, the chantiers in flight), then its cards
 * (`KanbanColumn`, `columns.tsx`). Light check and Merge queue share one
 * height of card (the operator, 25/10).
 */
function Column({
  area,
  name,
  count,
  hint,
  sub,
  children,
}: {
  readonly area: string;
  readonly name: string;
  readonly count: number | string;
  readonly hint: string;
  readonly sub?: ReactNode;
  readonly children: ReactNode;
}) {
  return (
    <KanbanColumn
      area={area}
      even={area === "check" || area === "mq" ? "checkmq" : area}
      name={name}
      count={count}
      hint={hint}
      sub={sub}
      head="min-[1280px]:h-[68px]"
      list={area !== "livre" ? "space-y-[7px]" : undefined}
    >
      {children}
    </KanbanColumn>
  );
}

/**
 * The banner (#1824): what needs the operator, one line each, each opening
 * its panel — only when something does (spec tracerworks-dev#147): a calm
 * factory costs no space, the dot by « factory » says it (`Shell.tsx`).
 */
function NeedsBanner({ ps }: { readonly ps: readonly Project[] }) {
  const { open } = useLive();
  const several = useSeveral();
  const lines = bannerOf(ps);
  if (!lines.length) return null;
  return (
    <Admonition type="destructive" data-banner="needs" title={K.needs(lines.length)}>
      <ul className="divide-y divide-border">
        {lines.map((n) => (
          <NeedRow key={`${n.project ?? "machine"}:${n.key}`} n={n} several={several} open={open} />
        ))}
      </ul>
    </Admonition>
  );
}

function NeedRow({ n, several, open }: { readonly n: NeedLine; readonly several: boolean; readonly open: (p: PanelOpen) => void }) {
  const body = (
    <>
      {several && n.project ? <Pill slug={n.project} /> : null}
      <span className="shrink-0 tabular-nums text-foreground">{n.num}</span>
      {n.title ? <span className="min-w-0 flex-1 basis-0 truncate text-foreground-light">{n.title}</span> : null}
      <span className={cn("min-w-0 basis-full sm:ml-auto sm:basis-auto sm:truncate", n.tone === "you" ? "text-term-violet" : "text-term-red", n.key === "mem" && "sm:whitespace-normal")}>
        {n.why}
      </span>
    </>
  );
  const look = "flex w-full min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5 py-1 text-left text-[11.5px] sm:flex-nowrap";
  const target = n.open;
  return (
    <li data-need={n.key}>
      {target ? (
        <button type="button" className={cn(look, "hover:bg-surface-200")} onClick={() => open(target)}>
          {body}
        </button>
      ) : (
        <div className={look}>{body}</div>
      )}
    </li>
  );
}

/** One machine line (spec tracerworks-dev#30), in a grey frame as the gauges' (03/12): each runner once, the jobs waiting added up, the 30 latest runs of every project. */
function MachineLine({ ps, shown = ps }: { readonly ps: readonly Project[]; readonly shown?: readonly Project[] }) {
  const { open, panel, serverNow } = useLive();
  const one = ps.length === 1;
  const runners = runnersOf(ps).filter(({ p }) => p.control.runners !== null);
  const unread = ps.filter((p) => p.control.waiting_jobs === null);
  const jobs = ps.flatMap((p) => (p.control.waiting_jobs ?? []).map((job) => ({ job, project: p.slug })));
  const runs = latestRuns(ps);
  const now = serverNow();
  const runnerButton = ({ p, runner: r }: { p: Project; runner: Runner }) => {
    const off = r.status !== "online";
    const what = off
      ? <span className="text-term-red">{K.offline}</span>
      : !r.busy
        ? K.free
        : r.job
          ? (
            // its spec and its time in minutes, nothing more; the job, its PR and its branch in the panel (03/12)
            <>
              <span className="text-term-blue">{jobForText(jobFor(p, r.job))}</span>
              {r.job.started_at ? <span>{" "}{inMinutes(now - r.job.started_at)}</span> : null}
            </>
          )
          : K.busyUnreadable;
    return (
      <button key={r.name} type="button" data-runner={r.name} onClick={() => open({ kind: "runner", runner: r, project: p.slug })} className="-mx-[5px] flex items-center gap-1.5 rounded-[4px] px-[5px] hover:bg-term-tk hover:text-foreground">
        <span aria-hidden className={cn("size-[7px] rounded-full", runnerLight(!off, r.busy))} />
        <b className="font-medium text-foreground">{r.name}</b> {what}
      </button>
    );
  };
  return (
    <div data-machine="" className="flex flex-wrap items-center min-[1280px]:flex-nowrap min-[1280px]:overflow-hidden min-[1280px]:whitespace-nowrap gap-x-[22px] gap-y-1 rounded-[6px] border px-[12px] py-[9px] text-[11px] text-foreground-lighter">
      {runners.map(runnerButton)}
      {one && unread.length ? (
        <span className="text-term-red">{K.jobsUnknown}</span>
      ) : (
        <>
          {unread.map((p) => (
            <span key={p.slug} className="flex items-center gap-1 text-term-red">
              <Pill slug={p.slug} /> {K.jobsUnknown}
            </span>
          ))}
          {jobs.length ? (
            <button type="button" data-jobs-waiting={jobs.length} className="text-term-yellow hover:underline" onClick={() => open({ kind: "list", jobs })}>
              {K.jobsWait(jobs.length)}
            </button>
          ) : unread.length === ps.length ? null : (
            <span>{K.noJobWaits}</span>
          )}
        </>
      )}
      {runs.length ? (
        <span role="group" aria-label={K.runsTip} className="ml-auto flex items-center gap-[3px]" data-runs={runs.length}>
          {runs.map(({ p, r }) => (
            <RunMark
              key={`${p.slug}:${r.url}`}
              p={p}
              r={r}
              on={panel?.kind === "run" && panel.run.url === r.url && panel.project === p.slug}
              onOpen={() => open({ kind: "run", run: r, project: p.slug })}
            />
          ))}
        </span>
      ) : null}
      {shown.length === 1 && shown[0] ? (
        <span className={runs.length ? undefined : "ml-auto"}>
          <RepoLink repo={shown[0].repo} />
        </span>
      ) : null}
    </div>
  );
}

/**
 * A run of the machine line: wide enough to aim at, lit at once under the
 * mouse with what it is — its spec, its PR, its result — as a gauge's detail,
 * pressed on a click, framed while its panel is open (03/12).
 */
function RunMark({ p, r, on, onOpen }: { readonly p: Project; readonly r: Run; readonly on: boolean; readonly onOpen: () => void }) {
  const { serverNow } = useLive();
  const f = jobFor(p, r);
  const what = `${r.workflow} · ${r.pr ? `PR #${r.pr}` : (r.branch ?? "?")} · ${r.conclusion ?? "?"}`;
  const rows: [string, string][] = [
    [P.dt.result, P.run[r.conclusion ?? ""] ?? r.conclusion ?? "?"],
    [P.dt.for, r.pr ? `PR #${r.pr}` : (r.branch ?? "?")],
    [P.dt.duration, r.duration != null ? duration(r.duration) : "?"],
    [P.dt.finished, ago(r.finished_at, serverNow())],
  ];
  return (
    <HoverCard openDelay={0} closeDelay={0}>
      <HoverCardTrigger asChild>
        <button
          type="button"
          data-run={r.url}
          data-open={on ? "" : undefined}
          aria-pressed={on}
          aria-label={what}
          onClick={onOpen}
          className={cn(
            "h-[14px] w-[8px] rounded-[2px] outline-offset-1 hover:brightness-150 hover:outline hover:outline-1 hover:outline-foreground-light active:scale-90",
            on && "brightness-150 outline outline-1 outline-foreground",
            runLook(r.conclusion),
          )}
        />
      </HoverCardTrigger>
      <HoverCardContent align="end" className="w-80 text-xs" data-run-detail={r.url}>
        <p className="mb-2 text-foreground">
          {f && "spec" in f ? (
            <>
              <span className={BLUE_TEXT}>#{f.spec}</span> {cleanTitle(f.title)}
            </>
          ) : (
            r.title
          )}
        </p>
        <p className="mb-2 text-foreground-lighter">{r.workflow}</p>
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
          {rows.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-foreground-lighter">{k}</dt>
              <dd className="text-foreground-light">{v}</dd>
            </div>
          ))}
        </dl>
      </HoverCardContent>
    </HoverCard>
  );
}

/** What the queue says of its next start (« waits for a session: 2/2 busy »), its column's line; else what the column is. */
function queueHint(ps: readonly Project[]): string {
  const [first] = ps;
  // a refusal in yellow says why nothing starts: the grey line keeps the column's sentence, said once (03/12)
  if (relaunchOf(ps.filter((p) => p.queue !== null))?.refusal) return K.queueHint;
  return first && ps.some((p) => p.queue?.length) ? queueSays(first) || K.queueHint : K.queueHint;
}

/** Under QUEUE, as on the old page: the next start and why it would launch nothing. */
function QueueSub({ ps }: { readonly ps: readonly Project[] }) {
  const readable = ps.filter((p) => p.queue !== null);
  return <NextStart r={relaunchOf(readable)} queue={readable.flatMap((p) => p.queue ?? [])} />;
}

/** QUEUE: the cards as the relauncher would take them. */
function QueueColumn({ ps }: { readonly ps: readonly Project[] }) {
  const read = ps.filter((p) => p.queue !== null);
  const unread = ps.filter((p) => p.queue === null);
  if (ps.length === 1 && unread.length) return <Empty>{K.postUnknown}</Empty>;
  const q = queueMerged(read.map((p) => ({ queue: p.queue, load: p.project_in_flight }))).map(({ at, spec }) => ({ p: read[at] as Project, s: spec }));
  return (
    <>
      {unread.map((p) => (
        <Unread key={p.slug} p={p} text={K.postUnknown} />
      ))}
      {q.map(({ p, s }) => <QueueCard key={`${p.slug}:${s.number}`} p={p} s={s} />)}
      {read.length && !q.length ? <Empty /> : null}
    </>
  );
}

function MqCardOf({ c, inTest }: { readonly c: MqCard; readonly inTest?: boolean }) {
  if (c.kind === "work") return <ChantierCard p={c.p} w={c.w} col="mq" inTest={inTest} />;
  if (c.kind === "pr") return <PrCard p={c.p} pr={c.pr} inTest={inTest} />;
  return <Empty>PR #{c.pull}</Empty>;
}
const mqKey = (c: MqCard) => `${c.p.slug}:${c.kind === "work" ? c.w.spec : c.kind === "pr" ? `pr${c.pr.number}` : `n${c.pull}`}`;

/** MERGE QUEUE: the PR in test on top, « next » in order, the held ones, the last exit. */
function MqColumnView({ ps }: { readonly ps: readonly Project[] }) {
  const several = useSeveral();
  const { serverNow } = useLive();
  const m = mqColumn(ps);
  const held = m.held.length ? (
    <>
      <Label>{K.held}</Label>
      {m.held.map((c) => (
        <MqCardOf key={mqKey(c)} c={c} />
      ))}
    </>
  ) : null;
  const unread = m.unread.map((p) => (ps.length === 1 ? <p key={p.slug} className="text-[11px] text-term-red">{K.mqUnknown}</p> : <Unread key={p.slug} p={p} text={K.mqUnknown} />));
  if (m.unknown)
    return (
      <>
        {unread}
        {held}
      </>
    );
  const out = m.out;
  return (
    <>
      {unread}
      {m.testing.length ? m.testing.map((c) => <MqCardOf key={mqKey(c)} c={c} inTest />) : <Empty />}
      <Label>{K.next}</Label>
      {m.next.length ? m.next.map((c) => <MqCardOf key={mqKey(c)} c={c} />) : <Empty />}
      {held}
      {out ? (
        <p data-last-out="" className="flex items-center gap-1.5 text-[11px] text-term-grey">
          {several ? <Pill slug={out.p.slug} /> : null}
          {K.lastOut(out.exit.pull, K.outcome[out.exit.outcome] ?? out.exit.outcome)}
          {out.exit.left_at ? ` · ${TEXTS.time.ago(duration(serverNow() - out.exit.left_at))}` : ""}
        </p>
      ) : null}
    </>
  );
}

/** A delivery's mark (`kit/Mark.tsx`): in prod a green check, not yet a yellow ring, unknown a dim « ? ». */
const PROD_MARK = { prod: <Mark name="done" />, not_yet: <Mark name="todo" tone="text-term-yellow" />, unknown: <span className="text-foreground-lighter">?</span> } as const;

/** DELIVERED (spec tracerworks-dev#38): each project's latest deployment at the head; not in prod yet, then in prod, then merged. */
function DeliveredColumn({ ps }: { readonly ps: readonly Project[] }) {
  const { open, serverNow } = useLive();
  const several = useSeveral();
  const now = serverNow();
  if (ps.length === 1 && ps[0]?.delivered === null) return <Empty>{K.postUnknown}</Empty>;
  const read = ps.filter((p) => p.delivered !== null);
  const of = new Map<Delivered, Project>(read.flatMap((p) => (p.delivered ?? []).map((d) => [d, p] as const)));
  const rows = deliveredRows([...of.keys()], now);
  const lasts = read.map((p) => [p, deliveredRows(p.delivered ?? [], now).last] as const).filter((x): x is readonly [Project, Delivered] => x[1] != null);
  const row = (d: Delivered) => {
    const p = of.get(d) as Project;
    const name = deliveredName(d);
    const state = prodOf(d);
    const mark = state === "none" ? null : PROD_MARK[state];
    return (
      <button
        key={`${p.slug}:${d.url}`}
        type="button"
        data-delivered={`${p.slug}:${d.number}`}
        onClick={() => open({ kind: "delivered", delivered: d, project: p.slug })}
        className="flex w-full min-w-0 items-center gap-[8px] border-b border-term-rule px-[2px] py-[3px] text-left text-[11.5px] hover:bg-card"
      >
        {mark ? (
          <span data-prod={state} title={K.prod[state]} className="inline-flex w-[1em] shrink-0 justify-center">
            {mark}
          </span>
        ) : null}
        {several ? <Pill slug={p.slug} /> : null}
        <span className="shrink-0 text-foreground-lighter">
          {name.pr ? <span className="mr-[3px] opacity-70">PR</span> : null}
          {name.num}
        </span>
        <span className="min-w-0 flex-1 truncate text-foreground">{name.title}</span>
        <span className="shrink-0 text-[11px] text-term-grey">{when(d.at, now)}</span>
      </button>
    );
  };
  const head = lasts.length ? (
    <div className="mb-[6px] flex flex-wrap gap-x-3 gap-y-1 text-[11px]" data-lasts="">
      {lasts.map(([p, d]) => (
        <button key={p.slug} type="button" data-last={p.slug} title={K.lastDeploy} onClick={() => open({ kind: "delivered", delivered: d, project: p.slug })} className="flex items-center gap-[6px] text-term-green hover:underline">
          {several ? <Pill slug={p.slug} /> : null}
          <Mark name="deploy" />
          {d.install ? `${K.installed} ` : ""}
          {when(d.at, now)}
        </button>
      ))}
    </div>
  ) : null;
  const unread = ps.filter((p) => p.delivered === null).map((p) => <Unread key={p.slug} p={p} text={K.postUnknown} />);
  if (!rows.waiting.length && !rows.shipped.length && !rows.merged.length)
    return (
      <>
        {unread}
        {head}
        <Empty />
      </>
    );
  return (
    <>
      {unread}
      {head}
      {rows.waiting.length ? (
        <p data-group="wait" className="flex mt-[6px] mb-[2px] items-center gap-[6px] text-[11px] text-term-yellow">
          <Mark name="running" />
          {K.notInProd(rows.pending)}
        </p>
      ) : null}
      {rows.waiting.map(row)}
      {rows.shipped.length ? (
        <p data-group="prod" className="flex mt-[6px] mb-[2px] items-center gap-[6px] text-[11px] text-term-green">
          <Mark name="done" />
          {K.inProd}
        </p>
      ) : null}
      {rows.shipped.map(row)}
      {rows.merged.length ? <p data-group="merged" className="mt-[6px] mb-[2px] text-[11px] text-term-grey">{K.merged}</p> : null}
      {rows.merged.map(row)}
      {rows.older ? <p className="mt-[6px] text-[11px] text-term-grey">{K.older(rows.older)}</p> : null}
    </>
  );
}

/**
 * The cards of a column of one height — Light check and Merge queue share
 * theirs (the operator, 25/10) — in one column (a phone), each its own.
 * Measured at each draw (`useFitBoard`, `columns.tsx`).
 */
/**
 * One height per group of cards (03/12: one size, but no big holes):
 * a column's cards up to its first label (« waiting », « next »…) share one,
 * each labelled group its own, never shorter than the first; Light check's
 * first group shares Merge queue's. The keys are `evenKeys`', the heights
 * `groupHeights`'.
 */
function evenCards(el: HTMLElement, columns: number) {
  const groups = new Map<string, HTMLElement[]>();
  for (const col of el.querySelectorAll<HTMLElement>("[data-even]")) {
    const items = [...col.querySelectorAll<HTMLElement>("[data-card], [data-group-label]")];
    const keys = evenKeys(col.dataset.even ?? "", items.map((x) => (x.hasAttribute("data-group-label") ? "label" : "card")));
    items.forEach((x, i) => {
      const key = keys[i];
      if (key) groups.set(key, [...(groups.get(key) ?? []), x]);
    });
  }
  for (const cards of groups.values()) for (const c of cards) c.style.minHeight = "";
  // one column (a phone): each card its own height, no hole under a short one
  if (columns < 2) return;
  const tallest = Object.fromEntries([...groups].map(([key, cards]) => [key, Math.max(0, ...cards.map((c) => c.offsetHeight))]));
  const heights = groupHeights(tallest);
  for (const [key, cards] of groups) for (const c of cards) c.style.minHeight = `${heights[key] ?? 0}px`;
}

export function Board({ ps }: { readonly ps: readonly Project[] }) {
  const { serverNow } = useLive();
  const board = useRef<HTMLDivElement>(null);
  useFitBoard(board, evenCards);
  const several = ps.length > 1;
  const dev = byRank(several, ofEach(ps, (p) => inColumn(p, "dev")));
  const checking = ofEach(ps, (p) => inColumn(p, "check"));
  const { top, waiting } = devSplit(dev);
  const check = byRank(several, [
    ...checking.map(({ p, i, x }) => ({ p, i, x: x as { readonly rank?: number | null }, w: x as Worker | null, pr: null as PullRequest | null })),
    ...ofEach(ps, alonePrs).map(({ p, i, x }) => ({ p, i, x: { rank: null }, w: null as Worker | null, pr: x as PullRequest | null })),
  ]);
  const mqCount = total(ps.map((p) => (p.merge_queue ? (p.merge_queue.testing ? 1 : 0) + p.merge_queue.waiting.length : null)));
  const livreCount = total(ps.map((p) => (p.delivered ? deliveredRows(p.delivered, serverNow()).count : null)));
  return (
    <div
      ref={board}
      data-board=""
      className={BOARD_GRID}
    >
      <Column area="queue" name={K.cols.queue} count={total(ps.map((p) => (p.queue ? p.queue.length : null))) ?? "?"} hint={queueHint(ps)} sub={<QueueSub ps={ps} />}>
        <QueueColumn ps={ps} />
      </Column>
      <Column area="dev" name={K.cols.dev} count={dev.length} hint={K.devColHint} sub={<p data-in-flight="" className="text-[11px] text-foreground-light">{devHint(ps)}</p>}>
        {top.map(({ p, x }) => <ChantierCard key={`${p.slug}:${x.spec}`} p={p} w={x} />)}
        {waiting.length ? <Label>{K.waiting}</Label> : null}
        {waiting.map(({ p, x }) => <ChantierCard key={`${p.slug}:${x.spec}`} p={p} w={x} />)}
        {!dev.length ? <Empty /> : null}
      </Column>
      <Column area="check" name={K.cols.check} count={checking.length} hint={K.checkHint}>
        {check.map(({ p, w, pr }) =>
          pr ? <PrCard key={`${p.slug}:pr${pr.number}`} p={p} pr={pr} /> : w ? <ChantierCard key={`${p.slug}:${w.spec}`} p={p} w={w} /> : null,
        )}
        {!check.length ? <Empty /> : null}
      </Column>
      <Column area="mq" name={K.cols.mq} count={mqCount ?? "?"} hint={several ? K.mqHintEach : K.mqHint}>
        <MqColumnView ps={ps} />
      </Column>
      <Column area="livre" name={K.cols.livre} count={livreCount ?? "?"} hint={K.livreHint}>
        <DeliveredColumn ps={ps} />
      </Column>
    </div>
  );
}

/** « 5/7 in flight » (03/12: the rest is seen on the board). */
export function devHint(ps: readonly Project[]): string {
  const [d] = ps;
  if (!d) return "";
  const n = (v: number | null | undefined) => (v == null ? "?" : String(v));
  return K.devHint(n(d.in_flight), n(d.in_flight_limit));
}

/**
 * Factory, without a page header (the old page; option B of question 8 of
 * #131, taken after the fact): the banner when something needs the
 * operator, the machine's line across the page, the board.
 */
export default function Factory() {
  const { shown, projects, body } = useLive();
  if (!body || !shown.length) return null;
  return (
    <div data-page="factory" className="space-y-[12px] px-[18px] pt-[12px] pb-[18px]">
      {/* the whole machine's, whatever the project shown: a filter never shows nor hides a line (spec #147) */}
      <NeedsBanner ps={projects} />
      <MachineLine ps={projects} shown={shown} />
      <Board ps={shown} />
    </div>
  );
}


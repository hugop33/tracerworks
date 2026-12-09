/**
 * THE SIDE PANEL (#1819, spec tracerworks-dev#130, the verdict's 11): the
 * kit's `Sheet`, on the right, the whole width on a phone. What a card, a
 * line of the banner, a runner, a run or a delivery opens; each reads the
 * figures of the project it was opened in (spec tracerworks-dev#3). A
 * chantier's or a PR's panel follows each snapshot (#859): its column, its
 * CI, read again; a PR gone from the list (merged) stays as last seen.
 */
import { ExternalLink } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Button, cn, Sheet, SheetContent, SheetDescription, SheetHeader, SheetSection, SheetTitle, Skeleton } from "ui";

import { BLUE_TEXT } from "@/kit/blue";
import Mark, { type MarkName } from "@/kit/Mark";
import { COMPUTED_DEADLINE_MS, readJson, reasonOf } from "@/api";
import { cleanTitle, columnOf, isPending, titleOf, heldByLock, jobFor, relaunchOf, levelGap, levelText, levelWhy, prodOf, prOf, queueLine, queuePlace, sectionsFor, stateOf, type Section, whyOf } from "@/factory/kanban";
import { CiWord, Excerpt, NextStart, Pill, Rows, TICKET_MARK, TicketRow } from "@/factory/parts";
import { useLive, useTick } from "@/live/Live";
import { actionsUrl, issueUrl } from "@/live/github";
import { ofProject } from "@/live/projects";
import { ago, duration, int, jobChrono, rankText, tokens, when } from "@/live/time";
import type { Delivered, Issue, Job, Project, PullRequest, Worker } from "@/live/types";
import { TEXTS } from "@/texts";

import type { PanelOpen } from "./open";

const P = TEXTS.panel;
const K = TEXTS.factory;

/** A way out to GitHub: the kit's button, its arrow. */
export function GhButton({ href, children }: { readonly href: string; readonly children: ReactNode }) {
  return (
    <Button asChild variant="default" size="tiny" iconRight={<ExternalLink />}>
      <a href={href} target="_blank" rel="noopener noreferrer">
        {children}
      </a>
    </Button>
  );
}


function Head({ kind, children }: { readonly kind: ReactNode; readonly children: ReactNode }) {
  return (
    <SheetHeader>
      <SheetDescription data-panel-kind="">{kind}</SheetDescription>
      <SheetTitle className="leading-snug">{children}</SheetTitle>
    </SheetHeader>
  );
}

const Body = ({ children }: { readonly children: ReactNode }) => <SheetSection className="space-y-5 overflow-auto text-sm">{children}</SheetSection>;
const Links = ({ children }: { readonly children: ReactNode }) => <div className="flex flex-wrap gap-2 pt-1">{children}</div>;
const Dim = ({ children }: { readonly children: ReactNode }) => <p className="text-foreground-lighter">{children}</p>;
const Code = ({ children }: { readonly children: ReactNode }) => (
  <code className="block w-fit select-all rounded border bg-surface-200 px-2 py-0.5 font-mono text-xs">{children}</code>
);

/** A job's mark (`kit/Mark.tsx`): waiting a dim dashed ring, running yellow, passed green, failed red, else a dim « skipped ». */
const JOB_MARK: Readonly<Record<string, MarkName>> = { waiting: "checking", running: "running", success: "done", failure: "failed" };

/** A PR's jobs, as GitHub lists them (#859): state, name, machine, and a chrono — ticking while running. */
function JobLine({ j }: { readonly j: Job }) {
  const now = useTick(1000);
  const mark = JOB_MARK[j.state] ?? "skipped";
  const chrono = jobChrono(j, now);
  return (
    <a
      href={j.url ?? undefined}
      target="_blank"
      rel="noopener noreferrer"
      data-job={j.name}
      title={`${j.name} — ${K.jobState[j.state] ?? j.state}${j.runner ? ` · ${j.runner}` : ""}`}
      className="flex items-center gap-2 py-0.5 text-xs hover:bg-surface-200"
    >
      <span className="inline-flex w-3 justify-center">
        <Mark name={mark} tone={j.state === "waiting" ? "text-foreground-lighter" : undefined} />
      </span>
      <span className="min-w-0 flex-1 truncate text-foreground-light">{j.name}</span>
      <span className="text-foreground-lighter">{j.machine ? P.machine[j.machine] : "—"}</span>
      <span data-chrono={j.state} className={cn("w-20 text-right", j.state === "running" ? "text-term-yellow" : "text-foreground-lighter")}>{chrono}</span>
    </a>
  );
}

function Labels({ labels }: { readonly labels: readonly string[] | null | undefined }) {
  if (!labels?.length) return null;
  return (
    <div className="flex flex-wrap gap-1">
      {labels.map((l) => (
        <span key={l} className="rounded border px-1.5 text-xs text-foreground-light">
          {l}
        </span>
      ))}
    </div>
  );
}

/** A chantier's panel (#1819): its six sections in one order; its card's column's first, framed in blue. */
function ChantierPanel({ o, p }: { readonly o: Extract<PanelOpen, { kind: "work" }>; readonly p: Project }) {
  const { open, serverNow } = useLive();
  useTick(1000);
  const w: Worker | Issue | undefined = p.workers.find((x) => x.spec === o.spec) ?? (p.queue ?? []).find((s) => s.number === o.spec);
  if (!w)
    return (
      <>
        <Head kind={P.col[o.col]}>#{o.spec}</Head>
        <Body>
          <Links>
            <GhButton href={issueUrl(p.repo, o.spec)}>{P.open.spec}</GhButton>
          </Links>
        </Body>
      </>
    );
  const worker = "spec" in w ? w : null;
  const pending = worker != null && isPending(worker);
  const number = worker ? worker.spec : (w as Issue).number;
  // its column as the fresh snapshot has it: started, in CI, in the queue… (a held card stays under the merge queue; a done one, off the board, where it was opened)
  const col = worker ? (o.col === "mq" && columnOf(worker) !== "dev" ? "mq" : (columnOf(worker) ?? o.col)) : o.col;
  const started = col !== "queue" && worker != null;
  const pr = started && worker ? prOf(p, worker) : undefined;
  const pull = pr ? pr.number : (worker?.pull_request?.number ?? null);
  const q = p.merge_queue;
  const at = queuePlace(q, pull);
  const now = serverNow();
  const c = worker?.current_ticket;
  const S: Record<Section, ReactNode> = {
    work:
      !started || !worker ? (
        <div className="space-y-1">
          <Dim>{P.notStarted}</Dim>
          {col === "queue" ? <NextStart r={relaunchOf([p])} queue={p.queue} /> : null}
        </div>
      ) : (
        <>
          <Rows
            rows={[
              [
                P.dt.state,
                (() => {
                  const s = stateOf(worker);
                  return (
                    <span className="inline-flex items-center gap-1.5">
                      {s.mark ? <Mark name={s.mark} /> : null}
                      {s.text}
                    </span>
                  );
                })(),
              ],
              [
                P.dt.ticket,
                c ? (
                  <>
                    #{c.number} {c.title} <span className="text-foreground-lighter">{c.declared ? P.declared : P.deduced}</span>
                  </>
                ) : isPending(worker) ? (
                  <Skeleton className="h-4 w-40" />
                ) : worker.tickets === null ? (
                  TEXTS.unknown
                ) : (
                  "—"
                ),
              ],
              whyOf(worker) ? [
                P.dt.why,
                <span className="inline-flex items-center gap-1.5 text-term-red">
                  <Mark name="question" />
                  {whyOf(worker)}
                </span>,
              ] : null,
              [P.dt.activity, ago(worker.last_activity, now)],
              [P.dt.tokens, tokens(worker.tokens)],
              [
                P.dt.level,
                <span className={levelGap(worker) ? "text-destructive" : undefined} title={K.level.tip}>
                  {levelText(worker)} {levelWhy(worker) ? <span className="text-foreground-lighter">{levelWhy(worker)}</span> : null}
                </span>,
              ],
              worker.ci_mode ? [P.dt.ciMode, <span title={K.ciMode.tip(worker.ci_mode.label, worker.ci_mode.source)}>{K.ciMode.word(worker.ci_mode.label)} <span className="text-foreground-lighter">({worker.ci_mode.source === "label" ? K.level.label : K.level.byDefault})</span></span>] : null,
              [P.dt.branch, <code className="font-mono text-xs">{worker.branch ?? "—"}</code>],
              [P.dt.since, worker.started_at ? duration(now - worker.started_at) : "?"],
            ]}
          />
          {worker.state === "done" ? (
            <div className="space-y-1">
              <Dim>{P.mergedStop}</Dim>
              <Dim>{P.runOnVps}</Dim>
              <Code>{P.stopCommand(worker.spec)}</Code>
            </div>
          ) : null}
        </>
      ),
    tickets: (
      <div className="space-y-2">
        <TicketRow of={w} project={p.slug} onOpen={(t) => open({ kind: "ticket", ticket: t, of: w, project: p.slug })} />
        <ul className="space-y-0.5">
          {(w.tickets ?? []).map((t) => (
            <li key={t.number}>
              <button type="button" className="flex w-full gap-2 text-left text-xs hover:bg-surface-200" onClick={() => open({ kind: "ticket", ticket: t, of: w, project: p.slug })}>
                <span className="inline-flex w-3 justify-center">
                  <Mark name={TICKET_MARK[t.status]} />
                </span>
                <span className="tabular-nums text-foreground-lighter">#{t.number}</span>
                <span className="min-w-0 truncate text-foreground-light">{t.title}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    ),
    ci: pr ? (
      <div className="space-y-2">
        <Rows
          rows={[
            [
              "PR",
              <button type="button" className={cn("text-left hover:underline", BLUE_TEXT)} onClick={() => open({ kind: "pr", pr, project: p.slug })}>
                #{pr.number} {pr.title}
              </button>,
            ],
            [
              P.dt.ci,
              <>
                <CiWord ci={pr.ci} />
                {pr.ci_since ? P.forSpan(duration(now - pr.ci_since)) : ""}
              </>,
            ],
          ]}
        />
        <div>{(pr.ci_jobs ?? []).map((j) => <JobLine key={`${j.name}:${j.url ?? ""}`} j={j} />)}</div>
        {(p.machine_reruns ?? [])
          .filter((r) => r.pull === pr.number)
          .map((r) => (
            <Dim key={r.text}>{r.text}</Dim>
          ))}
        <Links>
          <GhButton href={pr.url}>{P.open.pr}</GhButton>
          {pr.ci_url ? <GhButton href={pr.ci_url}>{P.open.ci}</GhButton> : null}
        </Links>
      </div>
    ) : pull && worker?.pull_request ? (
      <Rows
        rows={[
          ["PR", `#${pull}`],
          [P.dt.ci, <CiWord ci={worker.pull_request.ci} />],
        ]}
      />
    ) : (
      <Dim>{P.noPr}</Dim>
    ),
    mq:
      q == null ? (
        <p className="text-destructive">{K.mqUnknown}</p>
      ) : worker && heldByLock(worker) && at === null && worker.chain?.held_for != null ? (
        <p>{P.mq.held(worker.chain.held_for)}</p>
      ) : (
        <div className="space-y-2">
          <p>
            {queueLine(q, pull)}
            {at === "test" && q.testing?.started_at ? P.forSpan(duration(now - q.testing.started_at)) : ""}
          </p>
          {at === "test" && q.testing?.run_url ? (
            <Links>
              <GhButton href={q.testing.run_url}>{P.open.run}</GhButton>
            </Links>
          ) : null}
        </div>
      ),
    story: worker?.history?.length ? (
      <div className="space-y-1">
        {worker.history.map((h) => (
          <Dim key={h}>{h}</Dim>
        ))}
        <Code>{P.historyCommand(worker.spec)}</Code>
      </div>
    ) : (
      <Dim>{P.noStory}</Dim>
    ),
    spec: (
      <div className="space-y-2">
        <Labels labels={w.labels} />
        {pending && w.excerpt == null ? <Skeleton className="h-16 w-full" /> : <Excerpt text={w.excerpt} />}
        <Links>
          <GhButton href={issueUrl(p.repo, number)}>{P.open.spec}</GhButton>
        </Links>
      </div>
    ),
  };
  const [focus, ...rest] = sectionsFor(col, at === "test");
  const section = (k: Section, top: boolean) => (
    <section key={k} data-section={k} data-focus={top ? "" : undefined} className={cn("space-y-2", top && "rounded-lg border border-[#3b62ce] p-4")}>
      <h3 className={cn("text-[11px] uppercase tracking-wide", top ? BLUE_TEXT : "text-foreground-lighter")}>
        {P.sec[k]}
        {top && P.sec[k] !== P.col[col] ? ` · ${P.col[col]}` : ""}
      </h3>
      {S[k]}
    </section>
  );
  return (
    <>
      <Head kind={`${P.col[col]}${worker?.rank == null ? "" : ` · ${rankText(worker.rank)}`}`}>
        #{number} {pending && w.title == null ? <Skeleton className="inline-block h-4 w-40 align-middle" /> : titleOf(w)}
      </Head>
      <Body>
        {focus ? section(focus, true) : null}
        {rest.map((k) => section(k, false))}
      </Body>
    </>
  );
}

/** A PR's panel: its CI, its jobs waiting, the runners on it, its auto-merge, its branch, its spec. */
function PrPanel({ pr, p }: { readonly pr: PullRequest; readonly p: Project }) {
  const { serverNow } = useLive();
  const c = p.control;
  const waiting = (c.waiting_jobs ?? []).filter((j) => j.pr === pr.number).map((j) => j.job).join(", ") || "—";
  const on = (c.runners ?? []).filter((r) => r.job && r.job.pr === pr.number).map((r) => `${r.name} (${r.job?.name ?? ""})`).join(", ") || "—";
  return (
    <>
      <Head kind={P.pullRequest}>
        #{pr.number} {pr.title}
      </Head>
      <Body>
        <Rows
          rows={[
            [
              P.dt.ci,
              <>
                <CiWord ci={pr.ci} />
                {pr.ci_since ? P.forSpan(duration(serverNow() - pr.ci_since)) : ""}
              </>,
            ],
            [P.dt.waiting, waiting],
            [P.dt.runners, on],
            [P.dt.autoMerge, P.autoMerge(Boolean(pr.auto_merge))],
            [P.dt.branch, <code className="font-mono text-xs">{pr.branch ?? "—"}</code>],
            [P.dt.spec, pr.spec ? `#${pr.spec}` : P.noSpec],
          ]}
        />
        {pr.ci_jobs === undefined || (pr.ci_jobs && !pr.ci_jobs.length) ? null : (
          <section className="space-y-1">
            <h3 className="text-[11px] uppercase tracking-wide text-foreground-lighter">{P.jobsSec}</h3>
            {pr.ci_jobs === null ? <Dim>{P.jobsUnknown}</Dim> : pr.ci_jobs.map((j) => <JobLine key={`${j.name}:${j.url ?? ""}`} j={j} />)}
          </section>
        )}
        <Links>
          <GhButton href={pr.url}>{P.open.pr}</GhButton>
          {pr.ci_url ? <GhButton href={pr.ci_url}>{P.open.ci}</GhButton> : null}
        </Links>
      </Body>
    </>
  );
}

type DeliveryRead = { readonly data?: DeliveryJson; readonly failed?: string } | null;
type DeliveryJson = {
  readonly error?: string | null;
  readonly pull?: {
    readonly number: number;
    readonly tokens?: { input: number; cache_write: number; cache_read: number; output: number; total: number } | null;
    readonly times: { published?: number | null; opened?: number | null; merged?: number | null; prod?: number | null; prod_state?: string | null };
    readonly ci: {
      runs?: number | null;
      first_green?: boolean | null;
      minutes?: { github: number; vps: number } | null;
      failed_tests?: readonly string[] | null;
      last_run_url?: string | null;
    };
    readonly size: { changed_files?: number | null; additions?: number | null; deletions?: number | null; closed_issues?: number | null };
    readonly spec?: { number: number } | null;
  } | null;
};

const KIND_LOOK = ["bg-[#3b62ce]", "bg-warning", "bg-foreground-muted", "bg-brand"] as const;

/** A delivered PR's figures (#860), read from the history base when its panel opens: unknown is « unknown », never a zero. */
function DeliveryFigures({ d, p }: { readonly d: Delivered; readonly p: Project }) {
  const [read, setRead] = useState<DeliveryRead>(null);
  useEffect(() => {
    let live = true;
    setRead(null);
    readJson<DeliveryJson>(ofProject(`delivered.json?pr=${d.number}`, p.slug), COMPUTED_DEADLINE_MS).then(
      (data) => live && setRead({ data }),
      (err: unknown) => live && setRead({ failed: reasonOf(err) }),
    );
    return () => {
      live = false;
    };
  }, [d.number, p.slug]);
  const links = <GhButton href={d.url}>{P.open.pr}</GhButton>;
  if (!read) return <Dim>{TEXTS.loading}</Dim>;
  const failed = read.failed ?? read.data?.error;
  if (failed) return <p className="text-destructive">{P.statsUnreadable(failed)}</p>;
  const pull = read.data?.pull;
  if (!pull)
    return (
      <>
        <Dim>{P.notRecorded}</Dim>
        <Links>{links}</Links>
      </>
    );
  const unknown = <span className="text-foreground-lighter">{TEXTS.unknown}</span>;
  const lapse = (a: number | null | undefined, b: number | null | undefined) => (a == null || b == null ? unknown : duration(b - a));
  const t = pull.tokens;
  const kinds = t ? [t.input, t.cache_write, t.cache_read, t.output] : [];
  const sum = kinds.reduce((a, v) => a + v, 0) || 1;
  const w = pull.times;
  const c = pull.ci;
  const z = pull.size;
  const known = (v: number | null | undefined) => (v == null ? unknown : String(v));
  const sec = (title: string, body: ReactNode) => (
    <section className="space-y-2">
      <h3 className="text-[11px] uppercase tracking-wide text-foreground-lighter">{title}</h3>
      {body}
    </section>
  );
  return (
    <>
      {sec(
        P.statsTokens,
        <>
          {t ? (
            <div data-token-bar="" className="flex h-1.5 overflow-hidden rounded-full">
              {kinds.map((v, i) => (
                <span key={P.kinds[i]} className={KIND_LOOK[i]} style={{ width: `${((v / sum) * 100).toFixed(2)}%` }} />
              ))}
            </div>
          ) : null}
          <Rows rows={t ? [...kinds.map((v, i) => [P.kinds[i] ?? "", tokens(v)] as const), [P.dt.total, tokens(t.total)]] : [[P.dt.total, unknown]]} />
        </>,
      )}
      {sec(
        P.statsTimes,
        <Rows
          rows={[
            [P.dt.specToPr, lapse(w.published, w.opened)],
            [P.dt.prToMerge, lapse(w.opened, w.merged)],
            [
              P.dt.mergeToProd,
              w.prod != null && w.merged != null ? (
                duration(w.prod - w.merged)
              ) : w.prod_state === "unknown" ? (
                unknown
              ) : (
                <span className="text-foreground-lighter">{w.prod_state === "none" ? K.prod.none : P.notInProd}</span>
              ),
            ],
            [P.dt.specToProd, lapse(w.published, w.prod)],
          ]}
        />,
      )}
      {sec(
        P.statsCi,
        <Rows
          rows={[
            [
              P.dt.runs,
              <>
                {known(c.runs)}
                {c.first_green == null ? null : c.first_green ? (
                  <span className="text-term-green">
                    {" "}
                    · <Mark name="done" /> {P.greenAtOnce}
                  </span>
                ) : (
                  <span className="text-term-yellow">
                    {" "}
                    · <Mark name="failed" tone="text-term-yellow" /> {P.notGreenAtOnce}
                  </span>
                )}
              </>,
            ],
            [P.dt.ciMinutes, c.minutes ? `${P.machine.github} ${P.minutes(c.minutes.github.toFixed(1))} · ${P.machine.vps} ${P.minutes(c.minutes.vps.toFixed(1))}` : unknown],
            [
              P.dt.failedTests,
              c.failed_tests == null || c.runs == null
                ? unknown
                : c.failed_tests.length
                  ? c.failed_tests.map((x) => {
                      const [file, name] = x.split("::");
                      return (
                        <div key={x}>
                          {name ?? file} {name ? <span className="text-foreground-lighter">{file?.split("/").pop()}</span> : null}
                        </div>
                      );
                    })
                  : TEXTS.none,
            ],
          ]}
        />,
      )}
      {sec(
        P.statsSize,
        <Rows
          rows={[
            [P.dt.files, known(z.changed_files)],
            [
              P.dt.lines,
              z.additions == null || z.deletions == null ? (
                unknown
              ) : (
                <>
                  <span className="text-brand">+{int(z.additions)}</span> <span className="text-destructive">−{int(z.deletions)}</span>
                </>
              ),
            ],
            [P.dt.closedIssues, known(z.closed_issues)],
          ]}
        />,
      )}
      <Links>
        {links}
        {pull.spec ? <GhButton href={issueUrl(p.repo, pull.spec.number)}>{P.open.spec}</GhButton> : null}
        {c.last_run_url ? <GhButton href={c.last_run_url}>{P.open.ci}</GhButton> : null}
      </Links>
    </>
  );
}

const PROD: Readonly<Record<string, ReactNode>> = { prod: <Mark name="done" />, not_yet: <Mark name="todo" tone="text-term-yellow" />, unknown: "?", none: null };

function PanelBody({ o }: { readonly o: PanelOpen }) {
  const live = useLive();
  const { open, serverNow, projects } = live;
  const now = serverNow();
  const p = o.kind === "list" ? projects[0] : (projects.find((x) => x.slug === o.project) ?? projects[0]);
  // a PR's panel follows the snapshot; gone from the list (merged), it stays as last seen
  const seen = useRef<PullRequest | null>(null);
  if (!p) return null;
  switch (o.kind) {
    case "work":
      return <ChantierPanel o={o} p={p} />;
    case "pr": {
      const last = seen.current?.number === o.pr.number ? seen.current : o.pr;
      const fresh = (p.control.pull_requests ?? []).find((x) => x.number === o.pr.number) ?? last;
      seen.current = fresh;
      return <PrPanel pr={fresh} p={p} />;
    }
    case "spec": {
      const w = o.issue;
      return (
        <>
          <Head kind={P.spec(o.where)}>
            #{w.number} {w.title ?? K.titleUnknown}
          </Head>
          <Body>
            <Labels labels={w.labels} />
            <section className="space-y-2">
              <h3 className="text-[11px] uppercase tracking-wide text-foreground-lighter">{P.specStart}</h3>
              <Excerpt text={w.excerpt} />
            </section>
            <section className="space-y-2">
              <h3 className="text-[11px] uppercase tracking-wide text-foreground-lighter">{P.ticketsSec}</h3>
              <TicketRow of={w} project={p.slug} onOpen={(t) => open({ kind: "ticket", ticket: t, of: w, project: p.slug })} />
            </section>
            <Links>
              <GhButton href={issueUrl(p.repo, w.number)}>{P.open.spec}</GhButton>
            </Links>
          </Body>
        </>
      );
    }
    case "ticket": {
      const { ticket: t, of } = o;
      const c = "current_ticket" in of ? of.current_ticket : null;
      const spec = "spec" in of ? of.spec : of.number;
      const state = t.status === "current" ? (c?.declared ? P.currentDeclared : P.currentDeduced) : K.ticket[t.status];
      return (
        <>
          <Head kind={P.ticketKind}>
            #{t.number} {t.title}
          </Head>
          <Body>
            <Rows
              rows={[
                [
                  P.dt.state,
                  <span className="inline-flex items-center gap-1.5">
                    <Mark name={TICKET_MARK[t.status]} />
                    {state}
                  </span>,
                ],
                [
                  P.dt.spec,
                  <button
                    type="button"
                    className={cn("text-left hover:underline", BLUE_TEXT)}
                    onClick={() => open({ kind: "spec", issue: "spec" in of ? { ...of, number: of.spec } : of, where: "spec" in of ? P.where.atelier : P.where.queue, project: p.slug })}
                  >
                    #{spec} {of.title ?? ""}
                  </button>,
                ],
              ]}
            />
            <section className="space-y-2">
              <h3 className="text-[11px] uppercase tracking-wide text-foreground-lighter">{P.ticketStart}</h3>
              <Excerpt text={t.excerpt} />
            </section>
            <Links>
              <GhButton href={issueUrl(p.repo, t.number)}>{P.open.ticket}</GhButton>
            </Links>
          </Body>
        </>
      );
    }
    case "job": {
      const j = o.job;
      return (
        <>
          <Head kind={P.jobKind}>{j.job}</Head>
          <Body>
            <Rows
              rows={[
                [P.dt.for, j.pr ? `PR #${j.pr}` : (j.branch ?? "?")],
                [P.dt.waiting, j.since ? duration(now - j.since) : "?"],
              ]}
            />
            <Links>
              <GhButton href={j.url}>{P.open.job}</GhButton>
            </Links>
          </Body>
        </>
      );
    }
    case "runner": {
      const r = o.runner;
      const j = r.job;
      const f = j ? jobFor(p, j) : null;
      return (
        <>
          <Head kind={P.runnerKind}>{r.name}</Head>
          <Body>
            <Rows
              rows={[
                [P.dt.state, `${r.status} · ${r.busy ? K.busy : K.free}`],
                f && "spec" in f ? [P.dt.spec, `#${f.spec}${f.title ? ` ${cleanTitle(f.title)}` : ""}`] : null,
                j ? [P.dt.job, j.name] : null,
                j ? [P.dt.for, j.pr ? `PR #${j.pr}` : (j.branch ?? "?")] : null,
                j ? [P.dt.since, j.started_at ? duration(now - j.started_at) : "?"] : null,
              ]}
            />
            <Links>{j?.url ? <GhButton href={j.url}>{P.open.job}</GhButton> : <GhButton href={actionsUrl(p.repo)}>{P.open.actions}</GhButton>}</Links>
          </Body>
        </>
      );
    }
    case "run": {
      const r = o.run;
      const mark: MarkName = r.conclusion === "success" ? "done" : r.conclusion === "failure" ? "failed" : "skipped";
      return (
        <>
          <Head kind={P.runKind(r.workflow)}>
            <Mark name={mark} /> {r.title}
          </Head>
          <Body>
            <Rows
              rows={[
                [P.dt.result, P.run[r.conclusion ?? ""] ?? r.conclusion ?? "?"],
                [P.dt.for, r.pr ? `PR #${r.pr}` : (r.branch ?? "?")],
                [P.dt.duration, r.duration != null ? duration(r.duration) : "?"],
                [P.dt.finished, ago(r.finished_at, now)],
                [P.dt.runners, r.runners ? r.runners.join(", ") || "—" : TEXTS.unknown],
              ]}
            />
            <Links>
              <GhButton href={r.url}>{P.open.run}</GhButton>
            </Links>
          </Body>
        </>
      );
    }
    case "delivered": {
      const d = o.delivered;
      const pr = d.kind === "pr";
      return (
        <>
          <Head kind={P.deliveredKind(when(d.at, now))}>
            {pr ? (
              <>
                {PROD[prodOf(d)]} PR #{d.number}
              </>
            ) : (
              <>
                <Mark name="deploy" /> prod
              </>
            )}{" "}
            {d.title}
          </Head>
          <Body>
            {pr ? (
              <DeliveryFigures d={d} p={p} />
            ) : (
              <Links>
                <GhButton href={d.url}>{P.open.deploy}</GhButton>
              </Links>
            )}
          </Body>
        </>
      );
    }
    case "list":
      return (
        <>
          <Head kind={P.fullList}>
            {P.jobsWaiting} · {o.jobs.length}
          </Head>
          <Body>
            <ul className="space-y-0.5">
              {o.jobs.map(({ job, project }) => (
                <li key={`${project}:${job.url}`}>
                  <button type="button" onClick={() => open({ kind: "job", job, project })} className="flex w-full items-center gap-2 text-left text-xs hover:bg-surface-200">
                    <Mark name="checking" tone="text-foreground-lighter" />
                    {projects.length > 1 ? <Pill slug={project} /> : null}
                    <span className="w-16 shrink-0 tabular-nums">{job.pr ? `PR #${job.pr}` : (job.branch ?? "?")}</span>
                    <span className="min-w-0 flex-1 truncate">{job.job}</span>
                    <span className="tabular-nums text-foreground-lighter">{job.since ? duration(now - job.since) : ""}</span>
                  </button>
                </li>
              ))}
            </ul>
          </Body>
        </>
      );
  }
}

export default function Panel() {
  const { panel, open } = useLive();
  return (
    <Sheet open={panel !== null} onOpenChange={(on) => !on && open(null)}>
      <SheetContent
        size="lg"
        className="flex flex-col gap-0"
        data-panel={panel?.kind ?? ""}
        // the panel itself takes the focus, not its first ticket: no tooltip over what it opens on
        onOpenAutoFocus={(e) => {
          e.preventDefault();
          (e.currentTarget as HTMLElement | null)?.focus();
        }}
      >
        {panel !== null ? <PanelBody o={panel} /> : null}
      </SheetContent>
    </Sheet>
  );
}



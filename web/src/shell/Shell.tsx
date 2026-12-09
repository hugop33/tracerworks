/**
 * THE TOP OF EVERY SCREEN (spec tracerworks-dev#130, the verdict's 3): the
 * brand, the four tabs, the live line and the project filter on its first
 * line; the machine's gauges on its second, always in view; a paused queue
 * said under it, on every screen. Then the screen, and the one side panel
 * every screen opens. Nothing to click to refresh (spec tracerworks-dev#45).
 */
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { cn, HoverCard, HoverCardContent, HoverCardTrigger, Progress, ToggleGroup, ToggleGroupItem, TooltipProvider } from "ui";
import { Admonition } from "ui-patterns/Admonition";

import { factoryDot, FACTORY_STATUS_LOOK } from "@/factory/look";
import { Pill } from "@/factory/parts";
import { bannerOf } from "@/factory/kanban";
import Mark from "@/kit/Mark";
import { TOOLTIP_DELAY_MS } from "@/kit/templates/Page";
import { useLive, useTick } from "@/live/Live";
import { hueOf, shortOf } from "@/live/projects";
import { ageLate, ageText, snapshotAge } from "@/live/time";
import Panel from "@/panel/Panel";
import { TEXTS } from "@/texts";

import { detailTip, type Gauge, gauges as gaugesOf } from "./gauges";

/** The tabs, each the app's own route. */
export const TABS: readonly { readonly to: string; readonly label: string }[] = [
  { to: "/factory", label: TEXTS.tabs.factory },
  { to: "/measures", label: TEXTS.tabs.measures },
  { to: "/github", label: TEXTS.tabs.github },
  { to: "/settings", label: TEXTS.tabs.settings },
];

const TONE_BAR = {
  ok: "[&>div]:bg-brand",
  warn: "[&>div]:bg-warning",
  bad: "[&>div]:bg-destructive",
  unknown: "[&>div]:bg-transparent",
} as const;

/**
 * A gauge: its name and its bar (the operator, 30/09); on a phone its short
 * value under it. Its detail opens on hover and on the keyboard's focus
 * (the kit's `HoverCard`), and on a touch, closing by itself 4 s later
 * (#848) — a touch the `HoverCard` alone ignores.
 */
function GaugeItem({ g, open, onOpen }: { readonly g: Gauge; readonly open: boolean; readonly onOpen: (key: string | null, touch?: boolean) => void }) {
  return (
    <HoverCard open={open} onOpenChange={(on) => onOpen(on ? g.key : null)} openDelay={100} closeDelay={50}>
      <HoverCardTrigger asChild>
        <button
          type="button"
          data-gauge={g.key}
          aria-label={`${g.label}: ${g.text}`}
          onPointerDown={(e) => e.pointerType === "touch" && onOpen(g.key, true)}
          className="flex min-w-0 flex-col gap-1 text-left sm:w-[132px]"
        >
          <span className="flex items-baseline justify-between gap-2 text-[11.5px]">
            <span className="truncate whitespace-nowrap text-foreground-lighter">{g.label}</span>
            <span className="hidden tabular-nums text-foreground-light sm:inline">{g.pct == null ? "?" : `${Math.round(g.pct)}%`}</span>
          </span>
          <Progress value={Math.min(100, g.pct ?? 0)} className={TONE_BAR[g.tone]} aria-hidden />
          <span className="truncate text-[11px] tabular-nums text-foreground-light sm:hidden">{g.text}</span>
        </button>
      </HoverCardTrigger>
      <HoverCardContent align="start" className="w-80 text-xs" data-gauge-detail={g.key}>
        <p className="mb-2 text-sm text-foreground">{g.label}</p>
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
          {g.rows.map(([k, v]) => (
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

function Gauges() {
  const { projects } = useLive();
  const now = useTick(1000);
  const [open, setOpen] = useState<string | null>(null);
  const tip = useRef(
    detailTip<ReturnType<typeof setTimeout>>({
      show: (key) => setOpen(key),
      hide: () => setOpen(null),
      later: (f, ms) => setTimeout(f, ms),
      cancel: (id) => clearTimeout(id),
    }),
  ).current;
  const v = projects[0]?.vps;
  if (!v) return null;
  const items = gaugesOf(v, v.read_at ?? projects[0]?.generated_at, projects.flatMap((p) => p.workers), now);
  const onOpen = (key: string | null, touch = false) => (key == null ? tip.leave() : tip.enter(key, touch));
  return (
    <div data-gauges="" className="grid grid-cols-3 gap-x-4 gap-y-2 sm:flex sm:flex-wrap sm:gap-x-5">
      {items.map((g) => (
        <GaugeItem key={g.key} g={g} open={open === g.key} onOpen={onOpen} />
      ))}
    </div>
  );
}

/**
 * A case of the top (03/12, #158): a tab and an item of the project
 * filter are one size — the tab's, the smallest — and the one chosen is
 * filled alike. Its type said here, so the kit's toggle (`text-sm`,
 * `font-medium`, `h-[34px]`) takes the tab's.
 */
const CASE = "h-auto rounded-[5px] border px-[10px] py-[3px] text-[12.5px] leading-normal font-normal";
/** The open tab's fill. */
const CASE_ON = "border-strong bg-term-tk text-foreground";
/**
 * The filter's item: the case, the open tab's fill when chosen (Radix says
 * it twice: `data-state`, `aria-checked`), the kit's own fill undone. Each
 * class written whole: Tailwind finds only those (`Factory.test.tsx`).
 */
const FILTER_CASE = cn(
  CASE,
  "border-transparent bg-transparent text-foreground-lighter hover:bg-transparent hover:text-foreground",
  "data-[state=on]:border-strong data-[state=on]:bg-term-tk data-[state=on]:text-foreground",
  "aria-checked:border-strong aria-checked:bg-term-tk aria-checked:text-foreground",
);

function ProjectFilter() {
  const { projects, filter, setFilter } = useLive();
  if (projects.length < 2) return null;
  const on = projects.some((p) => p.slug === filter) ? filter : "all";
  return (
    <ToggleGroup type="single" value={on} onValueChange={(v: string) => v && setFilter(v === "all" ? "" : v)} aria-label={TEXTS.live.projectsTip}>
      <ToggleGroupItem value="all" data-only="" className={FILTER_CASE}>
        {TEXTS.live.allProjects}
      </ToggleGroupItem>
      {projects.map((p) => (
        <ToggleGroupItem key={p.slug} value={p.slug} data-only={p.slug} className={cn(FILTER_CASE, "gap-1.5")}>
          <span aria-hidden className="size-2 rounded-full" style={{ background: hueOf(projects, p.slug) ?? undefined }} />
          {/* its trigram, its slug in its title (spec tracerworks-dev#157) */}
          <span title={p.slug}>{shortOf(projects, p.slug)}</span>
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  );
}

/**
 * The live line: GitHub's age on the server's clock, « < 1 min », then
 * minutes, red past three cycles (a frozen snapshot); « data from … ago »
 * while the one kept in this browser is shown; what failed, said.
 */
export function LiveLine() {
  const live = useLive();
  const now = useTick(1000);
  const L = TEXTS.live;
  const raw = live.raw;
  if (!raw || live.projects.length === 0) {
    const said = live.failed ? L.snapshotUnreadable(live.failed) : live.building ? L.firstBuilding : TEXTS.loading;
    return (
      <span data-live="" className={`inline-flex items-center gap-1 text-[11px] ${live.failed ? "text-term-red" : "text-foreground-lighter"}`}>
        {live.failed ? <Mark name="failed" /> : null}
        {said}
      </span>
    );
  }
  const age = snapshotAge(raw, now);
  const late = ageLate(age);
  const alerts = [
    live.failed ? L.refreshFailed(live.failed) : null,
    !live.remembered && raw.build_error ? L.rebuildFailed(raw.build_error) : null,
    live.shown.some((p) => p.github && p.github.issues !== "ok") ? L.githubUnreadable : null,
    live.localFailed ? L.localFailed(live.localFailed) : null,
  ].filter((a): a is string => a != null);
  return (
    <span data-live="" className="flex flex-wrap items-center gap-x-1.5 text-[11px] text-foreground-lighter">
      <span aria-hidden className={`size-[6px] rounded-full ${live.remembered ? "bg-term-yellow" : late ? "bg-term-red" : "bg-term-green"}`} />
      <span>
        {live.remembered ? L.remembered : L.live} <span className={late ? "text-term-red" : undefined}>{ageText(age)}</span> {L.agoSuffix}
      </span>
      {alerts.map((a) => (
        <span key={a} className="inline-flex items-center gap-1 text-term-red">
          · <Mark name="failed" /> {a}
        </span>
      ))}
    </span>
  );
}

function Tabs() {
  const { pathname } = useLocation();
  return (
    // four tabs read as four, not as six words (03/12): each in its case, the open one filled, as the project filter
    <nav className="flex flex-wrap gap-x-[4px] gap-y-1 whitespace-nowrap text-foreground-lighter">
      {TABS.map((t) => {
        const on = pathname === t.to || pathname.startsWith(`${t.to}/`);
        const look = cn(CASE, on ? CASE_ON : "border-transparent hover:text-foreground");
        return (
          <Link key={t.to} to={t.to} aria-current={on ? "page" : undefined} className={look}>
            {t.label}
          </Link>
        );
      })}
    </nav>
  );
}

/** A paused queue is said at the top of every screen, with the way to the settings. */
function Paused() {
  const { projects, body } = useLive();
  const paused = body?.machine?.queue_paused ?? projects.some((p) => p.queue_paused);
  if (!paused) return null;
  return (
    <div className="px-4 pt-3">
      <Admonition type="warning" data-paused="" title={TEXTS.live.paused}>
        <Link to="/settings" className="underline">
          {TEXTS.live.pausedLink}
        </Link>
      </Admonition>
    </div>
  );
}

/**
 * The dot by « factory » (spec tracerworks-dev#147): green when nothing needs
 * the operator, red when something does — on every screen, for the projects
 * shown; the banner of Factory lists what.
 */
function FactoryDot() {
  // the whole machine's, as the banner: a filter never changes it (spec #147)
  const { projects, body } = useLive();
  // a part without its board (no workers yet: the first build) says nothing rather than break the header
  const parts = projects.filter((p) => Array.isArray(p.workers));
  if (!body || !parts.length) return null;
  const needs = bannerOf(parts);
  const dot = factoryDot(needs);
  const S = TEXTS.factory.status;
  const word = dot === "calm" ? S.calm : S.needs(needs.length);
  // a word in a box that changes colour, its detail on hover (03/12) — what needs the operator, each on its line
  return (
    <HoverCard openDelay={100} closeDelay={50}>
      <HoverCardTrigger asChild>
        <span
          data-factory-dot={dot}
          data-factory-status={dot}
          role="status"
          tabIndex={0}
          aria-label={word}
          className={`-ml-[8px] inline-flex h-[20px] cursor-default items-center rounded-[4px] border px-[7px] text-[11px] font-semibold leading-none ${FACTORY_STATUS_LOOK[dot]}`}
        >
          {word}
        </span>
      </HoverCardTrigger>
      <HoverCardContent align="start" className="w-96 text-xs" data-factory-status-detail="">
        {dot === "calm" ? (
          <p className="text-foreground-light">{S.calmWhy}</p>
        ) : (
          <ul className="space-y-1.5">
            {needs.map((n) => (
              <li key={n.key} className="flex gap-2">
                {n.project && projects.length > 1 ? <Pill slug={n.project} /> : n.project ? <span className="shrink-0 text-foreground-lighter">{n.project}</span> : null}
                <span className="shrink-0 font-bold text-term-blue">{n.num}</span>
                <span className="min-w-0 flex-1">
                  <span className="text-foreground">{n.title}</span> <span className={n.tone === "bad" ? "text-term-red" : "text-term-violet"}>— {n.why}</span>
                </span>
              </li>
            ))}
          </ul>
        )}
      </HoverCardContent>
    </HoverCard>
  );
}

function Header() {
  return (
    <header className="border-b">
      <div className="flex min-h-11 flex-wrap items-center gap-x-6 gap-y-2 px-[18px] py-2 text-[12.5px]">
        <span data-brand="" className="flex shrink-0 items-center gap-1.5 text-[14px] font-bold text-foreground">
          <Mark name="brand" className="size-4" />
          {TEXTS.brand}
        </span>
        <Tabs />
        {/* the status, right of the tabs (03/12) */}
        <FactoryDot />
        <div className="ml-auto flex flex-wrap items-center gap-x-4 gap-y-2">
          <LiveLine />
          <ProjectFilter />
        </div>
      </div>
      {/* the gauges in a frame, as the old page (`.frame`, 03/12): a thin blue border, no ground (03/12) */}
      <div className="px-[18px] pt-[4px] pb-[12px]">
        <div data-gauges-frame="" className="rounded-[6px] border border-term-blue px-[12px] py-[10px]">
          <Gauges />
        </div>
      </div>
    </header>
  );
}

/** The atelier: its top, the screen, the side panel. */
export default function Shell({ children }: { readonly children: ReactNode }) {
  // the address of before (`#settings`, `#factory`…) is mended in `main.tsx`; here, the panel closes with Escape
  const { open } = useLive();
  useEffect(() => {
    const escape = (e: KeyboardEvent) => e.key === "Escape" && open(null);
    addEventListener("keydown", escape);
    return () => removeEventListener("keydown", escape);
  }, [open]);
  return (
    <TooltipProvider delayDuration={TOOLTIP_DELAY_MS}>
      {/* clear of the iPhone's status bar and home indicator (`viewport-fit=cover`, `index.html`) */}
      <div className="min-h-screen bg-background pt-[env(safe-area-inset-top)] pr-[env(safe-area-inset-right)] pb-[env(safe-area-inset-bottom)] pl-[env(safe-area-inset-left)] text-foreground">
        <Header />
        <Paused />
        {children}
        <Panel />
      </div>
    </TooltipProvider>
  );
}

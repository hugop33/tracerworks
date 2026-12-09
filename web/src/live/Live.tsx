/**
 * THE ATELIER'S STATE, SHARED BY ITS SCREENS (spec tracerworks-dev#130): the
 * snapshot as the stream keeps it (`source.ts`), the local reading and the
 * gauges laid over it (`overlay.ts`), the projects shown — the filter kept
 * in THIS browser —, the side panel, the stars clicked.
 */
import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";

import { routeOf } from "@/api";
import type { PanelOpen } from "@/panel/open";

import { laid } from "./overlay";
import { projectsOf, shownProjects } from "./projects";
import { browserWorld, LiveSource, type LiveState } from "./source";
import { settleStars, starClick, type PendingStars } from "./stars";
import { nowS, snapshotAge } from "./time";
import type { Project, SnapshotBody } from "./types";

export const FILTER_KEY = "tracerworks.dashboard.project";

export type Live = LiveState & {
  /** The snapshot with the local reading and the gauges laid over it; null while none is known. */
  readonly body: SnapshotBody | null;
  readonly projects: readonly Project[];
  /** The projects the filter shows: one, or every one. */
  readonly shown: readonly Project[];
  readonly filter: string;
  readonly setFilter: (slug: string) => void;
  readonly panel: PanelOpen | null;
  readonly open: (panel: PanelOpen | null) => void;
  /** Now on the server's clock: the snapshot's build plus its age. */
  readonly serverNow: () => number;
  readonly stars: (project: string) => PendingStars;
  readonly star: (project: string, number: number, was: boolean) => void;
};

const LiveContext = createContext<Live | null>(null);

export function useLive(): Live {
  const live = useContext(LiveContext);
  if (live === null) throw new Error("useLive: no LiveProvider above");
  return live;
}

export function LiveProvider({ children, source: given }: { readonly children: ReactNode; readonly source?: LiveSource }) {
  const source = useMemo(() => given ?? new LiveSource(browserWorld(routeOf("events"))), [given]);
  const state = useSyncExternalStore(source.subscribe, source.get);
  useEffect(() => {
    source.start();
    const visible = () => source.visibility();
    const online = () => source.online();
    document.addEventListener("visibilitychange", visible);
    addEventListener("online", online);
    return () => {
      source.stop();
      document.removeEventListener("visibilitychange", visible);
      removeEventListener("online", online);
    };
  }, [source]);

  const [filter, setFilterState] = useState(() => localStorage.getItem(FILTER_KEY) ?? "");
  const setFilter = useCallback((slug: string) => {
    localStorage.setItem(FILTER_KEY, slug);
    setFilterState(slug);
  }, []);
  const [panel, open] = useState<PanelOpen | null>(null);

  const body = useMemo(() => (state.raw ? laid(state.raw, state.local, state.gauges) : null), [state.raw, state.local, state.gauges]);
  const projects = useMemo(() => (body && body.built_at != null ? projectsOf(body) : []), [body]);
  const shown = useMemo(() => shownProjects(projects, filter), [projects, filter]);

  // the stars clicked, each project's apart, until the snapshot says them (#1877)
  const pending = useRef(new Map<string, PendingStars>());
  const [, redraw] = useState(0);
  const stars = useCallback((project: string) => {
    let p = pending.current.get(project);
    if (!p) pending.current.set(project, (p = {}));
    return p;
  }, []);
  useEffect(() => {
    for (const p of projects) settleStars(stars(p.slug), p, nowS());
    redraw((n) => n + 1);
  }, [state.raw, projects, stars]);
  const star = useCallback(
    (project: string, number: number, was: boolean) => {
      void starClick(
        stars(project),
        number,
        was,
        (request) => fetch(routeOf("star"), request),
        () => redraw((n) => n + 1),
        nowS(),
        projects.length > 1 ? project : "",
      );
    },
    [stars, projects.length],
  );

  const raw = state.raw;
  const serverNow = useCallback(() => (raw && raw.built_at != null ? raw.built_at + snapshotAge(raw, nowS()) : nowS()), [raw]);

  const live: Live = { ...state, body, projects, shown, filter, setFilter, panel, open, serverNow, stars, star };
  return <LiveContext.Provider value={live}>{children}</LiveContext.Provider>;
}

/** A clock for what ticks by itself — an age, a countdown, a chrono: drawn again every `ms`. */
export function useTick(ms = 1000): number {
  const [now, setNow] = useState(nowS);
  useEffect(() => {
    const id = setInterval(() => setNow(nowS()), ms);
    return () => clearInterval(id);
  }, [ms]);
  return now;
}

/**
 * MEASURES (#1821, spec tracerworks-dev#130, the verdict on #131): the
 * kit's `Page`, the span in its aside; the eight tiles as the kit's
 * `ChartMetric`; then a section a theme — Quotas, CI, Delivery, Workers,
 * Machine, Kept from Quality —, each chart the kit's `ChartLine` or
 * `ChartBar` (two additions of ours to them, `vendor/supabase/VENDOR.md`).
 * The figures are `measures.json`'s, unchanged; asked for the project
 * shown (all: the first), at most every 5 s, again at each snapshot; two
 * charts of Delivery count every project's merges, whichever is shown.
 *
 * ELEVEN CHARTS, EIGHT TILES, TWO TABLES (03/12 and 04/12): what is
 * read, big —
 * the quotas, the CI's runs and durations, the merge queue, the merges and
 * deployments side by side, every project's merges by day and in all
 * (04/12), the waits by cause, the cost of a PR, the lowest free memory. The
 * other series stay in `measures.json`, undrawn.
 *
 * A STILL GRID (spec tracerworks-dev#147, ticket #150): the tiles one
 * height; a chart card three tracks of its row — its head, its plot, its
 * legend —, so the cards of a row share their heights, their axes and their
 * legends' line; a chart without data, or still asked, keeps its place and
 * its height — a hole, the kit's empty or loading state. Switching projects
 * changes what the cards hold, never where they stand.
 *
 * SUPABASE'S CHART FORMAT (03/12: « trop allongés », then « ça doit
 * être un beau rectangle, pas un rectangle allongé »), as its design system
 * composes a chart (`apps/design-system/registry/default/block/
 * chart-composed-*.tsx`) and as an earlier app's report variant
 * measures: two cards a row on a computer, one on a phone, each about
 * twice as wide as tall; its head the title, the sentence that defines it in
 * sight — not in a tooltip —, and its figure over the span where one is
 * natural (`ChartMetric`); a big plot, its dates under it, start and end,
 * and no axis of days besides; its values on the left axis; its legend
 * centred under it, as the kit's `ChartLegendContent` draws one.
 */
import { BarChart2 } from "lucide-react";
import { createContext, type ReactNode, useContext, useEffect, useMemo, useReducer, useState } from "react";
import {
  Card,
  cn,
  Sheet,
  SheetContent,
  SheetHeader,
  SheetSection,
  SheetTitle,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  ToggleGroup,
  ToggleGroupItem,
} from "ui";
import {
  Chart,
  ChartBar,
  ChartCard,
  ChartContent,
  ChartEmptyState,
  ChartHeader,
  ChartLine,
  ChartLoadingState,
  ChartMetric,
  ChartTitle,
} from "ui-patterns/Chart";

import { BLUE_TEXT } from "@/kit/blue";
import { DIM, HEAD, HINT } from "@/kit/compact";
import Mark from "@/kit/Mark";
import { COMPUTED_DEADLINE_MS, readJson } from "@/api";
import { RepoLink } from "@/factory/parts";
import Page from "@/kit/templates/Page";
import { WideSection } from "@/kit/templates/Section";
import { useLive } from "@/live/Live";
import { ofProject } from "@/live/projects";
import { int, nowS, when } from "@/live/time";
import { TEXTS } from "@/texts";

import {
  type ActionsMonth,
  actionsHead,
  type Alert,
  alertSent,
  alertsShown,
  type ClaudeWeek,
  claudeHead,
  dailyRows,
  emptyOf,
  framed,
  latestOf,
  type Measures as MeasuresJson,
  lowestOf,
  measureTiles,
  niceTicks,
  one,
  type Part,
  type QuotaHead,
  quotaRows,
  spanOwn,
  TabLoader,
  testName,
  totalOf,
} from "./figures";

const M = TEXTS.measures;
const N = M.name;
const F = M.figure;
const C = { blue: "#3b62ce", orange: "#d95926", grey: "#6b7a8c", green: "#2fa36b", red: "#d03b3b", ok: "#3f9e5a" };
const SPANS = ["7", "30", "90"] as const;

const million = (n: number) => (n >= 1e3 ? `${n >= 1e4 ? Math.round(n / 1e3) : one(n / 1e3)} k` : String(Math.round(n)));

/**
 * A chart's legend, as the kit's `ChartLegendContent` draws one (`ui`,
 * `shadcn/ui/chart.tsx`): centred under the plot, a small square a series,
 * its name beside it — a dash for a dashed one —; wrapped on a narrow card,
 * a line kept said or not. The kit's own reads the context of a Recharts
 * chart, which `ChartLine` and `ChartBar` keep to themselves.
 */
function Legend({ parts }: { readonly parts: readonly { readonly name: string; readonly color: string; readonly dashed?: boolean }[] }) {
  return (
    <ul className="flex min-h-[16px] flex-wrap items-center justify-center gap-x-4 leading-[16px]">
      {parts.map((p) => (
        <li key={p.name} className="flex items-center gap-1.5">
          {p.dashed ? (
            <span aria-hidden className="w-3 shrink-0 border-t-[1.5px] border-dashed" style={{ borderColor: p.color }} />
          ) : (
            <span aria-hidden className="h-2 w-2 shrink-0 rounded-[2px]" style={{ backgroundColor: p.color }} />
          )}
          {p.name}
        </li>
      ))}
    </ul>
  );
}

/** The figures are being asked (a span or a project switched to): every card in its place, its plot the kit's loading state. */
const Loading = createContext(false);

/**
 * Every plot — a chart and its dates under it, its hole without data, its
 * loading state — two and a half times as wide as tall, the card's width
 * deciding (`isFullHeight` inside, as Supabase's `h-40` box): a card about
 * twice as wide as tall at 1440 as at 1728 px, its drawing some 240 px high;
 * never under 220 px, a phone's too — and never wider than its card for it
 * (`max-w-full`: the browser carries a ratio's floor of 220 px to a width of
 * 550). The cards of a row are as wide: their plots as tall.
 */
export const PLOT = "h-auto aspect-[5/2] min-h-[220px] max-w-full";

/**
 * The axis of values, at the left as Supabase's (`YAxisProps`): its 36 px
 * hold « 100k », ours « 16000m » (the waits) at the 11 px floor — 52, so
 * that no label is cut.
 */
const AXIS = 52;

/** A chart's figure over the span (`figures.ts`): its label, its value. */
type Figure = { readonly label: string; readonly value: string };

/**
 * ONE ROW, ONE HEIGHT (ticket #150): a card spans three rows of its grid and
 * lays its parts on them (`subgrid`) — a chart its head, its plot, its
 * legend; a tile its label, its figure, its line under —, so each part is as
 * tall as the tallest of its row's: the cards of a row share their height,
 * their axes, their legends' line, their figures' line. Its one column never
 * wider than the card (`grid-cols-1`, from 0): a plot's ratio does not push
 * it out.
 */
export const TRACKS = "row-span-3 grid grid-cols-1 grid-rows-subgrid gap-y-0";

/**
 * A chart's card, as Supabase composes one: its head — its title and the
 * sentence that defines it, its figure over the span at the right where one
 * is natural, or the quotas' own figures (`head`) —, the chart, its legend.
 * The figure's column is one width, said or « — »: the sentence beside it
 * wraps by the card's width alone. Without data, or while asked, the plot is
 * a hole of its height and the legend keeps its lines, unseen.
 */
function ChartBox({
  title,
  head,
  say,
  figure,
  children,
  legend,
  empty,
  emptyText = M.noDataYet,
}: {
  readonly title: string;
  /** The card's figures in place of its title (the quotas'): a head of one height, whatever they say. */
  readonly head?: ReactNode;
  /** What the chart draws, in sight (an earlier app's report: « la définition des chiffres y tient, pas dans une infobulle »). */
  readonly say?: string;
  readonly figure?: Figure;
  readonly children?: ReactNode;
  readonly legend?: ReactNode;
  readonly empty?: boolean;
  readonly emptyText?: string;
}) {
  const loading = useContext(Loading);
  return (
    <Chart isLoading={loading} className={TRACKS}>
      <ChartCard data-chart={title} className={TRACKS}>
        <ChartHeader data-part="head" align="start" className="flex-wrap px-[12px] pt-[10px]">
          {head ?? (
            <>
              <div className="min-w-0 flex-1 basis-0">
                <ChartTitle className={HEAD}>{title}</ChartTitle>
                {say ? (
                  <p data-sentence="" className={cn(HINT, "leading-[16px]")}>
                    {say}
                  </p>
                ) : null}
              </div>
              {figure ? <ChartMetric data-figure="" label={figure.label} value={figure.value} align="end" className={cn(METRIC, END)} /> : null}
            </>
          )}
        </ChartHeader>
        <ChartContent
          data-part="plot"
          isEmpty={empty}
          emptyState={<ChartEmptyState data-hole="" className={PLOT} icon={<BarChart2 size={16} />} description={emptyText} />}
          loadingState={<ChartLoadingState className={PLOT} />}
          className="px-[12px] pb-0 pt-[10px]"
        >
          <div className={PLOT}>{children}</div>
        </ChartContent>
        <div data-part="legend" className={cn("px-[12px] pt-[8px] pb-[10px]", DIM, (empty || loading) && "invisible")}>
          {legend}
        </div>
      </ChartCard>
    </Chart>
  );
}

/** A chart of a day a point: a curve, or bars (stacked), a share's curve over the bars on its own axis. */
function Daily({
  m,
  title,
  say,
  parts,
  bars,
  fmt = (v: number) => String(Math.round(v)),
  limits,
  top,
  share,
  grouped,
  figure,
}: {
  readonly m: MeasuresJson;
  readonly title: string;
  readonly say?: string;
  /** Its figure over the span, where one is natural. */
  readonly figure?: Figure;
  readonly parts: readonly Part[];
  readonly bars?: boolean;
  readonly fmt?: (v: number) => string;
  readonly limits?: readonly { readonly y: number; readonly label: string }[];
  readonly top?: number;
  readonly share?: Part;
  /** Its bars side by side, not stacked: two counts that do not add up (the merges and the deployments). */
  readonly grouped?: boolean;
}) {
  const keys = parts.map((p) => p.k);
  const data = dailyRows(m, share ? [...keys, share.k] : keys) as never[];
  const config = Object.fromEntries([...parts, ...(share ? [share] : [])].map((p) => [p.k, { label: p.name, color: p.color }]));
  // Supabase's axes: the values on the left, the days said by the kit's dates under the plot, its first and its last
  const axes = {
    DateTimeFormat: "MMM D",
    showYAxis: true,
    showGrid: true,
    isFullHeight: true,
    YAxisProps: { width: AXIS, tickFormatter: fmt, ...(top != null ? { domain: [0, top] } : {}) },
  };
  const legend = parts.length > 1 || share ? <Legend parts={[...parts, ...(share ? [share] : [])].map((p) => ({ name: p.name, color: p.color }))} /> : null;
  return (
    <ChartBox title={title} say={say} figure={figure} empty={emptyOf(m, keys)} legend={legend}>
      {bars ? (
        <ChartBar
          {...axes}
          data={data}
          dataKey={keys[0] as string}
          dataKeys={keys}
          config={config}
          isStacked={keys.length > 1 && !grouped}
          line={share ? { key: share.k, color: share.color, tickFormatter: (v: number) => `${Math.round(v * 100)}%` } : undefined}
        />
      ) : (
        <ChartLine
          {...axes}
          data={data}
          dataKey={keys[0] as string}
          dataKeys={keys}
          config={config}
          referenceLines={limits?.map((l) => ({ y: l.y, label: l.label, strokeDasharray: "3 3" }))}
        />
      )}
    </ChartBox>
  );
}

/**
 * A quota's head, as Supabase heads a chart with its figures (the design
 * system's `chart-composed-demo`): the title over what is used now, at the
 * left; the end of the period at this pace at the right, its pace in its
 * tooltip, a dot of its state; under them, the alarm, said in its colour —
 * its line kept, said or not. Unknown, the figures keep their places, empty.
 * The end's column is as wide whatever it says (`END`): the title beside it
 * wraps, or not, by the card's width alone, so a project switched moves
 * nothing, even on a phone.
 */
function QuotaFigures({
  title,
  head,
  used,
  ends,
  tone,
}: {
  readonly title: string;
  readonly head: QuotaHead | null;
  readonly used: string;
  readonly ends: string;
  readonly tone: "bad" | "warn";
}) {
  const alarm = head?.alarm ?? null;
  return (
    <>
      <ChartMetric label={title} value={head?.now ?? ""} tooltip={head ? used : undefined} className={cn(METRIC, "min-w-0 flex-1 basis-0")} />
      <ChartMetric
        label={ends}
        value={head?.end ?? ""}
        tooltip={head?.pace}
        status={alarm ? (tone === "bad" ? "negative" : "warning") : "default"}
        align="end"
        className={cn(METRIC, END, !head && "invisible")}
      />
      <p data-say="" className={cn(DIM, "min-h-[16px] basis-full text-right", alarm && (tone === "bad" ? "text-term-red" : "text-term-yellow"))}>
        {alarm ? (
          <>
            <Mark name={tone === "bad" ? "failed" : "priority"} tone="" /> {alarm}
          </>
        ) : null}
      </p>
    </>
  );
}

/** The end's column: its label and « ≈ 12,339 min » (17 px, mono) at ease. */
const END = "w-[136px] shrink-0";

/** A quota's period in progress (#2048): its readings, dashed to the reset, its line, the present instant. */
function Quota({
  title,
  points,
  q,
  head,
  used,
  ends,
  tone,
  top,
  limit,
  fmt,
  unknown,
  now,
}: {
  readonly title: string;
  readonly points: readonly (readonly [number, number])[];
  readonly q: { readonly start: number; readonly end: number; readonly projected: number | null } | null | undefined;
  readonly head: QuotaHead | null;
  readonly used: string;
  readonly ends: string;
  readonly tone: "bad" | "warn";
  readonly top: number;
  readonly limit: { readonly y: number; readonly label: string };
  readonly fmt: (v: number) => string;
  readonly unknown: string;
  readonly now: number;
}) {
  const legend = (
    <Legend
      parts={[
        { name: N.readings, color: C.blue },
        { name: N.projection, color: C.grey, dashed: true },
        { name: limit.label, color: "#888", dashed: true },
      ]}
    />
  );
  const figures = <QuotaFigures title={title} head={q ? head : null} used={used} ends={ends} tone={tone} />;
  if (!q || !head) return <ChartBox title={title} head={figures} empty emptyText={unknown} legend={legend} />;
  const capped = q.projected != null && top === 100 ? 100 : null;
  // framed by the period: the kit's dates under the plot are its start and its reset
  const rows = framed(quotaRows(points, q.end, q.projected, capped), q.start, q.end);
  const y = top === 100 ? [0, 25, 50, 75, 100] : niceTicks(Math.max(top, ...rows.map((r) => Math.max(r.used ?? 0, r.projection ?? 0))));
  const inside = now >= q.start && now <= q.end;
  return (
    <ChartBox title={title} head={figures} legend={legend}>
      <ChartLine
        data={rows as never[]}
        dataKey="used"
        dataKeys={["used", "projection"]}
        dashedKeys={["projection"]}
        config={{ used: { label: N.readings, color: C.blue }, projection: { label: N.atThisPace, color: C.grey } }}
        DateTimeFormat="ddd D, HH:mm"
        showYAxis
        showGrid
        isFullHeight
        YAxisProps={{ width: AXIS, tickFormatter: fmt, domain: [0, y.at(-1) as number], ticks: y }}
        XAxisProps={{ type: "number", scale: "time", domain: [q.start * 1000, q.end * 1000] }}
        referenceLines={[{ y: limit.y, label: limit.label, strokeDasharray: "3 3" }]}
        referenceXLines={inside ? [{ x: now * 1000, label: N.now }] : []}
      />
    </ChartBox>
  );
}

/**
 * A theme's charts: two a row on a computer, one below 1024 px — the quotas'
 * as the others' —, each card on three tracks of its row (`TRACKS`). Three a
 * row made small strips (03/12).
 */
export const GRID = "grid w-full grid-cols-1 gap-4 lg:grid-cols-2";
const Grid = ({ children }: { readonly children: ReactNode }) => <div className={GRID}>{children}</div>;

/** A theme's section, the kit's wide one: its title and sentence above, its charts the page's whole width. */
const Theme = ({ id, head, children }: { readonly id: string; readonly head: readonly [string, string]; readonly children: ReactNode }) => (
  <WideSection data-section={id} title={head[0]} description={head[1]}>
    {children}
  </WideSection>
);

function AlertRow({ a }: { readonly a: Alert }) {
  return (
    <TableRow data-alert={a.key}>
      <TableCell className="w-full max-w-0 whitespace-normal [overflow-wrap:anywhere]">
        <Mark name={a.closed_at ? "done" : "blocked"} /> <span className="text-foreground-light">{a.text}</span>
      </TableCell>
      <TableCell className="hidden whitespace-nowrap text-foreground-lighter md:table-cell">
        {when(a.opened_at, nowS())}
        {a.closed_at ? ` → ${when(a.closed_at, nowS())}` : M.alerts.open}
      </TableCell>
      <TableCell className="whitespace-nowrap text-right text-foreground-lighter">{alertSent(a)}</TableCell>
    </TableRow>
  );
}

function AlertsHead() {
  return (
    <TableHeader>
      <TableRow>
        <TableHead>{M.alerts.head[0]}</TableHead>
        <TableHead className="hidden md:table-cell">{M.alerts.head[1]}</TableHead>
        <TableHead className="text-right">{M.alerts.head[2]}</TableHead>
      </TableRow>
    </TableHeader>
  );
}

/** The alerts of 30 days: the 12 latest, the rest in the kit's `Sheet` (the verdict's 6). */
function Alerts({ alerts }: { readonly alerts: readonly Alert[] }) {
  const [all, setAll] = useState(false);
  const loading = useContext(Loading);
  const a = alertsShown(alerts);
  return (
    <Card data-alerts={alerts.length}>
      <Table>
        <AlertsHead />
        <TableBody>
          {!alerts.length ? (
            <TableRow>
              <TableCell colSpan={3} className="text-foreground-lighter">
                {loading ? M.loading : M.alerts.none}
              </TableCell>
            </TableRow>
          ) : null}
          {a.shown.map((x) => (
            <AlertRow key={`${x.key}:${x.opened_at}`} a={x} />
          ))}
          {a.older ? (
            <TableRow>
              <TableCell colSpan={3}>
                <button type="button" data-older={a.older} className={cn("hover:underline", BLUE_TEXT)} onClick={() => setAll(true)}>
                  {M.alerts.older(a.older)}
                </button>
              </TableCell>
            </TableRow>
          ) : null}
        </TableBody>
      </Table>
      <Sheet open={all} onOpenChange={setAll}>
        <SheetContent size="lg" className="flex flex-col gap-0" data-panel="alerts">
          <SheetHeader>
            <SheetTitle>{M.alerts.all(alerts.length)}</SheetTitle>
          </SheetHeader>
          <SheetSection className="overflow-auto">
            <Table>
              <AlertsHead />
              <TableBody>
                {a.all.map((x) => (
                  <AlertRow key={`${x.key}:${x.opened_at}`} a={x} />
                ))}
              </TableBody>
            </Table>
          </SheetSection>
        </SheetContent>
      </Sheet>
    </Card>
  );
}

function FlakyTable({ m }: { readonly m: MeasuresJson }) {
  const F = M.flaky;
  const loading = useContext(Loading);
  return (
    <Card data-flaky={m.flaky.length}>
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>{F.head[0]}</TableHead>
            <TableHead className="text-right">{F.head[1]}</TableHead>
            <TableHead className="hidden md:table-cell">{F.head[2]}</TableHead>
            <TableHead className="hidden lg:table-cell">{F.head[3]}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {!m.flaky.length ? (
            <TableRow>
              <TableCell colSpan={4} className="whitespace-normal text-foreground-lighter">
                {loading ? M.loading : F.none}
              </TableCell>
            </TableRow>
          ) : null}
          {m.flaky.map((f) => {
            const t = testName(f.test);
            return (
              <TableRow key={f.test} data-test={f.test}>
                <TableCell className="w-full max-w-0 truncate lg:w-1/2" title={f.test}>
                  <span className="text-foreground">{t.name}</span> {t.file ? <span className="text-foreground-lighter">{t.file}</span> : null}
                </TableCell>
                <TableCell className="text-right tabular-nums">{f.failures}</TableCell>
                <TableCell className="hidden whitespace-nowrap md:table-cell">
                  <a href={f.last_url} target="_blank" rel="noopener noreferrer" className={cn("hover:underline", BLUE_TEXT)}>
                    {when(f.last_at, nowS())} <Mark name="external" />
                  </a>
                </TableCell>
                <TableCell className="hidden w-[35%] whitespace-normal text-foreground-lighter lg:table-cell">{f.rules.map((r) => F.rule[r] ?? r).join("; ")}</TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </Card>
  );
}

/** Nothing read yet: the figures of no day, which the screen draws as it draws any — every card in its place. */
export const unread = (now: number, days: number): MeasuresJson => ({ now, span: days, days: [], series: {}, runners: {}, flaky: [], alerts: [] });

/** The tiles' grid: four a row on a computer, two below 1280 px; each tile on three tracks of its row (`TRACKS`). */
const TILES = "grid grid-cols-2 gap-[10px] xl:grid-cols-4";

/**
 * A figure (the kit's `ChartMetric`) at the old page's sizes: its label a
 * head, its figure 17 px — its line kept, empty or while the kit's skeleton
 * stands for it.
 */
const METRIC = cn(
  "[&_h3]:text-[11px] [&_h3]:leading-[16px] [&_h3]:font-semibold [&_h3]:tracking-[.09em] [&_h3]:text-foreground-lighter",
  "[&>span]:mt-[2px] [&>span]:flex [&>span]:min-h-[24px] [&>span]:items-center [&>span]:text-[17px] [&>span]:leading-[24px] [&>span]:font-bold",
);

/**
 * A tile: a figure, the line under it two lines kept, filled or not, so a
 * project whose figure says less moves nothing. Its label and figure lie on
 * the tile's tracks (`contents`).
 */
const TILE = cn("contents [&>div]:items-start", METRIC);

/** The figures, once read — or not yet (`loading`): the same screen, its figures the kit's skeletons and loading states. */
export function MeasuresBody({ m, loading = false }: { readonly m: MeasuresJson; readonly loading?: boolean }) {
  const Q = m.quotas ?? {};
  const claude: ClaudeWeek | null = Q.claude ?? null;
  const actions: ActionsMonth | null = Q.actions ?? null;
  const p = (k: string, name: string, color: string): Part => ({ k, name, color });
  const pct = (v: number) => `${Math.round(v)}%`;
  return (
    <Loading.Provider value={loading}>
      <div className="pt-[14px]">
        <div data-tiles="" className={TILES}>
          {measureTiles(m).map(([label, value, sub]) => (
            <Card key={label} className={cn(TRACKS, "px-[12px] pt-[10px] pb-[12px]")} data-tile={label}>
              <Chart isLoading={loading} className="contents">
                <ChartMetric label={label} value={value} className={TILE} />
              </Chart>
              <p className={cn(DIM, "mt-[2px] min-h-[32px] leading-[16px]", loading && "invisible")}>{sub}</p>
            </Card>
          ))}
        </div>
        <Theme id="quotas" head={M.sec.quotas}>
          <Grid>
            <Quota
              title={M.chart.claude}
              points={claude?.seven_day ?? []}
              q={claude}
              head={claude ? claudeHead(claude) : null}
              used={M.usedWeek}
              ends={M.endOfWeek}
              tone="bad"
              top={100}
              limit={{ y: 80, label: M.alertLine(80) }}
              fmt={pct}
              unknown={M.claudeUnknown}
              now={m.now}
            />
            <Quota
              title={M.chart.actions}
              points={actions?.points ?? []}
              q={actions}
              head={actions ? actionsHead(actions) : null}
              used={M.usedMonth}
              ends={M.endOfMonth}
              tone="warn"
              top={actions?.included ?? 0}
              limit={{ y: actions?.included ?? 0, label: M.included(int(actions?.included ?? 0)) }}
              fmt={million}
              unknown={M.actionsUnknown}
              now={m.now}
            />
          </Grid>
        </Theme>
        <Theme id="ci" head={M.sec.ci}>
          <Grid>
            <Daily
              m={m}
              bars
              title={M.chart.runs}
              say={M.say.runs}
              parts={[p("runs_green", N.green, C.ok), p("runs_red", N.red, C.red), p("runs_other", N.other, C.grey)]}
              share={p("green_share", N.greenShare, C.blue)}
              figure={{ label: F.runs, value: totalOf(m, ["runs_green", "runs_red", "runs_other"]) }}
            />
            <Daily
              m={m}
              title={M.chart.duration}
              say={M.say.duration}
              fmt={(v) => `${one(v)}m`}
              parts={[p("ci_p50", N.median, C.blue), p("ci_p90", "p90", C.orange)]}
              figure={{ label: F.median, value: spanOwn(m.period?.ci_p50, (v) => `${one(v)} min`) }}
            />
          </Grid>
        </Theme>
        <Theme id="delivery" head={M.sec.delivery}>
          <Grid>
            <Daily m={m} title={M.chart.queue} say={M.say.queue} fmt={(v) => `${Math.round(v)}m`} parts={[p("mq_minutes", N.queueTime, C.blue)]} />
            <Daily
              m={m}
              bars
              grouped
              title={M.chart.delivered}
              say={M.say.delivered}
              parts={[p("merged", N.merged, C.blue), p("deploys", N.deploys, C.ok)]}
            />
            <Daily
              m={m}
              bars
              title={M.chart.mergedAll}
              say={M.say.mergedAll}
              parts={[p("merged_all", N.merged, C.blue)]}
              figure={{ label: M.inDays(m.span), value: totalOf(m, ["merged_all"]) }}
            />
            <Daily
              m={m}
              title={M.chart.mergedTotal}
              say={M.say.mergedTotal}
              parts={[p("merged_total", F.total, C.blue)]}
              figure={{ label: F.total, value: latestOf(m, "merged_total") }}
            />
          </Grid>
        </Theme>
        <Theme id="workers" head={M.sec.workers}>
          <Grid>
            <Daily
              m={m}
              bars
              title={M.chart.wait}
              say={M.say.wait}
              fmt={(v) => `${Math.round(v)}m`}
              parts={[p("wait_ci", "CI", C.orange), p("wait_memory", N.memory, C.red), p("wait_question", N.question, C.green)]}
              figure={{ label: F.total, value: totalOf(m, ["wait_ci", "wait_memory", "wait_question"], (v) => `${int(v / 60)} h`) }}
            />
            <Daily m={m} title={M.chart.cost} say={M.say.cost} fmt={(v) => `${one(v)}M`} parts={[p("cost_m", N.mean, C.blue)]} />
          </Grid>
        </Theme>
        <Theme id="machine" head={M.sec.machine}>
          <Grid>
            <Daily
              m={m}
              title={M.chart.memory}
              say={M.say.memory}
              fmt={(v) => `${one(v)}G`}
              limits={[{ y: 1.5, label: "1.5 GB" }]}
              parts={[p("mem_min_gb", N.lowest, C.blue)]}
              figure={{ label: F.lowest, value: lowestOf(m, "mem_min_gb", (v) => `${one(v)} GB`) }}
            />
          </Grid>
        </Theme>
        <Theme id="quality" head={M.sec.quality}>
          <div className="w-full space-y-4">
            <FlakyTable m={m} />
            <Alerts alerts={m.alerts} />
          </div>
        </Theme>
      </div>
    </Loading.Provider>
  );
}

export default function Measures() {
  const { shown, projects, raw } = useLive();
  const [days, setDays] = useState<string>("30");
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  const loader = useMemo(() => new TabLoader<MeasuresJson>((url) => readJson<MeasuresJson>(url, COMPUTED_DEADLINE_MS), Date.now, redraw), []);
  const p = shown[0];
  const several = projects.length > 1;
  const url = p ? ofProject(`measures.json?days=${days}`, several ? p.slug : "") : null;
  // asked at once for another span or project, and again at each snapshot (the page's cycle)
  useEffect(() => {
    if (url) void loader.load(url);
  }, [loader, url, raw?.built_at]);
  const span = (
    <ToggleGroup type="single" variant="segmented" tone="outline" size="sm" value={days} onValueChange={(v: string) => v && setDays(v)} aria-label={M.span}>
      {SPANS.map((n) => (
        <ToggleGroupItem key={n} value={n} data-days={n}>
          {M.days(Number(n))}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  );
  if (!p) return null;
  const description = (
    <>
      <RepoLink repo={p.repo} /> · {M.description(days)}
      {/* its place kept when one project is shown: switching projects moves nothing below */}
      {several ? (
        <span aria-hidden={shown.length > 1 ? undefined : true} className={shown.length > 1 ? undefined : "invisible"}>
          {M.firstProject}
        </span>
      ) : null}
    </>
  );
  const m = loader.data;
  // the figures read stay while a later read fails, as the page's did
  const failed = m ? (m.error ?? null) : loader.failed;
  return (
    <Page data-page="measures" size="large" title={M.title} description={description} aside={span}>
      {failed ? (
        <p role="alert" className="pt-[14px] text-sm text-destructive">
          {M.unreadable(failed)}
        </p>
      ) : (
        // still asked (a span or a project switched to): the same screen, waiting in place
        <MeasuresBody m={m ?? unread(nowS(), Number(days))} loading={!m} />
      )}
    </Page>
  );
}

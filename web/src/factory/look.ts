/**
 * THE LOOK OF THE BOARD'S STATES (spec tracerworks-dev#147, « terminal
 * sobre »): the old page's colours, by name (`term-*`, `ecarts.css`), each
 * with one meaning. Pure, tested beside (`look.test.ts`).
 */
import type { Dot, NeedLine, Tone } from "./kanban";

/**
 * A card's one thin border, its state's colour on its four sides (the old
 * page's `.kcard`): transparent at rest, `term-idle` on hover; dark green at
 * work, violet waiting for the operator, red blocked; our blue in test in the
 * merge queue. A state the operator must see wins over the test.
 */
const EDGE: Readonly<Record<Tone | "test", string>> = {
  work: "border-term-green2",
  you: "border-term-violet",
  bad: "border-term-red",
  test: "border-[#3b62ce]",
  "": "border-transparent hover:border-term-idle",
};
export const cardEdge = (tone: Tone, inTest = false): string => EDGE[tone === "" && inTest ? "test" : tone];

/** A CI job's dot (the old page's `.dots i`): dark green passed, YELLOW RUNNING, red failed, grey waiting or cancelled. */
export const DOT_LOOK: Readonly<Record<Dot, string>> = { ok: "bg-term-green2", run: "bg-term-yellow", ko: "bg-term-red", "": "bg-term-idle" };

/** A runner's light: red offline, YELLOW BUSY (the old page had it blue), grey free. */
export const runnerLight = (online: boolean, busy: boolean | null | undefined): string => (!online ? "bg-term-red" : busy ? "bg-term-yellow" : "bg-term-grey");

/** One of the latest runs (all finished): dark green a success, red a failure, grey otherwise. */
export const runLook = (conclusion: string | null | undefined): string =>
  conclusion === "success" ? "bg-term-green2" : conclusion === "failure" ? "bg-term-red" : "bg-term-grey";

/** A PR's CI said in words: running yellow, passed green, failed red, else dim. */
export const CI_WORD_LOOK: Readonly<Record<string, string>> = {
  running: "text-term-yellow",
  queued: "text-foreground-lighter",
  success: "text-term-green",
  failure: "text-term-red",
  none: "text-foreground-lighter",
  merged: "text-term-green",
};

/** The dot by « factory », on every screen: calm (green) when nothing needs the operator, else needs (red). */
export type FactoryDot = "calm" | "needs";
export const factoryDot = (lines: readonly NeedLine[]): FactoryDot => (lines.length ? "needs" : "calm");
export const FACTORY_DOT_LOOK: Readonly<Record<FactoryDot, string>> = { calm: "bg-term-green", needs: "bg-term-red" };
/** The status word's box by the brand (spec #147, 03/12): green when nothing needs the operator, red when something does. */
export const FACTORY_STATUS_LOOK: Readonly<Record<FactoryDot, string>> = {
  calm: "border-term-green2 bg-term-tk-on text-term-green",
  needs: "border-term-red bg-term-red/10 text-term-red",
};

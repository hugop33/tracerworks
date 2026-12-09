/**
 * THE MARKS (spec tracerworks-dev#147, 03/12: « pas d'émoji, tout
 * simplement »): every mark of the app is a lucide icon in `currentColor`
 * — the brand, Material Symbols' plane taking off (`icons/`, #161) —,
 * with the old page's shapes and colours — never an emoji nor a glyph
 * (`marks.test.ts` refuses them in the sources). One table, here: a mark's
 * name, its shape, its fill, its colour.
 */
import {
  ArrowUpRight,
  Ban,
  Check,
  Circle,
  CircleDashed,
  CircleDot,
  CircleSlash,
  Diamond,
  Flag,
  type LucideIcon,
  Square,
  Triangle,
  TriangleAlert,
  X,
} from "lucide-react";

import { cn } from "ui";

import FlightTakeoff from "./icons/FlightTakeoff";

type Look = { readonly icon: LucideIcon; readonly fill?: boolean; readonly tone: string };

export const MARKS = {
  /** a ticket done, a check passed, in prod */
  done: { icon: Check, tone: "text-term-green" },
  /** the ticket worked on, a chantier at work */
  current: { icon: Circle, fill: true, tone: "text-term-green" },
  /** a ticket to do, a chantier stopped */
  todo: { icon: Circle, tone: "text-term-grey" },
  /** a question for the operator, a needs-human */
  question: { icon: Flag, tone: "text-term-violet" },
  /** a priority, a plan overrun */
  priority: { icon: Triangle, tone: "text-term-yellow" },
  /** a failure, a red */
  failed: { icon: X, tone: "text-term-red" },
  /** blocked, waiting for a human */
  blocked: { icon: Square, fill: true, tone: "text-term-red" },
  /** a check running, a job waiting */
  checking: { icon: CircleDashed, tone: "text-term-yellow" },
  /** in the merge queue */
  queued: { icon: CircleDot, tone: "text-term-yellow" },
  /** parked, set aside */
  parked: { icon: CircleSlash, tone: "text-term-yellow" },
  /** running now: a job, a chrono */
  running: { icon: Circle, fill: true, tone: "text-term-yellow" },
  /** cancelled, skipped */
  skipped: { icon: Ban, tone: "text-term-grey" },
  /** an alert */
  alert: { icon: TriangleAlert, tone: "text-term-red" },
  /** idle */
  idle: { icon: Diamond, tone: "text-term-grey" },
  /** a deployment */
  deploy: { icon: Triangle, fill: true, tone: "text-term-green" },
  /** a link that leaves for GitHub */
  external: { icon: ArrowUpRight, tone: "" },
  /** the brand: the plane taking off, Material Symbols' (#161) */
  brand: { icon: FlightTakeoff, fill: true, tone: "text-term-blue" },
} as const satisfies Record<string, Look>;

export type MarkName = keyof typeof MARKS;

/** A mark: its icon at the text's size, in its colour — or the `tone` given (`text-term-yellow`…), in its place. */
export default function Mark({ name, tone, className, label }: { readonly name: MarkName; readonly tone?: string; readonly className?: string; readonly label?: string }) {
  const look: Look = MARKS[name];
  const Icon = look.icon;
  return (
    <Icon
      data-mark={name}
      aria-hidden={label ? undefined : true}
      aria-label={label}
      role={label ? "img" : undefined}
      className={cn("inline-block size-[1em] shrink-0 align-[-0.125em]", tone ?? look.tone, className)}
      fill={look.fill ? "currentColor" : "none"}
      strokeWidth={look.fill ? 0 : 2}
    />
  );
}

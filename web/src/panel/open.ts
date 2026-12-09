/**
 * WHAT THE SIDE PANEL SHOWS (#1819, spec tracerworks-dev#130): what a card,
 * a line of the banner, a runner, a run or a delivery opens — each with the
 * project it was drawn in, whose figures it reads (spec tracerworks-dev#3).
 */
import type { Delivered, Issue, PullRequest, Run, Runner, Ticket, WaitingJob, Worker } from "@/live/types";

/** A kanban column: its chantiers are drawn there by their phase. */
export type Column = "queue" | "dev" | "check" | "mq";

export type PanelOpen =
  | { readonly kind: "work"; readonly spec: number; readonly col: Column; readonly project: string }
  | { readonly kind: "spec"; readonly issue: Issue; readonly where: string; readonly project: string }
  | { readonly kind: "ticket"; readonly ticket: Ticket; readonly of: Issue | Worker; readonly project: string }
  | { readonly kind: "pr"; readonly pr: PullRequest; readonly project: string }
  | { readonly kind: "job"; readonly job: WaitingJob; readonly project: string }
  | { readonly kind: "runner"; readonly runner: Runner; readonly project: string }
  | { readonly kind: "run"; readonly run: Run; readonly project: string }
  | { readonly kind: "delivered"; readonly delivered: Delivered; readonly project: string }
  | { readonly kind: "list"; readonly jobs: readonly { readonly job: WaitingJob; readonly project: string }[] };

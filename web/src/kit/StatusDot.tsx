import type { ReactNode } from "react";

/**
 * THE STATUS DOT (taken from an earlier app built on the kit): a state ALWAYS said
 * with a word — the dot only paints it, green for « all is well » (the kit's
 * brand, which stays a state), orange for « look at it ». The kit's Studio
 * draws its own inline; this one is drawn once for every screen.
 */
export default function StatusDot({ ok, children }: { readonly ok: boolean; readonly children: ReactNode }) {
  return (
    <span data-status={ok ? "ok" : "warning"} className="inline-flex items-center gap-2">
      <span aria-hidden="true" className={`size-1.5 shrink-0 rounded-full ${ok ? "bg-brand" : "bg-warning"}`} />
      <span className={ok ? undefined : "text-warning"}>{children}</span>
    </span>
  );
}

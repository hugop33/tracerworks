import { ChevronRight } from "lucide-react";

/**
 * THE END OF A ROW THAT OPENS A PAGE (taken from an earlier app built on the kit; the
 * kit's `table-row-link`): the grey chevron › of 14 px says a page is behind
 * the row, and a button only a screen reader meets names it (« Open … »), out
 * of the tab order — the row itself takes the focus (`rowNavigation`). Its
 * click bubbles up to the row, which opens the page.
 */
export default function RowOpen({ label }: { readonly label: string }) {
  return (
    <>
      <div className="flex h-full items-center justify-end">
        <ChevronRight aria-hidden="true" size={14} className="text-foreground-muted/60" />
      </div>
      <button type="button" tabIndex={-1} className="sr-only">
        {label}
      </button>
    </>
  );
}

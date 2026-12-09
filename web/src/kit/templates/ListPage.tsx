import type { ReactNode } from "react";
import { TableCell, TableRow, TooltipProvider } from "ui";
import { PageContainer } from "ui-patterns/PageContainer";
import { PageSection, PageSectionContent } from "ui-patterns/PageSection";

import { PageHead, type PageSize, TOOLTIP_DELAY_MS } from "./Page";

/**
 * THE LIST TEMPLATE (taken from an earlier app built on the kit; Studio's
 * `page-layout-list.tsx` and `page-layout-list-simple.tsx`, read only under
 * `vendor/supabase`): the header, then the toolbar — search and filters on
 * the left, the main action on its right end —, then the list itself, a
 * `Table` in a `Card`. A search that finds nothing says so on one muted row
 * (`NoMatchRow`), the table kept (Studio's `empty-state-zero-items-table.tsx`:
 * « keep layout consistent with data state »).
 */
export default function ListPage({
  title,
  description,
  aside,
  toolbar,
  size = "default",
  children,
  ...data
}: {
  readonly title: ReactNode;
  readonly description?: ReactNode;
  /** The page's actions beside its title: only for a list without a toolbar. */
  readonly aside?: ReactNode;
  /** The `Toolbar` above the list. */
  readonly toolbar?: ReactNode;
  /** `default`; `large` for a wide table, `full` for a journal or a dense table. */
  readonly size?: PageSize;
  /** The list: a `Card` holding its `Table`, its empty state, its failure. */
  readonly children: ReactNode;
  readonly [data: `data-${string}`]: string | undefined;
}) {
  return (
    <TooltipProvider delayDuration={TOOLTIP_DELAY_MS}>
      <div {...data}>
        <PageHead title={title} description={description} aside={aside} size={size} />
        <PageContainer size={size} className="pb-8">
          <PageSection>
            <PageSectionContent>
              <div className="w-full space-y-4">
                {toolbar}
                {children}
              </div>
            </PageSectionContent>
          </PageSection>
        </PageContainer>
      </div>
    </TooltipProvider>
  );
}

/** One muted line in the table, which keeps its header and its place: zero results, or a list being read. */
export function NoMatchRow({ columns, children }: { readonly columns: number; readonly children: ReactNode }) {
  return (
    <TableRow>
      <TableCell colSpan={columns} role="status" className="text-foreground-lighter">
        {children}
      </TableCell>
    </TableRow>
  );
}

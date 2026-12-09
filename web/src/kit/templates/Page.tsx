import { ChevronDown } from "lucide-react";
import { Fragment, type ReactNode } from "react";
import { Link } from "react-router-dom";
import {
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  TooltipProvider,
} from "ui";
import { PageBreadcrumbs } from "ui-patterns/PageBreadcrumbs";
import { PageContainer } from "ui-patterns/PageContainer";
import {
  PageHeader,
  PageHeaderAside,
  PageHeaderDescription,
  PageHeaderMeta,
  PageHeaderSummary,
  PageHeaderTitle,
} from "ui-patterns/PageHeader";

/**
 * THE APP'S TEMPLATES (taken from an earlier app built on the kit): a screen fills one of
 * them and never composes the kit's page pieces itself — the header, the
 * container, the sections. Their sizes, spacings and the place of the
 * actions are decided once, here, as Studio decides them
 * (`vendor/supabase/apps/design-system/registry/default/example/
 * page-layout-*.tsx`, the reference copied read only).
 *
 * `Page` is the Detail and the Settings templates: the header, then the
 * page's sections (`Section`). `ListPage` is the List. Both hold the kit's
 * tooltips at their root.
 */

/** How long a tooltip of the kit waits (01/12: « in 100 ms, not zero »). */
export const TOOLTIP_DELAY_MS = 100;

/** The widths of a page, the kit's own (`PageContainer`): never written by hand. */
export type PageSize = "small" | "default" | "large" | "full";

/** A sibling of a crumb, to switch to from the trail: its name, its address, its picture. */
export type CrumbChoice = {
  readonly label: string;
  readonly to: string;
  readonly icon?: ReactNode;
};

/**
 * An object a sub-page is under, or the page itself (last, no address).
 * `menu`: its siblings, to switch to one from the trail itself — the crumb
 * reads « Name ▾ » and opens their list (the design system's
 * « Breadcrumb › Dropdown », `breadcrumb-dropdown.tsx`).
 */
export type Crumb = {
  readonly label: string;
  readonly to?: string;
  readonly menu?: readonly CrumbChoice[];
};

/** A crumb that opens its siblings: a `DropdownMenu` of the kit. */
function CrumbMenu({ label, menu }: { readonly label: string; readonly menu: readonly CrumbChoice[] }) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        data-crumb-menu=""
        aria-current="page"
        className="flex items-center gap-1 text-foreground [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-3.5"
      >
        {label}
        <ChevronDown aria-hidden />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-h-80 overflow-y-auto">
        {menu.map((choice) => (
          <DropdownMenuItem key={choice.to} asChild className="gap-2">
            <Link to={choice.to}>
              {choice.icon}
              {choice.label}
            </Link>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/**
 * A SUB-PAGE'S BREADCRUMB: a row of its own above the header, as Studio's
 * `page-layout-settings.tsx` (`PageBreadcrumbs`) — the objects the page is
 * under, each a link, the kit's chevron between them, the page itself last,
 * unlinked.
 */
function Breadcrumb({ trail }: { readonly trail: readonly Crumb[] }) {
  return (
    <PageBreadcrumbs>
      <BreadcrumbList>
        {trail.map((one, index) => (
          // The separator is an item of the list of its own (`<li>`), beside
          // the crumbs, never inside one: an `<li>` holds no `<li>`.
          <Fragment key={`${one.label}-${index}`}>
            {index > 0 && <BreadcrumbSeparator />}
            <BreadcrumbItem>
              {one.menu !== undefined ? (
                <CrumbMenu label={one.label} menu={one.menu} />
              ) : one.to === undefined ? (
                <BreadcrumbPage>{one.label}</BreadcrumbPage>
              ) : (
                <BreadcrumbLink asChild>
                  <Link to={one.to}>{one.label}</Link>
                </BreadcrumbLink>
              )}
            </BreadcrumbItem>
          </Fragment>
        ))}
      </BreadcrumbList>
    </PageBreadcrumbs>
  );
}

/** A page's header: its title, its sentence (a fragment, no full stop), its actions. */
export function PageHead({
  title,
  description,
  aside,
  size,
}: {
  readonly title: ReactNode;
  readonly description?: ReactNode;
  /** The page's actions, beside the title (`PageHeaderAside`). */
  readonly aside?: ReactNode;
  readonly size: PageSize;
}) {
  return (
    <PageHeader size={size}>
      <PageHeaderMeta>
        <PageHeaderSummary>
          <PageHeaderTitle>{title}</PageHeaderTitle>
          {description !== undefined && <PageHeaderDescription>{description}</PageHeaderDescription>}
        </PageHeaderSummary>
        {aside !== undefined && <PageHeaderAside>{aside}</PageHeaderAside>}
      </PageHeaderMeta>
    </PageHeader>
  );
}

/**
 * THE DETAIL AND SETTINGS TEMPLATES: the header, then the sections — each a
 * `Section` (its summary on the left, its cards on the right). Studio's
 * `page-layout-detail.tsx`. THE SETTINGS are drawn the same way (an earlier app's
 * verdict of 30/11): a `Section` per group, its `Card` of `FormItemLayout
 * layout="flex-row-reverse"` rows and its footer « Cancel / Save changes »,
 * as Studio's `page-layout-settings.tsx` and `form-patterns-pagelayout.tsx`
 * compose a card of settings.
 */
export default function Page({
  title,
  description,
  aside,
  breadcrumb,
  size = "default",
  children,
  ...data
}: {
  readonly title: ReactNode;
  readonly description?: ReactNode;
  readonly aside?: ReactNode;
  /** A sub-page's trail: a row above the header. */
  readonly breadcrumb?: readonly Crumb[];
  readonly size?: PageSize;
  readonly children: ReactNode;
  readonly [data: `data-${string}`]: string | undefined;
}) {
  return (
    <TooltipProvider delayDuration={TOOLTIP_DELAY_MS}>
      <div {...data}>
        {breadcrumb !== undefined && <Breadcrumb trail={breadcrumb} />}
        <PageHead title={title} description={description} aside={aside} size={size} />
        <PageContainer size={size} className="pb-8">
          {children}
        </PageContainer>
      </div>
    </TooltipProvider>
  );
}

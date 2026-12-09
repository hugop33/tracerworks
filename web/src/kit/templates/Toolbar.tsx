import { Search } from "lucide-react";
import type { ReactNode } from "react";
import { InputGroup, InputGroupAddon, InputGroupInput } from "ui";

import { composing } from "@/lib/composition";

/**
 * THE TOOLBAR ABOVE A LIST (taken from an earlier app built on the kit; Studio's
 * `page-layout-list` and the integrations' filter bar,
 * `MarketplaceFilterBar.tsx`, copied read only): the search and the filters
 * on the left, the actions on the right end.
 *
 * ONE HEIGHT FOR THE WHOLE ROW: every control of a toolbar is of the kit's
 * `tiny` size (26 px) — the search, each filter, each button (the kit's
 * `Button` is `tiny` by default). The size is written once, here.
 */
export const TOOLBAR_SIZE = "tiny";

export function Toolbar({
  children,
  actions,
}: {
  /** The search and the filters, on the left. */
  readonly children: ReactNode;
  /** The list's actions, on the right end of the row. */
  readonly actions?: ReactNode;
}) {
  return (
    <div data-toolbar="" className="flex flex-col flex-wrap justify-between gap-2 lg:flex-row lg:items-center">
      <div className="flex flex-col flex-wrap gap-2 lg:flex-row lg:items-center">{children}</div>
      {actions !== undefined && <div className="flex items-center gap-2">{actions}</div>}
    </div>
  );
}

/** The search of a list: its field and its loupe; Escape empties it, as in Studio. */
export function ToolbarSearch({
  id,
  label,
  value,
  disabled,
  onChange,
}: {
  readonly id: string;
  /** What is searched (« Search every setting »): the placeholder and the name a screen reader says. */
  readonly label: string;
  readonly value: string;
  /** While there is nothing to search (the list not read yet, or empty). */
  readonly disabled?: boolean;
  readonly onChange: (value: string) => void;
}) {
  return (
    <InputGroup className="w-full lg:w-64">
      <InputGroupAddon>
        <Search aria-hidden="true" />
      </InputGroupAddon>
      <InputGroupInput
        id={id}
        size={TOOLBAR_SIZE}
        placeholder={label}
        aria-label={label}
        value={value}
        disabled={disabled}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={(event) => {
          if (composing(event.nativeEvent)) return;
          if (event.key === "Escape" && value !== "") {
            event.preventDefault();
            onChange("");
          }
        }}
      />
    </InputGroup>
  );
}

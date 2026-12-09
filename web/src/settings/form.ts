import type { Block, Setting, SettingsJson } from "@/api";
import { MACHINE } from "@/settings/table";
import { TEXTS } from "@/texts";

/**
 * A SETTINGS PAGE, pure (spec tracerworks-dev#123, previews k2 to k5): the
 * machine's or a project's, a section per block, a card per section whose
 * footer sends the values changed in it alone — never a locked line.
 */

/** A page's neighbour, in its breadcrumb's menu. */
export type Sibling = { readonly slug: string; readonly name: string };

export type Scope = {
  /** `machine`, or a project's slug: its page's address. */
  readonly slug: string;
  readonly name: string;
  /** None: the machine's settings; else the project `POST /settings` names. */
  readonly project: string | null;
  readonly repo: string | null;
  /** The project file in its repository. */
  readonly file: string | null;
  readonly blocks: readonly Block[];
  readonly settings: readonly Setting[];
  readonly siblings: readonly Sibling[];
};

/** The machine's page, or a project's; none: no such page. */
export function scopeOf(data: SettingsJson, slug: string): Scope | null {
  const all: Sibling[] = [
    { slug: MACHINE, name: TEXTS.settings.machine },
    ...data.projects.map((p) => ({ slug: p.slug, name: p.slug })),
  ];
  const siblings = all.filter((s) => s.slug !== slug);
  if (slug === MACHINE) {
    return {
      slug,
      name: TEXTS.settings.machine,
      project: null,
      repo: null,
      file: null,
      blocks: data.blocks,
      settings: data.settings,
      siblings,
    };
  }
  const project = data.projects.find((p) => p.slug === slug);
  if (project === undefined) return null;
  return {
    slug,
    name: project.slug,
    project: project.slug,
    repo: project.repo ?? null,
    file: project.file ?? null,
    blocks: project.blocks,
    settings: project.settings,
    siblings,
  };
}

/** What a card's form holds, by field: a switch's boolean, the text of a number, a choice. */
export type Values = Record<string, unknown>;

/** A setting's field: its key, without the dots the form would read as a path. */
export function fieldName(key: string): string {
  return key.replaceAll(".", "__");
}

/** A list's items; none: no items. */
export function itemsOf(value: unknown): string[] {
  return Array.isArray(value) ? value.map(String) : [];
}

/** A value as its control holds it; a list, its items (its panel edits it). */
export function fieldValue(setting: Setting, value: unknown): unknown {
  if (setting.kind === "bool") return Boolean(value);
  if (setting.kind === "list") return itemsOf(value);
  return value === null || value === undefined ? "" : String(value);
}

export function initialValues(rows: readonly Setting[]): Values {
  return Object.fromEntries(rows.map((s) => [fieldName(s.key), fieldValue(s, s.value)]));
}

const WHOLE = /^[0-9]+$/;

/**
 * The body of a card's « Save changes »: the values changed, each as its
 * kind, `null` for one taken back to its file's (`cleared`, and still its
 * file's), one `pinned` as it was — or why nothing is sent.
 */
export function changesOf(
  rows: readonly Setting[],
  values: Values,
  cleared: ReadonlySet<string>,
  /** The values chosen as they were shown, to be set all the same (a colour pinned, spec tracerworks-dev#157). */
  pinned: ReadonlySet<string> = new Set(),
): { readonly changes: Record<string, unknown> } | { readonly error: string } {
  const changes: Record<string, unknown> = {};
  for (const s of rows) {
    if (s.kind === "fixed") continue;
    // a list is sent by its panel, whole; the card only takes it back
    if (s.kind === "list") {
      if (cleared.has(s.key)) changes[s.key] = null;
      continue;
    }
    const now = values[fieldName(s.key)];
    const was = fieldValue(s, s.value);
    const back = cleared.has(s.key);
    if (now === was && !back && !pinned.has(s.key)) continue;
    if (back && now === fieldValue(s, s.default)) {
      changes[s.key] = null;
      continue;
    }
    if (s.kind === "int") {
      const text = String(now).trim();
      if (!WHOLE.test(text)) return { error: TEXTS.page.wholeNumber(s.label) };
      changes[s.key] = Number(text);
    } else {
      changes[s.key] = now;
    }
  }
  return { changes };
}

/** A value in words: « On », « 3 tests », « 80 % ». */
export function shown(setting: Setting, value: unknown): string {
  if (setting.kind === "bool") return value ? TEXTS.page.on : TEXTS.page.off;
  if (setting.kind === "list") return TEXTS.page.items(itemsOf(value).length);
  if (value === null || value === undefined) return TEXTS.page.none;
  return setting.unit ? `${String(value)} ${setting.unit}` : String(value);
}

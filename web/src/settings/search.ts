import type { Setting, SettingsJson } from "@/api";
import { shown } from "@/settings/form";
import { MACHINE } from "@/settings/table";
import { TEXTS } from "@/texts";

/**
 * THE SEARCH OF EVERY SETTING (spec tracerworks-dev#123, ticket #129,
 * preview k7), pure: the machine's and each project's, by its title, its
 * phrase or its key — the files' lines too. Each match says its path
 * (« alpha › Waits ») and its value; its row opens its page at its height.
 */

export type Match = {
  /** `machine`, or a project's slug, then the setting's key: unique. */
  readonly id: string;
  readonly setting: Setting;
  /** « alpha › Waits ». */
  readonly where: string;
  readonly value: string;
  /** Its page, at its height. */
  readonly to: string;
};

/** Lower case, without accents: « Réglage » is found by « reglage ». */
function folded(text: string): string {
  return text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
}

export function searchSettings(data: SettingsJson, query: string): Match[] {
  const words = folded(query).split(/\s+/).filter(Boolean);
  if (words.length === 0) return [];
  const scopes = [
    { slug: MACHINE, name: TEXTS.settings.machine, blocks: data.blocks, settings: data.settings },
    ...data.projects.map((p) => ({ slug: p.slug, name: p.slug, blocks: p.blocks, settings: p.settings })),
  ];
  return scopes.flatMap((scope) =>
    scope.settings
      .filter((s) => {
        const text = folded(`${s.label} ${s.description} ${s.key}`);
        return words.every((word) => text.includes(word));
      })
      .map((s) => ({
        id: `${scope.slug} ${s.key}`,
        setting: s,
        where: TEXTS.settings.where(scope.name, scope.blocks.find((b) => b.key === s.block)?.label ?? s.block),
        value: s.kind === "fixed" ? String(s.value) : shown(s, s.value),
        to: `/settings/${scope.slug}?setting=${encodeURIComponent(s.key)}`,
      })),
  );
}

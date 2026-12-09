import { ExternalLink } from "lucide-react";
import { useEffect } from "react";
import { useParams, useSearchParams } from "react-router-dom";

import type { SettingsJson } from "@/api";
import Page from "@/kit/templates/Page";
import { Section } from "@/kit/templates/Section";
import { scopeOf } from "@/settings/form";
import { SettingsCard } from "@/settings/SettingsCard";
import { MACHINE } from "@/settings/table";
import { TEXTS } from "@/texts";
import { useRead } from "@/useRead";

/**
 * `Settings › <project>` AND `Settings › Machine` (spec
 * tracerworks-dev#123, previews k2 to k5): the breadcrumb, its neighbours
 * in a menu; a `Section` per block of `settings.json`, its card of
 * settings; the files' lines last, locked, the project file one click
 * away. `POST /settings` answers the page's new reading. Opened from the
 * search (`?setting=<key>`, ticket #129): at that setting's height, its row
 * marked.
 */
export default function ScopePage() {
  const { slug = MACHINE } = useParams();
  const [query] = useSearchParams();
  const sought = query.get("setting");
  const settings = useRead<SettingsJson>("settings.json");
  const scope = settings.data === null ? null : scopeOf(settings.data, slug);
  const drawn = scope !== null;

  useEffect(() => {
    if (!drawn || sought === null) return;
    const row = [...document.querySelectorAll<HTMLElement>("[data-setting]")].find((r) => r.dataset.setting === sought);
    row?.scrollIntoView?.({ block: "center" });
    // once drawn, once per setting sought: never while the operator scrolls
  }, [drawn, sought, slug]);
  const name = scope?.name ?? (slug === MACHINE ? TEXTS.settings.machine : slug);
  const description =
    slug === MACHINE
      ? TEXTS.page.machineDescription
      : scope?.repo
        ? TEXTS.page.projectDescription(scope.repo)
        : undefined;
  return (
    <Page
      data-page={`settings-${slug}`}
      breadcrumb={[
        { label: TEXTS.settings.title, to: "/settings" },
        {
          label: name,
          menu: (scope?.siblings ?? []).map((s) => ({ label: s.name, to: `/settings/${s.slug}` })),
        },
      ]}
      title={name}
      description={description}
    >
      {settings.error !== null && (
        <p role="alert" className="text-sm text-destructive">
          {TEXTS.settings.unreadable(settings.error)}
        </p>
      )}
      {settings.data === null && settings.error === null && (
        <p className="text-sm text-foreground-lighter">{TEXTS.settings.reading}</p>
      )}
      {settings.data !== null && scope === null && (
        <p role="alert" className="text-sm text-foreground-light">
          {TEXTS.page.noSuchPage(slug)}
        </p>
      )}
      {scope?.blocks.map((block) => {
        const rows = scope.settings.filter((s) => s.block === block.key);
        if (rows.length === 0) return null;
        const file = block.key === "project_file" && scope.file ? scope.file : null;
        return (
          <Section
            key={`${scope.slug}-${block.key}`}
            data-block={block.key}
            title={block.label}
            description={block.description}
            aside={
              file === null ? undefined : (
                <a
                  href={file}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 text-sm text-foreground-light hover:text-foreground"
                >
                  {TEXTS.page.openFile}
                  <ExternalLink size={12} aria-hidden />
                </a>
              )
            }
          >
            <SettingsCard rows={rows} project={scope.project} onSaved={settings.put} sought={sought} />
          </Section>
        );
      })}
    </Page>
  );
}

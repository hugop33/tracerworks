import type { ReactNode } from "react";
import {
  PageSection,
  PageSectionAside,
  PageSectionContent,
  PageSectionDescription,
  PageSectionMeta,
  PageSectionSummary,
  PageSectionTitle,
} from "ui-patterns/PageSection";

import { HEAD, HINT } from "@/kit/compact";

/**
 * A SECTION OF A PAGE (taken from an earlier app built on the kit): its summary on the
 * left — title, sentence, an action —, its content in cards on the right
 * (`PageSection orientation="horizontal"`, Studio's `page-layout-detail.tsx`
 * and `page-layout-settings.tsx`).
 */
export function Section({
  title,
  description,
  aside,
  children,
  ...data
}: {
  readonly title: string;
  readonly description: string;
  readonly aside?: ReactNode;
  readonly children: ReactNode;
  readonly [data: `data-${string}`]: string | undefined;
}) {
  return (
    <PageSection orientation="horizontal" {...data}>
      <PageSectionMeta>
        <PageSectionSummary>
          <PageSectionTitle>{title}</PageSectionTitle>
          <PageSectionDescription>{description}</PageSectionDescription>
        </PageSectionSummary>
        {aside !== undefined && <PageSectionAside>{aside}</PageSectionAside>}
      </PageSectionMeta>
      <PageSectionContent>{children}</PageSectionContent>
    </PageSection>
  );
}

/**
 * A WIDE SECTION (an earlier app's `WideSection`; the Measures mockup of
 * #131): a wide content's section, its title and sentence above, its
 * content under, the page's whole width — the report variant's, Studio's
 * « Usage ». Compact as the old page (spec tracerworks-dev#147): its title a
 * head as Factory's columns' — 11 px, spaced, upper case, a rule under it —,
 * its sentence a hint, the content 10 px under.
 */
export function WideSection({
  title,
  description,
  aside,
  children,
  ...data
}: {
  readonly title: string;
  readonly description?: string;
  readonly aside?: ReactNode;
  readonly children: ReactNode;
  readonly [data: `data-${string}`]: string | undefined;
}) {
  return (
    <PageSection className="gap-[10px] pt-[26px]" {...data}>
      <PageSectionMeta>
        <PageSectionSummary className="gap-[2px]">
          <PageSectionTitle className={`border-b pb-[6px] ${HEAD}`}>{title}</PageSectionTitle>
          {description !== undefined && <PageSectionDescription className={HINT}>{description}</PageSectionDescription>}
        </PageSectionSummary>
        {aside !== undefined && <PageSectionAside>{aside}</PageSectionAside>}
      </PageSectionMeta>
      <PageSectionContent>{children}</PageSectionContent>
    </PageSection>
  );
}

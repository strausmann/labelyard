// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import type { ReactNode } from "react";
import { SECTION_HEADING, SECTION_WIDTH } from "../ui";
import { useSettings } from "./api";
import { SectionForm } from "./SectionForm";

/** A titled block of a settings page. */
export function Section({ title, intro, children, label }: { title: string; intro?: ReactNode; children: ReactNode; label?: string }) {
  return (
    <section aria-label={label ?? title} className={`flex flex-col gap-4 ${SECTION_WIDTH}`}>
      <div>
        <h2 className={SECTION_HEADING}>{title}</h2>
        {intro ? <p className="mt-1 text-ink-2">{intro}</p> : null}
      </div>
      {children}
    </section>
  );
}

/** Waits for the settings list, then hands it on. */
export function WithSettings({ children }: { children: (views: NonNullable<ReturnType<typeof useSettings>["data"]>) => ReactNode }) {
  const { t } = useLingui();
  const settings = useSettings();
  if (settings.isPending) return <p role="status" className="text-ink-2">{t`Loading…`}</p>;
  if (settings.isError || !settings.data) return <p role="alert">{t`The settings could not be loaded.`}</p>;
  return <>{children(settings.data)}</>;
}

export function General() {
  const { t } = useLingui();
  return (
    <Section title={t`General`} intro={t`The name in the title bar, the language new visitors see, and the address of this hub.`}>
      <WithSettings>
        {(views) => (
          <SectionForm
            views={views}
            fields={[
              { key: "general.display_name", label: t`Display name` },
              { key: "general.language", label: t`Language`, choiceLabels: { en: "English", de: "Deutsch" } },
              { key: "general.time_zone", label: t`Time zone`, description: t`An IANA name such as Europe/Berlin.` },
              { key: "general.public_url", label: t`Public URL`, description: undefined },
            ]}
          />
        )}
      </WithSettings>
    </Section>
  );
}

export function Jobs() {
  const { t } = useLingui();
  return (
    <>
      <Section title={t`Jobs`} intro={t`How long finished jobs stay in the history.`}>
        <WithSettings>
          {(views) => <SectionForm views={views} fields={[{ key: "jobs.retention_days", label: t`Keep finished jobs for (days)` }]} />}
        </WithSettings>
      </Section>
      <PrintInbox />
    </>
  );
}

/** The print inbox's limits and where its labels take their data from (spec 6.4, M6, M14). */
function PrintInbox() {
  const { t } = useLingui();
  return (
    <Section title={t`Print inbox`} intro={t`The list of labels that waits for printing, shared by every device and every app that adds to it.`}>
      <WithSettings>
        {(views) => (
          <SectionForm
            views={views}
            fields={[
              { key: "inbox.max_items", label: t`Most labels in the inbox`, description: t`Copies count. An app that would go over this is told the inbox is full.` },
              { key: "inbox.expiry_days", label: t`Remove lines after (days)`, description: t`Lines that were not printed leave the inbox this many days after they were added.` },
              { key: "inbox.expiry_warning_days", label: t`Warn before removal (days)`, description: t`The notification centre and the inbox page warn this many days ahead.` },
              { key: "inbox.idempotency_days", label: t`Remember sent requests for (days)`, description: t`An app that sends the same request twice within this time adds it once.` },
              { key: "inbox.max_image_mib", label: t`Image storage (MiB)`, description: t`All images in the inbox together. An image that would not fit is refused.` },
              {
                key: "inbox.freshness",
                label: t`Data when printing`,
                choiceLabels: {
                  snapshot: t`Stored data`,
                  fresh: t`Current data`,
                  fresh_with_fallback: t`Current data, stored as fallback`,
                },
                choiceHelp: {
                  snapshot: t`Labels print from the data stored with each line. Nothing changes until you accept a refresh.`,
                  fresh: t`Labels print with current data from the source. If the source does not answer, nothing is printed.`,
                  fresh_with_fallback: t`Labels print with current data from the source, or with the stored data if the source does not answer.`,
                },
              },
            ]}
          />
        )}
      </WithSettings>
    </Section>
  );
}

// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { Trans, useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";
import { Button } from "react-aria-components";
import { ImageIcon, InfoIcon, SearchIcon, WarnIcon } from "../../shell/icons";
import { useIsAdmin } from "../integrations/api";
import { PRIMARY_BUTTON, SECONDARY_BUTTON } from "../ui";
import { useAppName } from "./apps";
import { CandidateList } from "./CandidateList";
import { splitByCode } from "./locationFormat";
import type { LocationProblem } from "./useLocationAssets";

const LINK = "text-link underline underline-offset-2 focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-link";
const AS_PRIMARY = `${PRIMARY_BUTTON} gap-2 no-underline focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-link`;
const AS_SECONDARY = `${SECONDARY_BUTTON} no-underline focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-link`;

/** Snipe-IT › Locations › <where this page is>. Locations have no list page of their own: both links lead to Snipe-IT's page, where the search finds them. */
export function Crumbs({ current }: { current: ReactNode }) {
  const { t } = useLingui();
  const appName = useAppName()("snipeit");
  return (
    <nav aria-label={t`Breadcrumb`} className="flex flex-wrap items-center gap-x-2 text-small text-ink-2">
      <Link to="/integrations/$app" params={{ app: "snipeit" }} className="inline-flex min-h-8 items-center text-ink-2 underline underline-offset-2">
        {appName}
      </Link>
      <span aria-hidden="true" className="text-ink-3">›</span>
      <Link to="/integrations/$app" params={{ app: "snipeit" }} className="inline-flex min-h-8 items-center text-ink-2 underline underline-offset-2">
        {t`Locations`}
      </Link>
      <span aria-hidden="true" className="text-ink-3">›</span>
      <span aria-current="page" className="font-bold text-ink">
        {current}
      </span>
    </nav>
  );
}

/** The code inside a bold sentence: as drawn, plain text that wraps. */
const Quoted = ({ children }: { children: ReactNode }) => <span className="[overflow-wrap:anywhere]">{children}</span>;
const Code = ({ children }: { children: ReactNode }) => <code className="break-words font-mono text-ink [overflow-wrap:anywhere]">{children}</code>;

function Note({ tone, children }: { tone: "info" | "warn"; children: ReactNode }) {
  return (
    <div role="note" className={`flex gap-3 rounded-r2 p-3 text-small ${tone === "warn" ? "border border-warn bg-accent-soft" : "bg-info-soft"}`}>
      <span className="mt-0.5 shrink-0">
        {tone === "warn" ? <WarnIcon size={18} /> : <InfoIcon width={18} height={18} className="text-link" />}
      </span>
      <div className="flex min-w-0 flex-col gap-0.5">{children}</div>
    </div>
  );
}

/**
 * Everything the location route can answer instead of the assets, one state each. They are never mixed: only a real
 * search that found nothing says "no location in Snipe-IT has this code", and a Snipe-IT that did not answer never
 * reads as "not found".
 */
export function LocationProblemView({ problem, code, retry }: { problem: LocationProblem; code: string; retry: () => void }) {
  const { t } = useLingui();
  const admin = useIsAdmin();
  const name = useAppName()("snipeit");

  const frame = (heading: string, body: ReactNode, current: ReactNode = code) => (
    <div className="flex flex-col gap-6">
      <Crumbs current={current} />
      <h1 className="break-words text-title font-bold">{heading}</h1>
      {body}
    </div>
  );

  switch (problem.kind) {
    case "not-found":
      return frame(
        t`No location with this code or ID`,
        <>
          <Note tone="info">
            <strong>
              {/* A label printed before the code existed carries the number: the page cannot tell an ID from a code. */}
              <Trans>
                No location in {name} has the code or ID “<Quoted>{code}</Quoted>”.
              </Trans>
            </strong>
            <span>{t`${name} was asked and answered. Check the code on the label, or search for the location by name.`}</span>
          </Note>
          <div className="flex flex-wrap gap-2">
            <Link to="/integrations/$app" params={{ app: "snipeit" }} search={{ q: code }} className={AS_PRIMARY}>
              <SearchIcon width={18} height={18} />
              {t`Search ${name}`}
            </Link>
          </div>
        </>,
        t`Not found`,
      );
    case "invalid":
      return frame(
        t`This is not a location code`,
        <p className="m-0 text-ink-2">
          <Code>{code}</Code> {t`cannot be a ${name} location code. It was not sent to ${name}.`}
        </p>,
      );
    case "several": {
      const row = (c: { id: number; name: string }) => {
        const { code: own, title } = splitByCode(c.name, code);
        return (
          <div className="flex items-center gap-3 p-3">
            <span aria-hidden="true" className="grid size-14 shrink-0 place-items-center rounded-r2 border border-line bg-sunken text-ink-2">
              <ImageIcon width={28} height={28} />
            </span>
            <span className="min-w-0 flex-1">
              <b className="[overflow-wrap:anywhere]">
                {own ? <span className="font-mono">{own}</span> : null}
                {own ? (title ? ` — ${title}` : "") : title}
              </b>
            </span>
            <Link
              to="/loc/$id"
              params={{ id: String(c.id) }}
              aria-label={t`Open ${c.name} (#${c.id})`}
              className={`${AS_SECONDARY} shrink-0`}
            >
              {t`Open`}
            </Link>
          </div>
        );
      };
      return frame(
        t`Which location?`,
        <>
          <p className="m-0 text-ink-2">
            {problem.total <= 2 ? (
              <Trans>
                Two locations in {name} carry the code <Code>{code}</Code>. Choose the one you scanned.
              </Trans>
            ) : (
              <Trans>
                {problem.total} locations in {name} carry the code <Code>{code}</Code>. Choose the one you scanned.
              </Trans>
            )}
          </p>
          <CandidateList candidates={problem.candidates} total={problem.total} renderRow={row} />
        </>,
      );
    }
    case "too-broad":
      return frame(
        t`The code is too short for ${name}`,
        <p className="m-0 text-ink-2">
          {t`This code matches too many locations in ${name} to tell them apart. Scan the label again or use a longer code:`} <Code>{code}</Code>
        </p>,
      );
    case "not-set-up":
      return frame(
        t`${name} is not set up`,
        <>
          <p className="m-0 text-ink-2">{t`${name} is not set up yet, so this location cannot be shown.`}</p>
          {admin ? (
            <Link to="/settings/integrations" className={`w-fit ${LINK}`}>
              {t`Open Settings › Integrations`}
            </Link>
          ) : (
            <p className="m-0 text-ink-2">{t`Ask an admin to set up ${name}.`}</p>
          )}
        </>,
      );
    case "down":
      return frame(
        t`${name} could not be reached`,
        <>
          <Note tone="warn">
            <strong>
              <Trans>
                The location “<Quoted>{code}</Quoted>” could not be looked up.
              </Trans>
            </strong>
            <span>{t`${name} did not answer, so nothing is known about this code. This is not “not found”.`}</span>
          </Note>
          <div className="flex flex-wrap items-center gap-2">
            <Button className={SECONDARY_BUTTON} onPress={retry}>
              {t`Try again`}
            </Button>
            {admin ? (
              <Link to="/settings/integrations/$app/$tab" params={{ app: "snipeit", tab: "connection" }} className={LINK}>
                {t`Open the ${name} connection`}
              </Link>
            ) : null}
          </div>
        </>,
      );
    case "offline":
    case "other":
      return (
        <div className="flex flex-col items-start gap-3">
          <p role="alert" className="m-0">
            {problem.kind === "offline" ? t`The server cannot be reached.` : t`The location could not be loaded.`}
          </p>
          <Button className={SECONDARY_BUTTON} onPress={retry}>
            {t`Try again`}
          </Button>
        </div>
      );
  }
}

// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";
import { Button, Radio } from "react-aria-components";
import { ApiError } from "../../api/client";
import { useRelativeTime } from "../../shell/relativeTime";
import { StatusBadge, type BadgeState } from "../../shell/StatusBadge";
import { SECONDARY_BUTTON } from "../ui";
import type { Connection } from "./api";
import { useAsnErrorText } from "./errors";

const FOCUS = "data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";

export type Tone = "info" | "warn" | "bad" | "ok";

const TONE: Record<Tone, string> = {
  info: "border-transparent bg-info-soft",
  warn: "border-warn bg-sunken",
  bad: "border-bad bg-sunken",
  ok: "border-ok bg-sunken",
};
const TONE_SHAPE: Record<Tone, string> = { info: "text-link", warn: "text-warn", bad: "text-bad", ok: "text-ok" };

/** A note: a shape (never colour alone), a bold first line and the rest. `alert` makes a screen reader read it out at once. */
export function Callout({ tone, title, children, alert, id }: { tone: Tone; title: string; children?: ReactNode; alert?: boolean; id?: string }) {
  const diamond = tone === "warn";
  return (
    <div
      id={id}
      {...(alert ? { role: "alert" } : { role: "note" })}
      data-tone={tone}
      className={`flex min-w-0 items-start gap-3 rounded-r2 border p-4 ${TONE[tone]}`}
    >
      <svg viewBox="0 0 10 10" width="12" height="12" aria-hidden="true" focusable="false" className={`mt-1.5 shrink-0 fill-current ${TONE_SHAPE[tone]}`}>
        {diamond ? <polygon points="5,0 10,5 5,10 0,5" /> : <circle cx="5" cy="5" r="5" />}
      </svg>
      <div className="flex min-w-0 flex-col gap-1">
        <p className="font-bold text-ink [overflow-wrap:anywhere]">{title}</p>
        {children ? <div className="text-ink [overflow-wrap:anywhere]">{children}</div> : null}
      </div>
    </div>
  );
}

/** One choice of a radio group, drawn as a card: a title and a line under it; a disabled card says why in its line. */
export function RadioCard({ value, title, children, isDisabled }: { value: string; title: ReactNode; children?: ReactNode; isDisabled?: boolean }) {
  return (
    <Radio
      value={value}
      isDisabled={isDisabled}
      className={`group flex min-h-11 min-w-0 cursor-default items-start gap-3 rounded-r2 border border-line-strong bg-surface p-3 text-ink transition-colors duration-150 data-[selected]:border-link data-[selected]:bg-info-soft data-[disabled]:border-line data-[disabled]:bg-sunken data-[disabled]:text-ink-2 ${FOCUS}`}
    >
      <span
        aria-hidden="true"
        className="mt-1 size-4 shrink-0 rounded-full border-2 border-line-strong group-data-[selected]:border-[5px] group-data-[selected]:border-link group-data-[disabled]:border-line"
      />
      <span className="flex min-w-0 flex-col gap-0.5">
        <span className="font-bold [overflow-wrap:anywhere]">{title}</span>
        {children ? <span className="text-small text-ink-2 [overflow-wrap:anywhere]">{children}</span> : null}
      </span>
    </Radio>
  );
}

/** "Paperless › Print ASN labels": the first crumb leads to the numbers page. */
export function Crumbs({ here, via }: { here: string; via?: { label: string; to: "/asn" | "/asn/print"; search?: Record<string, string> } }) {
  const { t } = useLingui();
  return (
    <nav aria-label={t`Breadcrumb`} className="text-small text-ink-3">
      <ol className="m-0 flex list-none flex-wrap items-center gap-x-2 p-0">
        <li>
          <Link to="/asn" className="text-link underline underline-offset-2">
            {t`Paperless`}
          </Link>
        </li>
        {via ? (
          <>
            <li aria-hidden="true">›</li>
            <li>
              <Link to={via.to} {...(via.search ? { search: via.search } : {})} className="text-link underline underline-offset-2">
                {via.label}
              </Link>
            </li>
          </>
        ) : null}
        <li aria-hidden="true">›</li>
        <li aria-current="page" className="font-bold text-ink">
          {here}
        </li>
      </ol>
    </nav>
  );
}

/**
 * The connections or the series could not be read: the page says so instead of standing empty, with the hub's reason in words and
 * a way on. A refusal of the key (403) needs another key, so it offers no second try.
 */
export function LoadFailure({ kind, error, onRetry }: { kind: "connections" | "series"; error: unknown; onRetry: () => void }) {
  const { t } = useLingui();
  const errorText = useAsnErrorText();
  if (error instanceof ApiError && error.status === 403) {
    return (
      <Callout tone="bad" alert title={t`This key may not use the ASN pages`}>
        {t`Reading the numbers and printing ASN labels need a print or admin key. Sign in with one, or ask an admin.`}
      </Callout>
    );
  }
  return (
    <Callout tone="bad" alert title={kind === "connections" ? t`The Paperless connections could not be read.` : t`The series could not be read.`}>
      <p>{errorText(error)}</p>
      <Button className={`${SECONDARY_BUTTON} mt-2`} onPress={onRetry}>
        {t`Try again`}
      </Button>
    </Callout>
  );
}

/** A read of Paperless that has gone on for minutes: the page stopped asking and says why, with a way to ask again. */
export function StillReading({ onAsk }: { onAsk: () => void }) {
  const { t } = useLingui();
  return (
    <Callout tone="info" title={t`Paperless is slow to answer`}>
      <p>{t`The numbers of a large archive can take many minutes to read. This page stopped asking by itself.`}</p>
      <Button className={`${SECONDARY_BUTTON} mt-2`} onPress={onAsk}>
        {t`Ask again`}
      </Button>
    </Callout>
  );
}

/** What a key below the print scope reads where the ASN pages would be, the way the settings tell a key that is no admin key. */
export function NeedsPrintKey() {
  const { t } = useLingui();
  return (
    <div className="flex max-w-prose flex-col gap-2">
      <h1 className="text-title font-bold">{t`You need a print key`}</h1>
      <p className="text-ink-2">{t`The ASN pages read the numbers of Paperless and print labels. They need a print or admin key. Sign in with one, or ask an admin.`}</p>
    </div>
  );
}

/**
 * The probe state of a connection in words, as a shape plus a word. `checking` is calm: it is not an error. `brief` is for a
 * place where the name of the connection stands next to it already ("Checking", not "Checking the connection").
 */
export function ConnectionBadge({ connection, brief }: { connection: Connection | undefined; brief?: boolean }) {
  const { t } = useLingui();
  if (!connection) return null;
  const words: Record<Connection["state"], [BadgeState, string]> = {
    connected: ["ok", t`Connected`],
    checking: ["idle", brief ? t`Checking` : t`Checking the connection`],
    not_reachable: ["warn", t`Not reachable`],
    access_denied: ["bad", t`Access denied`],
    error: ["bad", t`Connection error`],
    not_configured: ["idle", t`Not set up`],
  };
  const [state, label] = words[connection.state];
  return <StatusBadge state={state} label={label} />;
}

/**
 * The two warnings a connection can carry, in the words of the job page and of the settings: another connection points to
 * the same Paperless (`address_shared`, on both of them), and the token may not see every document (`visibility`). Both are
 * warnings only; printing stays possible.
 */
export function ConnectionWarnings({ connection }: { connection: Pick<Connection, "address_shared" | "visibility"> | null | undefined }) {
  const { t } = useLingui();
  if (!connection) return null;
  const visibility = connection.visibility;
  return (
    <>
      {connection.address_shared ? (
        <Callout tone="warn" title={t`Another connection points to the same Paperless`}>
          {t`Labelyard keeps the numbers of each connection apart, so a number could be printed twice. Every connection has to be a different Paperless: change or remove one of the addresses. Printing stays possible.`}
        </Callout>
      ) : null}
      {visibility === "hidden_documents" || visibility === "unverified" ? (
        <Callout tone="warn" title={visibility === "hidden_documents" ? t`This token does not see every document` : t`It is not known whether this token sees every document`}>
          {visibility === "hidden_documents"
            ? t`A number that a hidden document holds can look free. Use a user in Paperless who sees all documents. Printing stays possible.`
            : t`Labelyard could not check it. A number that a hidden document holds can look free. Printing stays possible.`}
        </Callout>
      ) : null}
    </>
  );
}

/** "Checked just now" / "checked 2 min ago": the relative phrase of the shell, in lower case so it reads as part of a sentence. */
export function useAgo(iso: string | null): string {
  const phrase = useRelativeTime(iso ?? "");
  return phrase.text === "" ? "" : phrase.text.charAt(0).toLocaleLowerCase() + phrase.text.slice(1);
}

export const LINK = "text-link underline underline-offset-2";
/** A link that stands on a line of its own (the way out of a note): 44 px tall to touch, like the buttons. */
export const LINK_LINE = `${LINK} inline-flex min-h-11 items-center`;

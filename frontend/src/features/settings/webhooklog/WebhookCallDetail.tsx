// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { getRouteApi, Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { Button } from "react-aria-components";
import { ApiError } from "../../../api/client";
import { StatusBadge } from "../../../shell/StatusBadge";
import { useRelativeTime } from "../../../shell/relativeTime";
import { PANEL, PRIMARY_BUTTON, SECONDARY_BUTTON } from "../../ui";
import { ModalDialog } from "../controls";
import { Breadcrumb } from "../rules/parts";
import { canOfferReplay, useCall, useReplay, type CallDetail } from "./api";
import { outcomeBadge, useLogWords } from "./words";

const route = getRouteApi("/settings/webhook-log/$call");
const LINK = "text-link underline underline-offset-2";

/** Text only: JSON for a parsed payload, the string itself otherwise. The box scrolls; it never widens the page. */
function TextBox({ text, label }: { text: string; label: string }) {
  return (
    <pre aria-label={label} className="max-h-96 max-w-full overflow-auto whitespace-pre-wrap break-words rounded-r2 bg-sunken p-3 font-mono text-small">
      {text}
    </pre>
  );
}

/**
 * Control, bidirectional and invisible characters of a stored payload, which the log keeps as the sender wrote it. `JSON.stringify`
 * escapes the C0 controls but not the C1 controls, the bidi marks (U+202A to U+202E, U+2066 to U+2069), zero-width and formatting
 * characters, the byte order mark or the tag characters: one of them could reorder what the operator reads.
 */
// eslint-disable-next-line no-control-regex -- the characters to find are the point
const HIDDEN = /[\u0000-\u0008\u000b-\u001f\u007f-\u009f\u061c\u200b\u200e\u200f\u2028-\u202e\u2060-\u2069\ufeff\u{e0000}-\u{e007f}]/gu;

/** Each hidden character as its `\uXXXX` escape (a character above the BMP as its surrogate pair), so the box shows text only. */
export const visible = (text: string): string =>
  text.replace(HIDDEN, (ch) =>
    Array.from({ length: ch.length }, (_, i) => `\\u${ch.charCodeAt(i).toString(16).padStart(4, "0")}`).join(""),
  );

export const payloadText = (payload: unknown): string => visible(typeof payload === "string" ? payload : (JSON.stringify(payload, null, 2) ?? ""));

/** The hub's answer is stored as the text it sent; JSON is laid out, anything else shown as it is. */
function answerText(body: string): string {
  try {
    return JSON.stringify(JSON.parse(body), null, 2);
  } catch {
    return body;
  }
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[6rem_minmax(0,1fr)] gap-3 py-1">
      <dt className="text-small text-ink-2">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </div>
  );
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section aria-label={title} className={`${PANEL} flex min-w-0 flex-col gap-3`}>
      <h3 className="text-section font-bold">{title}</h3>
      {children}
    </section>
  );
}

function Became({ call }: { call: CallDetail }) {
  const { t } = useLingui();
  const words = useLogWords();
  const { items, jobs } = call.produced;
  return (
    <Card title={t`What became of it`}>
      {items.length === 0 && jobs.length === 0 ? (
        <p>{call.http_status >= 400 ? t`No job and no inbox line: the call was refused before anything was made.` : t`No job and no inbox line were made.`}</p>
      ) : null}
      {items.length > 0 ? (
        <ul className="flex flex-col gap-1">
          {items.map((item) => (
            <li key={item.id} className="font-bold">{words.line(item.state)}</li>
          ))}
        </ul>
      ) : null}
      {items.some((i) => i.state === "parked" || i.state === "claimed") ? (
        <Link to="/inbox" className={LINK}>
          {t`Open the print inbox`}
        </Link>
      ) : null}
      {jobs.map((job) => {
        const sheet = job.sheet_code ? (job.cells && job.cells.length > 0 ? `${job.sheet_code}, ${words.cellsText(job.cells)}` : job.sheet_code) : null;
        return (
          <div key={job.id} className="flex flex-col gap-0.5">
            {sheet && job.state === "done" ? <p className="font-bold">{t`Printed on sheet ${sheet}`}</p> : null}
            <Link to="/jobs/$jobId" params={{ jobId: job.id }} className={LINK}>
              {t`Job ${job.id.slice(0, 4)}…${job.id.slice(-2)}`}
            </Link>
            <span className="text-small text-ink-2">{sheet ? t`Sheet ${sheet} · ${words.job(job.state)}` : words.job(job.state)}</span>
          </div>
        );
      })}
    </Card>
  );
}

/** The replay action of a call refused for a configuration reason: asks first, because it can print. */
function ReplayAction({ call }: { call: CallDetail }) {
  const { t } = useLingui();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const replay = useReplay(call.id);
  const message = (error: unknown): string => {
    const code = error instanceof ApiError ? error.code : null;
    if (code === "replay_already_done") return t`This call was replayed already.`;
    if (code === "replay_not_possible") return t`The stored payload is not complete enough to replay.`;
    if (code === "replay_not_allowed") return t`This call cannot be replayed.`;
    return t`The replay could not be started.`;
  };
  return (
    <>
      <Button onPress={() => (replay.reset(), setOpen(true))} className={SECONDARY_BUTTON}>
        {t`Replay this call`}
      </Button>
      <ModalDialog title={t`Replay this call?`} alert isOpen={open} onClose={() => !replay.isPending && setOpen(false)}>
        <p>{t`The stored payload is run through the rules as they are now, as if Grocy had sent it again. If a rule says “print now”, it prints. The result is a new record in the log, linked to this one.`}</p>
        <div role="note" className="rounded-r2 border border-line bg-sunken p-3 text-small">
          <b>{t`Check first`}</b> {t`This call was refused (${call.reason ?? ""}). Make sure the cause is fixed. Grocy may have sent this label again since; replaying then prints it twice.`}
        </div>
        {replay.isError ? (
          <p role="alert" className="font-bold text-bad">
            {message(replay.error)}
          </p>
        ) : null}
        <div className="flex flex-wrap gap-3">
          <Button onPress={() => setOpen(false)} isDisabled={replay.isPending} className={SECONDARY_BUTTON}>
            {t`Cancel`}
          </Button>
          <Button
            isDisabled={replay.isPending}
            onPress={() =>
              replay.mutate(undefined, {
                onSuccess: (created) => {
                  setOpen(false);
                  void navigate({ to: "/settings/webhook-log/$call", params: { call: created.id } });
                },
              })
            }
            className={PRIMARY_BUTTON}
          >
            {t`Replay call`}
          </Button>
        </div>
      </ModalDialog>
    </>
  );
}

export function WebhookCallRoute() {
  const { t } = useLingui();
  const words = useLogWords();
  const { call: id } = route.useParams();
  const query = useCall(id);
  const call = query.data;
  const when = useRelativeTime(call?.received_at ?? "");
  const crumbs = [{ label: t`Settings`, to: "/settings" as const }, { label: t`Webhook log`, to: "/settings/webhook-log" as const }, { label: when.text || t`Call` }];

  if (query.isPending) return <p role="status">{t`Loading…`}</p>;
  if (query.isError || call === undefined) {
    const missing = query.error instanceof ApiError && query.error.status === 404;
    return (
      <div className="flex flex-col gap-4">
        <Breadcrumb items={crumbs} />
        <p role="alert" className="font-bold text-bad">
          {missing ? t`This call is not in the log (any more).` : t`The call could not be loaded.`}
        </p>
      </div>
    );
  }

  const time = new Date(call.received_at).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <Breadcrumb items={crumbs} />
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-title font-bold">{t`Call ${time}`}</h2>
        <span className="font-mono text-lg font-bold">{call.http_status}</span>
        <StatusBadge state={outcomeBadge(call.outcome)} label={words.outcome(call.outcome)} />
        {canOfferReplay(call) ? (
          <span className="ml-auto">
            <ReplayAction call={call} />
          </span>
        ) : null}
      </div>
      {call.reason ? <p className="font-bold">{call.integration === "kept" ? words.keptReason(call.reason) : words.reason(call.reason)}</p> : null}
      {call.replayed_by ? (
        <p className="text-ink-2">
          {t`This call was replayed.`}{" "}
          <Link to="/settings/webhook-log/$call" params={{ call: call.replayed_by }} className={LINK}>
            {t`Open the replay`}
          </Link>
        </p>
      ) : null}
      {call.replay_of ? (
        <p className="text-ink-2">
          {t`A replay of an earlier call.`}{" "}
          <Link to="/settings/webhook-log/$call" params={{ call: call.replay_of }} className={LINK}>
            {t`Open the first call`}
          </Link>
        </p>
      ) : null}

      <div className="grid min-w-0 gap-4 lg:grid-cols-2">
        <div className="flex min-w-0 flex-col gap-4">
          <Card title={t`What the call carried`}>
            <p className="text-small text-ink-2">{t`Shown as text. Fields named token, key, secret, signature or password are replaced before anything is stored.`}</p>
            {call.payload === null || call.payload === undefined ? <p>{t`No payload was recorded for this call.`}</p> : <TextBox label={t`Payload`} text={payloadText(call.payload)} />}
            {call.payload_truncated ? <p className="text-small font-bold">{t`Only the start of the payload was stored.`}</p> : null}
            {call.dropped_fields > 0 ? <p className="text-small">{plural(call.dropped_fields, { one: "# field not recorded", other: "# fields not recorded" })}</p> : null}
            {call.redacted_paths.length > 0 ? (
              <p className="text-small">
                <b>{t`Replaced:`}</b> {call.redacted_paths.map((p, i) => (
                  <span key={p}>
                    {i > 0 ? ", " : ""}
                    <code className="font-mono">{p}</code>
                  </span>
                ))}
              </p>
            ) : null}
          </Card>
          <Card title={t`What the hub answered`}>
            {call.response_body ? <TextBox label={t`Answer`} text={answerText(call.response_body)} /> : <p>{t`The answer was not recorded.`}</p>}
          </Card>
        </div>
        <div className="flex min-w-0 flex-col gap-4">
          <Card title={t`The call`}>
            <dl>
              <Row label={t`Received`}>{when.full}</Row>
              <Row label={t`Route`}>
                <span className="font-mono text-small">{call.route}</span>
                {call.query ? <span className="block font-mono text-small">?{call.query}</span> : null}
              </Row>
              <Row label={t`Key`}>{call.key_name ?? t`No key`}</Row>
              <Row label={t`From`}>{[call.source_ip, call.user_agent].filter(Boolean).join(" · ") || "-"}</Row>
              <Row label={t`Content`}>{[call.content_type, call.body_bytes === null ? null : t`${call.body_bytes} bytes`].filter(Boolean).join(" · ") || "-"}</Row>
              {call.rule_id ? (
                <Row label={t`Rule`}>
                  <Link to="/settings/rules" className={LINK}>
                    {call.rule_name ?? t`A print rule decided; see Print rules`}
                  </Link>
                </Row>
              ) : null}
              <Row label={t`Time`}>{t`${call.duration_ms} ms`}</Row>
            </dl>
          </Card>
          <Became call={call} />
        </div>
      </div>
    </div>
  );
}

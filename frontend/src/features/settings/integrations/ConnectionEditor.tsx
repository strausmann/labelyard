// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useEffect, useId, useImperativeHandle, useRef, useState, type RefObject } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Button } from "react-aria-components";
import { ApiError, apiFetch } from "../../../api/client";
import type { Connection } from "../../asn/api";
import { useAsnErrorText } from "../../asn/errors";
import { Callout } from "../../asn/parts";
import { PANEL, SECONDARY_BUTTON } from "../../ui";
import {
  settingsKey,
  useConnectionDetail,
  useCreateConnection,
  usePatchConnection,
  useProbeConnection,
  useSaveSettings,
  useTestIntegration,
  type ConnectionDetail,
  type ConnectionPatch,
  type ProbeIn,
  type SettingView,
} from "../api";
import { sameUrl, useSettingsDraft } from "../draft";
import { SettingField } from "../SettingField";
import { addressMoved, slugOf } from "./connectionDraft";
import { EditorBar, ProbeLine, type ProbeResult } from "./EditorBar";
import { NOTE_BOX, revealPanel, useEditorEntry, useFocusFirstError, useShowNote, type EditorHandle, type EditorState, type Saved } from "./editorKit";
import { EditorField, NotSaved, TextChange } from "./fields";
import { hubText } from "./hubText";
import { answerLost, changedMeanwhile, conflictKey, readConnectionNow, type Meanwhile } from "./saveCheck";

const FOCUS = "data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";
export const DANGER_LINK = `press inline-flex min-h-11 items-center px-2 text-small font-bold text-bad underline underline-offset-2 ${FOCUS}`;

/** What every editor of a connection is handed by the page. */
export interface EditorProps {
  handle: RefObject<EditorHandle | null>;
  onState: (state: EditorState) => void;
  onSaved: (saved?: Saved) => void;
  onCancel: () => void;
}

const NAME_KEY = "integrations.paperless.name";
const URL_KEY = "integrations.paperless.url";
const TOKEN_KEY = "integrations.paperless.token";
const TIMEOUT_KEY = "integrations.paperless.timeout";
const PREFIX_KEY = "integrations.paperless.asn_prefix";
const STALE_KEY = "integrations.paperless.asn_stale_days";

/** The words shared by both editors: what each field is and what it says under it. */
function useCopy() {
  const { t } = useLingui();
  return {
    name: t`Name`,
    url: t`Address the hub uses`,
    token: t`Token`,
    timeout: t`Timeout (seconds)`,
    prefix: t`Label prefix`,
    stale: t`Days until a printed number is listed as not scanned`,
    urlHint: t`The base address of Paperless, without /api, for example https://paperless.example.invalid. Internal. Only admins see this address.`,
    tokenHint: t`The API token of a Paperless user who sees all documents. The hub only reads with it.`,
    tokenOld: t`This token is saved for the old address. Enter it again to use the new address.`,
    prefixHint: t`What every label of this connection starts with. It has to be the barcode prefix Paperless reads (PAPERLESS_CONSUMER_ASN_BARCODE_PREFIX).`,
    notANumber: t`Enter a number.`,
  };
}

/**
 * An editor of one connection that is not `default`: its fields are the connection's own (`PATCH` / `POST` of the connection
 * routes), and it can be deleted. `null` adds a new one. The token is write-only: the field starts empty, says whether one is
 * saved, and is empty again once the save is known to have worked.
 */
export function ConnectionEditor({ connectionId, connections, onDelete, ...rest }: EditorProps & { connectionId: string | null; connections: readonly Connection[]; onDelete: (detail: ConnectionDetail) => void }) {
  const { t } = useLingui();
  const detail = useConnectionDetail(connectionId);
  if (connectionId === null) return <ConnectionForm detail={null} connections={connections} onDelete={onDelete} {...rest} />;
  if (detail.isPending) return <p role="status" className="text-ink-2">{t`Loading…`}</p>;
  // A later read that failed (the network dropped) leaves the form and what is typed in it alone: only "no answer at all" ends it.
  if (detail.data === undefined && detail.isError) {
    return (
      <div className="flex flex-col gap-3">
        <p role="alert">{t`The connection could not be loaded.`}</p>
        <div>
          <Button onPress={rest.onCancel} className={SECONDARY_BUTTON}>
            {t`Cancel`}
          </Button>
        </div>
      </div>
    );
  }
  return <ConnectionForm detail={detail.data!} connections={connections} onDelete={onDelete} {...rest} />;
}

interface Draft {
  name: string;
  url: string;
  token: string;
  timeout: string;
  prefix: string;
  staleDays: string;
}

const NEW_CONNECTION: Draft = { name: "", url: "", token: "", timeout: "5", prefix: "ASN", staleDays: "30" };

const parseNumber = (text: string): number | null => {
  const trimmed = text.trim();
  if (trimmed === "") return null;
  const value = Number(trimmed);
  return Number.isFinite(value) ? value : null;
};

/** An address without the space and the closing slash a person may type: two spellings of one place compare equal. */
const bareAddress = (address: string): string => address.trim().replace(/\/+$/, "");

/**
 * What the person is told about a save whose answer did not come: it is not known (the list could not be read), the list shows it
 * was not saved, or only a token was sent and a token is the one thing no list shows.
 */
export type Outcome = "unknown" | "not_saved" | "token_unknown";

/** The saved connection holds what was typed: the name (as the hub cleans it), the address, the prefix and the numbers (the token cannot be compared). */
const holds = (saved: ConnectionDetail, typed: Draft, timeout: number, stale: number): boolean =>
  saved.name === hubText(typed.name) && sameUrl(saved.url, typed.url) && saved.prefix === typed.prefix && saved.timeout === timeout && saved.stale_days === stale;

function ConnectionForm({ detail, connections, onDelete, handle, onState, onSaved, onCancel }: EditorProps & { detail: ConnectionDetail | null; connections: readonly Connection[]; onDelete: (detail: ConnectionDetail) => void }) {
  const { t } = useLingui();
  const copy = useCopy();
  const asnError = useAsnErrorText();
  const panel = useEditorEntry();
  const headingId = useId();
  const name = detail?.name ?? "";
  const [initial] = useState<Draft>(() =>
    detail ? { name: detail.name, url: detail.url, token: "", timeout: String(detail.timeout), prefix: detail.prefix, staleDays: String(detail.stale_days) } : NEW_CONNECTION,
  );
  const [draft, setDraft] = useState<Draft>(initial);
  const [refusal, setRefusal] = useState<ApiError | null>(null);
  const [result, setResult] = useState<ProbeResult | null>(null);
  // A save whose answer was lost: nobody knows whether it was saved. A second Save first asks the list; it never creates a second entry by itself.
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const uncertain = useRef(false);
  // Another admin changed what this form is about to overwrite: said before it is sent, and sent only when the person presses Save again.
  const [conflict, setConflict] = useState<Meanwhile[] | null>(null);
  const seen = useRef<string | null>(null);
  const [gone, setGone] = useState(false);
  const notes = useShowNote(outcome ?? conflict ?? gone);
  const create = useCreateConnection();
  const patch = usePatchConnection(detail?.id ?? "");
  const probe = useProbeConnection();
  const saving = create.isPending || patch.isPending;
  useFocusFirstError(panel, refusal);

  // The token is sent as the Paperless user pasted it, without the space or the line break a paste can carry along.
  const token = draft.token.trim();
  const moved = detail !== null && addressMoved(draft.url, initial.url);
  // A new connection needs its token; so does one whose address moved: it is sent to the address it was saved for only.
  const tokenNeeded = detail === null || moved;
  const tokenMissing = tokenNeeded && token === "";
  const timeout = parseNumber(draft.timeout);
  const stale = parseNumber(draft.staleDays);
  const staleWhole = stale !== null && Number.isInteger(stale);
  const changed =
    detail === null
      ? draft.name !== "" || draft.url !== "" || draft.token !== "" || draft.timeout !== initial.timeout || draft.prefix !== initial.prefix || draft.staleDays !== initial.staleDays
      : draft.name !== initial.name || moved || token !== "" || draft.timeout !== initial.timeout || draft.prefix !== initial.prefix || draft.staleDays !== initial.staleDays;
  const canSave = !gone && changed && draft.name.trim() !== "" && draft.url.trim() !== "" && !tokenMissing && timeout !== null && staleWhole;
  const prefixChanged = detail !== null && draft.prefix !== initial.prefix;

  const set = (next: Partial<Draft>) => {
    setRefusal(null);
    setResult(null);
    setOutcome(null);
    setConflict(null);
    // The person edited after the note: what the next Save would overwrite is a new question, so the note comes again.
    seen.current = null;
    setDraft((current) => ({ ...current, ...next }));
  };

  /** The slug of a new connection: made once, so a second attempt asks for the same entry and the hub refuses a copy. */
  const slug = useRef<string | null>(null);

  /**
   * The fields this save would send, with what each was, is now on the server and is typed. A token is bound to the address the
   * person saw: when one is sent, the address is compared too, moved by this person or not (`bound`: it is no part of the check
   * after a lost answer, where only what the person changed counts).
   */
  const outgoing = (fresh: ConnectionDetail) => {
    const fields: { field: string; was: string; now: string; typed: string; bound?: true }[] = [];
    if (draft.name !== initial.name) fields.push({ field: copy.name, was: initial.name, now: fresh.name, typed: hubText(draft.name) });
    if (moved) fields.push({ field: copy.url, was: initial.url, now: fresh.url, typed: draft.url.trim() });
    else if (token !== "") fields.push({ field: copy.url, was: bareAddress(initial.url), now: bareAddress(fresh.url), typed: bareAddress(draft.url), bound: true });
    if (draft.timeout !== initial.timeout) fields.push({ field: copy.timeout, was: initial.timeout, now: String(fresh.timeout), typed: String(timeout) });
    if (draft.prefix !== initial.prefix) fields.push({ field: copy.prefix, was: initial.prefix, now: fresh.prefix, typed: draft.prefix });
    if (draft.staleDays !== initial.staleDays) fields.push({ field: copy.stale, was: initial.staleDays, now: String(fresh.stale_days), typed: String(stale) });
    return fields;
  };

  const doSave = async (): Promise<boolean> => {
    if (!canSave || saving || timeout === null || stale === null) return false;
    setRefusal(null);
    setOutcome(null);
    // The read before the write failed: the address that goes with a token is then the only guard, and it is said afterwards.
    let readFailed = false;
    try {
      if (detail !== null) {
        const found = await readConnectionNow(detail.id);
        if (found.kind === "gone") {
          setGone(true);
          return false;
        }
        readFailed = found.kind === "unknown";
        if (found.kind === "found") {
          const meanwhile = changedMeanwhile(outgoing(found.value));
          if (meanwhile.length > 0 && seen.current !== conflictKey(meanwhile)) {
            // Said first; the same press on Save again, over the same state, is the person's decision.
            seen.current = conflictKey(meanwhile);
            setConflict(meanwhile);
            return false;
          }
        }
      } else if (uncertain.current) {
        // The first attempt may have been saved: look, and never send a second copy while it may exist.
        const found = await readConnectionNow(slug.current ?? "");
        if (found.kind === "found" && holds(found.value, draft, timeout, stale)) return finish(true);
        if (found.kind === "unknown") {
          setOutcome("unknown");
          return false;
        }
      }
      if (detail === null) {
        slug.current ??= slugOf(
          draft.name,
          connections.map((c) => c.id),
        );
        await create.mutateAsync({
          slug: slug.current,
          name: draft.name.trim(),
          url: draft.url.trim(),
          token,
          timeout,
          prefix: draft.prefix,
          stale_days: stale,
        });
      } else {
        const body: ConnectionPatch = {};
        if (draft.name !== initial.name) body.name = draft.name.trim();
        // A token always travels with the address the form shows, in the same request: the hub binds the two, also when the
        // read above failed or the address was moved between that read and this save.
        if (moved || token !== "") body.url = draft.url.trim();
        if (token !== "") body.token = token;
        if (draft.timeout !== initial.timeout) body.timeout = timeout;
        if (draft.prefix !== initial.prefix) body.prefix = draft.prefix;
        if (draft.staleDays !== initial.staleDays) body.stale_days = stale;
        await patch.mutateAsync(body);
      }
      return finish(false, readFailed && !moved && token !== "" ? draft.url.trim() : undefined);
    } catch (error) {
      if (error instanceof ApiError && !answerLost(error)) {
        setRefusal(error);
        return false;
      }
      return afterLostAnswer(timeout, stale);
    } finally {
      // The mutation held the typed token; it is dropped now, not when the form is.
      create.reset();
      patch.reset();
    }
  };

  /** The write ended: the token is gone from the form with the form. */
  const finish = (verified: boolean, address?: string): boolean => {
    onSaved(verified ? { verified: true } : address ? { address } : undefined);
    return true;
  };

  /** The answer of a write never came: the list says whether it was saved. */
  const afterLostAnswer = async (timeoutNow: number, staleNow: number): Promise<boolean> => {
    uncertain.current = true;
    const found = await readConnectionNow(detail?.id ?? slug.current ?? "");
    const sent = found.kind === "found" && detail !== null ? outgoing(found.value).filter((f) => f.bound !== true) : [];
    // A save that changed nothing the list can show (only the token) cannot be compared: it stays "not known".
    if (found.kind === "found" && (detail === null ? holds(found.value, draft, timeoutNow, staleNow) : sent.length > 0 && sent.every((f) => f.now === f.typed))) return finish(true);
    if (found.kind === "found" && detail !== null && sent.length === 0) {
      // Only the token was sent: the list was read and shows nothing of a token, so the page cannot tell, and says exactly that.
      setOutcome("token_unknown");
      return false;
    }
    setOutcome(found.kind === "unknown" ? "unknown" : "not_saved");
    return false;
  };
  useImperativeHandle(handle, () => ({ save: doSave, reveal: () => revealPanel(panel) }));
  useEffect(() => onState({ dirty: changed, canSave }), [changed, canSave, onState]);

  const errors: Partial<Record<"name" | "url" | "token" | "timeout" | "prefix" | "stale_days", string>> = {};
  let line: string | null = null;
  if (timeout === null && draft.timeout.trim() !== "") errors.timeout = copy.notANumber;
  if (draft.staleDays.trim() !== "" && !staleWhole) errors.stale_days = copy.notANumber;
  if (refusal) {
    const field = refusal.errorDetail?.field;
    switch (refusal.code) {
      case "paperless_token_required":
        errors.token = t`The address changed: enter the token again so that it is only sent to the new address.`;
        break;
      case "paperless_connection_address_in_use":
        errors.url = t`Another connection already points to this address. Every connection must be a different Paperless.`;
        break;
      case "paperless_connection_exists":
      case "paperless_connection_slug_reserved":
        errors.name = t`A connection with a similar name exists. Choose another name.`;
        break;
      case "paperless_connection_limit":
        line = t`The hub holds the most connections it can. Remove one you no longer use, then add this one.`;
        break;
      case "asn_invalid_value":
        // The rule that was broken, in words: a value "not allowed" does not say what to change.
        if (field === "url") errors.url = t`This is not a valid address.`;
        else if (field === "name") errors.name = t`Enter a name of 1 to 64 characters.`;
        else if (field === "prefix")
          // The hub refuses a prefix for its length or for its characters (visible ASCII, no space): each gets its own words.
          errors.prefix = /[^!-~]/.test(draft.prefix)
            ? t`A prefix may only hold visible letters, digits and signs: no spaces and no accents. Paperless reads it from the barcode.`
            : t`Enter a prefix of up to 32 characters, the one Paperless reads.`;
        else if (field === "stale_days") errors.stale_days = t`Enter a whole number of days from 1 to 3650.`;
        else if (field === "timeout") errors.timeout = t`This is not a usable timeout. Enter the seconds the hub waits for Paperless, for example 5.`;
        else if (field === "token") errors.token = t`This token is not accepted. Paste only the token, with nothing around it.`;
        else line = asnError(refusal);
        break;
      default:
        line = asnError(refusal);
    }
  }
  const shown = Object.keys(errors).length;

  const body: ProbeIn = {};
  // The test sends the typed token to the address the form shows, never to whatever the hub holds now.
  if (moved || token !== "") body.url = draft.url.trim();
  if (token !== "") body.token = token;
  if (draft.timeout !== initial.timeout && timeout !== null) body.timeout = timeout;
  const canTest = detail !== null && !(moved && tokenMissing) && timeout !== null;
  const runTest = () =>
    detail &&
    probe.mutate({ id: detail.id, ...(Object.keys(body).length > 0 ? { body } : {}) }, { onSuccess: (answer) => setResult(answer) });

  const tokenPlaceholder = detail === null ? undefined : detail.token_state === "ok" ? t`Saved — enter a new value to replace` : detail.token_state === "undecryptable" ? t`Enter it again` : t`Not set`;

  return (
    <>
      <section ref={panel} aria-labelledby={headingId} className={`${PANEL} flex flex-col gap-5`}>
        <h3 id={headingId} className="text-section font-bold [overflow-wrap:anywhere]">
          {detail ? t`Edit connection “${name}”` : t`Add Paperless connection`}
        </h3>
        {detail === null ? <p className="text-ink-2">{t`Every connection must be a different Paperless. Two connections to one Paperless would keep separate numbers, so one number could be printed twice.`}</p> : null}
        <div className="grid items-start gap-5 md:grid-cols-2">
          <EditorField label={copy.name} value={draft.name} onChange={(name) => set({ name })} error={errors.name} />
          <EditorField label={copy.url} value={draft.url} onChange={(url) => set({ url })} type="url" mono inputMode="url" error={errors.url} hint={copy.urlHint} />
          <EditorField
            label={copy.token}
            value={draft.token}
            onChange={(token) => set({ token })}
            type="password"
            autoComplete="new-password"
            {...(tokenPlaceholder ? { placeholder: tokenPlaceholder } : {})}
            required={tokenNeeded}
            error={errors.token}
            hint={moved ? copy.tokenOld : copy.tokenHint}
          />
          <EditorField label={copy.timeout} value={draft.timeout} onChange={(next) => set({ timeout: next })} inputMode="decimal" error={errors.timeout} />
          <EditorField label={copy.prefix} value={draft.prefix} onChange={(prefix) => set({ prefix })} mono error={errors.prefix} hint={copy.prefixHint} />
          <EditorField label={copy.stale} value={draft.staleDays} onChange={(staleDays) => set({ staleDays })} inputMode="numeric" error={errors.stale_days} />
        </div>
        {prefixChanged ? <TextChange /> : null}
        <div ref={notes} className={`flex flex-col gap-5 empty:hidden ${NOTE_BOX}`}>
          {gone ? (
            <Callout tone="bad" alert title={t`This connection was removed`}>
              {t`Someone else deleted this connection while you were editing it, so your entries cannot be saved. Cancel to close the form.`}
            </Callout>
          ) : null}
          {conflict ? <ConflictNote found={conflict} kind="connection" /> : null}
          {outcome ? <LostAnswer outcome={outcome} onTest={canTest && !probe.isPending ? () => void runTest() : undefined} /> : null}
        </div>
        {line ? (
          <p role="alert" className="text-ink">
            {line}
          </p>
        ) : null}
        {refusal && shown > 0 ? <NotSaved count={shown} /> : null}
        {result ? <ProbeLine result={result} listVisibility={detail?.visibility ?? null} /> : null}
        {probe.isError ? <p role="alert">{asnError(probe.error, t`The test could not be run.`)}</p> : null}
        {detail === null ? <p className="text-small text-ink-2">{t`A new connection can be tested once it is saved.`}</p> : null}
        <div className="flex flex-wrap items-center gap-3">
          <Button onPress={onCancel} className={SECONDARY_BUTTON}>
            {t`Cancel`}
          </Button>
          {detail ? (
            <Button onPress={() => onDelete(detail)} className={DANGER_LINK}>
              {t`Delete connection`}
            </Button>
          ) : null}
        </div>
      </section>
      <EditorBar dirty={changed} canSave={canSave} saving={saving} onSave={() => void doSave()} onTest={() => void runTest()} testing={probe.isPending} canTest={canTest} />
    </>
  );
}

/**
 * The answer of a save did not come: what is known, and what the person can do. A save of the token alone cannot be read back
 * from any list, so it says that, and offers the test (`onTest`) that tries the token typed.
 */
export function LostAnswer({ outcome, onTest }: { outcome: Outcome; onTest?: (() => void) | undefined }) {
  const { t } = useLingui();
  if (outcome === "token_unknown") {
    return (
      <Callout tone="warn" alert title={t`The server did not answer`}>
        <p>{t`The new token may have been stored. This page cannot see whether the new token was stored, because a token is never shown again. Test connection tries the token you typed. Save again to be sure. Your entries are kept.`}</p>
        {onTest ? (
          <Button onPress={onTest} className={`${SECONDARY_BUTTON} mt-2`}>
            {t`Test connection`}
          </Button>
        ) : null}
      </Callout>
    );
  }
  return outcome === "unknown" ? (
    <Callout tone="warn" alert title={t`The server did not answer`}>
      {t`It may have saved this. The list could not be read to check, so look at it before you save again. Your entries are kept.`}
    </Callout>
  ) : (
    <Callout tone="warn" alert title={t`The server did not answer`}>
      {t`The list does not show this entry, so it was not saved. Your entries are kept: save again.`}
    </Callout>
  );
}

/**
 * Another admin changed what is about to be overwritten: which fields, what they are now, and what the next press does. Each
 * noun and each press has its own sentence, so no word is put into a sentence that another language has to bend around.
 */
export function ConflictNote({ found, kind, action = "save" }: { found: readonly Meanwhile[]; kind: "connection" | "series"; action?: "save" | "test" }) {
  const { t } = useLingui();
  // What it is now, and what the form was opened with: both are named, so the person sees where a token would go and where it was meant to go.
  const changes = found.map((f) => t`${f.field}: “${f.now}” (your form was opened with “${f.was}”)`).join("; ");
  return (
    <Callout tone="warn" alert title={t`Changed meanwhile`}>
      {action === "test"
        ? t`Someone else changed this connection since you opened the form: ${changes}. Test connection again to send your token there anyway, or Cancel.`
        : kind === "series"
          ? t`Someone else changed this series since you opened the form: ${changes}. Save again to replace their change with yours, or Cancel to keep it.`
          : t`Someone else changed this connection since you opened the form: ${changes}. Save again to replace their change with yours, or Cancel to keep it.`}
    </Callout>
  );
}

/**
 * The editor of the connection `default`: its address, token and timeout are settings of the hub (the same settings as
 * before, with the same locks of the container), and so are its name, its prefix and the days. It is saved with the settings.
 */
export function DefaultConnectionEditor({ views, handle, onState, onSaved, onCancel }: EditorProps & { views: SettingView[] }) {
  const { t } = useLingui();
  const copy = useCopy();
  const asnError = useAsnErrorText();
  const panel = useEditorEntry();
  const headingId = useId();
  // The form lives on the values it was opened with, not on the settings query: that is read again in the background (focus, an
  // event) and would move an untouched field under the person, and a token typed beside it would go to an address never seen.
  const [openedViews] = useState<SettingView[]>(views);
  const draft = useSettingsDraft(openedViews);
  const save = useSaveSettings();
  const test = useTestIntegration("paperless");
  const [tested, setTested] = useState<ProbeResult | null>(null);
  // The refusal is kept here: the mutation is reset when it ends, so that the typed token does not stay in its record.
  const [failure, setFailure] = useState<ApiError | null>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const client = useQueryClient();
  const [conflict, setConflict] = useState<{ found: Meanwhile[]; action: "save" | "test" } | null>(null);
  const notes = useShowNote(outcome ?? conflict);
  const seen = useRef<string | null>(null);
  // What the form was opened with: the base of the comparison with a fresh read.
  const opened: Record<string, unknown> = Object.fromEntries(openedViews.map((v) => [v.key, v.value]));
  const view = (key: string) => draft.view(key);
  // The heading names the connection as it is saved, not as it is being typed.
  const name = String(openedViews.find((v) => v.key === NAME_KEY)?.value || "Paperless");
  const connectionKeys = [URL_KEY, TOKEN_KEY, TIMEOUT_KEY];
  const keys = [NAME_KEY, ...connectionKeys, PREFIX_KEY, STALE_KEY].filter((key) => view(key) !== undefined);
  const { values, invalid } = draft.payload(keys);
  const probe = draft.payload(connectionKeys);

  const urlView = view(URL_KEY);
  const secretView = view(TOKEN_KEY);
  const urlNow = String(draft.valueOf(URL_KEY));
  const urlChanged = Boolean(urlView) && !urlView!.locked && draft.isDirty(URL_KEY) && urlNow.trim() !== "" && !sameUrl(urlNow, String(urlView!.value ?? ""));
  const secretRequired = Boolean(secretView && !secretView.locked && secretView.is_set && urlChanged && draft.valueOf(TOKEN_KEY) === "");
  // The hub refuses a save that moves the address and keeps a token bound to the old one: the field asks for it again.
  const secretRefused = failure?.code === "secret_required_for_new_url";
  const dirty = Object.keys(values).length > 0;
  const canSave = dirty && invalid.length === 0 && !secretRequired && !secretRefused;
  useFocusFirstError(panel, failure);

  // The hub names the setting it refused ("<key>: <why>"); the words go under that field.
  const refusal422 = failure?.code === "invalid_value" ? failure.detail : null;
  const fieldRefusal = (key: string): string | null => (refusal422?.startsWith(`${key}: `) ? refusal422.slice(key.length + 2) : null);
  const refused = keys.filter((key) => fieldRefusal(key) !== null).length;

  const labelOf: Record<string, string> = { [NAME_KEY]: copy.name, [URL_KEY]: copy.url, [TIMEOUT_KEY]: copy.timeout, [PREFIX_KEY]: copy.prefix, [STALE_KEY]: copy.stale };

  // A token is bound to the address the form shows. When the address field is the container's (locked) it cannot travel with the
  // token: the value the page loaded is compared with a fresh one before anything is sent, and that comparison is all there is.
  const tokenTyped = typeof values[TOKEN_KEY] === "string" && values[TOKEN_KEY] !== "";
  const addressFree = urlView !== undefined && !urlView.locked;
  const shownUrl = String(draft.valueOf(URL_KEY));
  const sendValues: Record<string, unknown> = tokenTyped && addressFree ? { ...values, [URL_KEY]: shownUrl.trim() } : values;

  /** A saved setting holds what was typed; the name and the address are compared as the hub keeps them. */
  const sameSetting = (key: string, saved: unknown, typed: unknown): boolean => {
    const a = String(saved ?? "");
    const b = String(typed ?? "");
    if (key === URL_KEY) return sameUrl(a, b);
    if (key === NAME_KEY) return a === hubText(b);
    return a === b;
  };

  const doSave = async (): Promise<boolean> => {
    // Another admin may have changed what this save is about to overwrite: read the settings again and say so first.
    let readFailed = false;
    try {
      const fresh = await apiFetch<SettingView[]>("/api/v1/settings");
      const freshOf = (key: string) => String(fresh.find((v) => v.key === key)?.value ?? "");
      const compared = Object.keys(values)
        .filter((key) => key in labelOf)
        .map((key) => ({ field: labelOf[key]!, was: String(opened[key] ?? ""), now: freshOf(key), typed: key === NAME_KEY ? hubText(String(values[key] ?? "")) : String(values[key] ?? "") }));
      // The address is compared whenever a token goes with it, changed by this person or not.
      if (tokenTyped && !(URL_KEY in values)) {
        compared.push({ field: labelOf[URL_KEY]!, was: bareAddress(String(opened[URL_KEY] ?? "")), now: bareAddress(freshOf(URL_KEY)), typed: bareAddress(shownUrl) });
      }
      const meanwhile = changedMeanwhile(compared);
      if (meanwhile.length > 0 && seen.current !== conflictKey(meanwhile)) {
        seen.current = conflictKey(meanwhile);
        setConflict({ found: meanwhile, action: "save" });
        return false;
      }
    } catch {
      /* the read failed: the save goes on, and the address in the request binds the token */
      readFailed = true;
    }
    const sent = draft.snapshot(keys);
    setFailure(null);
    setOutcome(null);
    try {
      await save.mutateAsync(sendValues);
      draft.clearSettled(sent);
      // With no fresh read the shown address went along with the token and may have replaced one another admin set: it is said.
      onSaved(readFailed && tokenTyped && addressFree && !(URL_KEY in values) ? { address: shownUrl.trim() } : undefined);
      return true;
    } catch (error) {
      if (error instanceof ApiError && !answerLost(error)) {
        setFailure(error);
        return false;
      }
      // The answer never came: read the settings again and compare, so the person is told whether it was saved.
      const now = await apiFetch<SettingView[]>("/api/v1/settings").catch(() => null);
      const compared = Object.keys(values).filter((key) => key !== TOKEN_KEY);
      if (now && compared.length > 0 && compared.every((key) => sameSetting(key, now.find((v) => v.key === key)?.value, values[key]))) {
        client.setQueryData(settingsKey, now);
        draft.clearSettled(sent);
        onSaved({ verified: true });
        return true;
      }
      // Only the token was sent: the settings show nothing of it, so the page cannot tell and says exactly that.
      setOutcome(now ? (compared.length === 0 ? "token_unknown" : "not_saved") : "unknown");
      return false;
    } finally {
      save.reset();
    }
  };
  useImperativeHandle(handle, () => ({ save: doSave, reveal: () => revealPanel(panel) }));
  useEffect(() => onState({ dirty, canSave }), [dirty, canSave, onState]);

  const change = (key: string) => (value: string | boolean | null) => {
    setFailure(null);
    setConflict(null);
    setOutcome(null);
    // The person edited after a note: what the next press would overwrite is a new question, so the note comes again.
    seen.current = null;
    if (connectionKeys.includes(key)) {
      test.reset();
      setTested(null);
    }
    draft.set(key, value);
  };
  // The test sends the typed token to the address the form shows, never to whatever the hub holds now.
  const testValues: Record<string, unknown> = tokenTyped && addressFree ? { ...probe.values, [URL_KEY]: shownUrl.trim() } : probe.values;
  const runTest = async () => {
    // An address the container sets cannot travel with the token, so the token goes to whatever the container says now. The one
    // comparison there is is made first, as Save does it, and the form may have been open for a long time.
    if (tokenTyped && !addressFree) {
      try {
        const fresh = await apiFetch<SettingView[]>("/api/v1/settings");
        const now = String(fresh.find((v) => v.key === URL_KEY)?.value ?? "");
        const meanwhile = changedMeanwhile([{ field: labelOf[URL_KEY]!, was: bareAddress(String(opened[URL_KEY] ?? "")), now: bareAddress(now), typed: bareAddress(shownUrl) }]);
        if (meanwhile.length > 0 && seen.current !== conflictKey(meanwhile)) {
          seen.current = conflictKey(meanwhile);
          setConflict({ found: meanwhile, action: "test" });
          return;
        }
      } catch {
        /* the read failed: the test goes on */
      }
    }
    test.mutate(testValues, {
      onSuccess: (answer) => setTested(answer),
    });
  };
  const canTest = probe.invalid.length === 0 && !secretRequired;

  const field = (key: string, label: string, extra: { description?: string; mono?: boolean; required?: boolean } = {}) => {
    const v = view(key);
    if (!v) return null;
    return <SettingField view={v} label={label} value={draft.valueOf(key)} onChange={change(key)} error={fieldRefusal(key)} keepFromPasswordManagers {...extra} />;
  };

  return (
    <>
      <section ref={panel} aria-labelledby={headingId} className={`${PANEL} flex flex-col gap-5`}>
        <h3 id={headingId} className="text-section font-bold [overflow-wrap:anywhere]">
          {t`Edit connection “${name}”`}
        </h3>
        <div className="grid items-start gap-5 md:grid-cols-2">
          {field(NAME_KEY, copy.name)}
          {field(URL_KEY, copy.url, { description: copy.urlHint })}
          {field(TOKEN_KEY, copy.token, { required: secretRequired || secretRefused })}
          {field(TIMEOUT_KEY, copy.timeout)}
          {field(PREFIX_KEY, copy.prefix, { mono: true, description: copy.prefixHint })}
          {field(STALE_KEY, copy.stale)}
        </div>
        {draft.isDirty(PREFIX_KEY) ? <TextChange /> : null}
        <div ref={notes} className={`flex flex-col gap-5 empty:hidden ${NOTE_BOX}`}>
          {conflict ? <ConflictNote found={conflict.found} kind="connection" action={conflict.action} /> : null}
          {outcome ? <LostAnswer outcome={outcome} onTest={canTest && !test.isPending ? () => void runTest() : undefined} /> : null}
        </div>
        {failure && refused === 0 && !secretRefused ? (
          <p role="alert" className="text-ink">
            {asnError(failure, t`Saving failed.`)}
          </p>
        ) : null}
        {refused > 0 ? <NotSaved count={refused} /> : null}
        {tested ? <ProbeLine result={tested} /> : null}
        {test.isError ? <p role="alert">{t`The test could not be run.`}</p> : null}
        <p className="text-small text-ink-2">{t`This is the connection of the hub's settings and stays. Its address, token and timeout are settings of this hub; a value that the container sets is shown locked.`}</p>
        <div>
          <Button onPress={onCancel} className={SECONDARY_BUTTON}>
            {t`Cancel`}
          </Button>
        </div>
      </section>
      <EditorBar dirty={dirty} canSave={canSave} saving={save.isPending} onSave={() => void doSave()} onTest={() => void runTest()} testing={test.isPending} canTest={canTest} />
    </>
  );
}

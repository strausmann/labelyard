// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useEffect, useId, useImperativeHandle, useState, type RefObject } from "react";
import { Button } from "react-aria-components";
import { ApiError } from "../../../api/client";
import type { Connection } from "../../asn/api";
import { useAsnErrorText } from "../../asn/errors";
import { PANEL, SECONDARY_BUTTON } from "../../ui";
import {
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
import { useEditorEntry, type EditorHandle, type EditorState } from "./editorKit";
import { EditorField, NotSaved, TextChange } from "./fields";

const FOCUS = "data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";
export const DANGER_LINK = `press inline-flex min-h-11 items-center px-2 text-small font-bold text-bad underline underline-offset-2 ${FOCUS}`;

/** What every editor of a connection is handed by the page. */
export interface EditorProps {
  handle: RefObject<EditorHandle | null>;
  onState: (state: EditorState) => void;
  onSaved: () => void;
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
 * saved, and is empty again after every save.
 */
export function ConnectionEditor({ connectionId, connections, onDelete, ...rest }: EditorProps & { connectionId: string | null; connections: readonly Connection[]; onDelete: (detail: ConnectionDetail) => void }) {
  const { t } = useLingui();
  const detail = useConnectionDetail(connectionId);
  if (connectionId === null) return <ConnectionForm detail={null} connections={connections} onDelete={onDelete} {...rest} />;
  if (detail.isPending) return <p role="status" className="text-ink-2">{t`Loading…`}</p>;
  if (detail.isError) {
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
  return <ConnectionForm detail={detail.data} connections={connections} onDelete={onDelete} {...rest} />;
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
  const create = useCreateConnection();
  const patch = usePatchConnection(detail?.id ?? "");
  const probe = useProbeConnection();
  const saving = create.isPending || patch.isPending;

  const moved = detail !== null && addressMoved(draft.url, initial.url);
  // A new connection needs its token; so does one whose address moved: it is sent to the address it was saved for only.
  const tokenNeeded = detail === null || moved;
  const tokenMissing = tokenNeeded && draft.token === "";
  const timeout = parseNumber(draft.timeout);
  const stale = parseNumber(draft.staleDays);
  const staleWhole = stale !== null && Number.isInteger(stale);
  const changed =
    detail === null
      ? draft.name !== "" || draft.url !== "" || draft.token !== "" || draft.timeout !== initial.timeout || draft.prefix !== initial.prefix || draft.staleDays !== initial.staleDays
      : draft.name !== initial.name || moved || draft.token !== "" || draft.timeout !== initial.timeout || draft.prefix !== initial.prefix || draft.staleDays !== initial.staleDays;
  const canSave = changed && draft.name.trim() !== "" && draft.url.trim() !== "" && !tokenMissing && timeout !== null && staleWhole;
  const prefixChanged = detail !== null && draft.prefix !== initial.prefix;

  const set = (next: Partial<Draft>) => {
    setRefusal(null);
    setResult(null);
    setDraft((current) => ({ ...current, ...next }));
  };

  const doSave = async (): Promise<boolean> => {
    if (!canSave || saving || timeout === null || stale === null) return false;
    setRefusal(null);
    try {
      if (detail === null) {
        await create.mutateAsync({
          slug: slugOf(
            draft.name,
            connections.map((c) => c.id),
          ),
          name: draft.name.trim(),
          url: draft.url.trim(),
          token: draft.token,
          timeout,
          prefix: draft.prefix,
          stale_days: stale,
        });
      } else {
        const body: ConnectionPatch = {};
        if (draft.name !== initial.name) body.name = draft.name.trim();
        if (moved) body.url = draft.url.trim();
        if (draft.token !== "") body.token = draft.token;
        if (draft.timeout !== initial.timeout) body.timeout = timeout;
        if (draft.prefix !== initial.prefix) body.prefix = draft.prefix;
        if (draft.staleDays !== initial.staleDays) body.stale_days = stale;
        await patch.mutateAsync(body);
      }
      // The token is gone from the form with the form.
      onSaved();
      return true;
    } catch (error) {
      setRefusal(error instanceof ApiError ? error : new ApiError(0, "network_error", ""));
      return false;
    }
  };
  useImperativeHandle(handle, () => ({ save: doSave }));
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
        if (field === "url") errors.url = t`This is not a valid address.`;
        else if (field === "name" || field === "timeout" || field === "prefix" || field === "stale_days" || field === "token") errors[field] = t`This value is not allowed.`;
        else line = asnError(refusal);
        break;
      default:
        line = asnError(refusal);
    }
  }
  const shown = Object.keys(errors).length;

  const body: ProbeIn = {};
  if (moved) body.url = draft.url.trim();
  if (draft.token !== "") body.token = draft.token;
  if (draft.timeout !== initial.timeout && timeout !== null) body.timeout = timeout;
  const canTest = detail !== null && !(moved && tokenMissing) && timeout !== null;
  const runTest = () =>
    detail &&
    probe.mutate(
      { id: detail.id, ...(Object.keys(body).length > 0 ? { body } : {}) },
      { onSuccess: (answer) => setResult(answer) },
    );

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
        {line ? (
          <p role="alert" className="text-ink">
            {line}
          </p>
        ) : null}
        {refusal && shown > 0 ? <NotSaved count={shown} /> : null}
        {result ? <ProbeLine result={result} /> : null}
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
 * The editor of the connection `default`: its address, token and timeout are settings of the hub (the same settings as
 * before, with the same locks of the container), and so are its name, its prefix and the days. It is saved with the settings.
 */
export function DefaultConnectionEditor({ views, handle, onState, onSaved, onCancel }: EditorProps & { views: SettingView[] }) {
  const { t } = useLingui();
  const copy = useCopy();
  const panel = useEditorEntry();
  const headingId = useId();
  const draft = useSettingsDraft(views);
  const save = useSaveSettings();
  const test = useTestIntegration("paperless");
  const [tested, setTested] = useState<ProbeResult | null>(null);
  const view = (key: string) => draft.view(key);
  // The heading names the connection as it is saved, not as it is being typed.
  const name = String(views.find((v) => v.key === NAME_KEY)?.value || "Paperless");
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
  const secretRefused = save.error instanceof ApiError && save.error.code === "secret_required_for_new_url";
  const dirty = Object.keys(values).length > 0;
  const canSave = dirty && invalid.length === 0 && !secretRequired && !secretRefused;

  // The hub names the setting it refused ("<key>: <why>"); the words go under that field.
  const refusal422 = save.error instanceof ApiError && save.error.code === "invalid_value" ? save.error.detail : null;
  const fieldRefusal = (key: string): string | null => (refusal422?.startsWith(`${key}: `) ? refusal422.slice(key.length + 2) : null);
  const refused = keys.filter((key) => fieldRefusal(key) !== null).length;

  const doSave = (): Promise<boolean> =>
    new Promise<boolean>((resolve) => {
      const sent = draft.snapshot(keys);
      save.mutate(values, {
        onSuccess: () => {
          draft.clearSettled(sent);
          onSaved();
          resolve(true);
        },
        onError: () => resolve(false),
      });
    });
  useImperativeHandle(handle, () => ({ save: doSave }));
  useEffect(() => onState({ dirty, canSave }), [dirty, canSave, onState]);

  const change = (key: string) => (value: string | boolean | null) => {
    if (save.isError) save.reset();
    if (connectionKeys.includes(key)) {
      test.reset();
      setTested(null);
    }
    draft.set(key, value);
  };
  const runTest = () =>
    test.mutate(probe.values, {
      onSuccess: (answer) => setTested(answer),
    });

  const field = (key: string, label: string, extra: { description?: string; mono?: boolean; required?: boolean } = {}) => {
    const v = view(key);
    if (!v) return null;
    return <SettingField view={v} label={label} value={draft.valueOf(key)} onChange={change(key)} error={fieldRefusal(key)} {...extra} />;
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
        {save.isError && refused === 0 && !secretRefused ? (
          <p role="alert" className="text-ink">
            {save.error instanceof ApiError && save.error.detail ? save.error.detail : t`Saving failed.`}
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
      <EditorBar dirty={dirty} canSave={canSave} saving={save.isPending} onSave={() => void doSave()} onTest={runTest} testing={test.isPending} canTest={probe.invalid.length === 0} />
    </>
  );
}

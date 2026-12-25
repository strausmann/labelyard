// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { Trans, useLingui } from "@lingui/react/macro";
import { useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "react-aria-components";
import { ApiError } from "../../../api/client";
import { connectionsKey, useConnections, useSeriesLists, type Connection, type SeriesRow } from "../../asn/api";
import { useAsnErrorText } from "../../asn/errors";
import { ConnectionBadge, ConnectionWarnings, LINK, LINK_LINE } from "../../asn/parts";
import { PANEL, SECONDARY_BUTTON } from "../../ui";
import { ModalDialog } from "../controls";
import { useDeleteConnection, useDeleteSeries, useProbeConnection, type SettingView } from "../api";
import { WithSettings } from "../sections";
import { ConnectionEditor, DefaultConnectionEditor } from "./ConnectionEditor";
import { EditorBar, ProbeLine, type ProbeResult } from "./EditorBar";
import type { EditorHandle, EditorState, Saved } from "./editorKit";
import { QuestionButtons } from "./fields";
import { SeriesEditor } from "./SeriesEditor";
import { SeriesTable } from "./SeriesTable";
import { useUnsavedGuard } from "./useUnsavedGuard";

/**
 * What the page has open: a series (a new one when `series` is null) or a connection (a new one when `connection` is null).
 * `name` is what the person called it when the form opened, so the page can still name it once it is gone.
 */
type Target = { kind: "series"; connection: string; series: string | null; name?: string } | { kind: "connection"; connection: string | null; name?: string };

const sameTarget = (a: Target, b: Target): boolean => JSON.stringify(a) === JSON.stringify(b);

type Deleting = { kind: "series"; connection: Connection; row: SeriesRow } | { kind: "connection"; connection: Connection };

const IDLE: EditorState = { dirty: false, canSave: false };

/**
 * Settings › Integrations › Paperless: every connection with its probe state, its warnings and its series, and the editors
 * that add or change them. The page's bar (Test connection, Save) belongs to the editor that is open; a series, a connection
 * and the settings of `default` are saved from it and take part in the unsaved-changes guard.
 */
export function PaperlessConnections() {
  return <WithSettings>{(views) => <Connections views={views} />}</WithSettings>;
}

function Connections({ views }: { views: SettingView[] }) {
  const { t } = useLingui();
  const client = useQueryClient();
  const connections = useConnections();
  const list = connections.data ?? [];
  const lists = useSeriesLists(list);
  const [target, setTarget] = useState<Target | null>(null);
  const [asked, setAsked] = useState<Target | null>(null);
  const [state, setState] = useState<EditorState>(IDLE);
  const [deleting, setDeleting] = useState<Deleting | null>(null);
  // What each test found, with the state the list showed once it was read again: a list that shows another state later has moved on.
  const [probes, setProbes] = useState<Record<string, { result: ProbeResult | "failed"; state: Connection["state"] | null }>>({});
  const [testing, setTesting] = useState(false);
  // What the last close of a form says: saved, saved after a lost answer, or closed because the thing was removed by someone else.
  const [notice, setNotice] = useState<string | null>(null);
  const handle = useRef<EditorHandle | null>(null);
  const opener = useRef<Element | null>(null);
  const probe = useProbeConnection();
  // "Test connection" asks Paperless one connection after the other: leaving the page ends the run.
  const leaving = useRef(false);
  useEffect(() => {
    leaving.current = false;
    return () => {
      leaving.current = true;
    };
  }, []);

  const guard = useUnsavedGuard(target !== null && state.dirty, { save: () => handle.current?.save() ?? Promise.resolve(false), canSave: state.canSave });
  const report = useCallback((next: EditorState) => setState(next), []);

  const open = (next: Target) => {
    opener.current = document.activeElement;
    setState(IDLE);
    setAsked(null);
    setNotice(null);
    setTarget(next);
  };
  const request = (next: Target) => {
    // The form that is open already: it is brought into view and takes the focus, instead of the press doing nothing.
    if (target !== null && sameTarget(target, next)) {
      handle.current?.reveal();
      return;
    }
    // Opening another form while one holds edits would drop them without a word: ask first.
    if (target !== null && state.dirty) setAsked(next);
    else open(next);
  };
  const close = (message?: string) => {
    const back = opener.current;
    const was = target;
    setTarget(null);
    setState(IDLE);
    setNotice(message ?? null);
    // What a probe found about the connection that was saved is no longer true of it.
    if (was?.kind === "connection" && was.connection !== null) {
      const id = was.connection;
      setProbes((current) => Object.fromEntries(Object.entries(current).filter(([key]) => key !== id)));
    }
    // Where the person was: the button that opened the form.
    requestAnimationFrame(() => {
      if (back instanceof HTMLElement && back.isConnected) back.focus();
    });
  };
  const saved = (info?: Saved) => {
    const address = info?.address;
    close(
      info?.verified
        ? t`Saved. The server had not answered, and the list shows the entry.`
        : address
          ? t`Saved. The connection could not be read first, so its address is now “${address}”, the one shown in the form.`
          : t`Saved.`,
    );
  };

  const testAll = async () => {
    setTesting(true);
    const next: Record<string, { result: ProbeResult | "failed"; state: Connection["state"] | null }> = {};
    for (const connection of list) {
      if (leaving.current) return;
      try {
        next[connection.id] = { result: await probe.mutateAsync({ id: connection.id }), state: null };
      } catch {
        next[connection.id] = { result: "failed", state: null };
      }
      if (leaving.current) return;
      setProbes({ ...next });
    }
    setTesting(false);
    // What each probe found is the state of its connection now: the badges follow. The list as it is read after that is what the lines belong to.
    await client.invalidateQueries({ queryKey: connectionsKey });
    if (leaving.current) return;
    const after = client.getQueryData<Connection[]>(connectionsKey) ?? [];
    setProbes((current) => Object.fromEntries(Object.entries(current).map(([id, entry]) => [id, { ...entry, state: after.find((c) => c.id === id)?.state ?? null }])));
  };
  // What a test found is shown while the list still says the same of the connection; a list read again with another state has moved on.
  const visibleProbe = (c: Connection) => {
    const entry = probes[c.id];
    return entry && (entry.state === null || entry.state === c.state) ? entry.result : undefined;
  };

  // The thing that is open was deleted by someone else: the form closes with a word, and the guard has nothing left to ask about.
  let vanished: string | null = null;
  if (target !== null && connections.data !== undefined) {
    if (target.kind === "series" && target.series !== null) {
      const index = list.findIndex((c) => c.id === target.connection);
      const query = lists[index];
      if (index < 0 || (query?.isSuccess === true && !query.isFetching && !query.data?.some((r) => r.id === target.series))) {
        const named = target.name ?? "";
        vanished = t`The series “${named}” was removed by someone else, so its form was closed.`;
      }
    } else if (target.kind === "connection" && target.connection !== null && target.connection !== "default" && !list.some((c) => c.id === target.connection)) {
      const named = target.name ?? "";
      vanished = t`The connection “${named}” was removed by someone else, so its form was closed.`;
    }
  }
  if (vanished !== null) {
    // Adjusted while rendering, not in an effect: the page never draws a frame with a form for a thing that is gone.
    setTarget(null);
    setState(IDLE);
    setNotice(vanished);
  }

  const editor = (() => {
    if (target === null) return null;
    const common = { handle, onState: report, onSaved: saved, onCancel: () => close() };
    const key = JSON.stringify(target);
    if (target.kind === "series") {
      const connection = list.find((c) => c.id === target.connection);
      const index = list.findIndex((c) => c.id === target.connection);
      const row = target.series === null ? null : (lists[index]?.data?.find((r) => r.id === target.series) ?? undefined);
      if (!connection || row === undefined) return null;
      return <SeriesEditor key={key} connection={connection} row={row} {...common} />;
    }
    if (target.connection === "default") return <DefaultConnectionEditor key={key} views={views} {...common} />;
    return (
      <ConnectionEditor
        key={key}
        connectionId={target.connection}
        connections={list}
        onDelete={(detail) => {
          const connection = list.find((c) => c.id === detail.id);
          if (connection) setDeleting({ kind: "connection", connection });
        }}
        {...common}
      />
    );
  })();

  return (
    <div role="group" aria-label={t`Paperless`} className="flex flex-col gap-4">
      <p className="text-ink-2">{t`Each connection is one Paperless instance with its own prefix and its own numbers. Series split the numbers of one instance, so the ranges of its series must not overlap.`}</p>
      <p className="text-small text-ink-2">
        <Link to="/asn" className={LINK}>
          {t`Open the ASN numbers`}
        </Link>{" "}
        ·{" "}
        <Link to="/asn/print" className={LINK}>
          {t`Print ASN labels`}
        </Link>
      </p>
      {connections.isPending ? <p role="status" className="text-ink-2">{t`Loading…`}</p> : null}
      {connections.isError ? <p role="alert">{t`The connections could not be loaded.`}</p> : null}
      {list.map((connection, index) => {
        const query = lists[index];
        return (
          <ConnectionPanel
            key={connection.id}
            connection={connection}
            rows={query?.data}
            failed={query?.isError === true}
            result={visibleProbe(connection)}
            onEditConnection={() => request({ kind: "connection", connection: connection.id, name: connection.name })}
            onAddSeries={() => request({ kind: "series", connection: connection.id, series: null })}
            onEditSeries={(row) => request({ kind: "series", connection: connection.id, series: row.id, name: row.name })}
            onDeleteSeries={(row) => setDeleting({ kind: "series", connection, row })}
          />
        );
      })}
      {/* What the last form ended with; it goes when another form opens. */}
      <div role="status" className="empty:hidden">
        {notice ? <p className="m-0 font-bold text-ink">{notice}</p> : null}
      </div>
      <div>
        <Button onPress={() => request({ kind: "connection", connection: null })} className={SECONDARY_BUTTON}>
          <PlusIcon />
          {t`Add Paperless connection`}
        </Button>
      </div>
      {editor ?? <EditorBar dirty={false} canSave={false} saving={false} onSave={() => undefined} onTest={() => void testAll()} testing={testing} canTest={list.length > 0} />}
      {guard}
      <ModalDialog title={t`Discard your changes?`} alert isOpen={asked !== null} onClose={() => setAsked(null)}>
        <p>{t`You changed this form and did not save it. If you open another one now, the changes are lost.`}</p>
        <QuestionButtons danger={t`Discard changes`} onDanger={() => asked && open(asked)} safe={t`Keep editing`} onSafe={() => setAsked(null)} />
      </ModalDialog>
      {deleting ? (
        <DeleteDialog
          key={deleting.kind === "series" ? deleting.row.id : deleting.connection.id}
          what={deleting}
          // The form that is open for the very thing that is asked about: its unsaved entries go with it, and the question says so.
          unsaved={
            state.dirty &&
            target !== null &&
            ((deleting.kind === "series" && target.kind === "series" && target.series === deleting.row.id) ||
              (deleting.kind === "connection" && target.kind === "connection" && target.connection === deleting.connection.id))
          }
          onClose={() => setDeleting(null)}
          onDeleted={() => {
            const gone = deleting;
            setDeleting(null);
            // What was open for the thing that is gone is gone with it.
            if (target && ((gone.kind === "connection" && target.kind === "connection" && target.connection === gone.connection.id) || (gone.kind === "series" && target.kind === "series" && target.series === gone.row.id))) close();
          }}
        />
      ) : null}
    </div>
  );
}

function PlusIcon() {
  return (
    <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true" className="mr-2 fill-none stroke-current stroke-2 [stroke-linecap:round]">
      <path d="M8 3v10M3 8h10" />
    </svg>
  );
}

function ConnectionPanel({
  connection,
  rows,
  failed,
  result,
  onEditConnection,
  onAddSeries,
  onEditSeries,
  onDeleteSeries,
}: {
  connection: Connection;
  rows: readonly SeriesRow[] | undefined;
  failed: boolean;
  result: ProbeResult | "failed" | undefined;
  onEditConnection: () => void;
  onAddSeries: () => void;
  onEditSeries: (row: SeriesRow) => void;
  onDeleteSeries: (row: SeriesRow) => void;
}) {
  const { t } = useLingui();
  return (
    <section aria-label={connection.name} className={`${PANEL} flex flex-col gap-4`}>
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
        <div className="flex min-w-0 flex-col gap-1">
          <h3 className="text-section font-bold [overflow-wrap:anywhere]">{connection.name}</h3>
          <p className="text-small text-ink-2">
            <Trans>
              Paperless prefix <code className="font-mono font-bold text-ink [overflow-wrap:anywhere]">{connection.prefix}</code> · token (sealed), the hub only reads
            </Trans>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <ConnectionBadge connection={connection} brief />
          <Button aria-label={t`Edit connection ${connection.name}`} onPress={onEditConnection} className={SECONDARY_BUTTON}>
            {t`Edit connection`}
          </Button>
        </div>
      </div>
      <ConnectionWarnings connection={connection} />
      {result === "failed" ? <p role="alert">{t`The test could not be run.`}</p> : result ? <ProbeLine result={result} listVisibility={connection.visibility} /> : null}
      {failed ? (
        <p role="alert">{t`The series could not be loaded.`}</p>
      ) : rows === undefined ? (
        <p role="status" className="text-ink-2">{t`Loading…`}</p>
      ) : rows.length === 0 ? (
        <div className="flex flex-col gap-1 rounded-r2 border border-dashed border-line-strong p-4">
          <p className="font-bold">{t`Add a series first`}</p>
          <p className="text-small text-ink-2">{t`Without a series this connection cannot print labels.`}</p>
        </div>
      ) : (
        <SeriesTable connection={connection} rows={rows} onEdit={onEditSeries} onDelete={onDeleteSeries} />
      )}
      <div>
        <Button aria-label={t`Add series to ${connection.name}`} onPress={onAddSeries} className={SECONDARY_BUTTON}>
          <PlusIcon />
          {t`Add series`}
        </Button>
      </div>
    </section>
  );
}

/**
 * The question before a delete, and the refusal that can follow it. It names what goes; a refusal names the reason and the
 * way on, and offers no second try that cannot work.
 */
function DeleteDialog({ what, unsaved, onClose, onDeleted }: { what: Deleting; unsaved: boolean; onClose: () => void; onDeleted: () => void }) {
  const { t, i18n } = useLingui();
  const asnError = useAsnErrorText();
  const removeSeries = useDeleteSeries(what.connection.id);
  const removeConnection = useDeleteConnection();
  const [refused, setRefused] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const busy = removeSeries.isPending || removeConnection.isPending;

  const confirm = async () => {
    setError(null);
    try {
      if (what.kind === "series") await removeSeries.mutateAsync(what.row.id);
      else await removeConnection.mutateAsync(what.connection.id);
      onDeleted();
    } catch (failure) {
      const inUse = failure instanceof ApiError && (failure.code === "asn_series_in_use" || failure.code === "paperless_connection_in_use");
      if (inUse) setRefused(true);
      else setError(failure);
    }
  };

  if (what.kind === "series") {
    const name = what.row.name;
    if (refused) {
      return (
        <ModalDialog title={t`The series “${name}” cannot be deleted`} alert isOpen onClose={onClose}>
          <p>{t`It still holds numbers that the hub keeps so that no number is printed twice: labels that were printed, numbers of a running job, lost numbers or numbers Paperless has assigned. Release or settle the ones you can on the numbers page. A series that has to stay can be left unused.`}</p>
          <div className="flex flex-wrap items-center gap-3">
            <Link to="/asn" className={LINK_LINE}>
              {t`Open the ASN numbers`}
            </Link>
            {/* eslint-disable-next-line jsx-a11y/no-autofocus */}
            <Button autoFocus onPress={onClose} className={SECONDARY_BUTTON}>
              {t`Close`}
            </Button>
          </div>
        </ModalDialog>
      );
    }
    const from = i18n.number(what.row.range_from);
    const to = i18n.number(what.row.range_to);
    return (
      <ModalDialog title={t`Delete the series “${name}”?`} alert isOpen onClose={onClose}>
        <p>{t`This removes the series “${name}” (numbers ${from}–${to}) from the connection “${what.connection.name}”. Labels that were printed keep their text. Nothing changes in Paperless.`}</p>
        {unsaved ? <p className="font-bold">{t`The changes you typed in its form go with it.`}</p> : null}
        {error ? <p role="alert">{asnError(error)}</p> : null}
        <QuestionButtons danger={t`Delete series`} onDanger={() => void confirm()} safe={t`Keep series`} onSafe={onClose} disabled={busy} />
      </ModalDialog>
    );
  }

  const name = what.connection.name;
  const count = what.connection.series_count;
  if (refused || count > 0) {
    return (
      <ModalDialog title={t`The connection “${name}” cannot be deleted yet`} alert isOpen onClose={onClose}>
        <p>
          {count > 0
            ? plural(count, { one: "It still has # series. Delete its series first, then the connection.", other: "It still has # series. Delete its series first, then the connection." })
            : t`It still has series or numbers. Delete its series first, then the connection.`}
        </p>
        <div>
          {/* eslint-disable-next-line jsx-a11y/no-autofocus */}
          <Button autoFocus onPress={onClose} className={SECONDARY_BUTTON}>
            {t`Close`}
          </Button>
        </div>
      </ModalDialog>
    );
  }
  return (
    <ModalDialog title={t`Delete the connection “${name}”?`} alert isOpen onClose={onClose}>
      <p>{t`This deletes the connection and its sealed token from the hub. Nothing changes in Paperless: its documents and their numbers stay where they are.`}</p>
      {unsaved ? <p className="font-bold">{t`The changes you typed in its form go with it.`}</p> : null}
      {error ? <p role="alert">{asnError(error)}</p> : null}
      <QuestionButtons danger={t`Delete connection`} onDanger={() => void confirm()} safe={t`Keep connection`} onSafe={onClose} disabled={busy} />
    </ModalDialog>
  );
}

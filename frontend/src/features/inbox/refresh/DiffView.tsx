// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { useEffect, useRef } from "react";
import { Button, Dialog, Heading, Modal, ModalOverlay } from "react-aria-components";
import { PRIMARY_BUTTON } from "../../../shell/SignIn";
import { useBackdropClose } from "../../../shell/useBackdropClose";
import { SECONDARY_BUTTON } from "../../ui";
import { needsNewRefresh, useRefreshRender, type RefreshChange, type RenderTarget, type RefreshFlow, type RefreshItem } from "./api";
import { FailureNotice } from "./RefreshBar";

const FOCUS = "data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";

/** A value of the source, as text only: whatever it holds is shown, never interpreted. */
function Value({ text }: { text: string | null }) {
  const { t } = useLingui();
  return text === null || text === "" ? <span className="text-ink-3">{t`(empty)`}</span> : <>{text}</>;
}

/** One rendered label (before or after): the hub's own picture, or the reason there is none. */
function RenderedLabel({ refreshId, itemId, side, target, alt }: { refreshId: string; itemId: string; side: "before" | "after"; target: RenderTarget; alt: string }) {
  const { t } = useLingui();
  const picture = useRefreshRender(refreshId, itemId, side, target);
  return (
    <div aria-busy={picture.isPending} className="grid min-h-24 place-items-center overflow-x-auto rounded-r2 bg-sunken p-3">
      {picture.url ? (
        <img src={picture.url} alt={alt} className="max-w-full bg-white [image-rendering:pixelated]" />
      ) : picture.isError ? (
        <p className="m-0 text-small text-ink-2">{t`The label could not be drawn.`}</p>
      ) : (
        <p role="status" className="m-0 text-small text-ink-2">
          {t`Drawing the label…`}
        </p>
      )}
    </div>
  );
}

/** Only the fields that differ: the old value struck, the new one marked. The roles let a screen reader read a row as a row. */
function FieldDiff({ changes }: { changes: readonly RefreshChange[] }) {
  const { t } = useLingui();
  return (
    <div role="table" aria-label={t`Changed fields`} className="flex flex-col rounded-r2 border border-line">
      <div role="row" className="sr-only">
        <span role="columnheader">{t`Field`}</span>
        <span role="columnheader">{t`Stored now`}</span>
        <span role="columnheader">{t`After accepting`}</span>
      </div>
      {changes.map((c) => (
        <div
          key={c.field}
          role="row"
          className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-start gap-x-3 gap-y-1 border-line px-3 py-2 not-first:border-t sm:grid-cols-[8rem_minmax(0,1fr)_auto_minmax(0,1fr)]"
        >
          <span role="rowheader" className="col-span-3 font-bold [overflow-wrap:anywhere] sm:col-span-1">
            {c.label}
          </span>
          <span role="cell" className="min-w-0 text-ink-2 [overflow-wrap:anywhere]">
            <del className="decoration-ink-3 [overflow-wrap:anywhere]">
              <Value text={c.before} />
            </del>
          </span>
          <span role="cell" aria-hidden="true" className="text-ink-3">
            →
          </span>
          <span role="cell" className="min-w-0 [overflow-wrap:anywhere]">
            <ins className="rounded-r2 bg-ok/20 px-1.5 no-underline [overflow-wrap:anywhere]">
              <Value text={c.after} />
            </ins>
          </span>
        </div>
      ))}
    </div>
  );
}

/** Entries this view pushed and then took back itself: their `popstate` is not a press on Back. */
let ownPops = 0;
// Always installed, so the pop of an entry taken back after the view is gone is still recognised (and kept from the router).
if (typeof window !== "undefined") {
  window.addEventListener("popstate", (event) => {
    if (ownPops > 0) {
      ownPops -= 1;
      event.stopImmediatePropagation();
    }
  });
}

/**
 * On a phone the sheet covers the page, so the Back button closes it instead of leaving the inbox: opening pushes one
 * history entry (a copy of the current state, so the router keeps its place), Back pops it and closes, and a close by
 * another way takes the entry back.
 */
function useBackClose(onClose: () => void) {
  const latest = useRef(onClose);
  useEffect(() => {
    latest.current = onClose;
  });
  useEffect(() => {
    const marker = { ...(window.history.state as object | null), labelyardDiffSheet: true };
    window.history.pushState(marker, "");
    let popped = false;
    const onPop = () => {
      popped = true;
      latest.current();
    };
    window.addEventListener("popstate", onPop);
    return () => {
      window.removeEventListener("popstate", onPop);
      if (!popped && (window.history.state as { labelyardDiffSheet?: boolean } | null)?.labelyardDiffSheet) {
        ownPops += 1;
        window.history.back();
      }
    };
  }, []);
}

export interface DiffViewProps {
  flow: RefreshFlow;
  item: RefreshItem;
  /** The line's name as the inbox shows it. */
  name: string;
  source: string;
  /** What to draw the two pictures for (a tape printer, or a page printer with its sheet type); null: they are left out. */
  target: RenderTarget | null;
  onClose: () => void;
}

/**
 * One changed line (design P3-4 `detail`): the label as stored and as it would be after accepting, side by side on a
 * wide screen and stacked on a phone, then the changed fields. On a phone it is a sheet of the visible height (screen
 * minus the keyboard) whose buttons stay at its foot while the content scrolls.
 */
export function DiffView({ flow, item, name, source, target, onClose }: DiffViewProps) {
  const { t } = useLingui();
  const refreshId = flow.result?.refresh_id ?? "";
  const backdrop = useBackdropClose(true, onClose);
  useBackClose(onClose);
  const failure = flow.failure !== null && flow.failure.where === item.item_id ? flow.failure : null;
  const stale = failure !== null && needsNewRefresh(failure.error);
  const count = item.changes.length;

  return (
    <ModalOverlay
      ref={backdrop}
      isOpen
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      isDismissable={false}
      className="fixed inset-x-0 top-(--vv-top) z-50 flex h-(--vvh) items-start justify-center bg-ink/40 p-2 sm:items-center sm:p-4 data-[entering]:animate-[fadein_160ms_ease-out]"
    >
      <Modal className="flex max-h-full w-full max-w-3xl flex-col overflow-hidden rounded-r3 border border-line bg-surface max-sm:h-full data-[entering]:animate-[popin_180ms_cubic-bezier(0.23,1,0.32,1)]">
        <Dialog className="flex min-h-0 flex-1 flex-col outline-none">
          <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto overscroll-contain p-4 sm:p-6">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="flex min-w-0 flex-col gap-1">
                <Heading slot="title" className="m-0 text-section font-bold [overflow-wrap:anywhere]">
                  {name}
                </Heading>
                <p className="m-0 text-small text-ink-2 [overflow-wrap:anywhere]">{source}</p>
              </div>
              <span className="inline-flex min-h-6 items-center rounded-full bg-info-soft px-2.5 text-small font-bold text-link">{plural(count, { one: "# field changed", other: "# fields changed" })}</span>
            </div>

            {failure !== null && <FailureNotice failure={failure} flow={flow} withRefresh={false} />}

            {target !== null ? (
              <div className="grid gap-4 sm:grid-cols-2">
                <section aria-label={t`Stored now`} className="flex min-w-0 flex-col gap-2">
                  <h3 className="m-0 text-body font-bold">{t`Stored now`}</h3>
                  <RenderedLabel refreshId={refreshId} itemId={item.item_id} side="before" target={target} alt={t`Label as stored`} />
                </section>
                <section aria-label={t`After accepting`} className="flex min-w-0 flex-col gap-2">
                  <h3 className="m-0 text-body font-bold">{t`After accepting`}</h3>
                  <RenderedLabel refreshId={refreshId} itemId={item.item_id} side="after" target={target} alt={t`Label after accepting`} />
                </section>
              </div>
            ) : (
              <p className="m-0 text-small text-ink-2">{t`Choose a sheet type to see the label before and after.`}</p>
            )}

            <h3 className="m-0 text-body font-bold">{t`Changed fields`}</h3>
            {count > 0 && <FieldDiff changes={item.changes} />}
            <p className="m-0 text-small text-ink-2">
              {t`Only changed fields are listed.`} {item.link_changed ? t`The code on the label changes too.` : t`The code is the same.`}
            </p>
          </div>

          {/* The decisions stay in reach at the foot while the content above scrolls. */}
          <div className="flex flex-wrap items-center gap-2 border-t border-line-strong bg-surface p-3 pb-[max(0.75rem,env(safe-area-inset-bottom,0px))] sm:px-6">
            {stale ? (
              <Button className={PRIMARY_BUTTON} isDisabled={flow.busy} onPress={() => void flow.refresh()}>
                {t`Refresh data`}
              </Button>
            ) : (
              <>
                <Button className={SECONDARY_BUTTON} isDisabled={flow.busy} onPress={() => flow.keep([item.item_id])}>
                  {t`Keep stored data`}
                </Button>
                <Button className={PRIMARY_BUTTON} isDisabled={flow.busy} onPress={() => void flow.accept([item.item_id], item.item_id)}>
                  {t`Accept`}
                </Button>
              </>
            )}
            <Button className={`press inline-flex min-h-11 items-center px-3 text-small font-bold text-link underline underline-offset-2 ${FOCUS}`} onPress={onClose}>
              {t`Close`}
            </Button>
          </div>
        </Dialog>
      </Modal>
    </ModalOverlay>
  );
}

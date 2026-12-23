// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useState } from "react";
import { Button, Checkbox } from "react-aria-components";
import { ModalDialog } from "../settings/controls";
import { SECONDARY_BUTTON } from "../ui";
import { useRelease, type NumberChange, type StaleNumber } from "./api";
import { useDateText } from "./dates";
import { useAsnErrorText } from "./errors";

const FOCUS = "data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";

/**
 * "Release" frees a printed number that was never scanned. The old label may still exist, and a number printed twice makes one
 * of its documents unfindable, so the dialog asks for the sentence "I have destroyed the old label" and the button stays off
 * until it is ticked. The request carries the confirmation only from here; the hub refuses without it as well.
 */
export function ReleaseDialog({
  connection,
  row,
  text,
  isOpen,
  onClose,
  onDone,
  onMarkLost,
}: {
  connection: string;
  row: StaleNumber;
  /** The number as the label writes it (`ASN00246`). */
  text: string;
  isOpen: boolean;
  onClose: () => void;
  onDone: (change: NumberChange) => void;
  onMarkLost: () => void;
}) {
  const { t } = useLingui();
  const release = useRelease(connection);
  const errorText = useAsnErrorText();
  const date = useDateText()(row.printed_at);
  const [ticked, setTicked] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const sheet = row.sheet_code;
  const cell = row.cell;
  const where = sheet === null ? t`a sheet that was removed` : cell === null ? sheet : t`${sheet}, cell ${cell}`;

  const close = () => {
    setTicked(false);
    setError(null);
    release.reset();
    onClose();
  };
  return (
    <ModalDialog title={t`Release ${text}?`} isOpen={isOpen} onClose={close} alert dismissable>
      <p>
        {row.reason === "reported_not_printed"
          ? t`Its page was marked as not printed on ${where}, on ${date}. The label may still exist. If you release the number, it can be printed again. If the old label is used after that, Paperless gets this number twice.`
          : t`Printed on ${where}, on ${date} and never scanned. If you release it, it can be printed again. If the old label is used after that, Paperless gets this number twice.`}
      </p>
      <Checkbox
        isSelected={ticked}
        onChange={setTicked}
        className={`group flex min-h-11 items-start gap-3 rounded-r2 p-1 text-ink ${FOCUS}`}
      >
        <span
          aria-hidden="true"
          className="mt-0.5 flex size-5 shrink-0 items-center justify-center rounded-r1 border-2 border-line-strong bg-surface group-data-[selected]:border-link group-data-[selected]:bg-link"
        >
          <svg viewBox="0 0 12 12" width="12" height="12" className="hidden fill-none stroke-surface stroke-2 group-data-[selected]:block">
            <path d="M2.5 6.5 5 9 9.5 3.5" />
          </svg>
        </span>
        <span>{t`I have destroyed the old label of ${text}.`}</span>
      </Checkbox>
      <p className="text-small text-ink-2">{t`Without the confirmation the number cannot be released. “Mark lost” keeps it out of use and needs no confirmation.`}</p>
      {error ? (
        <p role="alert" className="text-small font-bold text-bad">
          {error}
        </p>
      ) : null}
      <div className="flex flex-wrap justify-end gap-2">
        <Button
          className={SECONDARY_BUTTON}
          onPress={() => {
            close();
            onMarkLost();
          }}
        >
          {t`Mark lost instead`}
        </Button>
        <Button
          className={SECONDARY_BUTTON}
          isDisabled={!ticked || release.isPending}
          onPress={() =>
            release.mutate(
              { value: row.number, confirmed: ticked },
              {
                onSuccess: (change) => {
                  close();
                  onDone(change);
                },
                onError: (failure) => setError(errorText(failure)),
              },
            )
          }
        >
          {t`Release`}
        </Button>
        <Button
          className={`press inline-flex h-11 items-center justify-center rounded-r2 bg-accent px-5 font-bold text-accent-ink transition-colors duration-150 hover:bg-amber-600 hover:text-white ${FOCUS}`}
          onPress={close}
        >
          {t`Cancel`}
        </Button>
      </div>
    </ModalDialog>
  );
}

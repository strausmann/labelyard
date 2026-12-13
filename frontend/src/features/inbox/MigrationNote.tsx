// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import { useQueryClient } from "@tanstack/react-query";
import { useState, useSyncExternalStore } from "react";
import { Button } from "react-aria-components";
import { PANEL, SECONDARY_BUTTON } from "../ui";
import { useInboxErrorText, useRefusalText } from "./errors";
import { discardLocalCart, getMigrationNote, retryMigration, subscribeMigrationNote } from "./migrate";

/**
 * What is left of the old local cart in this browser after the move to the print inbox: how many lines, why each was
 * refused, and the two things to do about it. Nothing here retries by itself.
 */
export function MigrationNote() {
  const { t } = useLingui();
  const note = useSyncExternalStore(subscribeMigrationNote, getMigrationNote);
  const client = useQueryClient();
  const refusalText = useRefusalText();
  const errorText = useInboxErrorText();
  const [busy, setBusy] = useState(false);
  if (note === null) return null;
  const retry = () => {
    setBusy(true);
    void retryMigration(client).finally(() => setBusy(false));
  };
  return (
    <section role="status" aria-labelledby="migration-note-h" className={`${PANEL} flex flex-col gap-3`}>
      <h2 id="migration-note-h" className="m-0 text-section font-bold">
        {plural(note.count, { one: "# item from this browser could not be moved yet", other: "# items from this browser could not be moved yet" })}
      </h2>
      {note.error !== null && <p className="m-0 text-ink-2">{errorText(note.error)}</p>}
      {note.lines.length > 0 && (
        <ul className="m-0 flex list-none flex-col gap-1 p-0 text-small">
          {note.lines.map((line, index) => (
            <li key={index}>
              <span className="font-bold">{line.name}</span> <span className="text-ink-2">{refusalText(line.reason)}</span>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap gap-2">
        <Button className={SECONDARY_BUTTON} isDisabled={busy} onPress={retry}>
          {t`Try again`}
        </Button>
        <Button className={SECONDARY_BUTTON} isDisabled={busy} onPress={discardLocalCart}>
          {t`Discard these items`}
        </Button>
      </div>
    </section>
  );
}

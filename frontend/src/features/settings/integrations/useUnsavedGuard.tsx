// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useBlocker } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";
import { Button } from "react-aria-components";
import { PRIMARY_BUTTON } from "../../../shell/SignIn";
import { SECONDARY_BUTTON } from "../../ui";
import { ModalDialog } from "../controls";

const DISCARD_BUTTON =
  "press inline-flex h-11 items-center justify-center rounded-r2 border border-bad bg-surface px-4 text-small font-bold text-bad transition-colors duration-150 hover:bg-sunken data-[disabled]:opacity-60 data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";

export interface UnsavedGuardOptions {
  /** Saves the edits; resolves true when they are saved. Without it the dialog offers no "Save and leave". */
  save?: () => Promise<boolean>;
  /** False while the edits cannot be saved yet (an invalid entry): "Save and leave" is then not offered either. */
  canSave?: boolean;
}

/**
 * Leaving a tab (or the page) with edits that are not saved asks first, inside the page. Every way out goes through the
 * router's blocker: a tab, the sidebar, a breadcrumb, the browser's back button. Closing or reloading the browser tab gets
 * the browser's own prompt. Returns the dialog; render it once inside the tab that owns the edits.
 *
 * Keep editing stays on the page with every edit; Discard changes leaves and drops them; Save and leave saves, then leaves.
 */
export function useUnsavedGuard(dirty: boolean, { save, canSave = true }: UnsavedGuardOptions = {}): ReactNode {
  const { t } = useLingui();
  const [saving, setSaving] = useState(false);
  const blocker = useBlocker({ shouldBlockFn: () => dirty, enableBeforeUnload: dirty, disabled: !dirty, withResolver: true });
  const blocked = blocker.status === "blocked";

  return (
    <ModalDialog title={t`Leave without saving?`} alert isOpen={blocked} onClose={() => blocker.reset?.()}>
      <p>{t`You changed settings here and did not save them. If you leave now, the changes are lost.`}</p>
      <div className="flex flex-wrap gap-3">
        <Button onPress={() => blocker.proceed?.()} isDisabled={saving} className={DISCARD_BUTTON}>
          {t`Discard changes`}
        </Button>
        {save && canSave ? (
          <Button
            isDisabled={saving}
            onPress={() => {
              setSaving(true);
              void save()
                .then((saved) => {
                  if (saved) blocker.proceed?.();
                  else blocker.reset?.();
                })
                .finally(() => setSaving(false));
            }}
            className={SECONDARY_BUTTON}
          >
            {t`Save and leave`}
          </Button>
        ) : null}
        {/* The safe choice takes focus: Enter right after the dialog opens must not discard anything. */}
        {/* eslint-disable-next-line jsx-a11y/no-autofocus */}
        <Button autoFocus onPress={() => blocker.reset?.()} isDisabled={saving} className={PRIMARY_BUTTON}>
          {t`Keep editing`}
        </Button>
      </div>
    </ModalDialog>
  );
}

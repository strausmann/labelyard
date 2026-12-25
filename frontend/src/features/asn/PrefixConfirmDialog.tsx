// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { useState } from "react";
import { Button } from "react-aria-components";
import { PRIMARY_BUTTON } from "../../shell/SignIn";
import { ModalDialog } from "../settings/controls";
import { SECONDARY_BUTTON } from "../ui";
import { useConfirmPrefix, usePrefixCheck } from "./api";
import { useAsnErrorText } from "./errors";

/**
 * Paperless did not tell its barcode prefix (the variable is named in its environment, the token may not view its
 * configuration, or it is an older Paperless), so the first ASN job of the connection asks the person. The answer is stored
 * by the hub for exactly this prefix and this address; the dialog sends the prefix it shows, so a prefix that changed
 * meanwhile is refused instead of confirming another value.
 */
export function PrefixConfirmDialog({ connection, prefix, isOpen, onClose }: { connection: string; prefix: string; isOpen: boolean; onClose: () => void }) {
  const { t } = useLingui();
  const confirm = useConfirmPrefix(connection);
  const check = usePrefixCheck(connection);
  const errorText = useAsnErrorText();
  const [error, setError] = useState<string | null>(null);

  const close = () => {
    setError(null);
    confirm.reset();
    onClose();
  };
  return (
    <ModalDialog title={t`Confirm the barcode prefix`} isOpen={isOpen} onClose={close}>
      <p>
        {t`Paperless does not tell Labelyard which barcode prefix it reads, so the prefix cannot be checked. The labels of this connection start with`}{" "}
        <code className="font-mono font-bold">{prefix}</code>.
      </p>
      <p className="text-small text-ink-2">
        {t`Open the settings of Paperless, or the variable PAPERLESS_CONSUMER_ASN_BARCODE_PREFIX of its container, and compare. Paperless reads a label only when it starts with its own prefix.`}
      </p>
      <p className="text-small text-ink-2">{t`Your answer prints nothing. After you confirm, press the print button again.`}</p>
      {error ? (
        <p role="alert" className="text-small font-bold text-bad">
          {error}
        </p>
      ) : null}
      <div className="flex flex-wrap justify-end gap-2">
        <Button className={SECONDARY_BUTTON} onPress={close}>
          {t`Cancel`}
        </Button>
        <Button
          className={PRIMARY_BUTTON}
          isDisabled={confirm.isPending}
          onPress={() =>
            confirm.mutate(prefix, {
              onSuccess: () => close(),
              onError: (failure) => {
                setError(errorText(failure));
                // A prefix or an address that changed meanwhile: the badge reads Paperless again.
                void check.refetch();
              },
            })
          }
        >
          {t`Yes, the prefix is ${prefix}`}
        </Button>
      </div>
    </ModalDialog>
  );
}

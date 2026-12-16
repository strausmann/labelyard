// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { Trans, useLingui } from "@lingui/react/macro";
import { useEffect, useId, useRef, useState } from "react";
import { Button } from "react-aria-components";
import { ApiError } from "../../../api/client";
import { PRIMARY_BUTTON } from "../../../shell/SignIn";
import { SECONDARY_BUTTON } from "../../ui";
import { HINT, LABEL, ModalDialog } from "../controls";
import { useSetKeptWebhookSecret, type KeptWebhook } from "./keptWebhook";
import { generateWebhookSecret } from "./keptSecret";
import { useClockOf } from "./keptTime";

export type SecretMode = "set" | "rotate";

type Phase =
  | { kind: "confirm" }
  | { kind: "saving" }
  /** The only place the secret lives: while this phase is shown. Done, close and a failed save leave it. */
  | { kind: "shown"; secret: string; fingerprint: string; previousUntil: number | null; previousFingerprint: string | null }
  | { kind: "error" }
  | { kind: "closed" };

// -bottom-6 puts the stuck footer flush with the dialog edge (a sticky offset of 0 stops at the padding line, 24 px above it); pb-9 keeps its buttons where they were.
const FOOTER = "sticky -bottom-6 z-10 -mx-6 -mb-6 mt-2 flex flex-wrap items-center justify-end gap-3 border-t border-line bg-surface px-6 pt-3 pb-9";
const LINK_BUTTON =
  "press inline-flex min-h-11 items-center justify-center rounded-r2 px-3 text-small font-bold text-link underline underline-offset-2 data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link";

/**
 * The dialog of the shared secret: "set" saves a new secret at once, "rotate" asks first. The browser makes the secret,
 * the hub saves it, and only then is it shown, once: what is on the screen is always a secret that is stored. The dialog
 * holds it in its own state while it is shown and forgets it on Done, on close and on a failed save; the save hook keeps
 * no copy either. Render it only while it is open: an unmount ends everything it held.
 */
export function KeptSecretDialog({ mode, status, onClose, slowAfterMs = 10_000 }: { mode: SecretMode; status: KeptWebhook; onClose: () => void; slowAfterMs?: number }) {
  const { t } = useLingui();
  const clockOf = useClockOf();
  const { save, clear, error } = useSetKeptWebhookSecret();
  const [phase, setPhase] = useState<Phase>(mode === "rotate" ? { kind: "confirm" } : { kind: "saving" });
  const [copy, setCopy] = useState<"idle" | "done" | "failed">("idle");
  const [ticked, setTicked] = useState(false);
  const [slow, setSlow] = useState(false);
  const alive = useRef(true);
  const started = useRef(false);
  /** Set by Close/Done: an answer that arrives after it is not shown. */
  const left = useRef(false);
  const secretBox = useRef<HTMLDivElement>(null);
  const tickId = useId();
  const labelId = useId();

  // A save that hangs gets a way out: after a while the dialog offers Close. Closing leaves no secret on the screen; a save
  // that still arrives later is ignored here (the page shows its fingerprint, and a rotation gives a secret that can be copied).
  useEffect(() => {
    if (phase.kind !== "saving") return;
    const timer = setTimeout(() => setSlow(true), slowAfterMs);
    return () => {
      clearTimeout(timer);
      setSlow(false);
    };
  }, [phase.kind, slowAfterMs]);

  async function run() {
    const previousFingerprint = status.fingerprint;
    left.current = false;
    setPhase({ kind: "saving" });
    setCopy("idle");
    setTicked(false);
    const secret = generateWebhookSecret();
    try {
      const answer = await save(secret);
      if (alive.current && !left.current) setPhase({ kind: "shown", secret, fingerprint: answer.fingerprint, previousUntil: answer.previous_valid_until, previousFingerprint });
    } catch {
      // No secret on the screen: the one made for this attempt is dropped with it.
      if (alive.current && !left.current) setPhase({ kind: "error" });
    }
  }

  useEffect(() => {
    alive.current = true;
    clear();
    // Opened to set: the secret is made and saved at once. The guard keeps a development double mount from saving twice.
    if (mode === "set" && !started.current) {
      started.current = true;
      void run();
    }
    return () => {
      alive.current = false;
      clear();
    };
    // Once per mount, by design.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function finish() {
    left.current = true;
    setPhase({ kind: "closed" });
    clear();
    onClose();
  }

  async function copySecret(secret: string) {
    try {
      // A page on plain http has no clipboard at all (`navigator.clipboard` is undefined): that is a refusal as well.
      await navigator.clipboard.writeText(secret);
      setCopy("done");
      setTicked(true);
    } catch {
      setCopy("failed");
      // The secret is then selected for the person to copy it by hand.
      const box = secretBox.current;
      const selection = window.getSelection();
      if (box && selection) {
        const range = document.createRange();
        range.selectNodeContents(box);
        selection.removeAllRanges();
        selection.addRange(range);
      }
    }
  }

  const errorWords = (() => {
    if (!(error instanceof ApiError)) return t`The secret could not be saved.`;
    if (error.code === "network_error" || error.status === 0) return t`Labelyard could not reach its server.`;
    if (error.code === "secret_invalid") return t`The server did not accept the secret.`;
    return error.detail || t`The secret could not be saved.`;
  })();

  if (phase.kind === "closed") return null;

  if (phase.kind === "confirm") {
    return (
      <ModalDialog title={t`Rotate the secret?`} alert isOpen onClose={finish}>
        <p>
          <Trans>
            Labelyard creates a new secret and shows it once. The current secret (fingerprint <code className="font-mono">{status.fingerprint ?? ""}</code>) keeps working for <b>60 minutes</b>, so you can change Kept without a failed print in between.
          </Trans>
        </p>
        <p>{t`After 60 minutes the current secret stops working. You can end that earlier with “Remove previous now”.`}</p>
        <div className="flex flex-wrap justify-end gap-3">
          <Button onPress={finish} className={SECONDARY_BUTTON}>
            {t`Cancel`}
          </Button>
          <Button onPress={() => void run()} className={PRIMARY_BUTTON}>
            {t`Rotate and show the new secret`}
          </Button>
        </div>
      </ModalDialog>
    );
  }

  if (phase.kind === "saving") {
    return (
      <ModalDialog title={mode === "rotate" ? t`New secret for the Kept webhook` : t`Secret for the Kept webhook`} isOpen dismissable={false} onClose={() => undefined}>
        <p role="status">{t`Saving the secret…`}</p>
        {slow ? (
          <div className="flex flex-col gap-3">
            <p>{t`This is taking longer than expected. The hub may still save the secret, but it will not be shown here. If the page then shows a fingerprint, rotate the secret to get one you can copy.`}</p>
            <div className="flex justify-end">
              <Button onPress={finish} className={SECONDARY_BUTTON}>
                {t`Close`}
              </Button>
            </div>
          </div>
        ) : null}
      </ModalDialog>
    );
  }

  if (phase.kind === "error") {
    return (
      <ModalDialog title={t`The secret was not saved`} isOpen dismissable={false} onClose={finish}>
        <div role="alert" className="flex flex-col gap-2">
          <strong>{errorWords}</strong>
          <p>{t`Nothing changed: the old secret, if there was one, still works. No new secret was shown, so there is nothing to lose.`}</p>
        </div>
        <div className="flex flex-wrap justify-end gap-3">
          <Button onPress={finish} className={SECONDARY_BUTTON}>
            {t`Close`}
          </Button>
          <Button onPress={() => void run()} className={PRIMARY_BUTTON}>
            {t`Try again`}
          </Button>
        </div>
      </ModalDialog>
    );
  }

  const { secret, fingerprint, previousUntil, previousFingerprint } = phase;
  const rotated = mode === "rotate";
  const groups = secret.match(/.{1,8}/g) ?? [];
  return (
    <ModalDialog title={rotated ? t`New secret for the Kept webhook` : t`Secret for the Kept webhook`} isOpen dismissable={false} onClose={finish}>
      <div className="flex flex-col gap-1">
        <strong>{rotated ? t`New secret saved.` : t`Secret saved.`}</strong>
        <p className="text-ink-2">
          <Trans>
            Fingerprint <code className="font-mono">{fingerprint}</code>. Labelyard keeps it sealed and cannot show it again.
          </Trans>
        </p>
      </div>
      {rotated && previousUntil !== null ? (
        <div role="note" className="flex flex-col gap-1 rounded-r2 border border-line bg-sunken p-3">
          <strong>{t`The previous secret works until ${clockOf(previousUntil)}.`}</strong>
          <span>
            <Trans>
              Fingerprint <code className="font-mono">{previousFingerprint ?? ""}</code>. Change Kept within the hour, press Test webhook there, then remove the previous one on the page.
            </Trans>
          </span>
        </div>
      ) : null}
      <div className="flex flex-col gap-2">
        <span id={labelId} className={LABEL}>
          {t`Secret: copy it now`}
        </span>
        {/* The groups are separate elements without a space between them, so reading aloud and checking is easy and a copy by hand
            still holds the 64 characters: the copy handler puts the whole secret on the clipboard, whatever a browser makes of the grid. */}
        <div
          ref={secretBox}
          role="group"
          aria-labelledby={labelId}
          data-testid="kept-secret"
          onCopy={(event) => {
            event.clipboardData.setData("text/plain", secret);
            event.preventDefault();
          }}
          className="grid grid-cols-2 gap-x-6 gap-y-1 rounded-r2 border border-line-strong bg-sunken px-3 py-2 font-mono text-lg font-bold text-ink select-all sm:grid-cols-4 sm:gap-x-4 sm:text-base"
        >
          {groups.map((group, index) => (
            <span key={index}>{group}</span>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Button onPress={() => void copySecret(secret)} className={copy === "done" ? `${SECONDARY_BUTTON} border-ok text-ok` : SECONDARY_BUTTON}>
            {copy === "done" ? (
              <>
                <span aria-hidden="true">✓ </span>
                {t`Copied`}
              </>
            ) : (
              t`Copy secret`
            )}
          </Button>
          <span className={HINT}>{t`64 characters, letters a to f and digits.`}</span>
        </div>
        {copy === "failed" ? (
          <div role="status" className="flex flex-col gap-1 rounded-r2 border border-line bg-sunken p-3">
            <strong>{t`The browser did not allow copying.`}</strong>
            <span>{t`This happens on an address without https. Select the secret above and copy it yourself: it is selected for you.`}</span>
          </div>
        ) : null}
      </div>
      <div className="flex flex-col gap-1">
        <h3 className="text-small font-bold">{t`In Kept`}</h3>
        <p className="text-ink-2">
          <Trans>
            Location settings › Label webhook › Secret: paste it and save. Leave Header name empty. The address is <code className="font-mono [overflow-wrap:anywhere]">{status.url ?? ""}</code>.
          </Trans>
        </p>
      </div>
      <div className="flex flex-col gap-1">
        <label htmlFor={tickId} className="flex min-h-11 items-center gap-3 font-bold">
          <input id={tickId} type="checkbox" aria-describedby={`${tickId}-hint`} checked={ticked} onChange={(event) => setTicked(event.target.checked)} className="size-5 accent-accent" />
          {t`I copied the secret`}
        </label>
        <p id={`${tickId}-hint`} className={HINT}>
          {t`Closing without this loses the secret for good. If that happens, rotate again.`}
        </p>
      </div>
      <div className={FOOTER}>
        <Button onPress={finish} className={LINK_BUTTON}>
          {t`Close without copying`}
        </Button>
        <Button isDisabled={!ticked} onPress={finish} className={PRIMARY_BUTTON}>
          {t`Done`}
        </Button>
      </div>
    </ModalDialog>
  );
}

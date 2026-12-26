// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { plural } from "@lingui/core/macro";
import { useLingui } from "@lingui/react/macro";
import type { ReactNode } from "react";
import { Button } from "react-aria-components";
import { PRIMARY_BUTTON } from "../../../shell/SignIn";
import { Callout } from "../../asn/parts";
import { TextInput } from "../controls";
import { ErrorLine } from "../SettingField";

/** A text field of the editors: the refusal first (a shape and words), the hint below it, the field marked invalid. */
export function EditorField({
  label,
  value,
  onChange,
  error,
  hint,
  mono,
  inputMode,
  placeholder,
  type = "text",
  required,
  autoComplete,
  invalidMark,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  error?: string | null | undefined;
  hint?: ReactNode;
  mono?: boolean;
  inputMode?: "numeric" | "decimal" | "url" | "text";
  placeholder?: string;
  type?: "text" | "url" | "password";
  required?: boolean;
  autoComplete?: string;
  /** Marks the field invalid with no line of its own (the line stands under the other field of a pair). */
  invalidMark?: boolean;
}) {
  return (
    // A field that takes the focus is scrolled so that its label stays under the top bar and the field, its line and the
    // page's bar stay clear of each other: the margins belong to this wrapper, so the scroll is asked of the wrapper.
    <div data-editor-field="" className="scroll-mt-24 scroll-mb-44" onFocusCapture={(event) => event.currentTarget.scrollIntoView?.({ block: "nearest" })}>
      <TextInput
        label={label}
        value={value}
        onChange={onChange}
        type={type}
        mono={mono}
        {...(inputMode ? { inputMode } : {})}
        {...(placeholder ? { placeholder } : {})}
        // A name or an address next to a token is not a user name: no password manager offers to remember it.
        autoComplete={autoComplete ?? "off"}
        keepFromPasswordManagers
        {...(required !== undefined ? { required } : {})}
        // `aria` only: the browser's own validity would stop a press on Save before the page can say what is wrong.
        validationBehavior="aria"
        invalid={Boolean(error) || Boolean(invalidMark)}
        description={error ? <ErrorLine text={error} extra={hint} /> : hint}
      />
    </div>
  );
}

/** "Not saved. Fix the entries above." as the mockup draws it: a banner that a screen reader hears at once. */
export function NotSaved({ count }: { count: number }) {
  const { t } = useLingui();
  return (
    <Callout tone="warn" alert title={t`Not saved.`}>
      {plural(count, { one: "Fix the entry above.", other: "Fix the # entries above." })}
    </Callout>
  );
}

/** What a change of the text of a label means for the labels that exist: said plainly, no prohibition and no alarm. */
export function TextChange() {
  const { t } = useLingui();
  return (
    <Callout tone="info" title={t`Printed labels keep their text`}>
      {t`Labels that are already printed stay as they are. Only new labels get the new text. A page of an older job that failed cannot be printed again after this change; print a new page instead.`}
    </Callout>
  );
}

/** The two buttons that end a destructive question; the safe one is the primary button and takes the focus. */
export function QuestionButtons({ danger, onDanger, safe, onSafe, disabled }: { danger: string; onDanger: () => void; safe: string; onSafe: () => void; disabled?: boolean }) {
  return (
    <div className="flex flex-wrap gap-3">
      <Button onPress={onDanger} isDisabled={disabled} className="press inline-flex h-11 items-center justify-center rounded-r2 border border-bad bg-surface px-4 text-small font-bold text-bad transition-colors duration-150 hover:bg-sunken data-[disabled]:opacity-60 data-[focus-visible]:outline-3 data-[focus-visible]:outline-offset-2 data-[focus-visible]:outline-link">
        {danger}
      </Button>
      {/* The safe choice takes the focus: Enter right after the question opens must not delete anything. */}
      {/* eslint-disable-next-line jsx-a11y/no-autofocus */}
      <Button autoFocus onPress={onSafe} isDisabled={disabled} className={PRIMARY_BUTTON}>
        {safe}
      </Button>
    </div>
  );
}

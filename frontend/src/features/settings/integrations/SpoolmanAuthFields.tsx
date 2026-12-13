// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import { Label, Radio, RadioGroup, Text } from "react-aria-components";
import { HINT, LABEL } from "../controls";
import type { DraftValue, SettingsDraft } from "../draft";
import { SEGMENT, TRACK } from "../KeyPrinterChoice";
import { LockLine, SettingField } from "../SettingField";

export const SPOOLMAN_AUTH_KEYS = {
  mode: "integrations.spoolman.auth_mode",
  username: "integrations.spoolman.username",
  password: "integrations.spoolman.password",
  headerName: "integrations.spoolman.header_name",
  headerValue: "integrations.spoolman.header_value",
} as const;

/** Every setting the authentication choice owns; a connection test sends the unsaved ones. */
export const SPOOLMAN_AUTH_KEY_LIST: readonly string[] = Object.values(SPOOLMAN_AUTH_KEYS);

export type SpoolmanAuthMode = "none" | "basic" | "header";

/** The mode the form holds; anything the hub does not know reads as no authentication. */
export function authMode(draft: SettingsDraft): SpoolmanAuthMode {
  const value = String(draft.valueOf(SPOOLMAN_AUTH_KEYS.mode));
  return value === "basic" || value === "header" ? value : "none";
}

/** The secret the active mode uses, or null: only that one is bound to the address and must be entered again with a new one. */
export function activeSecretKey(mode: SpoolmanAuthMode): string | null {
  return mode === "basic" ? SPOOLMAN_AUTH_KEYS.password : mode === "header" ? SPOOLMAN_AUTH_KEYS.headerValue : null;
}

interface Props {
  draft: SettingsDraft;
  onChange: (key: string) => (value: DraftValue) => void;
  /** A refusal of the hub per setting key, shown under its field. */
  errors: Record<string, string | null | undefined>;
  /** The secret that has to be typed again in this save. */
  requiredKey: string | null;
  /** The environment variable that sets a value, as the operator writes it. */
  envName: (suffix: string) => string;
}

/**
 * How the hub signs in to a Spoolman behind a proxy (#172): not at all, with a username and password, or with a key in a
 * header. Only the chosen mode's fields are shown; the other mode's saved values stay as they are, bound but unused.
 */
export function SpoolmanAuthFields({ draft, onChange, errors, requiredKey, envName: envNameOf }: Props) {
  const { t } = useLingui();
  const modeView = draft.view(SPOOLMAN_AUTH_KEYS.mode);
  if (!modeView) return null;
  const mode = authMode(draft);
  const locked = modeView.locked;
  const envName = envNameOf("AUTH_MODE");
  const hints: Record<SpoolmanAuthMode, string> = {
    none: t`The hub sends no sign-in. Use it when Spoolman is open inside your network.`,
    basic: t`The hub sends the username and password with every request. Use it when Spoolman sits behind a proxy that asks for a login.`,
    header: t`The hub adds this header to every request. Use it when a proxy expects a key in a header.`,
  };
  const field = (key: string, label: string, suffix: string, extra: { mono?: boolean; description?: string } = {}) => {
    const view = draft.view(key);
    if (!view) return null;
    return (
      <SettingField
        view={view}
        label={label}
        value={draft.valueOf(key)}
        onChange={onChange(key)}
        error={errors[key] ?? null}
        required={requiredKey === key}
        envName={envNameOf(suffix)}
        {...extra}
      />
    );
  };

  return (
    <div className="flex flex-col gap-5 md:col-span-2">
      <RadioGroup
        value={mode}
        onChange={(next) => onChange(SPOOLMAN_AUTH_KEYS.mode)(next)}
        isDisabled={locked}
        orientation="horizontal"
        className="flex flex-col gap-1.5"
      >
        <Label className={LABEL}>{t`Authentication`}</Label>
        <div className={`${TRACK} max-w-full`}>
          <Radio value="none" className={SEGMENT}>{t`None`}</Radio>
          <Radio value="basic" className={SEGMENT}>{t`Basic auth`}</Radio>
          <Radio value="header" className={SEGMENT}>{t`Key header`}</Radio>
        </div>
        <Text slot="description" className={HINT}>
          {hints[mode]}
        </Text>
        {locked ? <LockLine text={t`Set by ${envName}`} /> : null}
      </RadioGroup>
      {mode === "basic" ? (
        <div className="grid items-start gap-5 md:grid-cols-2">
          {field(SPOOLMAN_AUTH_KEYS.username, t`Username`, "USERNAME")}
          {field(SPOOLMAN_AUTH_KEYS.password, t`Password`, "PASSWORD")}
        </div>
      ) : null}
      {mode === "header" ? (
        <div className="grid items-start gap-5 md:grid-cols-2">
          {field(SPOOLMAN_AUTH_KEYS.headerName, t`Header name`, "HEADER_NAME", { mono: true, description: t`The name your proxy expects, for example X-Access-Key.` })}
          {field(SPOOLMAN_AUTH_KEYS.headerValue, t`Header value`, "HEADER_VALUE")}
        </div>
      ) : null}
    </div>
  );
}

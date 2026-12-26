// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { useLingui } from "@lingui/react/macro";
import type { SheetCreator } from "./api";

/** A creator as a choice of the list filter: a key by its name, a person or a part of the hub as stored (#473). */
export function useCreatorName(): (creator: SheetCreator) => string {
  const { t } = useLingui();
  return (creator) => {
    const name = creator.name ?? "";
    if (creator.kind !== "key") return name;
    return creator.name === null ? t`Deleted key` : t`Key “${name}”`;
  };
}

/** "Created by …" under a sheet; the server names a creator to admins only. */
export function useCreatedBy(): (creator: SheetCreator | null | undefined) => string | null {
  const { t } = useLingui();
  return (creator) => {
    if (!creator) return null;
    const name = creator.name ?? "";
    if (creator.kind !== "key") return t`Created by ${name}`;
    return creator.name === null ? t`Created by a deleted key` : t`Created by key “${name}”`;
  };
}

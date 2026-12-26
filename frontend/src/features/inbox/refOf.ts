// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { shownId } from "../lookup/shownId";
import type { InboxLine } from "./api";

/** A line's reference as a person reads it, or `null`: a Kept database id is not one (see `shownId`). */
export const refOf = (line: Pick<InboxLine, "source_app" | "item_ref">): string | null => (line.item_ref === null ? null : shownId(line.source_app, line.item_ref));

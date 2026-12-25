// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { i18n } from "@lingui/core";
import { I18nProvider } from "@lingui/react";
import { cleanup, render, screen } from "@testing-library/react";
import { beforeAll, describe, expect, it, vi } from "vitest";
import { messages } from "../../i18n/locales/en/messages.po";
import fixture from "./keptDirections.fixture.json";
import { KeptDirectionControl, keptStyleLayout, type KeptDirection, type KeptDirections } from "./keptStyle";
import type { KeptStyle } from "./apps";

/**
 * What the direction control shows against what the hub does with what is submitted, for every style, stored direction
 * and medium. The rows are the hub's own answers (`test_kept_direction_fixture.py`). The control never rewrites the
 * stored value, so the submitted direction is the stored one, and the hub resolves it:
 *
 * - an enabled choice that is shown (other than Automatic) is what prints;
 * - a chosen choice that is off is not what prints, and the reason stands under the control;
 * - a control that shows something other than the stored value shows what prints.
 */
interface Row {
  medium: string;
  style: KeptStyle;
  stored: KeptDirection;
  drawn: { style: string; direction: "across" | "along" } | null;
  directions: KeptDirections;
}

const rows = fixture as Row[];
const NAMES: Record<string, KeptDirection> = { Automatic: "auto", Across: "across", Along: "along" };

/** What the control shows as chosen, whether that choice is off, and whether a reason stands under it. */
function shownBy(row: Row, towerFixed: boolean) {
  const onChange = vi.fn();
  render(
    <I18nProvider i18n={i18n}>
      <KeptDirectionControl value={row.stored} onChange={onChange} directions={row.directions} towerFixed={towerFixed} />
    </I18nProvider>,
  );
  const radio = screen.getAllByRole<HTMLInputElement>("radio").find((r) => r.checked);
  const answer = {
    shown: radio ? NAMES[radio.getAttribute("aria-label") ?? ""] : undefined,
    off: radio?.disabled ?? false,
    reason: screen.queryByRole("note") !== null,
    rewritten: onChange.mock.calls.length > 0,
  };
  cleanup();
  return answer;
}

/** The ways one row breaks the three rules above. */
function problems(row: Row, towerFixed: boolean): string[] {
  const { shown, off, reason, rewritten } = shownBy(row, towerFixed);
  const submitted = keptStyleLayout(row.style, row.stored).orientation;
  const printed = row.drawn?.direction ?? null;
  const at = `${row.medium} ${row.style} stored=${row.stored} towerFixed=${towerFixed}: shown=${shown} submitted=${submitted} printed=${printed}`;
  const out: string[] = [];
  if (rewritten) out.push(`${at}: the control changed the value by itself`);
  if (shown === undefined) out.push(`${at}: nothing is shown as chosen`);
  if (printed === null || shown === undefined) return out;
  if (!off && shown !== "auto" && shown !== printed) out.push(`${at}: the shown choice is not what prints`);
  if (off && (shown === printed || !reason)) out.push(`${at}: an off choice prints, or has no reason`);
  if (shown !== submitted && shown !== printed) out.push(`${at}: another value is shown than sent, and it does not print`);
  return out;
}

describe("the direction shown and the direction printed agree", () => {
  beforeAll(() => {
    i18n.loadAndActivate({ locale: "en", messages });
  });

  it("covers every style, stored direction and medium", () => {
    const media = new Set(rows.map((r) => r.medium));
    expect(media.size).toBe(13);
    expect(rows).toHaveLength(13 * 6 * 3);
  });

  // The print dialog and the print inbox fix the Tower's control; the settings show the stored value.
  it.each([
    ["the print dialog and the inbox", true],
    ["the settings", false],
  ])("%s", { timeout: 60_000 }, (_where, towerFixed) => {
    expect(rows.flatMap((row) => problems(row, towerFixed))).toEqual([]);
  });

  // A rule names no medium: the editor shows Across for the Tower whatever is stored, so every roll and tape that has a
  // Tower must print it across.
  it("the rule editor's fixed Across for the Tower is what every medium with a Tower prints", () => {
    const towers = rows.filter((r) => r.style === "tower" && !r.medium.startsWith("cell_") && r.directions.across.available);
    expect(towers.length).toBeGreaterThan(0);
    expect(towers.filter((r) => r.drawn?.direction !== "across" || r.drawn.style !== "tower")).toEqual([]);
  });
});
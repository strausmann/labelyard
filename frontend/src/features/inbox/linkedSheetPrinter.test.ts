// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { describe, expect, it } from "vitest";
import { newestWrittenCell } from "./linkedSheetPrinter";

const cell = (id: string, job_id: string | null, printed_at: string | null, updated_at: string | null = null) => ({ id, job_id, printed_at, updated_at });

describe("newestWrittenCell", () => {
  it("takes the cell written last and ignores cells no job wrote", () => {
    const cells = [cell("a", "j1", "2026-12-01T10:00:00Z"), cell("b", "j2", "2026-12-02T10:00:00Z"), cell("c", null, "2026-12-09T10:00:00Z")];
    expect(newestWrittenCell(cells)?.id).toBe("b");
  });

  it("compares moments, not text: a +02:00 offset is earlier than the same clock time in UTC", () => {
    // 12:00+02:00 is 10:00Z, so the UTC cell at 11:00Z is the newer one; as text "12:00..." would sort later.
    const cells = [cell("local", "j1", "2026-12-01T12:00:00+02:00"), cell("utc", "j2", "2026-12-01T11:00:00Z")];
    expect(newestWrittenCell(cells)?.id).toBe("utc");
  });

  it("falls back to the update time and sorts a cell without any time last", () => {
    const cells = [cell("none", "j1", null, null), cell("updated", "j2", null, "2026-12-03T09:00:00Z")];
    expect(newestWrittenCell(cells)?.id).toBe("updated");
    expect(newestWrittenCell([])).toBeUndefined();
  });
});

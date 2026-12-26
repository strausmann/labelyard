// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { SHEET_TYPE } from "../../test-api";
import { NEW_9, body, expectType, previewFor, routes, sheet, typeBox } from "./testkit";
import { itemView, previews, resetBetweenTests } from "./SheetSection.kit";
import type * as Debounced from "./useDebounced";

vi.mock("./useDebounced", async (importOriginal) => {
  const real = await importOriginal<typeof Debounced>();
  return { useDebounced: <T,>(value: T, ms: number) => real.useDebounced(value, Math.min(ms, 20)) };
});
vi.setConfig({ testTimeout: 15_000 });
resetBetweenTests();

// The tightest fit for nine labels is the ASN sheet (18 free); an ordinary sheet has 31 free.
const ASN = sheet("L4736-0009", 30, { asn: true });
const PLAIN = sheet("L4736-0001", 17);

describe("the print page never offers an ASN sheet", () => {
  it("the sheet it picks by itself is an ordinary one, though the ASN sheet fits tighter", async () => {
    const { calls } = await itemView(routes({ sheets: [ASN, PLAIN] }));

    await waitFor(() => expect(body(previews(calls).at(-1)!).placements).toEqual([{ sheet: "L4736-0001", cells: "first_free" }]));
  });

  it("the list of sheets does not name it", async () => {
    await itemView(routes({ sheets: [ASN, PLAIN] }));
    const box = (await screen.findByRole("combobox", { name: "Sheet" })) as HTMLInputElement;
    await waitFor(() => expect(box.value).toMatch(/L4736-0001/));

    await userEvent.click(box);

    expect((await screen.findAllByRole("option")).map((o) => o.textContent)).not.toContainEqual(expect.stringContaining("L4736-0009"));
  });

  it("with only an ASN sheet in the hub the print goes to a new sheet", async () => {
    const { calls } = await itemView(routes({ sheets: [ASN], preview: previewFor(null, NEW_9, []) }));

    await waitFor(() => expect(body(previews(calls).at(-1)!).placements).toEqual([{ new_sheet: { type: "L4736REV" }, cells: "first_free" }]));
  });
});

describe("a sheet type whose only room is on an ASN sheet", () => {
  it("an archived type is not offered for it: the room it has is not for this print", async () => {
    const old = { ...SHEET_TYPE, key: "OLDTYPE", product_codes: ["OLD-1"], vendor: "Old", archived_at: "2026-11-01T00:00:00Z" };
    const oldAsn = sheet("OLDX-0001", 17, { type_key: "OLDTYPE", type_label: "Old OLD-1", asn: true });
    await itemView(routes({ types: [SHEET_TYPE, old], sheets: [oldAsn, sheet("L4736-0001", 17)] }));

    await userEvent.click(await typeBox());

    expect((await screen.findAllByRole("option")).map((o) => o.textContent).join("|")).not.toMatch(/OLDTYPE/);
  });

  it("is not the type chosen by default, though it comes first", async () => {
    const other = { ...SHEET_TYPE, key: "zzz-type", product_codes: ["ZZ-1"], vendor: "Zzz" };
    const ordinary = sheet("ZZZ-0001", 17, { type_key: "zzz-type", type_label: "Zzz ZZ-1" });
    await itemView(routes({ types: [SHEET_TYPE, other], sheets: [ASN, ordinary] }), 1);

    await expectType(/zzz-type/);
  });
});

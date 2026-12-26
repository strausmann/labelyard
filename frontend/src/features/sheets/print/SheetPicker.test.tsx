// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { I18nProvider } from "@lingui/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeAll, describe, expect, it } from "vitest";
import { i18n, initI18n } from "../../../i18n";
import { sheetSummary } from "../../test-api";
import { SheetPicker } from "./SheetPicker";

beforeAll(() => initI18n("en"));

const PLAIN = sheetSummary("L4736-0001", { total: 48, used: 17, free: 31 });
const ASN = sheetSummary("L4736-0002", { total: 48, used: 38, free: 10, asn: true });

function open(sheets: ReturnType<typeof sheetSummary>[]) {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <I18nProvider i18n={i18n}>
        <SheetPicker typeKey="avery-l4736rev" typeLabel="Avery L4736REV" sheets={sheets} needed={9} value={null} onChange={() => {}} newCode="L4736-0003" />
      </I18nProvider>
    </QueryClientProvider>,
  );
}

describe("the sheet chooser", () => {
  it("hides ASN sheets: a sheet the ASN job printed takes no other label", async () => {
    open([ASN, PLAIN]);
    await userEvent.click(screen.getByRole("combobox", { name: "Sheet" }));

    const options = await screen.findAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual([expect.stringContaining("L4736-0001"), expect.stringContaining("New Avery L4736REV sheet")]);
    expect(screen.queryByText("L4736-0002")).not.toBeInTheDocument();
  });

  it("typing the code of an ASN sheet finds nothing", async () => {
    open([ASN, PLAIN]);
    await userEvent.type(screen.getByRole("combobox", { name: "Sheet" }), "L4736-0002");

    expect(screen.queryByRole("option", { name: /L4736-0002/ })).not.toBeInTheDocument();
  });

  it("an ordinary sheet is still offered, with its room", async () => {
    open([PLAIN]);
    await userEvent.click(screen.getByRole("combobox", { name: "Sheet" }));

    expect(await screen.findByRole("option", { name: /L4736-0001.*31 free.*fits 9/ })).toBeInTheDocument();
  });
});

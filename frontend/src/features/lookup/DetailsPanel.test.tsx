// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../test-utils";
import { mockApi, pngResponse, PRINTER_A, respond, seedCart, status } from "../test-api";

widenAppWaits();

beforeEach(() => {
  localStorage.clear();
  seedCart();
});
afterEach(() => vi.unstubAllGlobals());

type Fact = { key: string; label: string; kind: string; person?: boolean; value: string | null; currency?: string | null };
const fact = (key: string, label: string, value: string | null, kind = "text", over: Partial<Fact> = {}): Fact => ({ key, label, kind, person: false, value, ...over });

const details = (over: Record<string, unknown> = {}) => ({
  title: "Laptop, 14 in",
  kind: "asset",
  image: true,
  restricted: [],
  fields: [fact("tag", "Asset tag", "AT-0107"), fact("model", "Model", "Dell Latitude 5440"), fact("status", "Status", "Deployed", "badge")],
  ...over,
});

function routes(over: Record<string, unknown> = {}) {
  return {
    "GET /api/v1/lookup/snipeit/42": { app: "snipeit", id: "42", name: "Laptop, 14 in", url: "https://assets.example.invalid/hardware/42", extra: {} },
    "GET /api/v1/lookup/snipeit/42/details": details(),
    "GET /api/v1/printers": [PRINTER_A],
    [`GET /api/v1/printers/${PRINTER_A.id}/status`]: status(PRINTER_A.id),
    "POST /api/v1/render/preview": () => pngResponse(),
    ...over,
  };
}

/** The `<dd>` that belongs to a `<dt>` of the details list. */
const valueOf = (label: string) => {
  const term = screen.getByText(label, { selector: "dt" });
  return term.nextElementSibling as HTMLElement;
};
const flat = (text: string | null) => (text ?? "").replace(/\s/g, " ");
/** The panel is there and its facts have arrived (the heading shows while they are still loading). */
async function panel() {
  await screen.findByRole("heading", { level: 2, name: /^Details (from|aus) / });
  await waitFor(() => expect(screen.queryByText("Loading…")).toBeNull());
}

describe("DetailsPanel on the item page (1.9.0 P4)", () => {
  it("shows the facts the integration sent under Details from <app>", async () => {
    mockApi(routes());
    await renderApp({ path: "/asset/42" });
    await panel();
    expect(screen.getByRole("heading", { level: 2, name: "Details from Snipe-IT" })).toBeVisible();
    expect(valueOf("Model")).toHaveTextContent("Dell Latitude 5440");
    expect(valueOf("Asset tag").querySelector("code")).toHaveTextContent("AT-0107");
    expect(valueOf("Status")).toHaveTextContent("Deployed");
    expect(screen.getByText("Fresh from Snipe-IT, just now")).toBeVisible();
  });

  it("a restricted fact renders as masked row with the hint", async () => {
    const hidden = fact("assigned_to", "Assigned to", null, "text", { person: true });
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": details({ fields: [fact("model", "Model", "Dell"), hidden], restricted: ["assigned_to"] }) }));
    await renderApp({ path: "/asset/42" });
    await panel();
    const row = valueOf("Assigned to");
    expect(within(row).getByText("Hidden")).toBeVisible();
    expect(row).toHaveTextContent("Person names are hidden for Snipe-IT. An admin can show them under Settings › Integrations › Snipe-IT.");
  });

  it("a restricted key is masked even when a value came with it", async () => {
    const leaked = fact("assigned_to", "Assigned to", "Canary Person", "text", { person: true });
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": details({ fields: [leaked], restricted: ["assigned_to"] }) }));
    await renderApp({ path: "/asset/42" });
    await panel();
    expect(valueOf("Assigned to")).toHaveTextContent("Hidden");
    expect(screen.queryByText(/Canary Person/)).toBeNull();
  });

  it("a shown person row displays the name", async () => {
    const shown = fact("assigned_to", "Assigned to", "Sam Example", "text", { person: true });
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": details({ fields: [shown], restricted: [] }) }));
    await renderApp({ path: "/asset/42" });
    await panel();
    expect(valueOf("Assigned to")).toHaveTextContent("Sam Example");
    expect(screen.queryByText("Hidden")).toBeNull();
  });

  it("money is formatted in the locale from value and currency", async () => {
    const cost = fact("purchase_cost", "Purchase cost", "1249.00", "money", { currency: "EUR" });
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": details({ fields: [cost] }) }));
    const en = await renderApp({ path: "/asset/42" });
    await panel();
    expect(flat(valueOf("Purchase cost").textContent)).toBe("EUR 1,249.00");
    en.unmount();
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": details({ fields: [cost] }) }));
    await renderApp({ path: "/asset/42", language: "de" });
    await panel();
    expect(flat(valueOf("Kaufpreis").textContent)).toBe("1.249,00 EUR");
  });

  it("money without a currency is a plain amount", async () => {
    const cost = fact("purchase_cost", "Purchase cost", "1249.5", "money", { currency: null });
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": details({ fields: [cost] }) }));
    await renderApp({ path: "/asset/42" });
    await panel();
    expect(valueOf("Purchase cost")).toHaveTextContent("1,249.50");
  });

  it("a date is formatted from ISO in the locale", async () => {
    const bought = fact("purchase_date", "Purchase date", "2025-03-14", "date");
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": details({ fields: [bought] }) }));
    const en = await renderApp({ path: "/asset/42" });
    await panel();
    expect(valueOf("Purchase date")).toHaveTextContent("14 Mar 2025");
    en.unmount();
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": details({ fields: [bought] }) }));
    await renderApp({ path: "/asset/42", language: "de" });
    await panel();
    expect(valueOf("Kaufdatum")).toHaveTextContent("14.03.2025");
  });

  it("an unreadable date is shown as it came", async () => {
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": details({ fields: [fact("last_audit", "Last audit", "soon", "date")] }) }));
    await renderApp({ path: "/asset/42" });
    await panel();
    expect(valueOf("Last audit")).toHaveTextContent("soon");
  });

  it("missing fields are not rendered", async () => {
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": details({ fields: [fact("model", "Model", "Dell"), fact("company", "Company", null), fact("supplier", "Supplier", "  ")] }) }));
    await renderApp({ path: "/asset/42" });
    await panel();
    expect(screen.queryByText("Company")).toBeNull();
    expect(screen.queryByText("Supplier")).toBeNull();
    expect(screen.queryByText("None")).toBeNull();
  });

  it("a name row that only repeats the heading is left out, a different name stays", async () => {
    const same = fact("name", "Name", "Laptop, 14 in");
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": details({ fields: [same, fact("model", "Model", "Dell")] }) }));
    const first = await renderApp({ path: "/asset/42" });
    await panel();
    expect(screen.queryByText("Name", { selector: "dt" })).toBeNull();
    first.unmount();
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": details({ fields: [fact("name", "Name", "Other name")] }) }));
    await renderApp({ path: "/asset/42" });
    await panel();
    expect(valueOf("Name")).toHaveTextContent("Other name");
  });

  it("print controls come before details", async () => {
    mockApi(routes());
    await renderApp({ path: "/asset/42" });
    await panel();
    const detailsHeading = screen.getByRole("heading", { name: "Details from Snipe-IT" });
    const preview = screen.getByRole("heading", { name: "Preview" });
    const print = screen.getByRole("heading", { name: "Print" });
    const follows = (a: Node, b: Node) => Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    expect(follows(preview, print)).toBe(true);
    expect(follows(print, detailsHeading)).toBe(true);
  });

  it("the picture sits beside the title and comes from the image route", async () => {
    mockApi(routes());
    await renderApp({ path: "/asset/42" });
    await panel();
    expect(screen.getByRole("img", { name: "Image from Snipe-IT" })).toHaveAttribute("src", "/api/v1/lookup/snipeit/42/image?size=thumb");
  });

  it("an item without a picture shows the placeholder and asks for nothing", async () => {
    const { calls } = mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": details({ image: false }) }));
    await renderApp({ path: "/asset/42" });
    await panel();
    expect(screen.getByRole("img", { name: "No image" })).toBeVisible();
    expect(calls.some((c) => c.path.endsWith("/image"))).toBe(false);
    expect(screen.queryByText(/could not be loaded from Snipe-IT/)).toBeNull();
  });

  it("while the details are on their way the picture box is neutral, not 'No image'", async () => {
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": () => new Promise<never>(() => {}) }));
    await renderApp({ path: "/asset/42" });
    await screen.findByRole("heading", { level: 2, name: "Details from Snipe-IT" });
    expect(screen.queryByRole("img", { name: "No image" })).toBeNull();
    expect(screen.queryByRole("img", { name: "Image from Snipe-IT" })).toBeNull();
  });

  it("the picture box is neutral again while Try again asks for the details", async () => {
    let answer = 0;
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": () => (answer++ === 0 ? respond(502, { detail: { error_code: "integration_lookup_failed", error_message: "x" } }) : new Promise<never>(() => {})) }));
    await renderApp({ path: "/asset/42" });
    await screen.findByText("The details could not be loaded from Snipe-IT. Printing is not affected.");
    fireEvent.click(screen.getByRole("button", { name: "Try again: details from Snipe-IT" }));
    await waitFor(() => expect(screen.queryByRole("img", { name: "No image" })).toBeNull());
    expect(screen.queryByRole("img", { name: "Image from Snipe-IT" })).toBeNull();
  });

  it("joins the place with the default place, the purchase date with the cost, the person with the checkout day", async () => {
    const fields = [
      fact("assigned_to", "Assigned to", "Sam Example", "text", { person: true }),
      fact("checked_out", "Checked out", "2026-11-03", "date"),
      fact("location", "Location", "Office · Desk 4"),
      fact("default_location", "Default location", "Office"),
      fact("purchase_date", "Purchase date", "2025-03-14", "date"),
      fact("purchase_cost", "Purchase cost", "1249.00", "money", { currency: "EUR" }),
    ];
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": details({ fields }) }));
    await renderApp({ path: "/asset/42" });
    await panel();
    expect(flat(valueOf("Assigned to").textContent)).toBe("Sam Example (checked out 3 Nov 2026)");
    expect(flat(valueOf("Location").textContent)).toBe("Office · Desk 4 (default: Office)");
    expect(flat(valueOf("Purchased").textContent)).toBe("14 Mar 2025 · EUR 1,249.00");
    expect(screen.queryByText("Default location", { selector: "dt" })).toBeNull();
    expect(screen.queryByText("Purchase cost", { selector: "dt" })).toBeNull();
  });

  it("one fact of a pair is shown alone with its own label", async () => {
    const fields = [fact("default_location", "Default location", "Office"), fact("purchase_cost", "Purchase cost", "5", "money")];
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": details({ fields }) }));
    await renderApp({ path: "/asset/42" });
    await panel();
    expect(valueOf("Default location")).toHaveTextContent("Office");
    expect(valueOf("Purchase cost")).toHaveTextContent("5.00");
    expect(screen.queryByText("Purchased", { selector: "dt" })).toBeNull();
  });

  it("no checkout day beside a masked person, even if one came along", async () => {
    const fields = [fact("assigned_to", "Assigned to", null, "text", { person: true }), fact("checked_out", "Checked out", "2031-07-19", "date")];
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": details({ fields, restricted: ["assigned_to"] }) }));
    await renderApp({ path: "/asset/42" });
    await panel();
    expect(valueOf("Assigned to")).toHaveTextContent("Hidden");
    expect(screen.queryByText(/19 Jul 2031|2031/)).toBeNull();
    expect(screen.queryByText("Checked out", { selector: "dt" })).toBeNull();
  });

  it("labels are in the viewer's language, with the integration's word only for a key this build does not know", async () => {
    const fields = [fact("tag", "Asset tag", "AT-1"), fact("purchase_cost", "Purchase cost", "5", "money"), fact("something_new", "Their word", "x")];
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": details({ fields }) }));
    await renderApp({ path: "/asset/42", language: "de" });
    await panel();
    expect(valueOf("Inventarnummer")).toHaveTextContent("AT-1");
    expect(valueOf("Kaufpreis")).toHaveTextContent("5,00");
    expect(valueOf("Their word")).toHaveTextContent("x");
    expect(screen.queryByText("Asset tag", { selector: "dt" })).toBeNull();
  });

  it("image error shows the placeholder", async () => {
    mockApi(routes());
    await renderApp({ path: "/asset/42" });
    await panel();
    fireEvent.error(screen.getByRole("img", { name: "Image from Snipe-IT" }));
    expect(screen.getByRole("img", { name: "Image could not be loaded" })).toBeVisible();
    expect(screen.getByText("The image could not be loaded from Snipe-IT. Everything else is shown.")).toBeVisible();
    // the details stay
    expect(valueOf("Model")).toHaveTextContent("Dell Latitude 5440");
  });

  it("details failure does not block printing", async () => {
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": respond(502, { detail: { error_code: "integration_lookup_failed", error_message: "x" } }) }));
    await renderApp({ path: "/asset/42" });
    expect(await screen.findByText("The details could not be loaded from Snipe-IT. Printing is not affected.")).toBeVisible();
    expect(screen.getByRole("button", { name: "Add to print inbox" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Try again: details from Snipe-IT" })).toBeVisible();
  });

  it("an answer without a single fact shows no panel", async () => {
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": details({ fields: [fact("company", "Company", null)] }) }));
    await renderApp({ path: "/asset/42" });
    await screen.findByRole("heading", { level: 2, name: "Print" });
    await waitFor(() => expect(screen.queryByText("Loading…")).toBeNull());
    expect(screen.queryByRole("heading", { name: /Details from/ })).toBeNull();
  });

  it("an integration without details shows no panel and no note", async () => {
    mockApi(routes({ "GET /api/v1/lookup/snipeit/42/details": respond(404, { detail: { error_code: "integration_details_unsupported", error_message: "x" } }) }));
    await renderApp({ path: "/asset/42" });
    await screen.findByRole("heading", { level: 1, name: "Laptop, 14 in" });
    await screen.findByRole("heading", { name: "Print" });
    expect(screen.queryByRole("heading", { name: /Details from/ })).toBeNull();
    expect(screen.queryByText(/could not be loaded from Snipe-IT/)).toBeNull();
  });
});

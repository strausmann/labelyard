// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, SIGNED_IN, widenAppWaits } from "../../../test-utils";
import {
  ARCHIVE,
  asnError,
  asnRoutes,
  connection,
  connectionDetail,
  DEFAULT,
  INVOICES,
  MINE,
  SECOND,
  seriesRow,
  SHARED,
  type RouteOptions,
} from "../../asn/testkit";
import { KEY_ADMIN, mockApi, respond, settingsList } from "../../test-api";

widenAppWaits();
vi.setConfig({ testTimeout: 20_000 });
afterEach(() => vi.unstubAllGlobals());

const PAGE = "/settings/integrations/paperless/connection";
/** An invented token, built when the test runs: nothing in the repository looks like a credential. */
const TOKEN = ["tok", crypto.randomUUID()].join("-");
const OTHER_TOKEN = ["tok", crypto.randomUUID()].join("-");

const shared = seriesRow({ id: SHARED, name: "Shared", marker: "GEM", range_from: 20000, range_to: 29999, example: "ASN-GEM-20107" });
const invoices = seriesRow({ id: INVOICES, name: "Invoices", marker: "", range_from: 1, range_to: 99999, padding: 6, example: "BIZ000107" });
const BUSINESS = connection({ id: SECOND, name: "Business Paperless", prefix: "BIZ", series_count: 1 });
const BUSINESS_DETAIL = connectionDetail({ id: SECOND, name: "Business Paperless", prefix: "BIZ", series_count: 1, url: "https://business.example.invalid" });

const TWO: RouteOptions = {
  connections: [connection({ series_count: 2 }), BUSINESS],
  series: { [DEFAULT]: [seriesRow(), shared], [SECOND]: [invoices] },
  extra: { [`GET /api/v1/asn/connections/${SECOND}`]: BUSINESS_DETAIL },
};

interface Open {
  routes?: RouteOptions;
  extra?: Record<string, unknown>;
  language?: "en" | "de";
  session?: typeof SIGNED_IN;
  settings?: Parameters<typeof settingsList>[0];
}

async function open({ routes = TWO, extra = {}, language = "en", session, settings }: Open = {}) {
  const mocked = mockApi({
    "GET /api/v1/settings": settingsList(settings),
    "GET /api/v1/admin/api-keys": [KEY_ADMIN],
    "PUT /api/v1/settings": () => settingsList(settings),
    ...asnRoutes(routes),
    ...extra,
  });
  const app = await renderApp({ path: PAGE, language, ...(session ? { session } : {}) });
  return { ...mocked, ...app };
}

const region = async (name: string) => within(await screen.findByRole("region", { name }));
const family = () => region("Family Paperless");
const business = () => region("Business Paperless");
const bar = () => screen.getByRole("button", { name: "Save" });
const click = (name: string | RegExp, scope: Pick<typeof screen, "getByRole"> = screen) => userEvent.click(scope.getByRole("button", { name }));
const type = (name: string, text: string) => userEvent.type(screen.getByRole("textbox", { name }), text);
const sent = (calls: { method: string; path: string; body?: string | undefined }[], method: string, path: string) => calls.filter((c) => c.method === method && c.path === path);
const parsed = (call: { body?: string | undefined } | undefined) => JSON.parse(call!.body!) as Record<string, unknown>;

describe("the connection list", () => {
  it("the connection list shows each connection with its own prefix and probe state", async () => {
    await open({ routes: { ...TWO, connections: [connection({ series_count: 2 }), { ...BUSINESS, state: "not_reachable" }] } });
    const one = await family();
    expect(one.getByText("Connected")).toBeVisible();
    expect(one.getByText("ASN", { selector: "code" })).toBeVisible();
    expect(one.queryByText("BIZ")).toBeNull();
    const two = await business();
    expect(two.getByText("Not reachable")).toBeVisible();
    expect(two.getByText("BIZ", { selector: "code" })).toBeVisible();
    expect(two.queryByText("Connected")).toBeNull();
    // Each connection has its own series table.
    expect(one.getByRole("table", { name: "Series of Family Paperless" })).toBeVisible();
    expect(two.getByRole("table", { name: "Series of Business Paperless" })).toBeVisible();
  });

  it('the token line reads "token (sealed), the hub only reads"', async () => {
    await open();
    for (const scope of [await family(), await business()]) {
      expect(scope.getByText(/token \(sealed\), the hub only reads/)).toBeVisible();
      // The mockup's wording is wrong for Paperless: it has no read-only token, the hub only reads with an ordinary one.
      expect(scope.queryByText(/read-only token/)).toBeNull();
    }
  });

  it.each([
    ["hidden_documents", "This token does not see every document"],
    ["unverified", "It is not known whether this token sees every document"],
  ] as const)("a connection whose visibility is hidden_documents or unverified shows the warning (%s)", async (visibility, title) => {
    await open({ routes: { ...TWO, connections: [connection({ series_count: 2, visibility }), BUSINESS] } });
    const one = await family();
    expect(one.getByText(title)).toBeVisible();
    expect((await business()).queryByText(title)).toBeNull();
  });

  it("a connection whose visibility is ok or not yet known shows no warning", async () => {
    await open({ routes: { ...TWO, connections: [connection({ series_count: 2, visibility: "ok" }), { ...BUSINESS, visibility: null, state: "not_reachable" }] } });
    await family();
    expect(screen.queryByText(/does not see every document|whether this token sees/)).toBeNull();
  });

  it("two connections with address_shared true both show the warning, also right after a settings save of default", async () => {
    let saved = false;
    const list = () => [connection({ series_count: 2, address_shared: saved, ...(saved ? { name: "Home Paperless" } : {}) }), { ...BUSINESS, address_shared: saved }];
    const { calls } = await open({
      routes: TWO,
      extra: {
        "GET /api/v1/asn/connections": () => list(),
        "PUT /api/v1/settings": () => {
          saved = true;
          return settingsList({ "integrations.paperless.name": { value: "Home Paperless", is_set: true } });
        },
      },
    });
    await family();
    expect(screen.queryByText("Another connection points to the same Paperless")).toBeNull();
    const before = calls.filter((c) => c.path === "/api/v1/asn/connections").length;
    // A settings save of default: its answer cannot carry the warning, so the list is read again.
    await click(/^Edit connection/,await family());
    const name = await screen.findByRole("textbox", { name: "Name" });
    await userEvent.clear(name);
    await userEvent.type(name, "Home Paperless");
    await click("Save");
    expect(await screen.findAllByText("Another connection points to the same Paperless")).toHaveLength(2);
    expect(calls.filter((c) => c.path === "/api/v1/asn/connections").length).toBeGreaterThan(before);
    expect(await screen.findByRole("region", { name: "Home Paperless" })).toBeVisible();
    // The warning says what to do and that printing stays possible.
    expect(screen.getAllByText(/Every connection has to be a different Paperless/)).toHaveLength(2);
  });

  it("the badge reads Checking while the state is checking and the list is asked again", async () => {
    let asked = 0;
    await open({
      routes: { ...TWO, connections: [connection({ series_count: 2, state: "checking" }), BUSINESS] },
      extra: {
        "GET /api/v1/asn/connections": () => {
          asked += 1;
          return [connection({ series_count: 2, state: asked === 1 ? "checking" : "connected" }), BUSINESS];
        },
      },
    });
    const one = await family();
    expect(await one.findByText("Checking")).toBeVisible();
    // Calm: no alert, no error word, and the table and the buttons are there while it is asked.
    expect(screen.queryByRole("alert")).toBeNull();
    expect(one.queryByText(/Not reachable|error/i)).toBeNull();
    expect(one.getByRole("button", { name: /^Edit connection/ })).toBeEnabled();
    await waitFor(() => expect(asked).toBeGreaterThan(1), { timeout: 6000 });
    expect(await one.findByText("Connected")).toBeVisible();
    expect(one.queryByText("Checking")).toBeNull();
  });

  it("the name of default is a field of the settings form and the list shows it", async () => {
    let renamed = false;
    const { calls } = await open({
      routes: TWO,
      extra: {
        "PUT /api/v1/settings": () => {
          renamed = true;
          return settingsList({ "integrations.paperless.name": { value: "Our archive", is_set: true } });
        },
        "GET /api/v1/asn/connections": () => [connection({ name: renamed ? "Our archive" : "Family Paperless", series_count: 2 }), BUSINESS],
      },
    });
    // The list shows the name of the setting; the identifier stays default.
    expect((await family()).getByRole("heading", { name: "Family Paperless" })).toBeVisible();
    await click(/^Edit connection/,await family());
    const name = await screen.findByRole("textbox", { name: "Name" });
    expect(name).toHaveValue("Family Paperless");
    await userEvent.clear(name);
    await userEvent.type(name, "Our archive");
    await click("Save");
    expect(await screen.findByRole("region", { name: "Our archive" })).toBeVisible();
    const put = sent(calls, "PUT", "/api/v1/settings");
    expect(put).toHaveLength(1);
    // Only the changed setting travels; the identifier is not part of it.
    expect(parsed(put[0])).toEqual({ values: { "integrations.paperless.name": "Our archive" } });
    expect(calls.some((c) => c.path === "/api/v1/asn/connections/default" && c.method !== "GET")).toBe(false);
  });
});

describe("the series of a connection", () => {
  it("Looks like shows the server-built example text", async () => {
    // An example no client could build: it must be taken from the answer, not composed from marker, padding and range.
    await open({ routes: { ...TWO, series: { [DEFAULT]: [seriesRow({ example: "SERVER-BUILT 107" }), shared], [SECOND]: [invoices] } } });
    const table = (await family()).getByRole("table", { name: "Series of Family Paperless" });
    expect(within(table).getByText("SERVER-BUILT 107")).toBeVisible();
    expect(within(table).getByText("ASN-GEM-20107")).toBeVisible();
    expect(within(table).queryByText("ASN00107")).toBeNull();
  });

  it("shows name, marker, range and digits of each series, the range formatted for the language", async () => {
    await open();
    const table = (await family()).getByRole("table", { name: "Series of Family Paperless" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2);
    const cells = (row: HTMLElement) => within(row).getAllByRole("cell").slice(0, 5).map((cell) => cell.lastElementChild?.textContent);
    expect(cells(rows[0]!)).toEqual(["Mine", "none", "1–9,999", "5", "ASN00107"]);
    expect(cells(rows[1]!)).toEqual(["Shared", "GEM", "20,000–29,999", "5", "ASN-GEM-20107"]);
  });

  it("an empty connection shows Add a series first", async () => {
    await open({ routes: { connections: [connection({ series_count: 0 })], series: { [DEFAULT]: [] } } });
    const one = await family();
    expect(one.getByText("Add a series first")).toBeVisible();
    expect(one.queryByRole("table")).toBeNull();
    expect(one.getByRole("button", { name: /^Add series/ })).toBeEnabled();
  });

  it("a connection with one series and one with thirty read the same way", async () => {
    const many = Array.from({ length: 30 }, (_, i) => seriesRow({ id: `5e1f0000-0000-4000-8000-0000000001${String(i).padStart(2, "0")}`, name: `Series number ${i + 1} with a rather long name that must wrap and not push the buttons out`, range_from: 1000 * i + 1, range_to: 1000 * i + 999, example: `ASN${i}` }));
    await open({ routes: { connections: [connection({ series_count: 30 })], series: { [DEFAULT]: many } } });
    const table = (await family()).getByRole("table", { name: "Series of Family Paperless" });
    expect(within(table).getAllByRole("row")).toHaveLength(31);
    expect(within(table).getByRole("button", { name: /^Edit Series number 30/ })).toBeVisible();
  });

  it("formats numbers and ranges for the language and speaks German like a person", async () => {
    await open({ language: "de" });
    const one = await region("Family Paperless");
    const table = one.getByRole("table", { name: "Serien von Family Paperless" });
    const cells = within(within(table).getAllByRole("row")[1]!).getAllByRole("cell");
    expect(cells.slice(0, 4).map((cell) => cell.lastElementChild?.textContent)).toEqual(["Mine", "keine", "1–9.999", "5"]);
    expect(one.getByText(/Token \(versiegelt\), der Hub liest nur/)).toBeVisible();
    expect(one.getByRole("button", { name: /^Serie zu Family Paperless hinzufügen$/ })).toBeVisible();
  });
});

describe("the token", () => {
  const addForm = async () => {
    await click("Add Paperless connection");
    await screen.findByRole("heading", { name: "Add Paperless connection" });
  };

  it("adding a connection seals the token field and never shows it again", async () => {
    const created = connectionDetail({ id: "third", name: "Third Paperless", prefix: "ASN", series_count: 0, url: "https://third.example.invalid" });
    let list = TWO.connections!;
    const { calls } = await open({
      extra: {
        "POST /api/v1/asn/connections": () => {
          list = [...list, connection({ id: "third", name: "Third Paperless", series_count: 0 })];
          return respond(201, created);
        },
        "GET /api/v1/asn/connections": () => list,
        "GET /api/v1/asn/connections/third": created,
        "GET /api/v1/asn/connections/third/series": [],
      },
    });
    await family();
    await addForm();
    const field = screen.getByLabelText("Token") as HTMLInputElement;
    // Write-only: a password field that the browser is not asked to remember.
    expect(field).toHaveAttribute("type", "password");
    expect(field).toHaveAttribute("autocomplete", "new-password");
    await type("Name", "Third Paperless");
    await type("Address the hub uses", "https://third.example.invalid");
    await userEvent.type(field, TOKEN);
    await click("Save");
    expect(await screen.findByRole("region", { name: "Third Paperless" })).toBeVisible();
    const post = sent(calls, "POST", "/api/v1/asn/connections");
    expect(post).toHaveLength(1);
    expect(parsed(post[0])).toMatchObject({ name: "Third Paperless", url: "https://third.example.invalid", token: TOKEN });
    // The token is in that one request and nowhere else: not in the page, not in a later request, and the field is empty again.
    expect(document.body.innerHTML).not.toContain(TOKEN);
    expect(document.body.textContent).not.toContain(TOKEN);
    for (const c of calls.filter((c) => c !== post[0])) expect(c.body ?? "", `${c.method} ${c.path}`).not.toContain(TOKEN);
    expect(screen.queryByLabelText("Token")).toBeNull();
    // Opened again for an edit it is empty, and says that one is saved.
    await click(/^Edit connection/,await region("Third Paperless"));
    const again = (await screen.findByLabelText("Token")) as HTMLInputElement;
    expect(again.value).toBe("");
    expect(again).toHaveAttribute("placeholder", "Saved — enter a new value to replace");
    expect(document.body.innerHTML).not.toContain(TOKEN);
  });

  it("a rename sends no token and a refusal never brings the typed token back into the page", async () => {
    const { calls } = await open({
      extra: {
        [`PATCH /api/v1/asn/connections/${SECOND}`]: () => asnError(422, "paperless_connection_address_in_use", "x", { field: "url" }),
      },
    });
    await click(/^Edit connection/,await business());
    const name = await screen.findByRole("textbox", { name: "Name" });
    await userEvent.clear(name);
    await userEvent.type(name, "Invoices archive");
    await click("Save");
    await waitFor(() => expect(sent(calls, "PATCH", `/api/v1/asn/connections/${SECOND}`)).toHaveLength(1));
    expect(parsed(sent(calls, "PATCH", `/api/v1/asn/connections/${SECOND}`)[0])).toEqual({ name: "Invoices archive" });
    // Now an address and a token that the hub refuses: the token stays in its own field and appears in no text.
    const url = screen.getByRole("textbox", { name: "Address the hub uses" });
    await userEvent.clear(url);
    await userEvent.type(url, "https://elsewhere.example.invalid");
    await userEvent.type(screen.getByLabelText("Token"), OTHER_TOKEN);
    await click("Save");
    expect(await screen.findByText(/Another connection already points to this address/)).toBeVisible();
    for (const text of [document.body.textContent ?? "", ...screen.getAllByRole("alert").map((a) => a.textContent ?? "")]) expect(text).not.toContain(OTHER_TOKEN);
  });

  it("changing the address demands the token again", async () => {
    const { calls } = await open();
    await click(/^Edit connection/,await business());
    const url = await screen.findByRole("textbox", { name: "Address the hub uses" });
    expect(url).toHaveValue("https://business.example.invalid");
    await userEvent.clear(url);
    await userEvent.type(url, "https://moved.example.invalid");
    // The save waits for the token, and the field says why.
    expect(screen.getByText("This token is saved for the old address. Enter it again to use the new address.")).toBeVisible();
    expect(bar()).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Token"), TOKEN);
    expect(bar()).toBeEnabled();
    await click("Save");
    await waitFor(() => expect(sent(calls, "PATCH", `/api/v1/asn/connections/${SECOND}`)).toHaveLength(1));
    expect(parsed(sent(calls, "PATCH", `/api/v1/asn/connections/${SECOND}`)[0])).toEqual({ url: "https://moved.example.invalid", token: TOKEN });
  });

  it("an address typed the same way (a closing slash, a space) is not a new address and needs no token", async () => {
    await open();
    await click(/^Edit connection/,await business());
    const url = await screen.findByRole("textbox", { name: "Address the hub uses" });
    await userEvent.type(url, "/ ");
    expect(screen.queryByText(/saved for the old address/)).toBeNull();
    expect(bar()).toBeDisabled(); // nothing that counts changed
  });

  it("the address of a new connection must be a different Paperless, and the page says so where a person adds one", async () => {
    await open();
    await family();
    await click("Add Paperless connection");
    expect(await screen.findByText(/Every connection must be a different Paperless/)).toBeVisible();
  });

  it("a third connection created through the API appears in the list", async () => {
    const third = connection({ id: "third", name: "Third Paperless", prefix: "TRD", series_count: 0 });
    await open({ routes: { ...TWO, connections: [...TWO.connections!, third] }, extra: { "GET /api/v1/asn/connections/third/series": [] } });
    const scope = await region("Third Paperless");
    expect(scope.getByText("TRD", { selector: "code" })).toBeVisible();
    expect(scope.getByText("Add a series first")).toBeVisible();
    for (const name of ["Family Paperless", "Business Paperless", "Third Paperless"]) expect(screen.getByRole("region", { name })).toBeVisible();
  });
});

describe("the series editor", () => {
  const edit = async (name: string) => {
    await click(`Edit ${name}`, await family());
    return screen.findByRole("region", { name: `Edit series “${name}”` });
  };

  it("names a digit in the marker at once, without a request, and takes it back when it is gone", async () => {
    const { calls } = await open();
    const editor = within(await edit("Shared"));
    const marker = editor.getByRole("textbox", { name: "Marker" });
    await userEvent.clear(marker);
    await userEvent.type(marker, "G3M");
    expect(await editor.findByText("Letters only: remove the digit.")).toBeVisible();
    expect(marker).toBeInvalid();
    expect(bar()).toBeDisabled();
    expect(calls.filter((c) => c.method !== "GET")).toEqual([]);
    await userEvent.clear(marker);
    await userEvent.type(marker, "gem");
    expect(editor.queryByText(/Letters only: remove/)).toBeNull();
    expect(marker).toBeValid();
    expect(bar()).toBeEnabled();
  });

  it("the server error asn_series_overlap is shown on the range field and names no client-side rule", async () => {
    // The same numbers would overlap on the client's own reading too; the form sends them anyway and shows what the hub says.
    const { calls } = await open({
      extra: {
        [`PATCH /api/v1/asn/connections/${DEFAULT}/series/${SHARED}`]: () =>
          asnError(422, "asn_series_overlap", "The range overlaps another series of the connection.", {
            field: "range_from",
            overlaps: { series_id: MINE, name: "Mine", range_from: 1, range_to: 9999 },
          }),
      },
    });
    const editor = within(await edit("Shared"));
    const to = editor.getByRole("textbox", { name: "Numbers to" });
    await userEvent.clear(to);
    await userEvent.type(to, "9000");
    expect(editor.queryByText(/overlaps/)).toBeNull(); // nothing is said before the hub has answered
    await click("Save");
    expect(await editor.findByText(/This range overlaps the series “Mine” \(1–9,999\) on the same connection\./)).toBeVisible();
    expect(editor.getByText(/Choose numbers that no other series of Family Paperless uses\./)).toBeVisible();
    expect(to).toBeInvalid();
    expect(editor.getByRole("textbox", { name: "Numbers from" })).toBeInvalid();
    expect(sent(calls, "PATCH", `/api/v1/asn/connections/${DEFAULT}/series/${SHARED}`)).toHaveLength(1);
    // The banner of the mockup, and the series is not touched in the list.
    expect(screen.getByRole("alert")).toHaveTextContent("Not saved.");
  });

  it("the overlap error names the other series and its range from the structured fields of the answer", async () => {
    await open({
      extra: {
        [`PATCH /api/v1/asn/connections/${DEFAULT}/series/${SHARED}`]: () =>
          asnError(422, "asn_series_overlap", "message of the server that must not be shown", {
            field: "range_from",
            overlaps: { series_id: MINE, name: "Hobby box", range_from: 15000, range_to: 120000 },
          }),
      },
    });
    const editor = within(await edit("Shared"));
    await userEvent.type(editor.getByRole("textbox", { name: "Name" }), "!");
    await click("Save");
    expect(await editor.findByText(/overlaps the series “Hobby box” \(15,000–120,000\)/)).toBeVisible();
    expect(screen.queryByText(/message of the server/)).toBeNull();
  });

  it("shows a range, a padding and a marker refusal on the field the hub names", async () => {
    const refusals: Record<string, [string, string]> = {
      asn_series_range_invalid: ["range_to", "Numbers to"],
      asn_series_padding_invalid: ["padding", "Digits"],
      asn_marker_invalid: ["marker", "Marker"],
    };
    for (const [code, [field, label]] of Object.entries(refusals)) {
      const { unmount } = await open({
        extra: { [`PATCH /api/v1/asn/connections/${DEFAULT}/series/${SHARED}`]: () => asnError(422, code, "x", { field }) },
      });
      const editor = within(await edit("Shared"));
      await userEvent.type(editor.getByRole("textbox", { name: "Name" }), "!");
      await click("Save");
      await waitFor(() => expect(editor.getByRole("textbox", { name: label })).toBeInvalid());
      for (const other of ["Numbers from", "Digits", "Marker", "Numbers to"].filter((n) => n !== label)) {
        expect(editor.getByRole("textbox", { name: other }), `${other} is not the field of ${code}`).toBeValid();
      }
      unmount();
      vi.unstubAllGlobals();
    }
  });

  it("a range edit that would leave held numbers outside is refused with the reason and the way on", async () => {
    await open({
      extra: {
        [`PATCH /api/v1/asn/connections/${DEFAULT}/series/${MINE}`]: () => asnError(422, "asn_series_range_excludes_reservations", "x", { field: "range_from" }),
      },
    });
    await click("Edit Mine", await family());
    const editor = within(await screen.findByRole("region", { name: "Edit series “Mine”" }));
    const to = editor.getByRole("textbox", { name: "Numbers to" });
    await userEvent.clear(to);
    await userEvent.type(to, "400");
    await click("Save");
    expect(await editor.findByText(/would leave numbers of this series outside it/)).toBeVisible();
    expect(editor.getByText(/Release the ones you can on the numbers page first/)).toBeVisible();
    expect(editor.getByRole("link", { name: "Open the ASN numbers" })).toHaveAttribute("href", "/asn");
    // The link has a line of its own: inside the sentence its touch height would pull the lines of the hint apart.
    expect(editor.getByRole("link", { name: "Open the ASN numbers" }).parentElement).toHaveClass("block");
  });

  it("sends only what changed and closes with the saved series in the list", async () => {
    let row = shared;
    const { calls } = await open({
      extra: {
        "GET /api/v1/asn/connections/default/series": () => [seriesRow(), row],
        [`PATCH /api/v1/asn/connections/${DEFAULT}/series/${SHARED}`]: () => {
          row = { ...shared, range_to: 30500 };
          return row;
        },
      },
    });
    const editor = within(await edit("Shared"));
    const to = editor.getByRole("textbox", { name: "Numbers to" });
    await userEvent.clear(to);
    await userEvent.type(to, "30500");
    expect(screen.getByText("Unsaved")).toBeVisible();
    await click("Save");
    await waitFor(() => expect(screen.queryByRole("region", { name: "Edit series “Shared”" })).toBeNull());
    expect(parsed(sent(calls, "PATCH", `/api/v1/asn/connections/${DEFAULT}/series/${SHARED}`)[0])).toEqual({ range_to: 30500 });
    expect(within((await family()).getByRole("table")).getByText("20,000–30,500")).toBeVisible();
    expect(screen.queryByText("Unsaved")).toBeNull();
  });

  it("adds a series: the body carries the numbers as numbers, the marker as typed", async () => {
    const created = seriesRow({ id: ARCHIVE, name: "Archive", marker: "ARC", range_from: 30000, range_to: 30099, example: "ASN-ARC-30106" });
    let list = [seriesRow(), shared];
    const { calls } = await open({
      extra: {
        "GET /api/v1/asn/connections/default/series": () => list,
        [`POST /api/v1/asn/connections/${DEFAULT}/series`]: () => {
          list = [...list, created];
          return respond(201, created);
        },
      },
    });
    await click(/^Add series/,await family());
    const editor = within(await screen.findByRole("region", { name: "Add series to Family Paperless" }));
    expect(bar()).toBeDisabled();
    await userEvent.type(editor.getByRole("textbox", { name: "Name" }), "Archive");
    await userEvent.type(editor.getByRole("textbox", { name: "Marker" }), "arc");
    await userEvent.type(editor.getByRole("textbox", { name: "Numbers from" }), "30000");
    await userEvent.type(editor.getByRole("textbox", { name: "Numbers to" }), "30099");
    expect(editor.getByRole("textbox", { name: "Digits" })).toHaveValue("5");
    await click("Save");
    expect(await (await family()).findByText("ASN-ARC-30106")).toBeVisible();
    expect(parsed(sent(calls, "POST", `/api/v1/asn/connections/${DEFAULT}/series`)[0])).toEqual({ name: "Archive", marker: "arc", range_from: 30000, range_to: 30099, padding: 5 });
  });

  it("says plainly what a change of marker or digits means for labels that are printed, and says it for no other change", async () => {
    await open();
    const editor = within(await edit("Shared"));
    expect(editor.queryByText("Printed labels keep their text")).toBeNull();
    await userEvent.type(editor.getByRole("textbox", { name: "Numbers to" }), "0");
    expect(editor.queryByText("Printed labels keep their text")).toBeNull();
    const marker = editor.getByRole("textbox", { name: "Marker" });
    await userEvent.clear(marker);
    await userEvent.type(marker, "FAM");
    const note = editor.getByRole("note");
    expect(note).toHaveTextContent("Printed labels keep their text");
    expect(note).toHaveTextContent(/A page of an older job that failed cannot be printed again after this change; print a new page instead\./);
    // No prohibition and no alarm: it is a note, not an alert.
    expect(within(note).queryByRole("alert")).toBeNull();
    expect(bar()).toBeEnabled();
    // Putting the marker back takes the note away.
    await userEvent.clear(marker);
    await userEvent.type(marker, "GEM");
    expect(editor.queryByText("Printed labels keep their text")).toBeNull();
  });

  it("closes without saving on Cancel and keeps the list as it was", async () => {
    const { calls } = await open();
    const editor = within(await edit("Shared"));
    await userEvent.type(editor.getByRole("textbox", { name: "Name" }), " changed");
    await click("Cancel", editor);
    expect(screen.queryByRole("region", { name: "Edit series “Shared”" })).toBeNull();
    expect(calls.filter((c) => c.method !== "GET")).toEqual([]);
    expect(within((await family()).getByRole("table")).getByText("Shared")).toBeVisible();
  });
});

describe("leaving with edits", () => {
  const dialog = () => screen.findByRole("alertdialog", { name: "Leave without saving?" });
  const sidebarJobs = () => within(screen.getAllByRole("navigation", { name: "Main" })[0]!).getByRole("link", { name: "Jobs" });
  const editShared = async () => {
    await click("Edit Shared", await family());
    const editor = within(await screen.findByRole("region", { name: "Edit series “Shared”" }));
    await userEvent.type(editor.getByRole("textbox", { name: "Name" }), "!");
  };

  it("leaving with an unsaved series edit asks first", async () => {
    const { router } = await open();
    await editShared();
    await userEvent.click(sidebarJobs());
    const ask = await dialog();
    await userEvent.click(within(ask).getByRole("button", { name: "Keep editing" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(router.state.location.pathname).toBe(PAGE);
    expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("Shared!");
    await userEvent.click(sidebarJobs());
    await userEvent.click(within(await dialog()).getByRole("button", { name: "Discard changes" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/jobs"));
  });

  it("Save and leave saves the series, then leaves", async () => {
    const { router, calls } = await open({ extra: { [`PATCH /api/v1/asn/connections/${DEFAULT}/series/${SHARED}`]: () => ({ ...shared, name: "Shared!" }) } });
    await editShared();
    await userEvent.click(sidebarJobs());
    await userEvent.click(within(await dialog()).getByRole("button", { name: "Save and leave" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/jobs"));
    expect(sent(calls, "PATCH", `/api/v1/asn/connections/${DEFAULT}/series/${SHARED}`)).toHaveLength(1);
  });

  it("asks nothing while nothing was changed, with the editor open or closed", async () => {
    const { router } = await open();
    await userEvent.click(sidebarJobs());
    await waitFor(() => expect(router.state.location.pathname).toBe("/jobs"));
    expect(screen.queryByRole("alertdialog")).toBeNull();
    await userEvent.click(within(screen.getAllByRole("navigation", { name: "Main" })[0]!).getByRole("link", { name: /Settings/ }));
    await waitFor(() => expect(router.state.location.pathname).toMatch(/^\/settings/));
    await router.navigate({ to: "/settings/integrations/$app/$tab", params: { app: "paperless", tab: "connection" } });
    await click("Edit Shared", await family());
    await screen.findByRole("region", { name: "Edit series “Shared”" });
    await userEvent.click(sidebarJobs());
    await waitFor(() => expect(router.state.location.pathname).toBe("/jobs"));
    expect(screen.queryByRole("alertdialog")).toBeNull();
  });

  it("an edit of a connection takes part in the guard too, and so does a changed address of the default connection", async () => {
    await open();
    await click(/^Edit connection/,await business());
    await userEvent.type(await screen.findByRole("textbox", { name: "Name" }), "!");
    await userEvent.click(sidebarJobs());
    expect(await dialog()).toBeVisible();
    await userEvent.click(within(await dialog()).getByRole("button", { name: "Keep editing" }));
    await click("Cancel");
    await click(/^Edit connection/,await family());
    await userEvent.type(await screen.findByRole("textbox", { name: "Name" }), "!");
    await userEvent.click(sidebarJobs());
    expect(await dialog()).toBeVisible();
  });

  it("opening another editor while one has edits asks before it takes them away", async () => {
    await open();
    await editShared();
    await click("Edit Mine", await family());
    const ask = await screen.findByRole("alertdialog", { name: "Discard your changes?" });
    await userEvent.click(within(ask).getByRole("button", { name: "Keep editing" }));
    expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("Shared!");
    await click("Edit Mine", await family());
    await userEvent.click(within(await screen.findByRole("alertdialog", { name: "Discard your changes?" })).getByRole("button", { name: "Discard changes" }));
    expect(await screen.findByRole("region", { name: "Edit series “Mine”" })).toBeVisible();
  });
});

describe("deleting", () => {
  it("asks first and names what is deleted; Keep series deletes nothing", async () => {
    const { calls } = await open();
    await click("Delete Shared", await family());
    const ask = await screen.findByRole("alertdialog", { name: "Delete the series “Shared”?" });
    expect(ask).toHaveTextContent("20,000–29,999");
    // A connection can carry the name "Paperless": the text says that the series leaves the connection, not the program.
    expect(ask).toHaveTextContent("from the connection “Family Paperless”.");
    expect(ask).toHaveTextContent(/Labels that were printed keep their text\. Nothing changes in Paperless\./);
    await userEvent.click(within(ask).getByRole("button", { name: "Keep series" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(calls.filter((c) => c.method === "DELETE")).toEqual([]);
  });

  it("deletes the series after the question and reads the list again", async () => {
    let list = [seriesRow(), shared];
    const { calls } = await open({
      extra: {
        "GET /api/v1/asn/connections/default/series": () => list,
        [`DELETE /api/v1/asn/connections/${DEFAULT}/series/${SHARED}`]: () => {
          list = [seriesRow()];
          return null;
        },
      },
    });
    await click("Delete Shared", await family());
    await userEvent.click(within(await screen.findByRole("alertdialog", { name: "Delete the series “Shared”?" })).getByRole("button", { name: "Delete series" }));
    await waitFor(() => expect(within(screen.getByRole("region", { name: "Family Paperless" })).queryByText("Shared")).toBeNull());
    expect(sent(calls, "DELETE", `/api/v1/asn/connections/${DEFAULT}/series/${SHARED}`)).toHaveLength(1);
  });

  it("a series with numbers in use cannot be deleted: the refusal names the reason and the way on", async () => {
    const { calls } = await open({
      extra: { [`DELETE /api/v1/asn/connections/${DEFAULT}/series/${MINE}`]: () => asnError(422, "asn_series_in_use", "The series has numbers that are not released and cannot be deleted.") },
    });
    await click("Delete Mine", await family());
    await userEvent.click(within(await screen.findByRole("alertdialog", { name: "Delete the series “Mine”?" })).getByRole("button", { name: "Delete series" }));
    const refused = await screen.findByRole("alertdialog", { name: "The series “Mine” cannot be deleted" });
    expect(refused).toHaveTextContent(/still holds numbers/);
    expect(refused).toHaveTextContent(/labels that were printed/);
    expect(refused).toHaveTextContent(/Release or settle the ones you can on the numbers page/);
    expect(refused).toHaveTextContent(/can be left unused/);
    // The reason first, then what the person can do: three short sentences at most.
    const sentences = refused.querySelector("p")!.textContent!.split(/(?<=\.)\s+/);
    expect(sentences.length).toBeLessThanOrEqual(3);
    expect(sentences[0]).toMatch(/^It still holds numbers/);
    expect(within(refused).getByRole("link", { name: "Open the ASN numbers" })).toHaveAttribute("href", "/asn");
    expect(within(refused).queryByRole("button", { name: "Delete series" })).toBeNull();
    await userEvent.click(within(refused).getByRole("button", { name: "Close" }));
    // The series is still there.
    expect(within((await family()).getByRole("table")).getByText("Mine")).toBeVisible();
    expect(sent(calls, "DELETE", `/api/v1/asn/connections/${DEFAULT}/series/${MINE}`)).toHaveLength(1);
  });

  it("a connection with series cannot be deleted: it is said before anything is sent, with the way on", async () => {
    const { calls } = await open();
    await click(/^Edit connection/,await business());
    await click("Delete connection");
    const refused = await screen.findByRole("alertdialog", { name: "The connection “Business Paperless” cannot be deleted yet" });
    expect(refused).toHaveTextContent("It still has 1 series. Delete its series first, then the connection.");
    expect(calls.filter((c) => c.method === "DELETE")).toEqual([]);
  });

  it("deletes a connection without series after the question, and says what goes with it", async () => {
    let list = [connection({ series_count: 2 }), connection({ id: "third", name: "Third Paperless", series_count: 0 })];
    const { calls } = await open({
      routes: { ...TWO, connections: list },
      extra: {
        "GET /api/v1/asn/connections": () => list,
        "GET /api/v1/asn/connections/third": connectionDetail({ id: "third", name: "Third Paperless", series_count: 0 }),
        "GET /api/v1/asn/connections/third/series": [],
        "DELETE /api/v1/asn/connections/third": () => {
          list = [list[0]!];
          return null;
        },
      },
    });
    await click(/^Edit connection/,await region("Third Paperless"));
    await click("Delete connection");
    const ask = await screen.findByRole("alertdialog", { name: "Delete the connection “Third Paperless”?" });
    expect(ask).toHaveTextContent(/its sealed token/);
    expect(ask).toHaveTextContent(/Nothing changes in Paperless/);
    await userEvent.click(within(ask).getByRole("button", { name: "Delete connection" }));
    await waitFor(() => expect(screen.queryByRole("region", { name: "Third Paperless" })).toBeNull());
    expect(sent(calls, "DELETE", "/api/v1/asn/connections/third")).toHaveLength(1);
  });

  it("the default connection cannot be deleted and says why", async () => {
    await open();
    await click(/^Edit connection/,await family());
    expect(screen.queryByRole("button", { name: "Delete connection" })).toBeNull();
    expect(screen.getByText(/This is the connection of the hub's settings and stays/)).toBeVisible();
  });

  it("the hub's own refusal of a connection delete is worded too (a series came meanwhile)", async () => {
    await open({
      routes: { ...TWO, connections: [connection({ series_count: 2 }), connection({ id: "third", name: "Third Paperless", series_count: 0 })] },
      extra: {
        "GET /api/v1/asn/connections/third": connectionDetail({ id: "third", name: "Third Paperless", series_count: 0 }),
        "GET /api/v1/asn/connections/third/series": [],
        "DELETE /api/v1/asn/connections/third": () => asnError(422, "paperless_connection_in_use", "x"),
      },
    });
    await click(/^Edit connection/,await region("Third Paperless"));
    await click("Delete connection");
    await userEvent.click(within(await screen.findByRole("alertdialog", { name: "Delete the connection “Third Paperless”?" })).getByRole("button", { name: "Delete connection" }));
    expect(await screen.findByRole("alertdialog", { name: "The connection “Third Paperless” cannot be deleted yet" })).toBeVisible();
  });
});

describe("who sees it, and the test", () => {
  it("non-admins see no series settings", async () => {
    const { calls } = await open({ session: { ...SIGNED_IN, scope: "print" } });
    expect(await screen.findByRole("heading", { name: "You need an admin key" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Add series" })).toBeNull();
    expect(screen.queryByRole("table")).toBeNull();
    expect(calls.some((c) => c.path.startsWith("/api/v1/asn/connections"))).toBe(false);
  });

  it("Test connection tests the connection that is open with what is typed, and says what it found", async () => {
    const { calls } = await open({
      extra: { [`POST /api/v1/asn/connections/${SECOND}/probe`]: () => ({ outcome: "access_denied", status: 403, visibility: null, detail: "HTTP 403" }) },
    });
    await click(/^Edit connection/,await business());
    const timeout = await screen.findByRole("textbox", { name: "Timeout (seconds)" });
    await userEvent.clear(timeout);
    await userEvent.type(timeout, "9");
    await click("Test connection");
    expect(await screen.findByText("Access denied")).toBeVisible();
    expect(parsed(sent(calls, "POST", `/api/v1/asn/connections/${SECOND}/probe`)[0])).toEqual({ timeout: 9 });
  });

  it("the test of an unsaved new address sends the typed token and nothing else of the saved connection", async () => {
    const { calls } = await open({
      extra: { [`POST /api/v1/asn/connections/${SECOND}/probe`]: () => ({ outcome: "connected", status: 200, visibility: "hidden_documents", detail: "" }) },
    });
    await click(/^Edit connection/,await business());
    const url = await screen.findByRole("textbox", { name: "Address the hub uses" });
    await userEvent.clear(url);
    await userEvent.type(url, "https://moved.example.invalid");
    // Without the token the test would send nothing at all; the button waits for it and says why.
    expect(screen.getByRole("button", { name: "Test connection" })).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Token"), TOKEN);
    await click("Test connection");
    const found = within(await screen.findByRole("status", { name: "Test result" }));
    expect(found.getByText("Connected")).toBeVisible();
    expect(screen.getAllByText("This token does not see every document").length).toBeGreaterThan(0);
    expect(parsed(sent(calls, "POST", `/api/v1/asn/connections/${SECOND}/probe`)[0])).toEqual({ url: "https://moved.example.invalid", token: TOKEN });
    expect(document.body.textContent).not.toContain(TOKEN);
  });

  it("without an editor Test connection tests the saved connections one by one", async () => {
    const { calls } = await open({
      extra: {
        [`POST /api/v1/asn/connections/${DEFAULT}/probe`]: () => ({ outcome: "connected", status: 200, visibility: "ok", detail: "" }),
        [`POST /api/v1/asn/connections/${SECOND}/probe`]: () => ({ outcome: "not_reachable", status: null, visibility: null, detail: "timeout" }),
      },
    });
    await family();
    expect(bar()).toBeDisabled();
    await click("Test connection");
    await waitFor(() => expect(sent(calls, "POST", `/api/v1/asn/connections/${SECOND}/probe`)).toHaveLength(1));
    expect(sent(calls, "POST", `/api/v1/asn/connections/${DEFAULT}/probe`)).toHaveLength(1);
    expect(sent(calls, "POST", `/api/v1/asn/connections/${DEFAULT}/probe`)[0]!.body).toBeUndefined();
    expect(await (await business()).findByText(/No answer within the timeout/)).toBeVisible();
  });
});

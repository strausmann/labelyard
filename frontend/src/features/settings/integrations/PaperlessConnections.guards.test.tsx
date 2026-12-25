// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { checkingPollMs, resetCheckingPoll } from "../../asn/api";
import { renderApp, widenAppWaits } from "../../../test-utils";
import { asnError, asnRoutes, connection, connectionDetail, DEFAULT, INVOICES, SECOND, seriesRow, SHARED, type RouteOptions } from "../../asn/testkit";
import { KEY_ADMIN, mockApi, respond, settingsList } from "../../test-api";

widenAppWaits();
vi.setConfig({ testTimeout: 30_000 });
afterEach(() => vi.unstubAllGlobals());

const PAGE = "/settings/integrations/paperless/connection";
/** An invented token, built when the test runs: nothing in the repository looks like a credential. */
const TOKEN = ["tok", crypto.randomUUID()].join("-");

const shared = seriesRow({ id: SHARED, name: "Shared", marker: "GEM", range_from: 20000, range_to: 29999, example: "ASN-GEM-20107" });
const invoices = seriesRow({ id: INVOICES, name: "Invoices", marker: "", range_from: 1, range_to: 99999, padding: 6, example: "BIZ000107" });
const BUSINESS = connection({ id: SECOND, name: "Business Paperless", prefix: "BIZ", series_count: 1 });
const BUSINESS_DETAIL = connectionDetail({ id: SECOND, name: "Business Paperless", prefix: "BIZ", series_count: 1, url: "https://business.example.invalid" });
const TWO: RouteOptions = {
  connections: [connection({ series_count: 2 }), BUSINESS],
  series: { [DEFAULT]: [seriesRow(), shared], [SECOND]: [invoices] },
  extra: { [`GET /api/v1/asn/connections/${SECOND}`]: BUSINESS_DETAIL },
};

async function open(extra: Record<string, unknown> = {}, routes: RouteOptions = TWO, language: "en" | "de" = "en") {
  const mocked = mockApi({
    "GET /api/v1/settings": settingsList(),
    "GET /api/v1/admin/api-keys": [KEY_ADMIN],
    "PUT /api/v1/settings": () => settingsList(),
    ...asnRoutes(routes),
    ...extra,
  });
  const app = await renderApp({ path: PAGE, language });
  return { ...mocked, ...app };
}
const region = async (name: string) => within(await screen.findByRole("region", { name }));
const business = () => region("Business Paperless");
const click = (name: string | RegExp, scope: Pick<typeof screen, "getByRole"> = screen) => userEvent.click(scope.getByRole("button", { name }));
const type = (name: string, text: string) => userEvent.type(screen.getByRole("textbox", { name }), text);
const sent = (calls: { method: string; path: string; body?: string | undefined }[], method: string, path: string) => calls.filter((c) => c.method === method && c.path === path);
const parsed = (call: { body?: string | undefined } | undefined) => JSON.parse(call!.body!) as Record<string, unknown>;
/** The page lists its connections first; only then is there a button to press. */
const addConnection = async () => {
  await region("Family Paperless");
  await click("Add Paperless connection");
};
const replace = async (name: string, text: string) => {
  const field = screen.getByRole("textbox", { name });
  await userEvent.clear(field);
  await userEvent.type(field, text);
};

describe("after a refusal the focus is on the first field with an error", () => {
  it("series editor: the range field of an overlap", async () => {
    await open({ [`PATCH /api/v1/asn/connections/${DEFAULT}/series/${SHARED}`]: () => asnError(422, "asn_series_overlap", "overlap", { overlaps: { name: "Mine", range_from: 1, range_to: 9999 } }) });
    await click("Edit Shared", await region("Family Paperless"));
    await replace("Numbers to", "5000");
    await click("Save");
    const field = await screen.findByRole("textbox", { name: "Numbers to" });
    await waitFor(() => expect(field).toHaveAttribute("aria-invalid", "true"));
    await waitFor(() => expect(field).toHaveFocus());
  });

  it("connection editor: the name of a connection that exists", async () => {
    await open({ [`PATCH /api/v1/asn/connections/${SECOND}`]: () => asnError(409, "paperless_connection_exists", "exists") });
    await click(/^Edit connection/, await region("Business Paperless"));
    await screen.findByRole("textbox", { name: "Name" });
    await replace("Name", "Family");
    await click("Save");
    await waitFor(() => expect(screen.getByRole("textbox", { name: "Name" })).toHaveFocus());
  });
});

describe("a save whose answer was lost", () => {
  const newSeries = async () => {
    await click("Add series to Business Paperless", await region("Business Paperless"));
    await type("Name", "Archive");
    await type("Marker", "ARC");
    await type("Numbers from", "100000");
    await type("Numbers to", "100999");
  };
  const archive = seriesRow({ id: "5e1f0000-0000-4000-8000-0000000000e1", name: "Archive", marker: "ARC", range_from: 100000, range_to: 100999, padding: 5, example: "BIZ-ARC-100000" });
  const dropped = () => Promise.reject(new TypeError("network down"));

  it("a series that the list shows afterwards closes the form with 'saved' and sends nothing twice", async () => {
    let rows = [invoices];
    const { calls } = await open({
      [`POST /api/v1/asn/connections/${SECOND}/series`]: () => {
        rows = [invoices, archive];
        return dropped();
      },
      [`GET /api/v1/asn/connections/${SECOND}/series`]: () => rows,
    });
    await newSeries();
    await click("Save");
    expect(await screen.findByText("Saved. The server had not answered, and the list shows the entry.")).toBeVisible();
    expect(screen.queryByRole("textbox", { name: "Numbers to" })).toBeNull();
    expect(sent(calls, "POST", `/api/v1/asn/connections/${SECOND}/series`)).toHaveLength(1);
  });

  it("a series that the list does not show keeps the form and what is typed, and a second Save asks the list first", async () => {
    let rows = [invoices];
    const { calls } = await open({
      [`POST /api/v1/asn/connections/${SECOND}/series`]: () => dropped(),
      [`GET /api/v1/asn/connections/${SECOND}/series`]: () => rows,
    });
    await newSeries();
    // Save is pressed in the sticky bar; the note stands at the end of the form, under that bar on a phone.
    const before = Element.prototype.scrollIntoView;
    const broughtIntoView: Element[] = [];
    Element.prototype.scrollIntoView = function (this: Element) {
      broughtIntoView.push(this);
    };
    try {
      await click("Save");
      expect(await screen.findByText("The list does not show this entry, so it was not saved. Your entries are kept: save again.")).toBeVisible();
      await waitFor(() => expect(broughtIntoView).toContain(screen.getByRole("alert")));
    } finally {
      Element.prototype.scrollIntoView = before;
    }
    expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("Archive");
    expect(screen.getByRole("textbox", { name: "Numbers to" })).toHaveValue("100999");
    // The first answer was lost after all: it was saved. The second Save finds it and sends no copy.
    rows = [invoices, archive];
    await click("Save");
    expect(await screen.findByText("Saved. The server had not answered, and the list shows the entry.")).toBeVisible();
    expect(sent(calls, "POST", `/api/v1/asn/connections/${SECOND}/series`)).toHaveLength(1);
  });

  it("when the list cannot be read either, nothing is sent again and the person is told it may have been saved", async () => {
    let down = false;
    const { calls } = await open({
      [`POST /api/v1/asn/connections/${SECOND}/series`]: () => {
        down = true;
        return dropped();
      },
      [`GET /api/v1/asn/connections/${SECOND}/series`]: () => (down ? Promise.reject(new TypeError("network down")) : [invoices]),
    });
    await newSeries();
    await click("Save");
    expect(await screen.findByText(/It may have saved this/)).toBeVisible();
    expect(screen.getByRole("textbox", { name: "Name" })).toHaveValue("Archive");
    // Pressed again while the list still cannot be read: nothing is sent.
    await click("Save");
    await screen.findByText(/It may have saved this/);
    expect(sent(calls, "POST", `/api/v1/asn/connections/${SECOND}/series`)).toHaveLength(1);
  });

  it("a connection that is not in the list keeps the typed token until the save is known to have worked", async () => {
    const { calls } = await open({
      "POST /api/v1/asn/connections": () => dropped(),
      "GET /api/v1/asn/connections/third-paperless": () => asnError(404, "paperless_connection_not_found", "no"),
    });
    await addConnection();
    await type("Name", "Third Paperless");
    await type("Address the hub uses", "https://third.example.invalid");
    await userEvent.type(screen.getByLabelText("Token"), TOKEN);
    await click("Save");
    expect(await screen.findByText("The list does not show this entry, so it was not saved. Your entries are kept: save again.")).toBeVisible();
    expect((screen.getByLabelText("Token") as HTMLInputElement).value).toBe(TOKEN);
    expect(sent(calls, "POST", "/api/v1/asn/connections")).toHaveLength(1);
  });

  it("a connection that the list shows afterwards is saved and the token is gone with the form", async () => {
    const created = connectionDetail({ id: "third-paperless", name: "Third Paperless", prefix: "ASN", series_count: 0, url: "https://third.example.invalid", timeout: 5, stale_days: 30 });
    let there = false;
    await open({
      "POST /api/v1/asn/connections": () => {
        there = true;
        return dropped();
      },
      "GET /api/v1/asn/connections/third-paperless": () => (there ? created : asnError(404, "paperless_connection_not_found", "no")),
    });
    await addConnection();
    await type("Name", "Third Paperless");
    await type("Address the hub uses", "https://third.example.invalid");
    await userEvent.type(screen.getByLabelText("Token"), TOKEN);
    await click("Save");
    expect(await screen.findByText("Saved. The server had not answered, and the list shows the entry.")).toBeVisible();
    expect(screen.queryByLabelText("Token")).toBeNull();
    expect(document.body.innerHTML).not.toContain(TOKEN);
  });
});

describe("the token does not stay in the mutation cache", () => {
  const variablesOf = (client: { getMutationCache: () => { getAll: () => { state: { variables: unknown; data?: unknown } }[] } }) =>
    client.getMutationCache().getAll().map((m) => JSON.stringify([m.state.variables ?? null, m.state.data ?? null]));
  /** The cache drops a finished request on the next turn of the event loop. */
  const settle = () => new Promise((r) => setTimeout(r, 60));

  for (const refused of [false, true]) {
    it(`after Test connection with a typed token, in the editor of a connection (${refused ? "refused" : "answered"})`, async () => {
      const probePath = `/api/v1/asn/connections/${SECOND}/probe`;
      const { queryClient, calls } = await open({
        [`POST ${probePath}`]: () => (refused ? respond(500, { detail: "boom" }) : { outcome: "connected", status: 200, visibility: "ok", detail: "" }),
      });
      await click(/^Edit connection/, await business());
      await screen.findByRole("textbox", { name: "Name" });
      await userEvent.type(screen.getByLabelText("Token"), TOKEN);
      await click("Test connection");
      await waitFor(() => expect(sent(calls, "POST", probePath)).toHaveLength(1));
      // The test really ran, and its answer is on the page: a line for the result, a note when it could not be run.
      if (refused) expect(await screen.findByRole("alert")).toBeVisible();
      else expect(await screen.findByRole("status", { name: "Test result" })).toBeVisible();
      await act(settle);
      expect(variablesOf(queryClient).join()).not.toContain(TOKEN);
      expect(queryClient.getMutationCache().getAll()).toHaveLength(0);
    });

    it(`after Test connection with a typed token, in the editor of the default connection (${refused ? "refused" : "answered"})`, async () => {
      const testPath = "/api/v1/settings/integrations/paperless/test";
      const { queryClient, calls } = await open({
        "GET /api/v1/settings": settingsList({ "integrations.paperless.url": { value: "https://family.example.invalid", is_set: true }, "integrations.paperless.token": { is_set: true } }),
        [`POST ${testPath}`]: () => (refused ? respond(500, { detail: "boom" }) : { ok: true, outcome: "connected", status: 200, detail: "" }),
      });
      await click(/^Edit connection/, await region("Family Paperless"));
      await screen.findByLabelText("Token");
      await userEvent.type(screen.getByLabelText("Token"), TOKEN);
      await click("Test connection");
      await waitFor(() => expect(sent(calls, "POST", testPath)).toHaveLength(1));
      if (refused) expect(await screen.findByText("The test could not be run.")).toBeVisible();
      else expect(await screen.findByRole("status", { name: "Test result" })).toBeVisible();
      await act(settle);
      expect(variablesOf(queryClient).join()).not.toContain(TOKEN);
      expect(queryClient.getMutationCache().getAll()).toHaveLength(0);
    });
  }

  it("after a save of a connection and a refused one", async () => {
    const created = connectionDetail({ id: "third-paperless", name: "Third Paperless", prefix: "ASN", series_count: 0, url: "https://third.example.invalid" });
    let refuse = true;
    let list = TWO.connections!;
    const { queryClient } = await open({
      "POST /api/v1/asn/connections": () => {
        if (refuse) return asnError(409, "paperless_connection_exists", "exists");
        list = [...list, connection({ id: "third-paperless", name: "Third Paperless", series_count: 0 })];
        return respond(201, created);
      },
      "GET /api/v1/asn/connections": () => list,
      "GET /api/v1/asn/connections/third-paperless": created,
      "GET /api/v1/asn/connections/third-paperless/series": [],
    });
    await addConnection();
    await type("Name", "Third Paperless");
    await type("Address the hub uses", "https://third.example.invalid");
    await userEvent.type(screen.getByLabelText("Token"), TOKEN);
    await click("Save");
    await screen.findByText(/similar name exists/);
    expect(variablesOf(queryClient).join()).not.toContain(TOKEN);
    refuse = false;
    await click("Save");
    await screen.findByRole("region", { name: "Third Paperless" });
    expect(variablesOf(queryClient).join()).not.toContain(TOKEN);
  });
});

describe("two admins", () => {
  const seriesUrl = `/api/v1/asn/connections/${DEFAULT}/series`;

  it("a field another admin changed since the form opened is said before it is overwritten, and sent on the second Save", async () => {
    let rows = [seriesRow(), shared];
    const { calls } = await open({ [`GET ${seriesUrl}`]: () => rows, [`PATCH ${seriesUrl}/${SHARED}`]: () => ({ ...shared, range_to: 25000 }) });
    await click("Edit Shared", await region("Family Paperless"));
    await replace("Numbers to", "28000");
    // The other admin moved the end of the range to 26000 meanwhile.
    rows = [seriesRow(), { ...shared, range_to: 26000 }];
    await click("Save");
    expect(await screen.findByText(/Someone else changed this series since you opened the form: Numbers to: “26000”/)).toBeVisible();
    expect(sent(calls, "PATCH", `${seriesUrl}/${SHARED}`)).toHaveLength(0);
    await click("Save");
    await waitFor(() => expect(sent(calls, "PATCH", `${seriesUrl}/${SHARED}`)).toHaveLength(1));
    expect(parsed(sent(calls, "PATCH", `${seriesUrl}/${SHARED}`)[0])).toEqual({ range_to: 28000 });
  });

  it("another field changed by the other admin is no conflict: the edit goes at once", async () => {
    let rows = [seriesRow(), shared];
    const { calls } = await open({ [`GET ${seriesUrl}`]: () => rows, [`PATCH ${seriesUrl}/${SHARED}`]: () => shared });
    await click("Edit Shared", await region("Family Paperless"));
    await replace("Name", "Shared archive");
    rows = [seriesRow(), { ...shared, range_to: 26000 }];
    await click("Save");
    await waitFor(() => expect(sent(calls, "PATCH", `${seriesUrl}/${SHARED}`)).toHaveLength(1));
    expect(screen.queryByText(/Someone else changed/)).toBeNull();
  });

  it("a connection renamed by the other admin is said before a rename of its own", async () => {
    let name = "Business Paperless";
    const { calls } = await open({
      [`GET /api/v1/asn/connections/${SECOND}`]: () => ({ ...BUSINESS_DETAIL, name }),
      [`PATCH /api/v1/asn/connections/${SECOND}`]: () => BUSINESS_DETAIL,
    });
    await click(/^Edit connection/, await region("Business Paperless"));
    await screen.findByRole("textbox", { name: "Name" });
    await replace("Name", "Invoices archive");
    name = "Business archive";
    await click("Save");
    expect(await screen.findByText(/Someone else changed this connection since you opened the form: Name: “Business archive”/)).toBeVisible();
    expect(sent(calls, "PATCH", `/api/v1/asn/connections/${SECOND}`)).toHaveLength(0);
  });
});

describe("a series that vanishes while its form is open", () => {
  it("the form closes with a word and the guard has nothing to ask", async () => {
    let rows = [seriesRow(), shared];
    const { queryClient } = await open({ [`GET /api/v1/asn/connections/${DEFAULT}/series`]: () => rows });
    await click("Edit Shared", await region("Family Paperless"));
    await replace("Name", "Shared archive");
    rows = [seriesRow()];
    await queryClient.invalidateQueries({ queryKey: ["asn"] });
    expect(await screen.findByText("The series “Shared” was removed by someone else, so its form was closed.")).toBeVisible();
    expect(screen.queryByRole("textbox", { name: "Numbers to" })).toBeNull();
    // Leaving now asks nothing: the unsaved entries belong to a form that is gone.
    await userEvent.click(screen.getAllByRole("link", { name: "Print ASN labels" })[0]!);
    expect(screen.queryByRole("dialog", { name: "Leave without saving?" })).toBeNull();
  });

  it("deleting the series that is being edited names the changes that go with it", async () => {
    await open();
    await click("Edit Shared", await region("Family Paperless"));
    await replace("Name", "Shared archive");
    await click("Delete Shared", await region("Family Paperless"));
    expect(await screen.findByText("The changes you typed in its form go with it.")).toBeVisible();
  });
});

describe("the default connection", () => {
  it("shows no raw English text of the server after a refused save, in German", async () => {
    await open({ "PUT /api/v1/settings": () => respond(500, { detail: "Boom: the server says something English" }) }, TWO, "de");
    await click(/^Verbindung .* bearbeiten$/, await region("Family Paperless"));
    await replace("Name", "Familie");
    await click("Speichern");
    expect(await screen.findByRole("alert")).toBeVisible();
    expect(document.body.textContent).not.toContain("something English");
  });
});

describe("what the fields tell the browser", () => {
  it("name and address ask the password managers to keep out, and a pasted token loses its blanks", async () => {
    const { calls } = await open({
      "POST /api/v1/asn/connections": () => respond(201, connectionDetail({ id: "third", name: "Third Paperless", url: "https://third.example.invalid" })),
    });
    await addConnection();
    const name = screen.getByRole("textbox", { name: "Name" });
    expect(name).toHaveAttribute("autocomplete", "off");
    expect(name).toHaveAttribute("data-1p-ignore");
    expect(name).toHaveAttribute("data-lpignore", "true");
    expect(name).toHaveAttribute("data-bwignore", "true");
    await type("Name", "Third Paperless");
    await type("Address the hub uses", "https://third.example.invalid");
    await userEvent.type(screen.getByLabelText("Token"), `  ${TOKEN}  `);
    await click("Save");
    await waitFor(() => expect(sent(calls, "POST", "/api/v1/asn/connections")).toHaveLength(1));
    expect(parsed(sent(calls, "POST", "/api/v1/asn/connections")[0]).token).toBe(TOKEN);
  });

  it("a refusal says the rule that was broken, not 'not allowed'", async () => {
    await open({ [`PATCH /api/v1/asn/connections/${SECOND}`]: () => asnError(422, "asn_invalid_value", "bad", { field: "name" }) });
    await click(/^Edit connection/, await region("Business Paperless"));
    await screen.findByRole("textbox", { name: "Name" });
    await replace("Name", "x");
    await click("Save");
    expect(await screen.findByText("Enter a name of 1 to 64 characters.")).toBeVisible();
  });
});

describe("pressing Edit on the form that is open", () => {
  it("puts the focus in it instead of doing nothing", async () => {
    await open();
    const family = await region("Family Paperless");
    await click("Edit Shared", family);
    const field = await screen.findByRole("textbox", { name: "Name" });
    (document.activeElement as HTMLElement).blur();
    await click("Edit Shared", family);
    await waitFor(() => expect(field).toHaveFocus());
  });
});

describe("what a test found", () => {
  const probes = {
    [`POST /api/v1/asn/connections/${DEFAULT}/probe`]: () => ({ outcome: "connected", status: 200, visibility: "ok", detail: "" }),
    [`POST /api/v1/asn/connections/${SECOND}/probe`]: () => ({ outcome: "not_reachable", status: null, visibility: null, detail: "timeout" }),
  };

  it("the line of a connection is gone once that connection was saved", async () => {
    await open({ ...probes, [`PATCH /api/v1/asn/connections/${SECOND}`]: () => BUSINESS_DETAIL });
    await region("Family Paperless");
    await click("Test connection");
    expect(await (await business()).findByText(/No answer within the timeout/)).toBeVisible();
    await click(/^Edit connection/, await business());
    await screen.findByRole("textbox", { name: "Name" });
    await replace("Name", "Business archive");
    await click("Save");
    await waitFor(() => expect(screen.queryByText(/No answer within the timeout/)).toBeNull());
  });

  it("a connection whose list says it is connected shows the visibility warning once, not twice", async () => {
    const warned = connection({ visibility: "hidden_documents" });
    await open(
      { [`POST /api/v1/asn/connections/${DEFAULT}/probe`]: () => ({ outcome: "connected", status: 200, visibility: "hidden_documents", detail: "" }), [`POST /api/v1/asn/connections/${SECOND}/probe`]: () => ({ outcome: "connected", status: 200, visibility: "ok", detail: "" }) },
      { ...TWO, connections: [{ ...warned, series_count: 2 }, BUSINESS] },
    );
    await region("Family Paperless");
    await click("Test connection");
    await waitFor(() => expect(screen.getAllByRole("status", { name: "Test result" }).length).toBeGreaterThan(0));
    expect((await region("Family Paperless")).queryAllByText("This token does not see every document")).toHaveLength(1);
  });
});

describe("a token goes with the address the form shows", () => {
  const SHOWN = "https://business.example.invalid";
  const MOVED = "https://moved.example.invalid";
  const patchPath = `/api/v1/asn/connections/${SECOND}`;

  /** The connection as the hub reads it back: its address is what the other admin made of it. */
  async function openBusiness(read: () => unknown) {
    const opened = await open({ [`GET ${patchPath}`]: read, [`PATCH ${patchPath}`]: () => BUSINESS_DETAIL });
    await click(/^Edit connection/, await business());
    await screen.findByRole("textbox", { name: "Name" });
    return opened;
  }

  it("layer 1: only the token is replaced, the address was moved meanwhile: both addresses are named and nothing is sent", async () => {
    let url = SHOWN;
    const { calls } = await openBusiness(() => ({ ...BUSINESS_DETAIL, url }));
    await userEvent.type(screen.getByLabelText("Token"), TOKEN);
    url = MOVED; // the other admin moves the address after the form was opened
    await click("Save");
    const note = await screen.findByText(/Someone else changed this connection since you opened the form/);
    expect(note).toHaveTextContent(MOVED);
    expect(note).toHaveTextContent(SHOWN);
    expect(sent(calls, "PATCH", patchPath)).toHaveLength(0);
    // The person decides: a second Save sends the token with the address they saw, in one request.
    await click("Save");
    await waitFor(() => expect(sent(calls, "PATCH", patchPath)).toHaveLength(1));
    expect(parsed(sent(calls, "PATCH", patchPath)[0])).toEqual({ url: SHOWN, token: TOKEN });
  });

  it("layer 2: the fresh read fails: the request still carries the address shown in the form", async () => {
    let failing = false;
    const { calls } = await openBusiness(() => (failing ? Promise.reject(new TypeError("network down")) : BUSINESS_DETAIL));
    await userEvent.type(screen.getByLabelText("Token"), TOKEN);
    failing = true;
    await click("Save");
    await waitFor(() => expect(sent(calls, "PATCH", patchPath)).toHaveLength(1));
    expect(parsed(sent(calls, "PATCH", patchPath)[0])).toEqual({ url: SHOWN, token: TOKEN });
  });

  it("the unchanged address is no conflict: the token goes at once, with the address", async () => {
    const { calls } = await openBusiness(() => BUSINESS_DETAIL);
    await userEvent.type(screen.getByLabelText("Token"), TOKEN);
    await click("Save");
    await waitFor(() => expect(sent(calls, "PATCH", patchPath)).toHaveLength(1));
    expect(screen.queryByText(/Someone else changed/)).toBeNull();
    expect(parsed(sent(calls, "PATCH", patchPath)[0])).toEqual({ url: SHOWN, token: TOKEN });
  });

  it("a rename without a token sends no address and stays no conflict when the address moved", async () => {
    const { calls } = await openBusiness(() => ({ ...BUSINESS_DETAIL, url: MOVED }));
    await replace("Name", "Business archive");
    await click("Save");
    await waitFor(() => expect(sent(calls, "PATCH", patchPath)).toHaveLength(1));
    expect(parsed(sent(calls, "PATCH", patchPath)[0])).toEqual({ name: "Business archive" });
  });

  it("the test of a typed token goes to the address shown, not to the saved one", async () => {
    const { calls } = await openBusiness(() => BUSINESS_DETAIL);
    await userEvent.type(screen.getByLabelText("Token"), TOKEN);
    await click("Test connection");
    await waitFor(() => expect(sent(calls, "POST", `${patchPath}/probe`)).toHaveLength(1));
    expect(parsed(sent(calls, "POST", `${patchPath}/probe`)[0])).toEqual({ url: SHOWN, token: TOKEN });
  });

  describe("the connection default", () => {
    const U1 = "https://family.example.invalid";
    const U2 = "https://family-moved.example.invalid";
    const withUrl = (url: string, locked = false) => settingsList({ "integrations.paperless.url": { value: url, is_set: true, locked }, "integrations.paperless.token": { is_set: true, locked: false } });
    async function openDefault(read: () => unknown) {
      const opened = await open({ "GET /api/v1/settings": read, "PUT /api/v1/settings": () => withUrl(U1) });
      await click(/^Edit connection/, await family());
      await screen.findByLabelText("Token");
      return opened;
    }
    const family = () => region("Family Paperless");
    const puts = (calls: { method: string; path: string; body?: string | undefined }[]) => sent(calls, "PUT", "/api/v1/settings");

    it("layer 1: only the token is replaced, the address was moved meanwhile: both addresses named, nothing sent", async () => {
      let url = U1;
      const { calls } = await openDefault(() => withUrl(url));
      await userEvent.type(screen.getByLabelText("Token"), TOKEN);
      url = U2;
      await click("Save");
      const note = await screen.findByText(/Someone else changed this connection since you opened the form/);
      expect(note).toHaveTextContent(U2);
      expect(note).toHaveTextContent(U1);
      expect(puts(calls)).toHaveLength(0);
      await click("Save");
      await waitFor(() => expect(puts(calls)).toHaveLength(1));
      expect((parsed(puts(calls)[0]).values as Record<string, unknown>)).toEqual({ "integrations.paperless.url": U1, "integrations.paperless.token": TOKEN });
    });

    it("layer 2: the fresh read fails: the settings request carries the address shown", async () => {
      let failing = false;
      const { calls } = await openDefault(() => (failing ? Promise.reject(new TypeError("network down")) : withUrl(U1)));
      await userEvent.type(screen.getByLabelText("Token"), TOKEN);
      failing = true;
      await click("Save");
      await waitFor(() => expect(puts(calls)).toHaveLength(1));
      expect(parsed(puts(calls)[0]).values).toEqual({ "integrations.paperless.url": U1, "integrations.paperless.token": TOKEN });
    });

    it("the unchanged address is no conflict", async () => {
      const { calls } = await openDefault(() => withUrl(U1));
      await userEvent.type(screen.getByLabelText("Token"), TOKEN);
      await click("Save");
      await waitFor(() => expect(puts(calls)).toHaveLength(1));
      expect(screen.queryByText(/Someone else changed/)).toBeNull();
    });

    it("a background read that brings a moved address does not move the field: the token is held back, both addresses are named, Test sends the address shown", async () => {
      let url = U1;
      const testPath = "/api/v1/settings/integrations/paperless/test";
      const { calls, queryClient } = await openDefault(() => withUrl(url));
      queryClient.setDefaultOptions({ queries: { staleTime: 0 } });
      await userEvent.type(screen.getByLabelText("Token"), TOKEN);
      url = U2; // another admin moves the address, and the page reads the settings again in the background
      await queryClient.invalidateQueries({ queryKey: ["settings"] });
      await waitFor(() => expect(queryClient.getQueryData<{ key: string; value: unknown }[]>(["settings"])?.find((v) => v.key === "integrations.paperless.url")?.value).toBe(U2));
      expect(screen.getByDisplayValue(U1)).toBeVisible();
      expect(screen.queryByDisplayValue(U2)).toBeNull();
      await click("Test connection");
      await waitFor(() => expect(sent(calls, "POST", testPath)).toHaveLength(1));
      expect(parsed(sent(calls, "POST", testPath)[0]).values).toEqual({ "integrations.paperless.url": U1, "integrations.paperless.token": TOKEN });
      await click("Save");
      const note = await screen.findByText(/Someone else changed this connection since you opened the form/);
      expect(note).toHaveTextContent(U2);
      expect(note).toHaveTextContent(U1);
      expect(puts(calls)).toHaveLength(0);
      expect(screen.getByDisplayValue(U1)).toBeVisible();
    });

    it("the same with an address the container sets: nothing is sent before the decision", async () => {
      let url = U1;
      const { calls, queryClient } = await openDefault(() => withUrl(url, true));
      await userEvent.type(screen.getByLabelText("Token"), TOKEN);
      url = U2;
      await queryClient.invalidateQueries({ queryKey: ["settings"] });
      await waitFor(() => expect(queryClient.getQueryData<{ key: string; value: unknown }[]>(["settings"])?.find((v) => v.key === "integrations.paperless.url")?.value).toBe(U2));
      await click("Save");
      const note = await screen.findByText(/Someone else changed this connection since you opened the form/);
      expect(note).toHaveTextContent(U2);
      expect(note).toHaveTextContent(U1);
      expect(puts(calls)).toHaveLength(0);
    });

    it("an address that the container sets cannot travel with the token: it is compared, and a change is said", async () => {
      let url = U1;
      const { calls } = await openDefault(() => withUrl(url, true));
      await userEvent.type(screen.getByLabelText("Token"), TOKEN);
      url = U2;
      await click("Save");
      expect(await screen.findByText(/Someone else changed this connection since you opened the form/)).toBeVisible();
      expect(puts(calls)).toHaveLength(0);
      await click("Save");
      await waitFor(() => expect(puts(calls)).toHaveLength(1));
      expect(parsed(puts(calls)[0]).values).toEqual({ "integrations.paperless.token": TOKEN });
    });

    it("a test of the typed token against an address that the container sets compares first, like Save: a change is said and nothing is sent until the second press", async () => {
      const testPath = "/api/v1/settings/integrations/paperless/test";
      let url = U1;
      const { calls } = await openDefault(() => withUrl(url, true));
      await userEvent.type(screen.getByLabelText("Token"), TOKEN);
      url = U2; // the container was restarted with another address while the form stays open
      await click("Test connection");
      const note = await screen.findByText(/Someone else changed this connection since you opened the form/);
      expect(note).toHaveTextContent(U2);
      expect(note).toHaveTextContent(U1);
      expect(sent(calls, "POST", testPath)).toHaveLength(0);
      await click("Test connection");
      await waitFor(() => expect(sent(calls, "POST", testPath)).toHaveLength(1));
      expect(parsed(sent(calls, "POST", testPath)[0]).values).toEqual({ "integrations.paperless.token": TOKEN });
    });

    it("a test of the typed token against an unchanged locked address goes at once", async () => {
      const testPath = "/api/v1/settings/integrations/paperless/test";
      const { calls } = await openDefault(() => withUrl(U1, true));
      await userEvent.type(screen.getByLabelText("Token"), TOKEN);
      await click("Test connection");
      await waitFor(() => expect(sent(calls, "POST", testPath)).toHaveLength(1));
      expect(screen.queryByText(/Someone else changed/)).toBeNull();
    });
  });
});

describe("a write that a gateway answered is a lost answer, one that the hub refused is a refusal", () => {
  const patchPath = `/api/v1/asn/connections/${SECOND}`;
  const gateway = (status: number) => new Response("<html>gateway</html>", { status, headers: { "Content-Type": "text/html" } });
  const NOT_SAVED = "The list does not show this entry, so it was not saved. Your entries are kept: save again.";

  for (const status of [502, 503, 504]) {
    it(`a ${status} without a code of the hub: the list is read and the person is told, not 'Saving failed'`, async () => {
      const { calls } = await open({ [`PATCH ${patchPath}`]: () => gateway(status) });
      await click(/^Edit connection/, await business());
      await screen.findByRole("textbox", { name: "Name" });
      await replace("Name", "Business archive");
      await click("Save");
      expect(await screen.findByText(NOT_SAVED)).toBeVisible();
      expect(sent(calls, "PATCH", patchPath)).toHaveLength(1);
    });
  }

  it("a 503 with the hub's own code is a refusal: it says so and does not claim the list was checked", async () => {
    await open({ [`PATCH ${patchPath}`]: () => asnError(503, "hub_stopping", "restarting") });
    await click(/^Edit connection/, await business());
    await screen.findByRole("textbox", { name: "Name" });
    await replace("Name", "Business archive");
    await click("Save");
    expect(await screen.findByText(/The hub is restarting/)).toBeVisible();
    expect(screen.queryByText(NOT_SAVED)).toBeNull();
    expect(screen.queryByText("The server did not answer")).toBeNull();
  });

  it("a series: a 504 on the change is a lost answer too", async () => {
    await open({ [`PATCH /api/v1/asn/connections/${DEFAULT}/series/${SHARED}`]: () => gateway(504) });
    await click("Edit Shared", await region("Family Paperless"));
    await replace("Name", "Shared archive");
    await click("Save");
    expect(await screen.findByText(NOT_SAVED)).toBeVisible();
  });

  it("the default connection: a 502 on the settings save is a lost answer too", async () => {
    await open({
      "GET /api/v1/settings": settingsList({ "integrations.paperless.url": { value: "https://family.example.invalid", is_set: true }, "integrations.paperless.token": { is_set: true } }),
      "PUT /api/v1/settings": () => gateway(502),
    });
    await click(/^Edit connection/, await region("Family Paperless"));
    await replace("Name", "Familie");
    await click("Save");
    expect(await screen.findByText(NOT_SAVED)).toBeVisible();
  });
});

describe("a save of the token alone whose answer was lost", () => {
  const patchPath = `/api/v1/asn/connections/${SECOND}`;
  const TOKEN_WORDS = /cannot see whether the new token was stored/;

  it("the connection editor says that the page cannot see it, offers Test connection and tests the typed token", async () => {
    const { calls } = await open({ [`PATCH ${patchPath}`]: () => Promise.reject(new TypeError("network down")), [`POST ${patchPath}/probe`]: () => ({ outcome: "connected", status: 200, visibility: "ok", detail: "" }) });
    await click(/^Edit connection/, await business());
    await screen.findByRole("textbox", { name: "Name" });
    await userEvent.type(screen.getByLabelText("Token"), TOKEN);
    await click("Save");
    const note = (await screen.findByText(TOKEN_WORDS)).closest("[role='alert']") as HTMLElement;
    expect(note).not.toBeNull();
    // Neither "not saved" (it may be) nor "the list could not be read" (it could): the token is the one thing the list cannot show.
    expect(screen.queryByText(/so it was not saved/)).toBeNull();
    expect(screen.queryByText(/The list could not be read/)).toBeNull();
    await userEvent.click(within(note).getByRole("button", { name: "Test connection" }));
    await waitFor(() => expect(sent(calls, "POST", `${patchPath}/probe`)).toHaveLength(1));
    expect(parsed(sent(calls, "POST", `${patchPath}/probe`)[0])).toEqual({ url: "https://business.example.invalid", token: TOKEN });
  });

  it("the editor of the default connection says the same, and tests the typed token", async () => {
    const testPath = "/api/v1/settings/integrations/paperless/test";
    const { calls } = await open({
      "GET /api/v1/settings": settingsList({ "integrations.paperless.url": { value: "https://family.example.invalid", is_set: true }, "integrations.paperless.token": { is_set: true } }),
      "PUT /api/v1/settings": () => Promise.reject(new TypeError("network down")),
      [`POST ${testPath}`]: () => ({ ok: true, outcome: "connected", status: 200, detail: "" }),
    });
    await click(/^Edit connection/, await region("Family Paperless"));
    await screen.findByLabelText("Token");
    await userEvent.type(screen.getByLabelText("Token"), TOKEN);
    await click("Save");
    const note = (await screen.findByText(TOKEN_WORDS)).closest("[role='alert']") as HTMLElement;
    expect(screen.queryByText(/so it was not saved/)).toBeNull();
    await userEvent.click(within(note).getByRole("button", { name: "Test connection" }));
    await waitFor(() => expect(sent(calls, "POST", testPath)).toHaveLength(1));
  });
});

describe("names are compared the way the hub keeps them", () => {
  /** An invisible character the hub removes from a name (written by its code point: it cannot be seen in a source file). */
  const ZERO_WIDTH_SPACE = String.fromCharCode(0x200b);

  it("a connection renamed with an invisible character: the list shows the cleaned name, and that is 'saved'", async () => {
    const patchPath = `/api/v1/asn/connections/${SECOND}`;
    let name = "Business Paperless";
    const { calls } = await open({
      [`GET ${patchPath}`]: () => ({ ...BUSINESS_DETAIL, name }),
      [`PATCH ${patchPath}`]: () => {
        name = "Business archive";
        return Promise.reject(new TypeError("network down"));
      },
    });
    await click(/^Edit connection/, await business());
    await screen.findByRole("textbox", { name: "Name" });
    await replace("Name", `Business${ZERO_WIDTH_SPACE} archive`);
    await click("Save");
    expect(await screen.findByText("Saved. The server had not answered, and the list shows the entry.")).toBeVisible();
    expect(sent(calls, "PATCH", patchPath)).toHaveLength(1);
  });

  it("a new connection typed with an invisible character is found in the list by the name the hub made of it", async () => {
    const created = connectionDetail({ id: "third-paperless", name: "Third Paperless", prefix: "ASN", series_count: 0, url: "https://third.example.invalid", timeout: 5, stale_days: 30 });
    let there = false;
    const { calls } = await open({
      "POST /api/v1/asn/connections": () => {
        there = true;
        return Promise.reject(new TypeError("network down"));
      },
      "GET /api/v1/asn/connections/third-paperless": () => (there ? created : asnError(404, "paperless_connection_not_found", "no")),
    });
    await addConnection();
    await type("Name", `Third${ZERO_WIDTH_SPACE} Paperless`);
    await type("Address the hub uses", "https://third.example.invalid");
    await userEvent.type(screen.getByLabelText("Token"), TOKEN);
    await click("Save");
    expect(await screen.findByText("Saved. The server had not answered, and the list shows the entry.")).toBeVisible();
    expect(sent(calls, "POST", "/api/v1/asn/connections")).toHaveLength(1);
  });

  it("a new series typed with an invisible character is found in the list by the name the hub made of it", async () => {
    const archive = seriesRow({ id: "5e1f0000-0000-4000-8000-0000000000e1", name: "Archive", marker: "ARC", range_from: 100000, range_to: 100999, padding: 5, example: "BIZ-ARC-100000" });
    let rows = [invoices];
    const { calls } = await open({
      [`POST /api/v1/asn/connections/${SECOND}/series`]: () => {
        rows = [invoices, archive];
        return Promise.reject(new TypeError("network down"));
      },
      [`GET /api/v1/asn/connections/${SECOND}/series`]: () => rows,
    });
    await click("Add series to Business Paperless", await region("Business Paperless"));
    await type("Name", `Arch${ZERO_WIDTH_SPACE}ive`);
    await type("Marker", "ARC");
    await type("Numbers from", "100000");
    await type("Numbers to", "100999");
    await click("Save");
    expect(await screen.findByText("Saved. The server had not answered, and the list shows the entry.")).toBeVisible();
    expect(sent(calls, "POST", `/api/v1/asn/connections/${SECOND}/series`)).toHaveLength(1);
  });
});

describe("what another admin changed is said again after the person edited the form", () => {
  it("an edit after the note shows the note again before anything is sent", async () => {
    const patchPath = `/api/v1/asn/connections/${SECOND}`;
    let name = "Business Paperless";
    const { calls } = await open({ [`GET ${patchPath}`]: () => ({ ...BUSINESS_DETAIL, name }), [`PATCH ${patchPath}`]: () => BUSINESS_DETAIL });
    await click(/^Edit connection/, await business());
    await screen.findByRole("textbox", { name: "Name" });
    await replace("Name", "Invoices archive");
    name = "Business archive";
    await click("Save");
    await screen.findByText(/Someone else changed this connection since you opened the form/);
    await replace("Timeout (seconds)", "7");
    await waitFor(() => expect(screen.queryByText(/Someone else changed/)).toBeNull());
    await click("Save");
    expect(await screen.findByText(/Someone else changed this connection since you opened the form/)).toBeVisible();
    expect(sent(calls, "PATCH", patchPath)).toHaveLength(0);
  });
});

describe("what is said when the fresh read failed and the address went with the token", () => {
  it("the notice names the address the connection has now", async () => {
    const patchPath = `/api/v1/asn/connections/${SECOND}`;
    let failing = false;
    await open({ [`GET ${patchPath}`]: () => (failing ? Promise.reject(new TypeError("network down")) : BUSINESS_DETAIL), [`PATCH ${patchPath}`]: () => BUSINESS_DETAIL });
    await click(/^Edit connection/, await business());
    await screen.findByRole("textbox", { name: "Name" });
    await userEvent.type(screen.getByLabelText("Token"), TOKEN);
    failing = true;
    await click("Save");
    expect(await screen.findByText(/its address is now “https:\/\/business\.example\.invalid”/)).toBeVisible();
  });
});

describe("a prefix that the hub refused is told apart: its length or its characters", () => {
  const patchPath = `/api/v1/asn/connections/${SECOND}`;
  const refuse = { [`PATCH ${patchPath}`]: () => asnError(422, "asn_invalid_value", "bad", { field: "prefix" }) };

  it("characters: no space, no accent", async () => {
    await open(refuse);
    await click(/^Edit connection/, await business());
    await screen.findByRole("textbox", { name: "Name" });
    await replace("Label prefix", "AB C");
    await click("Save");
    expect(await screen.findByText(/may only hold visible letters, digits and signs/)).toBeVisible();
  });

  it("length: up to 32 characters", async () => {
    await open(refuse);
    await click(/^Edit connection/, await business());
    await screen.findByRole("textbox", { name: "Name" });
    await replace("Label prefix", "A".repeat(40));
    await click("Save");
    expect(await screen.findByText("Enter a prefix of up to 32 characters, the one Paperless reads.")).toBeVisible();
  });
});

describe("the series that cannot be deleted says why the hub keeps its numbers", () => {
  it("the refusal gives the reason and the way on", async () => {
    await open({ [`DELETE /api/v1/asn/connections/${DEFAULT}/series/${SHARED}`]: () => asnError(409, "asn_series_in_use", "in use") });
    await click("Delete Shared", await region("Family Paperless"));
    await click("Delete series");
    const refused = await screen.findByRole("alertdialog", { name: /cannot be deleted/ });
    expect(refused).toHaveTextContent("so that no number is printed twice");
    expect(refused).toHaveTextContent("can be left unused");
  });
});

describe("the series table in German", () => {
  it("a series without a marker says 'keine', and the table keeps a gap between the label and the buttons", async () => {
    await open({}, TWO, "de");
    const table = within(await screen.findByRole("table", { name: /Family Paperless/ }));
    expect(table.getByText("keine")).toBeVisible();
    // From 1280 on the label column holds its text on one line whatever its length, and the actions of that row give way (the
    // browser run in e2e/asn-series.spec.ts measures it); a gap stands between the columns.
    const row = table.getAllByRole("row")[1]!;
    expect(row.className).toContain("xl:grid-cols-[6rem_3.5rem_7.75rem_2.75rem_minmax(max-content,1fr)_minmax(min-content,max-content)]");
    expect(row.className).toContain("md:gap-x-2");
    expect(within(row).getByText("ASN00107").className).toContain("xl:whitespace-nowrap");
  });
});

describe("the state of the connections while a probe runs", () => {
  it("backs off from 3 to 30 seconds and starts afresh", () => {
    resetCheckingPoll();
    expect(checkingPollMs(1_000)).toBe(3_000);
    expect(checkingPollMs(13_000)).toBe(3_000);
    expect(checkingPollMs(61_000)).toBe(15_000);
    expect(checkingPollMs(1_000 + 300_000)).toBe(30_000);
    resetCheckingPoll();
    expect(checkingPollMs(900_000)).toBe(3_000);
  });
});

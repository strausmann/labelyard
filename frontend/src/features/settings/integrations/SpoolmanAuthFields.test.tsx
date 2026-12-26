// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../../test-utils";
import { KEY_ADMIN, mockApi, respond, settingsList } from "../../test-api";

afterEach(() => vi.unstubAllGlobals());
vi.setConfig({ testTimeout: 15_000 });
widenAppWaits();

const NOW = new Date("2026-12-12T10:00:00Z");
beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
});
afterEach(() => vi.useRealTimers());

const FAKE_PASSWORD = "fake-password-value-for-tests";
const PATH = "/settings/integrations/spoolman/connection";
const KEY = (suffix: string) => `integrations.spoolman.${suffix}`;
const TEST_ROUTE = "POST /api/v1/settings/integrations/spoolman/test";

type Over = Parameters<typeof settingsList>[0];
const BASIC: Over = {
  [KEY("url")]: { value: "http://spoolman.example.invalid:8080", is_set: true },
  [KEY("auth_mode")]: { value: "basic", choices: ["none", "basic", "header"] },
  [KEY("username")]: { value: "spools" },
  [KEY("password")]: { is_set: true },
};
const HEADER: Over = {
  [KEY("url")]: { value: "http://spoolman.example.invalid:8080", is_set: true },
  [KEY("auth_mode")]: { value: "header", choices: ["none", "basic", "header"] },
  [KEY("header_name")]: { value: "X-Access-Key" },
  [KEY("header_value")]: { is_set: true },
};

const open = async (over: Over = {}, extra: Record<string, unknown> = {}, path = PATH) => {
  const api = mockApi({ "GET /api/v1/settings": settingsList(over), "GET /api/v1/admin/api-keys": [KEY_ADMIN], "PUT /api/v1/settings": () => settingsList(over), ...extra });
  const app = await renderApp({ path });
  const card = await screen.findByRole("group", { name: "Spoolman" });
  return { ...api, ...app, card };
};

const body = (calls: { method: string; path: string; body?: string }[], method: string, path: string) =>
  JSON.parse(calls.filter((c) => c.method === method && c.path === path).at(-1)!.body!) as { values: Record<string, unknown> };

describe("the authentication choice", () => {
  it("is a radio group named Authentication with None, Basic auth and Key header", async () => {
    const { card } = await open(BASIC);
    const group = within(card).getByRole("radiogroup", { name: "Authentication" });
    expect(within(group).getAllByRole("radio").map((r) => r.closest("label")?.textContent)).toEqual(["None", "Basic auth", "Key header"]);
    expect(within(group).getByRole("radio", { name: "Basic auth" })).toBeChecked();
    expect(within(card).getByText(/sends the username and password with every request/)).toBeVisible();
  });

  it("None shows no field of either mode", async () => {
    const { card } = await open();
    expect(within(card).getByRole("radio", { name: "None" })).toBeChecked();
    for (const name of ["Username", "Password", "Header name", "Header value"]) expect(within(card).queryByLabelText(name)).toBeNull();
    expect(within(card).getByText("The hub sends no sign-in. Use it when Spoolman is open inside your network.")).toBeVisible();
  });

  it("Basic shows Username and a sealed Password, and nothing of the header mode", async () => {
    const { card } = await open(BASIC);
    expect(within(card).getByRole("textbox", { name: "Username" })).toHaveValue("spools");
    const password = within(card).getByLabelText("Password");
    expect(password).toHaveAttribute("type", "password");
    expect(password).toHaveValue("");
    expect(password).toHaveAttribute("placeholder", "Saved — enter a new value to replace");
    expect(within(card).getByRole("button", { name: "Remove saved value" })).toBeVisible();
    expect(within(card).queryByLabelText("Header name")).toBeNull();
    expect(within(card).queryByLabelText("Header value")).toBeNull();
  });

  it("Key header shows Header name and a sealed Header value, and nothing of Basic", async () => {
    const { card } = await open(HEADER);
    expect(within(card).getByRole("textbox", { name: "Header name" })).toHaveValue("X-Access-Key");
    expect(within(card).getByLabelText("Header value")).toHaveAttribute("placeholder", "Saved — enter a new value to replace");
    expect(within(card).queryByLabelText("Username")).toBeNull();
    expect(within(card).queryByLabelText("Password")).toBeNull();
    expect(within(card).getByText("The name your proxy expects, for example X-Access-Key.")).toBeVisible();
  });

  it("choosing Key header swaps the fields and saves only the mode", async () => {
    const { card, calls } = await open(BASIC);
    await userEvent.click(within(card).getByRole("radio", { name: "Key header" }));
    expect(within(card).getByRole("textbox", { name: "Header name" })).toBeVisible();
    expect(within(card).queryByLabelText("Username")).toBeNull();
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    // The other mode's saved secret and username are neither sent nor cleared.
    expect(body(calls, "PUT", "/api/v1/settings").values).toEqual({ [KEY("auth_mode")]: "header" });
  });

  it("the arrow keys move the choice", async () => {
    const { card } = await open(BASIC);
    within(card).getByRole("radio", { name: "Basic auth" }).focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(within(card).getByRole("radio", { name: "Key header" })).toBeChecked();
    await userEvent.keyboard("{ArrowLeft}{ArrowLeft}");
    expect(within(card).getByRole("radio", { name: "None" })).toBeChecked();
  });

  it("is only offered for Spoolman", async () => {
    mockApi({ "GET /api/v1/settings": settingsList(), "GET /api/v1/admin/api-keys": [KEY_ADMIN] });
    await renderApp({ path: "/settings/integrations/grocy/connection" });
    const card = await screen.findByRole("group", { name: "Grocy" });
    expect(within(card).queryByRole("radiogroup", { name: "Authentication" })).toBeNull();
  });
});

describe("the mode that is not chosen", () => {
  it("a header name typed before switching to Basic is neither saved nor tested", async () => {
    const { card, calls } = await open(BASIC, { [TEST_ROUTE]: { ok: true, status: 200, detail: "ok", outcome: "connected" } });
    await userEvent.click(within(card).getByRole("radio", { name: "Key header" }));
    await userEvent.type(within(card).getByRole("textbox", { name: "Header name" }), "Cookie");
    await userEvent.click(within(card).getByRole("radio", { name: "Basic auth" }));
    await userEvent.type(within(card).getByRole("textbox", { name: "Username" }), "x");
    await userEvent.click(within(card).getByRole("button", { name: "Test connection" }));
    await resultLine(card);
    expect(body(calls, "POST", "/api/v1/settings/integrations/spoolman/test").values).toEqual({ [KEY("username")]: "spoolsx" });
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    expect(body(calls, "PUT", "/api/v1/settings").values).toEqual({ [KEY("username")]: "spoolsx" });
  });

  it("a draft only in the hidden mode is no unsaved change", async () => {
    const { card } = await open(BASIC);
    await userEvent.click(within(card).getByRole("radio", { name: "Key header" }));
    await userEvent.type(within(card).getByRole("textbox", { name: "Header name" }), "X-Key");
    await userEvent.click(within(card).getByRole("radio", { name: "Basic auth" }));
    expect(within(card).getByRole("button", { name: "Save" })).toBeDisabled();
  });
});

describe("sealed secrets", () => {
  it("never put a value into the page, even one the server should not have sent", async () => {
    const { card } = await open({ ...BASIC, [KEY("password")]: { is_set: true, value: FAKE_PASSWORD } });
    expect(within(card).getByLabelText("Password")).toHaveValue("");
    expect(document.body.textContent).not.toContain(FAKE_PASSWORD);
    expect(document.body.innerHTML).not.toContain(FAKE_PASSWORD);
  });

  it("send a typed replacement with the address shown, and nothing else", async () => {
    const { card, calls } = await open(BASIC);
    await userEvent.type(within(card).getByLabelText("Password"), `new-${FAKE_PASSWORD}`);
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    expect(body(calls, "PUT", "/api/v1/settings").values).toEqual({ [KEY("url")]: "http://spoolman.example.invalid:8080", [KEY("password")]: `new-${FAKE_PASSWORD}` });
  });

  it("Remove saved value clears the secret on save", async () => {
    const { card, calls } = await open(HEADER);
    await userEvent.click(within(card).getByRole("button", { name: "Remove saved value" }));
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    expect(body(calls, "PUT", "/api/v1/settings").values).toEqual({ [KEY("header_value")]: "" });
  });
});

describe("a refused value", () => {
  it("shows the header name's 422 text at the field", async () => {
    const message = "this header is managed by the HTTP client";
    const { card } = await open(HEADER, {
      "PUT /api/v1/settings": () =>
        respond(422, { detail: { error_code: "invalid_value", error_message: `${KEY("header_name")}: ${message}`, keys: [KEY("header_name")] } }),
    });
    const name = within(card).getByRole("textbox", { name: "Header name" });
    await userEvent.clear(name);
    await userEvent.type(name, "Cookie");
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(name).toHaveAccessibleDescription(expect.stringContaining(message)));
    expect(name).toBeInvalid();
    // The key's name is not part of the words.
    expect(name).not.toHaveAccessibleDescription(expect.stringContaining("integrations.spoolman"));
    // The username field is not blamed for it.
    await userEvent.type(name, "x");
    await waitFor(() => expect(name).not.toHaveAccessibleDescription(expect.stringContaining(message)));
  });

  it("shows the username's 422 text at the username", async () => {
    const message = "must not contain a colon";
    const { card } = await open(BASIC, {
      "PUT /api/v1/settings": () => respond(422, { detail: { error_code: "invalid_value", error_message: `${KEY("username")}: ${message}`, keys: [KEY("username")] } }),
    });
    const user = within(card).getByRole("textbox", { name: "Username" });
    await userEvent.type(user, ":");
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(user).toHaveAccessibleDescription(expect.stringContaining(message)));
  });
});

/** The result line of a test (the badges in the header are status regions too). */
const resultLine = async (card: HTMLElement) => (await within(card).findByText(/^Last checked/)).closest<HTMLElement>("[role=status]")!;

describe("the connection test", () => {
  const run = async (result: Record<string, unknown>, over: Over = BASIC) => {
    const api = await open(over, { [TEST_ROUTE]: result });
    await userEvent.click(within(api.card).getByRole("button", { name: "Test connection" }));
    return api;
  };

  it("says Connected, with the time of the check", async () => {
    const { card } = await run({ ok: true, status: 200, detail: "ok", outcome: "connected" });
    const status = await resultLine(card);
    expect(within(status).getByText("Connected")).toBeVisible();
    // It continues "Last checked": in lower case, not "Last checked Just now".
    const time = within(status).getByText("just now");
    expect(time.tagName).toBe("TIME");
    expect(time).toHaveAttribute("datetime", NOW.toISOString());
  });

  it("says Access denied — check username/password or key", async () => {
    const { card } = await run({ ok: false, status: 401, detail: "HTTP 401", outcome: "access_denied" });
    const status = await resultLine(card);
    expect(within(status).getByText("Access denied — check username/password or key")).toBeVisible();
    expect(within(status).getByText("just now").tagName).toBe("TIME");
  });

  it("says Not reachable", async () => {
    const { card } = await run({ ok: false, status: null, detail: "timeout", outcome: "not_reachable" });
    const status = await resultLine(card);
    expect(within(status).getByText("Not reachable")).toBeVisible();
    expect(within(status).getByText("just now").tagName).toBe("TIME");
  });

  it("the header names a denied or unreachable result", async () => {
    const denied = await run({ ok: false, status: 401, detail: "HTTP 401", outcome: "access_denied" });
    await resultLine(denied.card);
    expect(within(denied.card).getAllByText("Access denied").length).toBeGreaterThan(0);
  });

  it("sends the unsaved authentication values, and no secret that was not typed", async () => {
    const { card, calls } = await open(BASIC, { [TEST_ROUTE]: { ok: true, status: 200, detail: "ok", outcome: "connected" } });
    await userEvent.click(within(card).getByRole("radio", { name: "Key header" }));
    await userEvent.type(within(card).getByRole("textbox", { name: "Header name" }), "X-Key");
    await userEvent.type(within(card).getByLabelText("Header value"), "k3y-test");
    await userEvent.click(within(card).getByRole("button", { name: "Test connection" }));
    await resultLine(card);
    expect(body(calls, "POST", "/api/v1/settings/integrations/spoolman/test").values).toEqual({
      [KEY("auth_mode")]: "header",
      [KEY("header_name")]: "X-Key",
      [KEY("header_value")]: "k3y-test",
      // A typed secret goes with the address the form shows.
      [KEY("url")]: "http://spoolman.example.invalid:8080",
    });
  });

  it("a result belongs to the mode it tested: switching the mode drops it", async () => {
    const { card } = await run({ ok: true, status: 200, detail: "ok", outcome: "connected" });
    await resultLine(card);
    await userEvent.click(within(card).getByRole("radio", { name: "None" }));
    expect(within(card).queryByText(/^Last checked/)).toBeNull();
  });
});

describe("environment locks", () => {
  it("a locked mode is read-only and names its variable; its fields stay read-only too", async () => {
    const { card } = await open({
      ...BASIC,
      [KEY("auth_mode")]: { value: "basic", locked: true, choices: ["none", "basic", "header"] },
      [KEY("username")]: { value: "spools", locked: true },
      [KEY("password")]: { is_set: true, locked: true },
    });
    const group = within(card).getByRole("radiogroup", { name: "Authentication" });
    for (const radio of within(group).getAllByRole("radio")) expect(radio).toBeDisabled();
    expect(within(card).getByRole("radio", { name: "Basic auth" })).toBeChecked();
    expect(within(card).getByText("Set by LABELYARD_SPOOLMAN_AUTH_MODE")).toBeVisible();
    const user = within(card).getByRole("textbox", { name: "Username" });
    expect(user).toHaveAttribute("readonly");
    expect(within(card).getByText("Set by LABELYARD_SPOOLMAN_USERNAME")).toBeVisible();
    expect(within(card).queryByLabelText("Password")).toBeNull();
    expect(within(card).getByText("Set by the container")).toBeVisible();
  });
});

describe("a new address and the secret bound to the old one", () => {
  const retype = async (card: HTMLElement) => {
    const url = within(card).getByRole("textbox", { name: "Address the hub uses" });
    await userEvent.clear(url);
    await userEvent.type(url, "http://other.example.invalid:8080");
  };

  it("asks for the Basic password again, and blocks Save until it is typed", async () => {
    const { card } = await open(BASIC);
    await retype(card);
    expect(within(card).getByRole("button", { name: "Save" })).toBeDisabled();
    expect(within(card).getByText("This secret is saved for the old URL. Enter it again to use the new URL.")).toBeVisible();
    await userEvent.type(within(card).getByLabelText("Password"), FAKE_PASSWORD);
    expect(within(card).getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("asks for the Header value, not the Password, while Key header is the mode", async () => {
    const { card } = await open({ ...HEADER, [KEY("password")]: { is_set: true } });
    await retype(card);
    expect(within(card).getByRole("button", { name: "Save" })).toBeDisabled();
    expect(within(card).getByLabelText("Header value")).toBeRequired();
    await userEvent.type(within(card).getByLabelText("Header value"), "k3y-test");
    expect(within(card).getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("asks for nothing under None", async () => {
    const { card } = await open({ ...BASIC, [KEY("auth_mode")]: { value: "none", choices: ["none", "basic", "header"] } });
    await retype(card);
    expect(within(card).getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("shows the hub's refusal of a mode switch at the password field (the secret is bound to an older URL)", async () => {
    const NONE = { ...BASIC, [KEY("auth_mode")]: { value: "none", choices: ["none", "basic", "header"] } };
    const { card } = await open(NONE, {
      "PUT /api/v1/settings": () =>
        respond(422, { detail: { error_code: "secret_required_for_new_url", error_message: "enter the secret again", keys: [KEY("password")] } }),
    });
    await userEvent.click(within(card).getByRole("radio", { name: "Basic auth" }));
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    // the refusal appears at the field, once, and Save waits for the secret
    expect(await within(card).findByText("This secret is saved for the old URL. Enter it again to use the new URL.")).toBeVisible();
    expect(within(card).getByLabelText("Password")).toBeRequired();
    expect(within(card).queryByRole("alert")).toBeNull();
    expect(within(card).getByRole("button", { name: "Save" })).toBeDisabled();
    await userEvent.type(within(card).getByLabelText("Password"), FAKE_PASSWORD);
    expect(within(card).getByRole("button", { name: "Save" })).toBeEnabled();
  });
});

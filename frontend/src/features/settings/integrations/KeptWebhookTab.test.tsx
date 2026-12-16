// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { renderApp, widenAppWaits } from "../../../test-utils";
import { apiErrorBody, KEY_ADMIN, mockApi, respond, settingsList } from "../../test-api";
import { CALL_IDS, webhookCall } from "../rules/testkit";
import { fakeWebhook, keptRule, keptSource, type KEPT_DEFAULT } from "./shared/testkit";

afterEach(() => vi.unstubAllGlobals());
vi.setConfig({ testTimeout: 20_000 });
widenAppWaits();

const BASE = "/api/v1/integrations/kept/label-webhook";
const URL_OK = "https://labels.example.invalid/api/v1/webhook/kept/label";

interface Overrides {
  status?: Parameters<typeof fakeWebhook>[0];
  rules?: ReturnType<typeof keptSource>;
  routes?: Record<string, unknown>;
}

const open = async ({ status, rules = keptSource(), routes = {} }: Overrides = {}, language: "en" | "de" = "en") => {
  const hook = fakeWebhook(status);
  const api = mockApi({
    ...hook.routes,
    "GET /api/v1/settings": settingsList(),
    "GET /api/v1/admin/api-keys": [KEY_ADMIN],
    "GET /api/v1/print-rules": () => ({ integrations: [rules], layout_kinds: ["content_type"] }),
    "PUT /api/v1/print-rules/kept/default": (init: RequestInit) => ({ ...rules, version: rules.version + 1, preset: false, default: (JSON.parse(String(init.body)) as { decision: typeof KEPT_DEFAULT }).decision }),
    "GET /api/v1/sheet-types": [],
    "GET /api/v1/admin/printers": [],
    "GET /api/v1/admin/webhook-calls": [],
    ...routes,
  });
  const app = await renderApp({ path: "/settings/integrations/kept/webhook", language });
  await screen.findByRole("region", { name: language === "de" ? "Kept-Etiketten empfangen" : "Receive Kept labels" });
  return { ...hook, ...api, ...app };
};

const clipboard = (writeText: (text: string) => Promise<void> = async () => undefined) => {
  const spy = vi.fn(writeText);
  Object.defineProperty(navigator, "clipboard", { value: { writeText: spy }, configurable: true });
  return spy;
};
const noClipboard = () => Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true });
const putBodies = (calls: { method: string; path: string; body: string | undefined }[], path: string) => calls.filter((c) => c.method === "PUT" && c.path === path).map((c) => JSON.parse(c.body!) as Record<string, unknown>);
const dialog = () => screen.findByRole("dialog");
const secretIn = async () => (await screen.findByTestId("kept-secret")).textContent!;

describe("the Kept Label webhook tab, the page", () => {
  it("the tab shows the address and copies it", async () => {
    const write = clipboard();
    await open({ status: { url: URL_OK } });
    const connect = screen.getByRole("region", { name: "Connect Kept" });
    expect(within(connect).getByRole("textbox", { name: "Address" })).toHaveValue(URL_OK);
    await userEvent.click(within(connect).getByRole("button", { name: "Copy address" }));
    expect(write).toHaveBeenCalledWith(URL_OK);
    expect(await within(connect).findByText("Copied")).toBeVisible();
  });

  it("the switch is disabled until a secret exists", async () => {
    const { calls } = await open();
    const toggle = screen.getByRole("switch", { name: "Receive Kept labels" });
    expect(toggle).toBeDisabled();
    expect(toggle).not.toBeChecked();
    expect(screen.getByText(/Set a secret first\. The webhook can only be switched on once it has a secret\./)).toBeVisible();
    expect(calls.some((c) => c.method === "PUT" && c.path === BASE)).toBe(false);
  });

  it("with a secret the switch turns the webhook on and shows the state", async () => {
    const { calls } = await open({ status: { secret_set: true, secret_state: "ok", fingerprint: "9e4b27d1" } });
    const toggle = screen.getByRole("switch", { name: "Receive Kept labels" });
    expect(toggle).toBeEnabled();
    await userEvent.click(toggle);
    await waitFor(() => expect(screen.getByRole("switch", { name: "Receive Kept labels" })).toBeChecked());
    expect(putBodies(calls, BASE)).toEqual([{ enabled: true }]);
    expect(screen.getAllByText("On").length).toBeGreaterThan(0);
  });

  it("the three setup reminders are always visible", async () => {
    for (const status of [{}, { secret_set: true, secret_state: "ok" as const, fingerprint: "9e4b27d1", enabled: true }]) {
      const view = await open({ status });
      const setup = screen.getByRole("group", { name: "Settings in Kept" });
      expect(within(setup).getByText(/Leave it empty\./)).toBeVisible();
      expect(within(setup).getByText(/Allow private addresses must be on/)).toBeVisible();
      expect(within(setup).getByText(/more than 5 minutes off/)).toBeVisible();
      view.unmount();
    }
  });

  it("an unreadable stored secret is said so, offers a new one and cannot be switched on", async () => {
    await open({ status: { secret_set: true, secret_state: "undecryptable", fingerprint: null, enabled: false } });
    expect(screen.getAllByText(/stored secret cannot be opened/).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: "Generate and set secret" })).toBeVisible();
    expect(screen.getByRole("switch", { name: "Receive Kept labels" })).toBeDisabled();
    // The state text does not claim that labels are accepted.
    expect(screen.queryByText(/Labelyard accepts labels from Kept/)).toBeNull();
  });

  it("an enabled webhook with an unreadable secret can be switched off, and only off", async () => {
    const { calls } = await open({ status: { secret_set: true, secret_state: "undecryptable", fingerprint: null, enabled: true } });
    const toggle = screen.getByRole("switch", { name: "Receive Kept labels" });
    expect(toggle).toBeEnabled();
    await userEvent.click(toggle);
    await waitFor(() => expect(putBodies(calls, BASE)).toEqual([{ enabled: false }]));
    // Off again with an unreadable secret: switching on stays refused.
    await waitFor(() => expect(screen.getByRole("switch", { name: "Receive Kept labels" })).toBeDisabled());
  });

  it("the secret block names the fingerprint and when the secret was changed", async () => {
    const changed = Date.UTC(2026, 11, 14, 18, 20) / 1000;
    await open({ status: { secret_set: true, secret_state: "ok", fingerprint: "9e4b27d1", secret_changed_at: changed } });
    const connect = screen.getByRole("region", { name: "Connect Kept" });
    expect(within(connect).getByText(/Fingerprint/).parentElement).toHaveTextContent(/9e4b27d1 · Changed .*14 Dec 2026/);
  });

  it("no change time, no Changed text", async () => {
    await open({ status: { secret_set: true, secret_state: "ok", fingerprint: "9e4b27d1", secret_changed_at: null } });
    expect(screen.queryByText(/Changed/)).toBeNull();
  });

  it("the Kept rules panel offers New rule, which opens the editor on a new Kept rule", async () => {
    await open({ rules: keptSource({ rules: [keptRule()], preset: false }) });
    const rules = await screen.findByRole("region", { name: "Rules for Kept" });
    expect(within(rules).getByRole("link", { name: "Edit rules" })).toBeVisible();
    expect(within(rules).getByRole("link", { name: /New rule/ })).toHaveAttribute("href", "/settings/rules/kept/new");
  });

  it("shows the last delivery and the last test from the recorded calls", async () => {
    await open({
      routes: {
        "GET /api/v1/admin/webhook-calls": [
          webhookCall(CALL_IDS.printed, { outcome: "test", http_status: 200, reason: null, received_at: "2026-12-15T14:02:00Z", integration: "kept" }),
          webhookCall(CALL_IDS.parked, { outcome: "parked", received_at: "2026-12-15T13:00:00Z", integration: "kept" }),
        ],
      },
    });
    const status = screen.getByRole("region", { name: "Receive Kept labels" });
    const delivery = await within(status).findByText("Last delivery");
    expect(delivery.parentElement).toHaveTextContent("Waiting in the inbox");
    expect(within(status).getByText("Last test").parentElement).toHaveTextContent("Answered 200. Nothing printed.");
  });

  it("the last delivery words a mixed and a duplicate answer and skips the unrecorded summary row", async () => {
    const routes = (outcome: string) => ({
      "GET /api/v1/admin/webhook-calls": [
        webhookCall(CALL_IDS.rejected, { outcome: "unrecorded", http_status: 0, received_at: "2026-12-15T15:00:00Z", integration: "kept" }),
        webhookCall(CALL_IDS.parked, { outcome, received_at: "2026-12-15T13:00:00Z", integration: "kept" }),
      ],
    });
    for (const [outcome, words] of [
      ["mixed", "Printed and parked"],
      ["duplicate", "Repeat, nothing done again"],
    ] as const) {
      const view = await open({ routes: routes(outcome) });
      const status = screen.getByRole("region", { name: "Receive Kept labels" });
      const delivery = await within(status).findByText("Last delivery");
      await waitFor(() => expect(delivery.parentElement).toHaveTextContent(words));
      view.unmount();
    }
  });

  it("the last delivery words a refusal as a sentence, never as the raw code", async () => {
    for (const [language, words, last] of [
      ["en", "The Kept label webhook is switched off", "Last delivery"],
      ["de", "ausgeschaltet", "Letzte Lieferung"],
    ] as const) {
      const view = await open(
        { routes: { "GET /api/v1/admin/webhook-calls": [webhookCall(CALL_IDS.rejected, { outcome: "rejected", http_status: 503, reason: "kept_label_disabled", received_at: "2026-12-15T15:00:00Z", integration: "kept" })] } },
        language,
      );
      const status = screen.getByRole("region", { name: language === "de" ? "Kept-Etiketten empfangen" : "Receive Kept labels" });
      const delivery = await within(status).findByText(last);
      await waitFor(() => expect(delivery.parentElement).toHaveTextContent(words));
      expect(status).not.toHaveTextContent("kept_label_disabled");
      view.unmount();
    }
  });

  it("the rules summary is read only and the default panel saves the decision without touching the copies", async () => {
    const { calls } = await open({ rules: keptSource({ rules: [keptRule()], preset: false }) });
    expect(await screen.findByRole("list", { name: "Rules for Kept" })).toBeVisible();
    expect(screen.getByText("As chosen in Kept")).toBeVisible();
    await userEvent.click(await screen.findByRole("radio", { name: "Print now" }));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(putBodies(calls, "/api/v1/print-rules/kept/default")).toHaveLength(1));
    const body = putBodies(calls, "/api/v1/print-rules/kept/default")[0] as { version: number; decision: { target: string; copies: number } };
    expect(body.version).toBe(1);
    expect(body.decision.target).toBe("print_now");
    expect(body.decision.copies).toBe(1);
  });

  it("without rules the panel names three examples as text", async () => {
    await open();
    const rules = await screen.findByRole("region", { name: "Rules for Kept" });
    expect(within(rules).getByText(/No rules yet\. Every Kept label waits in the print inbox\./)).toBeVisible();
    expect(within(rules).getAllByRole("listitem")).toHaveLength(3);
    expect(within(rules).queryByRole("button")).toBeNull();
    // Nothing to edit yet: New rule is the one action.
    expect(within(rules).queryByRole("link", { name: "Edit rules" })).toBeNull();
    expect(within(rules).getByRole("link", { name: /New rule/ })).toBeVisible();
  });
});

describe("the Kept Label webhook tab, the secret", () => {
  it("generate and set secret saves before it shows the secret", async () => {
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => (release = resolve));
    const hook = fakeWebhook();
    const { calls } = await open({
      routes: {
        [`PUT ${BASE}/secret`]: async () => {
          await gate;
          return (hook.routes[`PUT ${BASE}/secret`] as () => unknown)();
        },
      },
    });
    await userEvent.click(screen.getByRole("button", { name: "Generate and set secret" }));
    const box = await dialog();
    expect(await within(box).findByText("Saving the secret…")).toBeVisible();
    // The request left, the answer did not come: no secret is on the screen yet.
    expect(screen.queryByTestId("kept-secret")).toBeNull();
    expect(calls.filter((c) => c.method === "PUT" && c.path === `${BASE}/secret`)).toHaveLength(1);
    await act(async () => release());
    const shown = await secretIn();
    expect(shown).toMatch(/^[0-9a-f]{64}$/);
    // What is shown is what was saved.
    expect(putBodies(calls, `${BASE}/secret`)[0]).toEqual({ secret: shown });
    expect(within(await dialog()).getByText(/Fingerprint/)).toBeVisible();
  });

  it("a failed save shows the error and no secret", async () => {
    const { calls } = await open({ routes: { [`PUT ${BASE}/secret`]: () => respond(422, apiErrorBody("secret_invalid", "no")) } });
    await userEvent.click(screen.getByRole("button", { name: "Generate and set secret" }));
    const box = await dialog();
    expect(await within(box).findByRole("heading", { name: "The secret was not saved" })).toBeVisible();
    expect(within(box).getByText(/Nothing changed/)).toBeVisible();
    const sent = (putBodies(calls, `${BASE}/secret`)[0] as { secret: string }).secret;
    expect(screen.queryByTestId("kept-secret")).toBeNull();
    expect(document.body.textContent).not.toContain(sent);
    expect(within(box).queryByRole("button", { name: "Done" })).toBeNull();
    // Try again makes a new secret and saves it.
    await userEvent.click(within(box).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(putBodies(calls, `${BASE}/secret`)).toHaveLength(2));
    expect((putBodies(calls, `${BASE}/secret`)[1] as { secret: string }).secret).not.toBe(sent);
  });

  it("an unreachable server is said in plain words and still shows no secret", async () => {
    await open({ routes: { [`PUT ${BASE}/secret`]: () => Promise.reject(new TypeError("fetch failed")) } });
    await userEvent.click(screen.getByRole("button", { name: "Generate and set secret" }));
    const box = await dialog();
    expect(await within(box).findByText("Labelyard could not reach its server.")).toBeVisible();
    expect(screen.queryByTestId("kept-secret")).toBeNull();
  });

  it("copy failure shows the secret selectable with the reason", async () => {
    noClipboard();
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Generate and set secret" }));
    const shown = await secretIn();
    const box = await dialog();
    await userEvent.click(within(box).getByRole("button", { name: "Copy secret" }));
    expect(await within(box).findByText("The browser did not allow copying.")).toBeVisible();
    expect(within(box).getByText(/This happens on an address without https/)).toBeVisible();
    expect(window.getSelection()?.toString()).toBe(shown);
    // Copying by hand yields the 64 characters without any gap, whatever the groups look like.
    const data = { setData: vi.fn() };
    fireEvent.copy(screen.getByTestId("kept-secret"), { clipboardData: data });
    expect(data.setData).toHaveBeenCalledWith("text/plain", shown);
    // The tick stays a decision of the person: a failed copy does not set it.
    expect(within(box).getByRole("checkbox", { name: "I copied the secret" })).not.toBeChecked();
  });

  it("the tick is described by the sentence that says what closing without it costs", async () => {
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Generate and set secret" }));
    await secretIn();
    expect(within(await dialog()).getByRole("checkbox", { name: "I copied the secret" })).toHaveAccessibleDescription(/loses the secret for good/);
  });

  it("a copy that worked sets the tick and enables Done", async () => {
    const write = clipboard();
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Generate and set secret" }));
    const shown = await secretIn();
    const box = await dialog();
    await userEvent.click(within(box).getByRole("button", { name: "Copy secret" }));
    expect(write).toHaveBeenCalledWith(shown);
    expect(await within(box).findByRole("button", { name: "Copied" })).toBeVisible();
    expect(within(box).getByRole("checkbox", { name: "I copied the secret" })).toBeChecked();
    expect(within(box).getByRole("button", { name: "Done" })).toBeEnabled();
  });

  it("done stays disabled until the copied tick is set", async () => {
    clipboard();
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Generate and set secret" }));
    await secretIn();
    const box = await dialog();
    expect(within(box).getByRole("button", { name: "Done" })).toBeDisabled();
    await userEvent.click(within(box).getByRole("checkbox", { name: "I copied the secret" }));
    expect(within(box).getByRole("button", { name: "Done" })).toBeEnabled();
  });

  it("closing without copying is allowed and the secret is gone", async () => {
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Generate and set secret" }));
    const shown = await secretIn();
    await userEvent.click(within(await dialog()).getByRole("button", { name: "Close without copying" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(document.body.textContent).not.toContain(shown);
    // The page shows what was saved: a fingerprint, no secret.
    expect(await screen.findByText("A secret is set")).toBeVisible();
    expect(screen.getByText("9e4b27d1")).toBeVisible();
  });

  it("the secret never appears in the DOM or query cache after the dialog closes", async () => {
    clipboard();
    const { queryClient, calls } = await open();
    await userEvent.click(screen.getByRole("button", { name: "Generate and set secret" }));
    const shown = await secretIn();
    const box = await dialog();
    await userEvent.click(within(box).getByRole("button", { name: "Copy secret" }));
    // While it is shown the cache holds no copy either.
    expect(JSON.stringify(queryClient.getQueryCache().getAll().map((q) => q.state.data))).not.toContain(shown);
    await userEvent.click(within(box).getByRole("button", { name: "Done" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(document.body.innerHTML).not.toContain(shown);
    expect(JSON.stringify(queryClient.getQueryCache().getAll().map((q) => q.state))).not.toContain(shown);
    expect(queryClient.getMutationCache().getAll()).toHaveLength(0);
    expect(calls.every((c) => !c.path.includes(shown) && !c.search.includes(shown))).toBe(true);
    // Opening the dialog again shows a different secret: the first one is not kept for it.
    await userEvent.click(await screen.findByRole("button", { name: "Rotate secret" }));
    await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Rotate and show the new secret" }));
    expect(await secretIn()).not.toBe(shown);
  });

  it("rotate asks first and names the 60 minute overlap", async () => {
    const { calls } = await open({ status: { secret_set: true, secret_state: "ok", fingerprint: "9e4b27d1" } });
    await userEvent.click(screen.getByRole("button", { name: "Rotate secret" }));
    const box = await screen.findByRole("alertdialog");
    expect(within(box).getByRole("heading", { name: "Rotate the secret?" })).toBeVisible();
    expect(within(box).getByText(/60 minutes/, { selector: "b" })).toBeVisible();
    expect(within(box).getByText("9e4b27d1")).toBeVisible();
    // Nothing was sent, and there is nothing to show yet.
    expect(calls.some((c) => c.method === "PUT" && c.path === `${BASE}/secret`)).toBe(false);
    expect(screen.queryByTestId("kept-secret")).toBeNull();
    await userEvent.click(within(box).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(calls.some((c) => c.method === "PUT" && c.path === `${BASE}/secret`)).toBe(false);
  });

  it("a confirmed rotation shows the new secret and when the previous one ends", async () => {
    await open({ status: { secret_set: true, secret_state: "ok", fingerprint: "9e4b27d1" } });
    await userEvent.click(screen.getByRole("button", { name: "Rotate secret" }));
    await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Rotate and show the new secret" }));
    const shown = await secretIn();
    expect(shown).toMatch(/^[0-9a-f]{64}$/);
    const box = await dialog();
    expect(within(box).getByRole("heading", { name: "New secret for the Kept webhook" })).toBeVisible();
    expect(within(box).getByText(/The previous secret works until/)).toBeVisible();
    expect(within(box).getByText("9e4b27d1")).toBeVisible();
  });

  it("the rotated state shows the previous secret countdown and remove previous", async () => {
    const until = Math.floor(Date.now() / 1000) + 29 * 60 + 30;
    const { calls } = await open({ status: { secret_set: true, secret_state: "ok", fingerprint: "b81f06ac", previous_valid_until: until } });
    const box = screen.getByRole("group", { name: "Previous secret" });
    expect(within(box).getByText("30 min left")).toBeVisible();
    expect(within(box).getByRole("progressbar", { name: "Previous secret: 30 min left" })).toHaveAttribute("aria-valuenow", "30");
    expect(within(box).getByText(/valid until \d\d:\d\d/)).toBeVisible();
    await userEvent.click(within(box).getByRole("button", { name: "Remove previous now" }));
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE" && c.path === `${BASE}/secret/previous`)).toBe(true));
    await waitFor(() => expect(screen.queryByRole("group", { name: "Previous secret" })).toBeNull());
  });

  it("a previous secret whose hour is over is not shown", async () => {
    await open({ status: { secret_set: true, secret_state: "ok", fingerprint: "b81f06ac", previous_valid_until: Math.floor(Date.now() / 1000) - 5 } });
    expect(screen.queryByRole("group", { name: "Previous secret" })).toBeNull();
  });

  it("remove secret also switches the webhook off", async () => {
    const { calls } = await open({ status: { secret_set: true, secret_state: "ok", fingerprint: "9e4b27d1", enabled: true } });
    expect(screen.getByRole("switch", { name: "Receive Kept labels" })).toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Remove secret" }));
    const box = await screen.findByRole("alertdialog");
    expect(within(box).getByText(/switched off/)).toBeVisible();
    await userEvent.click(within(box).getByRole("button", { name: "Remove secret" }));
    await waitFor(() => expect(screen.getByRole("switch", { name: "Receive Kept labels" })).not.toBeChecked());
    expect(screen.getByRole("switch", { name: "Receive Kept labels" })).toBeDisabled();
    expect(calls.filter((c) => c.method === "DELETE" && c.path === `${BASE}/secret`)).toHaveLength(1);
    // One call did both: the page does not send a second one to switch off.
    expect(calls.some((c) => c.method === "PUT" && c.path === BASE)).toBe(false);
    expect(await screen.findByText("No secret yet")).toBeVisible();
  });
});

describe("the Kept Label webhook tab, German", () => {
  it("the German strings fit", async () => {
    await open({ status: { secret_set: true, secret_state: "ok", fingerprint: "9e4b27d1", secret_changed_at: Date.UTC(2026, 11, 14, 18, 20) / 1000, previous_valid_until: Math.floor(Date.now() / 1000) + 1800 } }, "de");
    const status = screen.getByRole("region", { name: "Kept-Etiketten empfangen" });
    expect(within(status).getByText("Letzte Lieferung")).toBeVisible();
    expect(within(status).getByText("Letzter Test")).toBeVisible();
    const connect = screen.getByRole("region", { name: "Kept verbinden" });
    expect(within(connect).getByRole("button", { name: "Adresse kopieren" })).toBeVisible();
    expect(within(connect).getByRole("button", { name: "Geheimnis erneuern" })).toBeVisible();
    expect(within(connect).getByRole("button", { name: "Geheimnis entfernen" })).toBeVisible();
    expect(within(connect).getByText("Ein Geheimnis ist festgelegt")).toBeVisible();
    expect(within(connect).getByText(/^Fingerabdruck/).parentElement).toHaveTextContent(/9e4b27d1 · Geändert .*14\. Dez/);
    expect(within(connect).getByRole("group", { name: "Vorheriges Geheimnis" })).toBeVisible();
    expect(within(screen.getByRole("group", { name: "Einstellungen in Kept" })).getByText(/Leer lassen\./)).toBeVisible();
    expect(await screen.findByRole("region", { name: "Sonst" })).toBeVisible();
    expect(await screen.findByText("Wie in Kept gewählt")).toBeVisible();
    expect(await screen.findByRole("region", { name: "Regeln für Kept" })).toBeVisible();
    // No English heading is left over.
    expect(screen.queryByText("Connect Kept")).toBeNull();
    expect(screen.queryByText("Otherwise")).toBeNull();
    await userEvent.click(within(connect).getByRole("button", { name: "Geheimnis erneuern" }));
    const box = await screen.findByRole("alertdialog");
    expect(within(box).getByRole("heading", { name: "Geheimnis erneuern?" })).toBeVisible();
    expect(within(box).getByRole("button", { name: "Erneuern und neues Geheimnis anzeigen" })).toBeVisible();
  });
});

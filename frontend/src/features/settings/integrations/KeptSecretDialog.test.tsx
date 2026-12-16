// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { I18nProvider } from "@lingui/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { i18n, initI18n } from "../../../i18n";
import { mockApi, respond } from "../../test-api";
import { KeptSecretDialog, type SecretMode } from "./KeptSecretDialog";
import { WEBHOOK_STATUS } from "./shared/fixtures";

afterEach(() => vi.unstubAllGlobals());
vi.setConfig({ testTimeout: 15_000 });

const SECRET_PATH = "PUT /api/v1/integrations/kept/label-webhook/secret";
const STATUS = { ...WEBHOOK_STATUS, secret_set: true, secret_state: "ok" as const, fingerprint: "9e4b27d1" };

const mount = async (mode: SecretMode, routes: Record<string, unknown> = {}, slowAfterMs?: number) => {
  await initI18n("en");
  const onClose = vi.fn();
  const api = mockApi({ [SECRET_PATH]: { fingerprint: "b81f06ac", previous_valid_until: null }, "GET /api/v1/integrations/kept/label-webhook": STATUS, ...routes });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const view = render(
    <QueryClientProvider client={client}>
      <I18nProvider i18n={i18n}>
        <KeptSecretDialog mode={mode} status={STATUS} onClose={onClose} slowAfterMs={slowAfterMs} />
      </I18nProvider>
    </QueryClientProvider>,
  );
  return { ...api, ...view, client, onClose };
};

describe("KeptSecretDialog", () => {
  it("set mode saves a fresh 64 character secret at once, before anything is shown", async () => {
    const { calls } = await mount("set");
    const shown = (await screen.findByTestId("kept-secret")).textContent!;
    expect(shown).toMatch(/^[0-9a-f]{64}$/);
    const puts = calls.filter((c) => c.method === "PUT");
    expect(puts).toHaveLength(1);
    expect(JSON.parse(puts[0]!.body!)).toEqual({ secret: shown });
  });

  it("rotate mode sends nothing until the confirmation", async () => {
    const { calls, onClose } = await mount("rotate");
    expect(screen.getByRole("alertdialog")).toHaveTextContent("60 minutes");
    const writes = () => calls.filter((c) => c.method !== "GET");
    expect(writes()).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(writes()).toHaveLength(0);
  });

  it("Done closes and the secret is gone from the page at once", async () => {
    Object.defineProperty(navigator, "clipboard", { value: { writeText: async () => undefined }, configurable: true });
    const { onClose } = await mount("set");
    const shown = (await screen.findByTestId("kept-secret")).textContent!;
    await userEvent.click(screen.getByRole("button", { name: "Copy secret" }));
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(onClose).toHaveBeenCalledTimes(1);
    // The parent may keep the dialog mounted: it holds nothing any more.
    expect(document.body.innerHTML).not.toContain(shown);
    expect(screen.queryByTestId("kept-secret")).toBeNull();
  });

  it("a failed save shows no secret, and the one made for it is dropped with the error", async () => {
    const { calls, client } = await mount("set", { [SECRET_PATH]: () => respond(500, { detail: "boom" }) });
    expect(await screen.findByRole("heading", { name: "The secret was not saved" })).toBeVisible();
    const sent = (JSON.parse(calls.find((c) => c.method === "PUT")!.body!) as { secret: string }).secret;
    expect(document.body.innerHTML).not.toContain(sent);
    expect(JSON.stringify(client.getQueryCache().getAll().map((q) => q.state))).not.toContain(sent);
    await waitFor(() => expect(client.getMutationCache().getAll()).toHaveLength(0));
    expect(within(screen.getByRole("dialog")).queryByTestId("kept-secret")).toBeNull();
  });

  it("an unmount (the parent closing it) forgets the secret as well", async () => {
    const { unmount, calls } = await mount("set");
    const shown = (await screen.findByTestId("kept-secret")).textContent!;
    unmount();
    expect(document.body.innerHTML).not.toContain(shown);
    expect(calls.filter((c) => c.method === "PUT")).toHaveLength(1);
  });

  it("a save that hangs offers Close, which leaves no secret and ignores a late answer", async () => {
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => (release = resolve));
    const { onClose, calls } = await mount(
      "set",
      {
        [SECRET_PATH]: async () => {
          await gate;
          return { fingerprint: "b81f06ac", previous_valid_until: null };
        },
      },
      40,
    );
    expect(screen.getByText("Saving the secret…")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Close" })).toBeNull();
    const longer = await screen.findByText(/taking longer than expected/);
    expect(longer).toHaveTextContent("will not be shown here");
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalledTimes(1);
    const sent = (JSON.parse(calls.find((c) => c.method === "PUT")!.body!) as { secret: string }).secret;
    release();
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(screen.queryByTestId("kept-secret")).toBeNull();
    expect(document.body.innerHTML).not.toContain(sent);
  });
});

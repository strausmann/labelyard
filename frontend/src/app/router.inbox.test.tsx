// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { createMemoryHistory } from "@tanstack/react-router";
import { act, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { initI18n } from "../i18n";
import { fakeInbox, mockApi } from "../features/test-api";
import { INFO, SIGNED_IN } from "../test-utils";
import { createQueryClient } from "./queryClient";
import { createAppRouter } from "./router";
import { INFO_KEY, SESSION_KEY } from "./session";

async function mountAt(path: string) {
  await initI18n("en");
  const queryClient = createQueryClient();
  queryClient.setQueryData(INFO_KEY, INFO);
  queryClient.setQueryData(SESSION_KEY, SIGNED_IN);
  const router = createAppRouter({ history: createMemoryHistory({ initialEntries: [path] }) });
  render(<App queryClient={queryClient} router={router} />);
  await act(async () => {
    await router.load();
  });
  return router;
}

beforeEach(() => {
  mockApi({ ...fakeInbox().routes });
});

describe("the print inbox route", () => {
  it("/inbox opens the print inbox page", async () => {
    const router = await mountAt("/inbox");
    expect(router.state.location.pathname).toBe("/inbox");
    expect(await screen.findByRole("heading", { level: 1, name: "Print inbox" })).toBeVisible();
  });

  it("redirects /cart and keeps sheet and tray", async () => {
    const router = await mountAt("/cart?sheet=L4736-0002&tray=tray-1");
    expect(router.state.location.pathname).toBe("/inbox");
    expect(router.state.location.search).toEqual({ sheet: "L4736-0002", tray: "tray-1" });
  });

  it("redirects a bare /cart to /inbox", async () => {
    const router = await mountAt("/cart");
    expect(router.state.location.pathname).toBe("/inbox");
    expect(router.state.location.search).toEqual({});
  });
});

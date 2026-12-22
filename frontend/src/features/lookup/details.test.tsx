// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import { INFO_KEY } from "../../app/session";
import { INFO } from "../../test-utils";
import { mockApi, respond } from "../test-api";
import { isDetailsUnsupported, useItemDetails } from "./details";

afterEach(() => vi.unstubAllGlobals());

/** One client per test: a wrapper that built it per render would drop the cache on every rerender. */
let client: QueryClient;
beforeEach(() => {
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(INFO_KEY, INFO);
});
const wrapper = ({ children }: { children: ReactNode }) => <QueryClientProvider client={client}>{children}</QueryClientProvider>;

const DETAILS = {
  title: "Cordless drill",
  kind: "asset",
  image: true,
  fields: [{ key: "assigned_to", label: "Assigned to", kind: "text", person: true, value: null }],
  restricted: ["assigned_to"],
};

describe("useItemDetails (1.9.0 P4)", () => {
  it("useItemDetails returns the facts and keeps the masked person row as the API sent it", async () => {
    const { calls } = mockApi({ "GET /api/v1/lookup/snipeit/A%2F1/details": () => DETAILS });
    const { result } = renderHook(() => useItemDetails("snipeit", "A/1"), { wrapper });
    await waitFor(() => expect(result.current.data).toBeDefined());
    expect(result.current.data?.fields?.[0]?.value).toBeNull();
    expect(result.current.data?.restricted).toEqual(["assigned_to"]);
    expect(calls[0]?.path).toBe("/api/v1/lookup/snipeit/A%2F1/details");
  });

  it("useItemDetails surfaces integration_details_unsupported as a recognisable error", async () => {
    mockApi({ "GET /api/v1/lookup/snipeit/7/details": () => respond(404, { detail: { error_code: "integration_details_unsupported", error_message: "x" } }) });
    const { result } = renderHook(() => useItemDetails("snipeit", "7"), { wrapper });
    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(isDetailsUnsupported(result.current.error)).toBe(true);
    expect(isDetailsUnsupported(new ApiError(404, "item_not_found", "gone"))).toBe(false);
  });

  it("useItemDetails does not ask an integration without the details capability", async () => {
    const { calls } = mockApi({ "GET /api/v1/lookup/spoolman/3/details": () => DETAILS });
    client.setQueryData(INFO_KEY, { ...INFO, integrations: INFO.integrations.map((i) => (i.name === "spoolman" ? { ...i, details: false } : i)) });
    renderHook(() => useItemDetails("spoolman", "3"), { wrapper });
    await new Promise((r) => setTimeout(r, 30));
    expect(calls).toHaveLength(0);
  });
});

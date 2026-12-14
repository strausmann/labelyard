// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClient } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { mockApi, respond } from "../test-api";
import { deviceId, getMigrationNote, migrateLocalCart, resetMigrationForTests } from "./migrate";

const CART = "lph.cart";
const DONE = "lph.cart.migrated";
const lines = [
  { app: "snipeit", id: "42", name: "Cordless drill", content_type: "qr_two_lines", copies: 1 },
  { app: "grocy", id: "7", name: "Flour", content_type: "qr_two_lines", copies: 3 },
];
const accepted = (index: number) => ({ index, item_id: `i${index}`, outcome: "parked", duplicate: false, snapshot_complete: true });
const refused = (index: number, reason: string) => ({ index, item_id: null, outcome: "refused", duplicate: false, snapshot_complete: null, reason });
const seed = (value: unknown = lines) => localStorage.setItem(CART, typeof value === "string" ? value : JSON.stringify(value));
const stored = () => JSON.parse(localStorage.getItem(CART) ?? "null") as unknown;
const importBody = (calls: { method: string; path: string; body?: string }[]) =>
  calls.filter((c) => c.path === "/api/v1/inbox/import").map((c) => JSON.parse(c.body ?? "{}") as { device_id: string; lines: Record<string, unknown>[] });
const client = () => new QueryClient();

beforeEach(() => {
  localStorage.clear();
  resetMigrationForTests();
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("migrateLocalCart", () => {
  it("sends the stored device id with each line's app, id, name, layout and copies", async () => {
    seed();
    const { calls } = mockApi({ "POST /api/v1/inbox/import": { revision: 2, results: [accepted(0), accepted(1)] } });
    expect(await migrateLocalCart(client())).toBe("done");
    const [body] = importBody(calls);
    expect(body?.device_id).toBe(localStorage.getItem("lph.device"));
    expect(body?.lines).toEqual(lines);
  });

  it("removes lph.cart only after a 2xx", async () => {
    seed();
    let seenDuringRequest: string | null = null;
    mockApi({
      "POST /api/v1/inbox/import": () => {
        seenDuringRequest = localStorage.getItem(CART);
        return { revision: 2, results: [accepted(0), accepted(1)] };
      },
    });
    expect(await migrateLocalCart(client())).toBe("done");
    expect(seenDuringRequest).not.toBeNull();
    expect(localStorage.getItem(CART)).toBeNull();
    expect(localStorage.getItem(DONE)).not.toBeNull();
  });

  it("keeps lph.cart and reports failed on a network error or a 5xx", async () => {
    seed();
    mockApi({ "POST /api/v1/inbox/import": () => respond(503, { detail: "down" }) });
    expect(await migrateLocalCart(client())).toBe("failed");
    expect(stored()).toEqual(lines);
    expect(localStorage.getItem(DONE)).toBeNull();
    expect(getMigrationNote()).toMatchObject({ error: expect.anything() });

    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("offline")));
    expect(await migrateLocalCart(client())).toBe("failed");
    expect(stored()).toEqual(lines);
  });

  it("a 409 inbox_full drops only the accepted lines and names the refused one with its reason", async () => {
    seed();
    mockApi({
      "POST /api/v1/inbox/import": () =>
        respond(409, { detail: { error_code: "inbox_full", error_message: "full", error_detail: { revision: 3, results: [accepted(0), refused(1, "inbox_full")] } } }),
    });
    expect(await migrateLocalCart(client())).toBe("failed");
    expect(stored()).toEqual([lines[1]]);
    expect(localStorage.getItem(DONE)).toBeNull();
    expect(getMigrationNote()?.lines).toEqual([{ name: "Flour", reason: "inbox_full" }]);
  });

  it("a 2xx with a refused line keeps that line, whatever the reason, and names it", async () => {
    seed();
    mockApi({ "POST /api/v1/inbox/import": { revision: 2, results: [refused(0, "app-lookup-not-found"), accepted(1)] } });
    expect(await migrateLocalCart(client())).toBe("failed");
    expect(stored()).toEqual([lines[0]]);
    expect(getMigrationNote()?.lines).toEqual([{ name: "Cordless drill", reason: "app-lookup-not-found" }]);
  });

  it("a 422 keeps the whole cart and does not try again by itself", async () => {
    seed();
    const { calls } = mockApi({ "POST /api/v1/inbox/import": () => respond(422, { detail: { error_code: "invalid_request", error_message: "bad" } }) });
    expect(await migrateLocalCart(client())).toBe("failed");
    expect(stored()).toEqual(lines);
    await Promise.resolve();
    expect(importBody(calls)).toHaveLength(1);
  });

  // Pins existing behaviour (no counter-run); still guards losing cart lines on a 401.
  it("a 401 keeps the whole cart, reports failed and sends nothing more", async () => {
    seed();
    const { calls } = mockApi({ "POST /api/v1/inbox/import": () => respond(401, { detail: { error_code: "unauthorized", error_message: "Sign in." } }) });
    expect(await migrateLocalCart(client())).toBe("failed");
    expect(stored()).toEqual(lines);
    expect(localStorage.getItem(DONE)).toBeNull();
    expect(getMigrationNote()).toMatchObject({ count: 2, error: expect.anything() });
    expect(importBody(calls)).toHaveLength(1);
  });

  it("a duplicate answer counts as accepted", async () => {
    seed();
    mockApi({ "POST /api/v1/inbox/import": { revision: 2, results: [{ ...accepted(0), duplicate: true }, { ...accepted(1), duplicate: true }] } });
    expect(await migrateLocalCart(client())).toBe("done");
    expect(localStorage.getItem(CART)).toBeNull();
  });

  it("a second tab with the same device id imports once", async () => {
    seed();
    const records = new Set<string>();
    const { calls } = mockApi({
      "POST /api/v1/inbox/import": (init: RequestInit) => {
        const body = JSON.parse(String(init.body)) as { device_id: string; lines: { app: string; id: string }[] };
        return {
          revision: 2,
          results: body.lines.map((l, index) => {
            const key = `${body.device_id}/${l.app}/${l.id}`;
            const duplicate = records.has(key);
            records.add(key);
            return { ...accepted(index), duplicate };
          }),
        };
      },
    });
    // The same page twice at once: one request. A later tab starts from the same stored device id and the server dedupes.
    const [a, b] = await Promise.all([migrateLocalCart(client()), migrateLocalCart(client())]);
    expect([a, b]).toEqual(["done", "done"]);
    expect(importBody(calls)).toHaveLength(1);
    seed();
    resetMigrationForTests();
    await migrateLocalCart(client());
    expect(records.size).toBe(2);
    expect(new Set(importBody(calls).map((b) => b.device_id)).size).toBe(1);
  });

  it("lines another tab cleared meanwhile are not brought back", async () => {
    seed();
    mockApi({
      "POST /api/v1/inbox/import": () => {
        localStorage.removeItem(CART);
        return { revision: 2, results: [accepted(0), refused(1, "inbox_full")] };
      },
    });
    await migrateLocalCart(client());
    // The other tab already took its decision; the refused line is not written back over an empty cart.
    expect(localStorage.getItem(CART)).toBeNull();
  });

  it("a refusal without a reason is named unknown, not inbox_full", async () => {
    seed();
    mockApi({ "POST /api/v1/inbox/import": { revision: 2, results: [accepted(0), { index: 1, item_id: null, outcome: "refused", duplicate: false, snapshot_complete: null }] } });
    await migrateLocalCart(client());
    expect(getMigrationNote()?.lines).toEqual([{ name: "Flour", reason: "unknown" }]);
  });

  it("a retry that finds the cart already gone clears the note an earlier try left", async () => {
    seed();
    mockApi({ "POST /api/v1/inbox/import": () => respond(503, { detail: "down" }) });
    expect(await migrateLocalCart(client())).toBe("failed");
    expect(getMigrationNote()).not.toBeNull();
    // Another tab moved the cart meanwhile.
    localStorage.removeItem(CART);
    expect(await migrateLocalCart(client())).toBe("none");
    expect(getMigrationNote()).toBeNull();
    // The same after the marker is set.
    seed();
    expect(await migrateLocalCart(client())).toBe("failed");
    localStorage.setItem(DONE, "1");
    expect(await migrateLocalCart(client())).toBe("none");
    expect(getMigrationNote()).toBeNull();
  });

  it("a run that throws is shown as the note's error and rejects nobody", async () => {
    seed();
    mockApi({ "POST /api/v1/inbox/import": { revision: 2, results: [accepted(0), accepted(1)] } });
    const broken = client();
    vi.spyOn(broken, "invalidateQueries").mockRejectedValue(new Error("cache broke"));
    await expect(migrateLocalCart(broken)).resolves.toBe("failed");
    expect(getMigrationNote()).toMatchObject({ error: expect.objectContaining({ message: "cache broke" }) });
  });

  it("junk in lph.cart is ignored", async () => {
    const { calls } = mockApi({ "POST /api/v1/inbox/import": { revision: 1, results: [] } });
    seed("{not json");
    expect(await migrateLocalCart(client())).toBe("none");
    seed({ app: "grocy" });
    expect(await migrateLocalCart(client())).toBe("none");
    seed([null, 5, { app: "grocy" }, { app: "grocy", id: "", name: "x", content_type: "qr_two_lines", copies: 1 }]);
    expect(await migrateLocalCart(client())).toBe("none");
    expect(importBody(calls)).toHaveLength(0);
  });

  it("valid lines among junk are imported, the junk goes with them", async () => {
    seed([null, lines[0], "x"]);
    const { calls } = mockApi({ "POST /api/v1/inbox/import": { revision: 2, results: [accepted(0)] } });
    expect(await migrateLocalCart(client())).toBe("done");
    expect(importBody(calls)[0]?.lines).toEqual([lines[0]]);
    expect(localStorage.getItem(CART)).toBeNull();
  });

  it("nothing to migrate sends no request", async () => {
    const { calls } = mockApi({});
    expect(await migrateLocalCart(client())).toBe("none");
    seed([]);
    expect(await migrateLocalCart(client())).toBe("none");
    expect(calls).toHaveLength(0);
  });

  it("an already migrated browser sends nothing even if a cart reappears", async () => {
    seed();
    localStorage.setItem(DONE, "1");
    const { calls } = mockApi({});
    expect(await migrateLocalCart(client())).toBe("none");
    expect(calls).toHaveLength(0);
  });

  it("refreshes the inbox after an import", async () => {
    seed();
    mockApi({ "POST /api/v1/inbox/import": { revision: 2, results: [accepted(0), accepted(1)] } });
    const c = client();
    const spy = vi.spyOn(c, "invalidateQueries");
    await migrateLocalCart(c);
    expect(spy).toHaveBeenCalledWith({ queryKey: ["inbox"] });
  });
});

describe("deviceId", () => {
  it("roundtrips: made once, then read back", () => {
    const first = deviceId();
    expect(first).toMatch(/^[0-9a-f-]{36}$/);
    expect(localStorage.getItem("lph.device")).toBe(first);
    resetMigrationForTests();
    expect(deviceId()).toBe(first);
  });

  it("survives a storage failure with one id for the page", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    const id = deviceId();
    expect(id).toBeTruthy();
    expect(deviceId()).toBe(id);
  });
});

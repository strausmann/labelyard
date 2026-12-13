// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider } from "@lingui/react";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { INFO_KEY } from "../app/session";
import { i18n, initI18n } from "../i18n";
import { INFO } from "../test-utils";
import { useRelativeTime } from "./relativeTime";

function wrapperFor(timeZone: string) {
  const client = new QueryClient();
  client.setQueryData(INFO_KEY, { ...INFO, time_zone: timeZone });
  return ({ children }: { children: ReactNode }) => (
    <I18nProvider i18n={i18n}>
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    </I18nProvider>
  );
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-12T14:00:00Z"));
});
afterEach(() => vi.useRealTimers());

describe("useRelativeTime", () => {
  it("formats in the hub time zone and the active language", async () => {
    await initI18n("de");
    const { result } = renderHook(() => useRelativeTime("2026-12-11T13:02:00Z"), { wrapper: wrapperFor("Europe/Berlin") });
    expect(result.current.text).toBe("Gestern 14:02");
    await initI18n("en");
  });

  it("takes its words from the German catalog with locale de", async () => {
    await initI18n("de");
    const wrapper = wrapperFor("Europe/Berlin");
    const words = (iso: string) => renderHook(() => useRelativeTime(iso), { wrapper }).result.current.text;
    expect(words("2026-12-12T13:59:50Z")).toBe("Gerade eben");
    expect(words("2026-12-12T13:55:00Z")).toBe("vor 5 Min.");
    expect(words("2026-12-12T12:00:00Z")).toBe("vor 2 Std.");
    expect(words("2026-12-11T13:02:00Z")).toBe("Gestern 14:02");
    await initI18n("en");
  });

  it("re-renders each minute", async () => {
    await initI18n("en");
    const { result } = renderHook(() => useRelativeTime("2026-12-12T13:58:30Z"), { wrapper: wrapperFor("Europe/Berlin") });
    expect(result.current.text).toBe("1 min ago");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2 * 60_000);
    });
    expect(result.current.text).toBe("3 min ago");
  });

  it("shares one interval among many rows and clears it with the last one", async () => {
    await initI18n("en");
    const set = vi.spyOn(globalThis, "setInterval");
    const clear = vi.spyOn(globalThis, "clearInterval");
    const wrapper = wrapperFor("UTC");
    const a = renderHook(() => useRelativeTime("2026-12-12T13:58:30Z"), { wrapper });
    const b = renderHook(() => useRelativeTime("2026-12-12T13:50:00Z"), { wrapper });
    expect(set).toHaveBeenCalledTimes(1);
    a.unmount();
    expect(clear).not.toHaveBeenCalled();
    b.unmount();
    expect(clear).toHaveBeenCalledTimes(1);
    // A mount after that starts a fresh interval; nothing leaked from before.
    const c = renderHook(() => useRelativeTime("2026-12-12T13:50:00Z"), { wrapper });
    expect(set).toHaveBeenCalledTimes(2);
    c.unmount();
    expect(clear).toHaveBeenCalledTimes(2);
  });
});

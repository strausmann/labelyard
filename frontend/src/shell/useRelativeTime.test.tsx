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
import { subscribeMinute, useRelativeTime } from "./relativeTime";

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

  it("ticks on the minute boundary, not a minute after mounting", async () => {
    await initI18n("en");
    vi.setSystemTime(new Date("2026-12-12T14:00:20Z")); // 20 s into the minute
    const { result } = renderHook(() => useRelativeTime("2026-12-12T13:58:30Z"), { wrapper: wrapperFor("UTC") });
    expect(result.current.text).toBe("1 min ago"); // now reads as 14:00:00
    await act(async () => {
      await vi.advanceTimersByTimeAsync(39_000);
    });
    expect(result.current.text).toBe("1 min ago"); // 14:00:59: still the same minute
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1_000);
    });
    expect(result.current.text).toBe("2 min ago"); // 14:01:00 sharp, not 14:01:20
  });

  it("shares one timer among many rows and clears it with the last one", async () => {
    await initI18n("en");
    const set = vi.spyOn(globalThis, "setTimeout");
    const clear = vi.spyOn(globalThis, "clearTimeout");
    // The clock sits on a minute boundary, so our timer is the one that waits a full minute.
    const ours = () => set.mock.calls.flatMap((call, n) => (call[1] === 60_000 ? [set.mock.results[n]!.value] : []));
    const wrapper = wrapperFor("UTC");
    const a = renderHook(() => useRelativeTime("2026-12-12T13:58:30Z"), { wrapper });
    const b = renderHook(() => useRelativeTime("2026-12-12T13:50:00Z"), { wrapper });
    expect(ours()).toHaveLength(1);
    const [first] = ours();
    a.unmount();
    expect(clear).not.toHaveBeenCalledWith(first);
    b.unmount();
    expect(clear).toHaveBeenCalledWith(first);
    // A mount after that starts a fresh timer; nothing leaked from before.
    const c = renderHook(() => useRelativeTime("2026-12-12T13:50:00Z"), { wrapper });
    expect(ours()).toHaveLength(2);
    c.unmount();
    expect(clear).toHaveBeenCalledWith(ours()[1]);
  });

  it("leaves no timer behind when the last listener unsubscribes inside the tick", async () => {
    const idle = vi.getTimerCount();
    const off = subscribeMinute(() => off());
    expect(vi.getTimerCount()).toBe(idle + 1);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(vi.getTimerCount()).toBe(idle);
  });
});

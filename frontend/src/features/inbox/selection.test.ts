// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { pruneSelection, readSelection, SELECTION_KEY, useSelection, writeSelection } from "./selection";

afterEach(() => {
  localStorage.clear();
  vi.restoreAllMocks();
});

const line = (id: string) => ({ id });

describe("selection", () => {
  it("roundtrips through lph.inbox.selection", () => {
    expect(readSelection()).toBeNull();
    writeSelection(new Set(["a", "b"]));
    expect(SELECTION_KEY).toBe("lph.inbox.selection");
    expect(localStorage.getItem("lph.inbox.selection")).not.toBeNull();
    expect(readSelection()).toEqual(new Set(["a", "b"]));
  });

  it("prunes ids that no longer exist", () => {
    expect(pruneSelection(new Set(["a", "gone"]), new Set(["a", "c"]))).toEqual(new Set(["a"]));
  });

  it("junk in storage reads as nothing stored", () => {
    localStorage.setItem(SELECTION_KEY, "{not json");
    expect(readSelection()).toBeNull();
    localStorage.setItem(SELECTION_KEY, JSON.stringify({ a: 1 }));
    expect(readSelection()).toBeNull();
  });

  it("all selected by default, SSE arrivals are not", () => {
    const { result, rerender } = renderHook(({ lines }) => useSelection(lines), {
      initialProps: { lines: [line("a"), line("b")] },
    });
    expect(result.current.selected).toEqual(new Set(["a", "b"]));
    rerender({ lines: [line("a"), line("b"), line("c")] });
    expect(result.current.selected).toEqual(new Set(["a", "b"]));
    expect(result.current.isSelected("c")).toBe(false);
  });

  it("keeps a stored selection and drops what vanished", () => {
    writeSelection(new Set(["a", "gone"]));
    const { result } = renderHook(() => useSelection([line("a"), line("b")]));
    expect(result.current.selected).toEqual(new Set(["a"]));
  });

  it("toggling persists", () => {
    const { result } = renderHook(() => useSelection([line("a"), line("b")]));
    act(() => result.current.toggle("a"));
    expect(readSelection()).toEqual(new Set(["b"]));
  });

  it("storage failure does not break the page", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("full");
    });
    expect(readSelection()).toBeNull();
    expect(() => writeSelection(new Set(["a"]))).not.toThrow();
    const { result } = renderHook(() => useSelection([line("a"), line("b")]));
    expect(result.current.selected).toEqual(new Set(["a", "b"]));
    act(() => result.current.toggle("a"));
    expect(result.current.selected).toEqual(new Set(["b"]));
  });

  it("deselect takes only the named lines out", () => {
    const { result } = renderHook(() => useSelection([line("a"), line("b"), line("c")]));
    act(() => result.current.deselect(["a", "c"]));
    expect([...result.current.selected]).toEqual(["b"]);
  });
});

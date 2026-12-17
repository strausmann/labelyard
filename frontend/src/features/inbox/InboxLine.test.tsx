// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { i18n } from "@lingui/core";
import { I18nProvider } from "@lingui/react";
import { createMemoryHistory, createRootRoute, createRoute, createRouter, RouterProvider } from "@tanstack/react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { INFO_KEY } from "../../app/session";
import { initI18n } from "../../i18n";
import { INFO } from "../../test-utils";
import { inboxLine } from "../test-api";
import { InboxLineView, type InboxLineViewProps } from "./InboxLine";

async function renderLine(over: Partial<InboxLineViewProps> = {}, line = inboxLine("1", { title: "Oat milk", source_app: "grocy", item_ref: "p:12" })) {
  await initI18n("en");
  const props: InboxLineViewProps = {
    line,
    selected: false,
    readOnly: false,
    tabbable: true,
    flag: null,
    layouts: ["qr_two_lines", "qr_only"],
    claimed: false,
    onToggle: vi.fn(),
    onFocusRow: vi.fn(),
    onCopies: vi.fn(async () => {}),
    onLayout: vi.fn(),
    onRemove: vi.fn(),
    onError: vi.fn(),
    ...over,
  };
  const root = createRootRoute({ component: () => <ul><InboxLineView {...props} /></ul> });
  const item = createRoute({ getParentRoute: () => root, path: "/lookup/$app/$id", component: () => null });
  const router = createRouter({ routeTree: root.addChildren([item]), history: createMemoryHistory({ initialEntries: ["/"] }) });
  const client = new QueryClient();
  client.setQueryData(INFO_KEY, INFO); // the app names come from the lookup capabilities of /info
  render(
    <QueryClientProvider client={client}>
      <I18nProvider i18n={i18n}>
        <RouterProvider router={router} />
      </I18nProvider>
    </QueryClientProvider>,
  );
  await act(async () => {
    await router.load();
  });
  return props;
}

describe("InboxLineView", () => {
  it("renders upstream text as text, in the row, its labels and its description", async () => {
    const hostile = `<img src=x onerror=alert(1)>‮‏${"x".repeat(500)}`;
    await renderLine({ flag: hostile }, inboxLine("1", { title: hostile }));
    expect(document.querySelector("img")).toBeNull();
    const row = screen.getByRole("listitem");
    expect(row.textContent).toContain(hostile);
    expect(screen.getByRole("checkbox")).toHaveAccessibleName(`Select ${hostile}`);
  });

  it("the name link goes to the hub's item view by encoded app and id, never upstream", async () => {
    await renderLine({}, inboxLine("1", { title: "Oat milk", source_app: "grocy", item_ref: "p:12/x y" }));
    expect(screen.getByRole("link", { name: "Oat milk" })).toHaveAttribute("href", "/lookup/grocy/p%3A12%2Fx%20y");
  });

  it("a parked Grocy line (a reference no lookup resolves) shows its name without a link", async () => {
    await renderLine(
      {},
      inboxLine("5", { title: "Parked", source_app: "grocy", item_ref: "grcy:p:12", refreshable: false }),
    );
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText("Parked")).toBeVisible();
  });

  it("a line without an item_ref has a name and no link", async () => {
    await renderLine({}, inboxLine("2", { title: "Shelf note", source_app: "manual", item_ref: null }));
    expect(screen.queryByRole("link")).toBeNull();
    expect(screen.getByText("Shelf note")).toBeVisible();
  });

  it("shows the badges the line itself supports and nothing else", async () => {
    await renderLine(
      {},
      inboxLine("3", { snapshot_complete: false, expires_in_days: 2, origin: "webhook", origin_detail: "grocy", source_app: "grocy", item_ref: "p:1" }),
    );
    expect(screen.getByText("Incomplete")).toBeVisible();
    expect(screen.getByText("Expires in 2 days")).toBeVisible();
    expect(screen.getByText("from Grocy")).toBeVisible();
    expect(screen.queryByText(/Source unreachable|Deleted at source|Changed/)).toBeNull();
  });

  it("a line far from expiry says when in plain text, not as a badge", async () => {
    await renderLine({}, inboxLine("4", { expires_in_days: 30 }));
    expect(screen.getByText(/expires in 30 days/)).toBeVisible();
    expect(screen.queryByText("Expires in 30 days")).toBeNull();
  });

  it("an image line shows its thumbnail, its size and a note, and cannot be selected", async () => {
    await renderLine(
      {},
      inboxLine("5", { kind: "image", title: "Shelf banner", source_app: "api", item_ref: null, origin: "api", origin_detail: "label-bot", image: { width_px: 696, height_px: 306, mime: "image/png", size_bytes: 10 } }),
    );
    expect(screen.getByRole("checkbox")).toBeDisabled();
    expect(screen.getByText("Image 696 × 306 px")).toBeVisible();
    expect(screen.getByText("from label-bot")).toBeVisible();
    expect(screen.getByText("Printing images arrives with the compatible endpoint.")).toBeVisible();
    const thumb = screen.getByRole("img");
    expect(thumb).toHaveAttribute("alt", "Thumbnail of the line");
    expect(thumb.getAttribute("src")).toMatch(/\/api\/v1\/inbox\/items\/.+\/image$/);
  });

  it("the whole row toggles; the name link, the copies field and Remove do not", async () => {
    const props = await renderLine();
    await userEvent.click(screen.getByRole("listitem"));
    expect(props.onToggle).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("link", { name: "Oat milk" }));
    await userEvent.click(screen.getByRole("spinbutton", { name: "Copies of Oat milk" }));
    await userEvent.click(screen.getByRole("button", { name: "Remove Oat milk" }));
    await userEvent.click(screen.getByRole("combobox", { name: "Layout of Oat milk" }));
    expect(props.onToggle).toHaveBeenCalledTimes(1);
    expect(props.onRemove).toHaveBeenCalledTimes(1);
  });

  it("selecting the title with the mouse does not toggle the row; a plain click afterwards does", async () => {
    const props = await renderLine();
    const row = screen.getByRole("listitem");
    const text = [...row.querySelectorAll("*")].find((el) => el.children.length === 0 && el.textContent === "Oat milk") ?? row;
    const range = document.createRange();
    range.selectNodeContents(text);
    const selection = window.getSelection()!;
    selection.removeAllRanges();
    selection.addRange(range);
    // A drag ends in a click with the selection still in place (user-event's own press would clear it).
    fireEvent.click(row);
    expect(props.onToggle).not.toHaveBeenCalled();
    selection.removeAllRanges();
    await userEvent.click(row);
    expect(props.onToggle).toHaveBeenCalledTimes(1);
  });

  it("the layout choice wraps under its label and keeps a width that shows a German layout name", async () => {
    await renderLine();
    const select = screen.getByRole("combobox", { name: "Layout of Oat milk" });
    // "QR-Code, Code und Titel" was cut to "QR-Code, Code und" in a 190 px select next to the label.
    expect(select.className).toContain("sm:min-w-60");
    // On a phone the select may shrink: 15 rem is wider than the text column of a row at 320 px.
    expect(select.className.split(/\s+/)).toContain("min-w-0");
    expect(select.closest("label")!.className).toContain("flex-wrap");
  });

  it("clicking the checkbox toggles once, not twice", async () => {
    const props = await renderLine();
    await userEvent.click(screen.getByRole("checkbox"));
    expect(props.onToggle).toHaveBeenCalledTimes(1);
  });

  it("read-only: no copies, no remove, no layout, but the line can still be selected", async () => {
    const props = await renderLine({ readOnly: true });
    expect(screen.queryByRole("spinbutton")).toBeNull();
    expect(screen.queryByRole("button", { name: /Remove/ })).toBeNull();
    expect(screen.queryByRole("combobox")).toBeNull();
    await userEvent.click(screen.getByRole("checkbox"));
    expect(props.onToggle).toHaveBeenCalledTimes(1);
  });

  it("copies edits are debounced into one request with the last value", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const props = await renderLine();
      const plus = screen.getByRole("button", { name: "More copies of Oat milk" });
      await userEvent.click(plus);
      await userEvent.click(plus);
      await userEvent.click(plus);
      expect(props.onCopies).not.toHaveBeenCalled();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(600);
      });
      expect(props.onCopies).toHaveBeenCalledTimes(1);
      expect(props.onCopies).toHaveBeenCalledWith(4);
    } finally {
      vi.useRealTimers();
    }
  });

  it("a failed copies change keeps the typed value and reports the error", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      const failure = new Error("409");
      const props = await renderLine({ onCopies: vi.fn(async () => Promise.reject(failure)) });
      const input = screen.getByRole("spinbutton", { name: "Copies of Oat milk" });
      await userEvent.clear(input);
      await userEvent.type(input, "5");
      await act(async () => {
        await vi.advanceTimersByTimeAsync(600);
      });
      expect(props.onError).toHaveBeenCalledWith(failure);
      expect(input).toHaveValue(5);
    } finally {
      vi.useRealTimers();
    }
  });

  it("a claimed line says it is printing on another device", async () => {
    await renderLine({ claimed: true });
    expect(screen.getByText("Printing on another device")).toBeVisible();
  });

  it("shows the stored Kept style as the current entry of the layout select", async () => {
    const line = inboxLine("1", { title: "Drill", source_app: "kept", item_ref: "K7D2QX", layout: { kind: "kept_style", style: "tower" } });
    await renderLine({}, line);
    const select = screen.getByRole("combobox", { name: "Layout of Drill" }) as HTMLSelectElement;
    expect(select.selectedOptions[0]).toHaveTextContent("Tower");
  });

  it("names the Classic style as the rc.2 label", async () => {
    const line = inboxLine("1", { title: "Box", source_app: "kept", item_ref: "K7D2QX", layout: { kind: "kept_style", style: "classic", classic: { content_type: "qr_two_lines" } } });
    await renderLine({}, line);
    expect((screen.getByRole("combobox", { name: "Layout of Box" }) as HTMLSelectElement).selectedOptions[0]).toHaveTextContent("Classic (rc.2)");
  });
});

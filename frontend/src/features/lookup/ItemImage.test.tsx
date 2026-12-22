// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ItemImage } from "./ItemImage";

describe("ItemImage (1.9.0 P4)", () => {
  it("ItemImage requests the thumb from the image route", () => {
    render(<ItemImage app="snipeit" id="A/1" size="thumb" alt="Drill" />);
    expect(screen.getByRole("img", { name: "Drill" })).toHaveAttribute("src", "/api/v1/lookup/snipeit/A%2F1/image?size=thumb");
  });

  it("ItemImage shows the placeholder on 404", () => {
    // the browser reports a 404 body that is no image as an error event of the <img>
    render(<ItemImage app="snipeit" id="7" size="detail" alt="Drill" />);
    fireEvent.error(screen.getByRole("img", { name: "Drill" }));
    expect(screen.getByTestId("item-image-placeholder")).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: "Drill" })?.tagName).not.toBe("IMG");
  });

  it("ItemImage shows the placeholder on a network error", () => {
    render(<ItemImage app="grocy" id="9" size="thumb" alt="Milk" />);
    fireEvent.error(screen.getByAltText("Milk"));
    expect(screen.getByTestId("item-image-placeholder")).toBeInTheDocument();
  });

  it("ItemImage shows the placeholder at once, and asks for nothing, when the item has no picture", () => {
    const { container } = render(<ItemImage app="snipeit" id="7" size="thumb" alt="Drill" present={false} />);
    expect(screen.getByTestId("item-image-placeholder")).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
    expect((container.firstElementChild as HTMLElement).style.width).toBe("min(160px, 100%)");
  });

  it("ItemImage keeps its box size while loading", () => {
    const { container } = render(<ItemImage app="grocy" id="9" size="thumb" alt="Milk" />);
    const box = container.firstElementChild as HTMLElement;
    expect(box.style.width).toBe("min(160px, 100%)");
    expect(box).toHaveClass("aspect-square");
    expect(box.style.height).toBe(""); // the height follows the width: square on a narrow screen too
    fireEvent.error(screen.getByAltText("Milk"));
    const after = container.firstElementChild as HTMLElement;
    expect(after.style.width).toBe("min(160px, 100%)"); // the placeholder takes the same box: nothing shifts
    expect(after).toHaveClass("aspect-square");
  });

  it("ItemImage takes a fresh try when the item changes", () => {
    const { rerender } = render(<ItemImage app="grocy" id="9" size="thumb" alt="Milk" />);
    fireEvent.error(screen.getByAltText("Milk"));
    rerender(<ItemImage app="grocy" id="10" size="thumb" alt="Bread" />);
    expect(screen.getByAltText("Bread")).toBeInTheDocument();
  });

  it("ItemImage never shows the old picture while the new one loads", () => {
    const { rerender } = render(<ItemImage app="grocy" id="9" size="thumb" alt="Milk" />);
    const old = screen.getByAltText("Milk");
    rerender(<ItemImage app="grocy" id="10" size="thumb" alt="Bread" />);
    expect(old).not.toBeInTheDocument(); // a new node: the browser has no old bitmap to keep showing
    expect(document.querySelector('img[src*="/9/image"]')).toBeNull();
    expect(screen.getByAltText("Bread")).toHaveAttribute("src", "/api/v1/lookup/grocy/10/image?size=thumb");
  });
});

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

  it("ItemImage keeps its box size while loading", () => {
    const { container } = render(<ItemImage app="grocy" id="9" size="thumb" alt="Milk" />);
    const box = container.firstElementChild as HTMLElement;
    expect(box.style.width).toBe("160px");
    expect(box.style.height).toBe("160px");
    fireEvent.error(screen.getByAltText("Milk"));
    const after = container.firstElementChild as HTMLElement;
    expect(after.style.width).toBe("160px"); // the placeholder takes the same box: nothing shifts
    expect(after.style.height).toBe("160px");
  });

  it("ItemImage takes a fresh try when the item changes", () => {
    const { rerender } = render(<ItemImage app="grocy" id="9" size="thumb" alt="Milk" />);
    fireEvent.error(screen.getByAltText("Milk"));
    rerender(<ItemImage app="grocy" id="10" size="thumb" alt="Bread" />);
    expect(screen.getByAltText("Bread")).toBeInTheDocument();
  });
});

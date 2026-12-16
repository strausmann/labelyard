// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { mockApi } from "../../../test-api";
import { keptRule, keptSource } from "./fixtures";
import { renderShared } from "./harness";
import { RulesSummary } from "./RulesSummary";

const TEXTS = { title: "Rules for Kept", empty: <p>No rules yet.</p> };

describe("RulesSummary", () => {
  it("is read-only and links to the rules page filtered to the integration", async () => {
    mockApi({});
    await renderShared(<RulesSummary source={keptSource({ rules: [keptRule()] })} printers={[]} texts={TEXTS} />);
    const list = await screen.findByRole("list", { name: "Rules for Kept" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(1);
    expect(within(list).getByText(/Things on the roll/)).toBeVisible();
    expect(within(list).queryByRole("button")).toBeNull();
    expect(within(list).queryByRole("link")).toBeNull();
    const edit = screen.getByRole("link", { name: "Edit rules" });
    expect(edit).toHaveAttribute("href", "/settings/rules?integration=kept");
  });

  it("an integration without rules shows the caller's empty text and no list", async () => {
    mockApi({});
    await renderShared(<RulesSummary source={keptSource()} printers={[]} texts={TEXTS} />);
    expect(await screen.findByText("No rules yet.")).toBeVisible();
    expect(screen.queryByRole("list", { name: "Rules for Kept" })).toBeNull();
  });
});

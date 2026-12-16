// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

import { screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { draftOfDefault } from "../../grocyLabel";
import { mockApi } from "../../../test-api";
import { DefaultDecisionPanel } from "./DefaultDecisionPanel";
import { GROCY_SOURCE, keptSource } from "./fixtures";
import { renderShared } from "./harness";

const grocyTexts = {
  title: "Default",
  description: "What happens to a Grocy label that no rule picks. Rules are checked first, in order.",
  presetHint: "No default is saved yet. Until you save one, a label that no rule picks waits in the inbox.",
  sheetTypeUnavailable: "gone",
};

const panel = async (source = GROCY_SOURCE, texts: Parameters<typeof DefaultDecisionPanel>[0]["texts"] = grocyTexts) => {
  mockApi({});
  const draft = draftOfDefault(source.default);
  const onChange = vi.fn();
  await renderShared(<DefaultDecisionPanel source={source} draft={draft} stored={draft} onChange={onChange} printers={[]} types={[]} printersFailed={false} texts={texts} footer={<span>footer</span>} />);
  return { onChange, region: await screen.findByRole("region", { name: texts.title }) };
};

describe("DefaultDecisionPanel", () => {
  it("renders the Grocy block identically after the extraction", async () => {
    const { region } = await panel();
    // The heading id and the region name are the ones the Grocy tab had before.
    expect(region).toHaveAttribute("aria-labelledby", "grocy-default-heading");
    expect(screen.getByRole("radio", { name: "Print in the inbox" })).toBeChecked();
    expect(screen.getByRole("button", { name: /Layout$/ })).toHaveTextContent("QR code, code, title and detail");
    // Copies: the stepper, as before; no locked field.
    expect(screen.getByRole("group", { name: "Copies" })).toBeVisible();
    expect(screen.getByRole("button", { name: "More copies" })).toBeEnabled();
    expect(screen.getByText(grocyTexts.presetHint)).toBeVisible();
    expect(screen.getByText("footer")).toBeVisible();
  });

  it("a source that sets the copies shows them locked, without a stepper", async () => {
    await panel(keptSource(), { ...grocyTexts, title: "Otherwise", copiesFromSource: { value: "As chosen in Kept", hint: "The person who presses Print in Kept picks the number." } });
    expect(screen.getByText("As chosen in Kept")).toBeVisible();
    expect(screen.getByText("The person who presses Print in Kept picks the number.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "More copies" })).toBeNull();
    expect(screen.getByRole("region", { name: "Otherwise" })).toHaveAttribute("aria-labelledby", "kept-default-heading");
  });
});

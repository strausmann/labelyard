// SPDX-FileCopyrightText: 2026 Björn Strausmann and Labelyard contributors
// SPDX-License-Identifier: AGPL-3.0-or-later

/**
 * WCAG 2.2 AA for warning and success text (1.4.3) and control borders (1.4.11), computed from
 * the colours in `tokens.css` itself (#451).
 */

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { contrastRatio } from "./tokens";

const css = readFileSync(resolve(__dirname, "tokens.css"), "utf8");

/** The declarations of the block that `selector` opens (the blocks hold no nested braces). */
function declarations(source: string, selector: string): Record<string, string> {
  const start = source.indexOf(`${selector} {`);
  if (start < 0) throw new Error(`selector not found: ${selector}`);
  const body = source.slice(source.indexOf("{", start) + 1, source.indexOf("}", start));
  return Object.fromEntries([...body.matchAll(/(--[a-z0-9-]+)\s*:\s*([^;]+);/g)].map((m) => [m[1]!, m[2]!.trim()]));
}

const light = declarations(css, ":root");
const themes = {
  light,
  "dark (chosen)": { ...light, ...declarations(css, '[data-theme="dark"]') },
  "dark (system)": { ...light, ...declarations(css, ':root:not([data-theme="light"])') },
};

function colour(theme: Record<string, string>, name: string): string {
  const value = theme[`--${name}`];
  if (value === undefined) throw new Error(`token not found: ${name}`);
  const reference = /^var\(--([a-z0-9-]+)\)$/.exec(value);
  return reference ? colour(theme, reference[1]!) : value;
}

const PAIRS = [
  { names: ["warn", "ok"], minimum: 4.5 },
  { names: ["line-strong"], minimum: 3 },
];
const GROUNDS = ["bg", "surface", "sunken"];

describe.each(Object.entries(themes))("contrast of the %s theme", (_label, theme) => {
  const cases = PAIRS.flatMap(({ names, minimum }) =>
    names.flatMap((name) => GROUNDS.map((ground) => ({ name, ground, minimum }))),
  );

  it.each(cases)("$name on $ground reaches $minimum:1", ({ name, ground, minimum }) => {
    expect(contrastRatio(colour(theme, name), colour(theme, ground))).toBeGreaterThanOrEqual(minimum);
  });
});

describe("the quiet edge", () => {
  it.each(Object.entries(themes))("stays quieter than the control border in the %s theme", (_label, theme) => {
    const surface = colour(theme, "surface");
    expect(contrastRatio(colour(theme, "line-edge"), surface)).toBeLessThan(
      contrastRatio(colour(theme, "line-strong"), surface),
    );
  });
});

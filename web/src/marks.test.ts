/**
 * NO EMOJI, NO GLYPH (spec tracerworks-dev#147, 03/12: « pas d'émoji,
 * tout simplement »): every mark of the app is an icon (`kit/Mark.tsx`).
 * The sources a reader could see — its words (`texts.ts`), its components,
 * its HTML — hold none of the old marks; and a screen drawn holds none.
 */
import { describe, expect, test } from "vitest";

import page from "../index.html?raw";

/** The old page's marks, and the other glyphs that stood for one; any emoji. */
const GLYPHS = /[⭐☆★✓✔✗✘●○◌◎◐◇◆■□▲△▼⚑⚠⊘⇪↗]|\p{Extended_Pictographic}/u;

const visible = (src: string) =>
  src
    .replace(/\/\*[\s\S]*?\*\//g, "") // comments
    .replace(/(^|[^:'"`])\/\/[^\n]*/g, "$1") // line comments (not the :// of a URL)
    .replace(/\{\/\*[\s\S]*?\*\/\}/g, "")
    .replace(/<!--[\s\S]*?-->/g, "");
export const glyphsIn = (src: string) =>
  visible(src)
    .split("\n")
    .filter((line) => GLYPHS.test(line));

const SOURCES = import.meta.glob<string>(["./**/*.{ts,tsx,css}", "!./**/*.test.{ts,tsx}", "!./**/testing.ts", "!./test/**"], { query: "?raw", import: "default", eager: true });

describe("no emoji nor glyph in the app (#147)", () => {
  test("its words, its components, its HTML", () => {
    expect(Object.keys(SOURCES)).toContain("./texts.ts");
    const found = Object.entries({ ...SOURCES, "../index.html": page }).flatMap(([file, src]) => glyphsIn(src).map((line) => `${file}: ${line.trim()}`));
    expect(found).toEqual([]);
  });

  test("the guard sees one (counter-proof): a star, a check, a flag, an emoji", () => {
    for (const line of ['star: "⭐"', 'done: "✓ done"', "`⚑ ${why}`", 'ok: "🚀"', 'priority: "▲ priority"', 'GLYPH = { current: "●" }'])
      expect(glyphsIn(line), line).toHaveLength(1);
    expect(glyphsIn('a: "≈ 130%", b: "≠ asked", c: "·", d: "—"')).toEqual([]);
  });
});

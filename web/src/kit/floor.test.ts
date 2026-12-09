/**
 * THE FLOOR OF A TEXT, 11 px (03/12: « on peut écrire petit, mais il y a
 * une taille limite »): no screen writes a smaller size into its classes; the
 * kit's own small sizes are lifted by `ecarts.css` (`--text-xs`, `--text-sm`,
 * its 9 and 10 px, a chart's texts), proved by `tests/web/test_kit_copy.py`.
 */
import { describe, expect, test } from "vitest";

const SOURCES = import.meta.glob<string>(["../**/*.{ts,tsx}", "!../**/*.test.{ts,tsx}", "!../test/**"], { query: "?raw", import: "default", eager: true });

/** The pixel sizes a source's Tailwind classes set: `text-[10.5px]` → 10.5. */
const sizesIn = (src: string) => [...src.matchAll(/\btext-\[(\d+(?:\.\d+)?)px\]/g)].map((m) => Number(m[1]));

describe("the floor of a text (ecarts.css)", () => {
  test("no screen writes a text under 11 px", () => {
    const small = Object.entries(SOURCES).flatMap(([file, src]) => sizesIn(src).filter((px) => px < 11).map((px) => `${file}: ${px}px`));
    expect(small).toEqual([]);
  });

});

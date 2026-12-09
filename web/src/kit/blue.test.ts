/**
 * NO COLOUR WRITTEN BY HAND (`ecarts.css`, VENDOR.md): a colour in a Tailwind
 * class of a screen is our blue `#3b62ce` — or a shade of it, mixed — and
 * nothing else; the old page's state colours are named (`term-*`, spec
 * tracerworks-dev#147), the kit's tokens are its own. Any other is refused
 * here, named.
 */
import { describe, expect, test } from "vitest";

const SOURCES = import.meta.glob<string>(["../**/*.{ts,tsx}", "!../**/*.test.{ts,tsx}", "!../test/**"], { query: "?raw", import: "default", eager: true });

/** The colours of a source's Tailwind classes: `text-[#5b82ee]`, `bg-[#3b62ce]/10`, `text-[color-mix(…,#3b62ce_70%,white)]`. */
const coloursIn = (src: string) => [...src.matchAll(/-\[[^\]\s"]*?(#[0-9a-fA-F]{3,8})(?![0-9a-fA-F])[^\]\s"]*\]/g)].map((m) => (m[1] ?? "").toLowerCase());

const ALLOWED = new Set(["#3b62ce"]);

describe("our blue, alone (ecarts.css)", () => {
  test("every colour a screen writes into its classes is ours", () => {
    const found = Object.entries(SOURCES).flatMap(([file, src]) => coloursIn(src).filter((c) => !ALLOWED.has(c)).map((c) => `${file}: ${c}`));
    expect(found).toEqual([]);
  });

  test("the guard sees one more blue (counter-proof)", () => {
    expect(coloursIn('className="shrink-0 text-[#5b82ee] hover:underline"')).toEqual(["#5b82ee"]);
    expect(coloursIn('"text-[color-mix(in_oklab,#3b62ce_70%,white)]"')).toEqual(["#3b62ce"]);
    expect(coloursIn('"border-[#3b62ce]/70 bg-[#3b62ce]/10"')).toEqual(["#3b62ce", "#3b62ce"]);
  });
});

/**
 * EVERYTHING THE APP SHOWS IS ENGLISH (#850): the page's guard
 * (`dashboard.test.mjs`, « no French left in the page », and its
 * counter-proof), run over the app's sources and its `index.html` — their
 * comments and tests aside, which no reader sees. And the queue named,
 * never its label (`test_merge_queue.py`, #1716).
 */
import { describe, expect, test } from "vitest";

import page from "../index.html?raw";

/* French a reader would see: an accent, a « », or a common French word. English never needs them. */
const FRENCH =
  /[àâçéèêëîïôûùüÿœ«»]|\b(le|la|les|des|du|une|est|sont|pas|aucun|aucune|depuis|dans|pour|avec|sans|sur|en cours|il y a|inconnue?|illisibles?|libre|occupé|fusionnée?|chantiers?|semaine|mois|jours?|alertes?|attente|livré|ouvrir|voir)\b/i;

const visible = (src: string) =>
  src
    .replace(/\/\*[\s\S]*?\*\//g, "") // comments
    .replace(/(^|[^:'"`])\/\/[^\n]*/g, "$1") // line comments (not the :// of a URL)
    .replace(/\{\/\*[\s\S]*?\*\/\}/g, "")
    .replace(/<!--[\s\S]*?-->/g, "");
/** A source's lines a reader could see in French; a property read (`p.chantiers`) is the snapshot's JSON, not text. */
const frenchIn = (src: string) =>
  visible(src)
    .split("\n")
    .filter((line) => FRENCH.test(line.replace(/\.[A-Za-z_]\w*/g, "").replace(/\bfont-sans\b/g, ""))) // Tailwind's family, not a word
    // quality.py's rule names are data keys, read and never shown
    .filter((line) => !/rule: \{ "même commit"/.test(line));

const SOURCES = import.meta.glob<string>(["./**/*.{ts,tsx,css}", "!./**/*.test.{ts,tsx}", "!./**/testing.ts", "!./test/**"], { query: "?raw", import: "default", eager: true });

describe("no French in the app (#850)", () => {
  test("its words, its components, its HTML", () => {
    expect(Object.keys(SOURCES).length).toBeGreaterThan(30); // the sources read, not none
    const found = Object.entries({ ...SOURCES, "../index.html": page }).flatMap(([file, src]) => frenchIn(src).map((line) => `${file}: ${line.trim()}`));
    expect(found).toEqual([]);
  });

  test("the guard sees French: one word put back is caught (counter-proof)", () => {
    const texts = SOURCES["./texts.ts"] ?? "";
    for (const [english, french] of [
      ['"no data yet"', '"aucune donnée encore"'],
      ['"queue empty"', '"la file est vide"'],
    ] as const) {
      const one = texts.replace(english, french);
      expect(one, english).not.toBe(texts);
      expect(frenchIn(one).length - frenchIn(texts).length, english).toBe(1);
    }
  });
});

describe("the workshop shows the queue, never a label of it (#1716)", () => {
  test("its column is « MERGE QUEUE »; no source names the label", () => {
    expect(SOURCES["./texts.ts"]).toContain('mq: "MERGE QUEUE"');
    const named = Object.entries(SOURCES).filter(([, src]) => /merge-queue|hors-file/.test(visible(src)));
    expect(named.map(([file]) => file)).toEqual([]);
  });
});

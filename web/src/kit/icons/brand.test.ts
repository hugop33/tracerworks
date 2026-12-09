/**
 * THE BRAND (spec tracerworks-dev#157, ticket #161): Material Symbols'
 * `flight_takeoff`, rounded and filled, untouched — in the app's header
 * (`Factory.test.tsx`) and in the browser's tab, the favicon of
 * `index.html` in our blue; its licence beside it, as the package gave it.
 */
import { createHash } from "node:crypto";

import { describe, expect, test } from "vitest";

import page from "../../../index.html?raw";
import LICENSE from "./LICENSE-material-symbols?raw";
import { FLIGHT_TAKEOFF_PATH } from "./FlightTakeoff";

/** The favicon's SVG, its data URL read back. */
const favicon = () => {
  const href = /<link\s+rel="icon"[^>]*href="data:image\/svg\+xml,([^"]+)"/.exec(page)?.[1];
  return decodeURIComponent(href ?? "");
};

describe("the plane taking off (#161)", () => {
  test("the favicon draws flight_takeoff's path in our blue, on its own viewBox, no diamond left", () => {
    const svg = favicon();
    expect(svg).toContain(`viewBox='0 -960 960 960'`);
    expect(svg).toContain(`d='${FLIGHT_TAKEOFF_PATH}'`);
    expect(svg).toContain(`fill='#3b62ce'`);
    expect(svg).not.toContain("M8 .5 15.5 8"); // the diamond of before
  });

  test("its licence is the package's LICENSE as it came (@material-symbols/svg-400 0.49.0)", () => {
    expect(LICENSE.startsWith("\n                                 Apache License\n")).toBe(true);
    expect(createHash("sha256").update(LICENSE).digest("hex")).toBe("cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30");
  });
});

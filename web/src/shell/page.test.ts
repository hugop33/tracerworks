/**
 * The app on a phone as the page was (`test_dashboard_page.py`, D7 of the
 * inventory on #131): clear of the iPhone's status bar, no bounce, the
 * factory's mark on its tab. Read from the files the build ships; never in
 * the kit's departures sheet, our blue alone (`tests/web/test_kit_copy.py`).
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, test } from "vitest";

const web = join(__dirname, "..", "..");
const index = readFileSync(join(web, "index.html"), "utf8");
const shell = readFileSync(join(web, "src", "shell", "Shell.tsx"), "utf8");

describe("the app on a phone", () => {
  test("it keeps clear of the iPhone's status bar: the viewport covers it, the safe areas pad every screen", () => {
    expect(index).toMatch(/<meta name="viewport" content="[^"]*viewport-fit=cover/);
    expect(index).toMatch(/<meta name="theme-color" content="#[0-9a-f]{6}"/);
    for (const [side, short] of [["top", "pt"], ["right", "pr"], ["bottom", "pb"], ["left", "pl"]])
      expect(shell).toContain(`${short}-[env(safe-area-inset-${side})]`);
  });

  test("it does not bounce when there is nothing to scroll", () => {
    expect(index).toMatch(/<html [^>]*style="overscroll-behavior: none"/);
  });

  test("its tab shows the factory's mark: the plane taking off in our blue (#161, its path: `kit/icons/brand.test.ts`)", () => {
    expect(index).toMatch(/<link\s+rel="icon"\s+type="image\/svg\+xml"\s+href="data:image\/svg\+xml,[^"]*viewBox='0 -960 960 960'[^"]*M822-501[^"]*%233b62ce/);
  });
});

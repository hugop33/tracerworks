/**
 * The addresses of before lead to their screen (spec tracerworks-dev#130,
 * ticket #132's switch): the page's `tabOf` and `settingsAddress` rules,
 * found again.
 */
import { describe, expect, test } from "vitest";

import { oldAddress } from "./address";

describe("an address of the page of before", () => {
  test("each tab of before opens its screen, its French name of before too", () => {
    expect(["#factory", "#usine", "#measures", "#mesures", "#github"].map(oldAddress)).toEqual([
      "#/factory",
      "#/factory",
      "#/measures",
      "#/measures",
      "#/github",
    ]);
  });

  test("Trends and Quality became Measures (#1821), English or French, whatever the case", () => {
    expect(["#trends", "#tendances", "#quality", "#qualite", "#Measures"].map(oldAddress)).toEqual(Array(5).fill("#/measures"));
  });

  test("the Settings of before lead to the same page (#123)", () => {
    expect(oldAddress("#settings")).toBe("#/settings");
    expect(oldAddress("#settings/my-shop")).toBe("#/settings/my-shop");
  });

  test("an unknown tab opened Factory, as it still does; the app's own address and none are left alone", () => {
    expect(oldAddress("#nowhere")).toBe("#/factory");
    expect(oldAddress("#settings/../x")).toBe("#/factory");
    expect(oldAddress("#/measures")).toBeNull();
    expect(oldAddress("")).toBeNull();
    expect(oldAddress("#")).toBeNull();
  });
});

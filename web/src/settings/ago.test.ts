import { describe, expect, it } from "vitest";

import { ago } from "./ago";

describe("how long ago", () => {
  it.each([
    [0, "0 min ago"],
    [59 * 60, "59 min ago"],
    [3 * 3600, "3 h ago"],
    [23 * 3600, "23 h ago"],
    [3 * 86400, "3 d ago"],
    [-120, "0 min ago"],
  ])("%s seconds before now: %s", (before, said) => expect(ago(1_000_000 - before, 1_000_000)).toBe(said));
});

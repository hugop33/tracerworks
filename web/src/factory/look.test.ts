/**
 * THE BOARD'S STATES IN THE OLD PAGE'S COLOURS (spec tracerworks-dev#147,
 * ticket #148): a card's border by its state, a CI job's dot by its state,
 * a runner's light, the dot by « factory ».
 */
import { describe, expect, test } from "vitest";

import { bannerOf, ciMarks, toneOf } from "./kanban";
import { cardEdge, DOT_LOOK, factoryDot, FACTORY_DOT_LOOK, runLook, runnerLight } from "./look";
import { calmControl, chantier, project } from "./testing";

describe("a card's one thin border says its state, only when it has one", () => {
  test("at work dark green, waiting for you violet, blocked red, else transparent until hovered", () => {
    expect(cardEdge("work")).toBe("border-term-green2");
    expect(cardEdge("you")).toBe("border-term-violet");
    expect(cardEdge("bad")).toBe("border-term-red");
    expect(cardEdge("")).toBe("border-transparent hover:border-term-idle");
  });

  test("in test in the merge queue, our blue — unless a state the operator must see", () => {
    expect(cardEdge("", true)).toBe("border-[#3b62ce]");
    expect(cardEdge("you", true)).toBe("border-term-violet");
    expect(cardEdge("bad", true)).toBe("border-term-red");
  });

  test("from a worker: asking is violet, a dead one red, an active one in development dark green", () => {
    expect(cardEdge(toneOf(chantier(1, { state: "asking" })))).toBe("border-term-violet");
    expect(cardEdge(toneOf(chantier(2, { state: "dead" })))).toBe("border-term-red");
    expect(cardEdge(toneOf(chantier(3)))).toBe("border-term-green2");
  });

  test("never the thick left edge of before", () => {
    for (const tone of ["work", "you", "bad", ""] as const) expect(cardEdge(tone)).not.toMatch(/border-l/);
  });
});

describe("a CI job's dot (the old page's `.dots i`)", () => {
  test("running yellow, passed dark green, failed red, waiting or cancelled grey", () => {
    const marks = ciMarks([
      { name: "a", state: "running" },
      { name: "b", state: "success" },
      { name: "c", state: "failure" },
      { name: "d", state: "waiting" },
    ]);
    expect(marks?.dots.map((d) => DOT_LOOK[d])).toEqual(["bg-term-yellow", "bg-term-green2", "bg-term-red", "bg-term-idle"]);
  });

  test("nothing running is blue any more", () => {
    expect(Object.values(DOT_LOOK).join(" ")).not.toMatch(/3b62ce|blue/);
  });
});

describe("the machine line: what runs is yellow", () => {
  test("a busy runner yellow, a free one grey, an offline one red", () => {
    expect(runnerLight(true, true)).toBe("bg-term-yellow");
    expect(runnerLight(true, false)).toBe("bg-term-grey");
    expect(runnerLight(false, true)).toBe("bg-term-red");
  });

  test("a finished run: success dark green, failure red, else grey", () => {
    expect([runLook("success"), runLook("failure"), runLook("cancelled"), runLook(null)]).toEqual(["bg-term-green2", "bg-term-red", "bg-term-grey", "bg-term-grey"]);
  });
});

describe("the dot by « factory » (no « Nothing for you to do » block)", () => {
  test("calm and green when nothing needs the operator", () => {
    const calm = bannerOf([project({ workers: [chantier(1)], control: calmControl() })]);
    expect(factoryDot(calm)).toBe("calm");
    expect(FACTORY_DOT_LOOK.calm).toBe("bg-term-green");
  });

  test("needs and red when a chantier waits for the operator", () => {
    const needs = bannerOf([project({ workers: [chantier(1, { state: "asking", asking: "Bash: rm x" })], control: calmControl() })]);
    expect(factoryDot(needs)).toBe("needs");
    expect(FACTORY_DOT_LOOK.needs).toBe("bg-term-red");
  });
});

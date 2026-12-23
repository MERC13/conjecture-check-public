import { describe, expect, it } from "vitest";
import data from "../public/pilot/claims.json";
import { ALTERED_PER_GAME, FIRST_ID, makeDeck, mark, ROUNDS } from "../src/game/deck";
import type { Claim } from "../src/game/types";

const claims = data.claims as unknown as Claim[];
const byId = new Map(claims.map((c) => [c.id, c]));

/** Small seeded generator, so a failure can be repeated. */
function rng(seed: number) {
  return () => {
    seed = (seed * 1664525 + 1013904223) % 4294967296;
    return seed / 4294967296;
  };
}

describe("deck", () => {
  it("deals ten different claims, four of them altered, with the first one pinned", () => {
    for (let s = 1; s <= 300; s++) {
      const d = makeDeck(claims, new Set(), rng(s), FIRST_ID);
      expect(d).toHaveLength(ROUNDS);
      expect(new Set(d).size).toBe(ROUNDS);
      expect(d[0]).toBe(FIRST_ID);
      expect(d.filter((id) => byId.get(id)!.altered)).toHaveLength(ALTERED_PER_GAME);
    }
  });

  it("deals unseen claims first in the next game", () => {
    for (let s = 1; s <= 100; s++) {
      const one = makeDeck(claims, new Set(), rng(s), FIRST_ID);
      const two = makeDeck(claims, new Set(one), rng(s + 999));
      expect(two).toHaveLength(ROUNDS);
      expect(two.filter((id) => one.includes(id))).toHaveLength(0);
    }
  });

  it("still deals a full game when everything has been seen", () => {
    const d = makeDeck(claims, new Set(claims.map((c) => c.id)), rng(7));
    expect(new Set(d).size).toBe(ROUNDS);
  });

  it("does not put altered claims in a fixed place", () => {
    const at = new Set<number>();
    for (let s = 1; s <= 100; s++) makeDeck(claims, new Set(), rng(s), FIRST_ID).forEach((id, i) => byId.get(id)!.altered && at.add(i));
    expect(at.size).toBe(ROUNDS - 1);
  });
});

describe("marking", () => {
  it("compares the guess with the truth and copies the agents' result", () => {
    const altered = claims.find((c) => c.altered)!;
    const missed = claims.find((c) => !c.altered && !c.agentsRight)!;
    expect(mark(altered, true).right).toBe(true);
    expect(mark(altered, false).right).toBe(false);
    expect(mark(missed, false)).toMatchObject({ right: true, agentsRight: false });
  });
});

describe("site data", () => {
  it("has the scored counts", () => {
    expect(claims.filter((c) => !c.altered)).toHaveLength(15);
    expect(claims.filter((c) => !c.altered && c.agentsRight)).toHaveLength(14);
    expect(claims.filter((c) => c.altered)).toHaveLength(10);
    expect(claims.filter((c) => c.altered && c.agentsRight)).toHaveLength(10);
  });

  it("gives every claim a plain line, a source with a link, and evidence files", () => {
    for (const c of claims) {
      expect(c.plain.length).toBeLessThan(190);
      expect(c.source.t).toBeTruthy();
      expect(c.source.u).toMatch(/^https:\/\//);
      expect(c.files.length).toBeGreaterThan(1);
      expect(Boolean(c.change)).toBe(c.altered);
    }
  });
});

import { describe, expect, it } from "vitest";
import data from "../public/pilot/claims.json";
import { about, amount, between, missChance, wells } from "../src/odds/odds";

const s = data.stats;

describe("the chance that nothing found is a miss", () => {
  it("equals a direct count over many claims", () => {
    for (const published of [0.01, 0.1, 0.5, 0.8, 0.99])
      for (const found of [0, 0.3, 0.702, 14 / 15, 1]) {
        const all = 1_000_000;
        const missed = all * published - all * published * found;
        const empty = missed + all * (1 - published);
        expect(missChance(published, found)).toBeCloseTo(missed / empty, 9);
      }
  });

  it("is certain at the ends", () => {
    expect(missChance(0.5, 1)).toBe(0);
    expect(missChance(1, 0.5)).toBe(1);
    expect(missChance(1, 1)).toBe(0);
    expect(missChance(0.3, 0)).toBeCloseTo(0.3, 12);
  });

  it("falls as the search gets better and grows with the share published", () => {
    for (let i = 1; i < 99; i++) {
      expect(missChance(0.5, (i + 1) / 100)).toBeLessThan(missChance(0.5, i / 100));
      expect(missChance((i + 1) / 100, 0.9)).toBeGreaterThan(missChance(i / 100, 0.9));
    }
  });

  it("gives the figures the page opens with: about 6, between 1 and 23", () => {
    const e = 100 * missChance(0.5, s.publishedFound / s.published);
    expect(about(e)).toBe("about 6");
    expect(between(100 * missChance(0.5, s.foundHigh), 100 * missChance(0.5, s.foundLow))).toBe("between 1 and 23");
  });
});

describe("wells and words", () => {
  it("never colours more wells than there are, at any setting", () => {
    for (let p = 1; p <= 99; p++)
      for (let f = 0; f <= 100; f += 5) {
        const w = wells(100, missChance(p / 100, f / 100), missChance(p / 100, s.foundLow));
        expect(w.missed).toBeGreaterThanOrEqual(0);
        expect(w.maybe).toBeGreaterThanOrEqual(0);
        expect(w.missed + w.maybe).toBeLessThanOrEqual(100);
      }
  });

  it("shows no range for a rate the visitor picked", () => {
    expect(wells(100, 0.2, null)).toEqual({ missed: 20, maybe: 0 });
  });

  it("says small counts in words", () => {
    expect(about(0)).toBe("none");
    expect(about(0.2)).toBe("fewer than 1");
    expect(between(1.2, 1.4)).toBe("about 1");
    expect(amount(3.333)).toBe("3.3");
    expect(amount(53.3)).toBe("53");
  });
});

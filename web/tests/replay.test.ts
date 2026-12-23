import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { clock, dwell, moments, tally, wellAt } from "../src/replay/timeline";
import type { ReplayFile } from "../src/replay/types";

const dir = path.join(__dirname, "../public/pilot/replay");
const files = readdirSync(dir).map((f) => JSON.parse(readFileSync(path.join(dir, f), "utf8")) as ReplayFile);
const audits = files.flatMap((f) => [f.A, f.B].map((a, i) => ({ name: `${f.id}-${"AB"[i]}`, a })));

describe.each(audits)("replay $name", ({ a }) => {
  const m = moments(a);
  const end = a.steps.length - 1;

  it("starts empty, ends with every paper placed, and never loses one", () => {
    expect(tally(a, m, -1).empty).toBe(a.papers.length);
    expect(tally(a, m, end).empty).toBe(0);
    let before = a.papers.length;
    for (let i = 0; i <= end; i++) {
      const now = tally(a, m, i).empty;
      expect(now).toBeLessThanOrEqual(before);
      before = now;
    }
  });

  it("ends on the ratings in the receipt", () => {
    a.papers.forEach((p, i) => {
      const w = wellAt(a, m, i, end);
      if (p.rate?.r === "close" || p.rate?.r === "related") expect(w).toBe(p.rate.r);
      else expect(["listed", "opened"]).toContain(w);
    });
    expect(a.papers.filter((p) => p.rate)).toHaveLength(a.opened);
  });

  it("points only at papers that exist, in time order, and lasts under a minute", () => {
    let t = 0;
    for (const s of a.steps) {
      for (const p of [...(s.h ?? []), ...(s.o === undefined ? [] : [s.o])]) expect(a.papers[p]).toBeDefined();
      expect(s.s).toBeGreaterThanOrEqual(t);
      t = s.s;
    }
    expect(a.steps.reduce((n, s) => n + dwell(s), 0)).toBeLessThan(60_000);
  });
});

describe("clock", () => {
  it("formats minutes and seconds", () => {
    expect(clock(0)).toBe("0:00");
    expect(clock(2028)).toBe("33:48");
  });
});

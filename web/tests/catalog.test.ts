import { describe, expect, it } from "vitest";
import raw from "../public/pilot/catalog.json";
import method from "../public/pilot/method.json";
import { find, STATUS, STATUSES, type CatalogFile } from "../src/catalog/catalog";

const file = raw as unknown as CatalogFile;

describe("catalog file", () => {
  it("lists every entry once, in order, with only its number and title", () => {
    expect(file.entries).toHaveLength(270);
    for (let i = 1; i < file.entries.length; i++) expect(file.entries[i]!.n).toBeGreaterThan(file.entries[i - 1]!.n);
    // Nothing here may say which entries the safety screen holds back.
    for (const e of file.entries) expect(Object.keys(e).sort()).toEqual(["n", "t"]);
  });

  it("shows all fifteen audited entries, each with a status the page has words for", () => {
    expect(file.audited).toHaveLength(15);
    for (const a of file.audited) {
      expect(file.entries.some((e) => e.n === a.n)).toBe(true);
      expect(STATUS[a.status]).toBeDefined();
    }
    for (const s of STATUSES) expect(file.audited.filter((a) => a.status === s)).toHaveLength(file.groups[s]);
  });

  it("has papers that agree with the status", () => {
    for (const a of file.audited) {
      const holds = a.papers.filter((p) => p.holds);
      const agents = new Set(holds.flatMap((p) => p.by));
      if (a.status === "none") expect(a.papers).toHaveLength(0);
      if (a.status === "unsupported") {
        expect(a.papers.length).toBeGreaterThan(0);
        expect(holds).toHaveLength(0);
      }
      if (a.status === "split") expect(holds.length).toBeGreaterThan(0);
      if (a.status === "related") expect(agents.size).toBe(2);
    }
  });

  it("gives every paper a title, a link and a quote found in it", () => {
    for (const p of file.audited.flatMap((a) => a.papers)) {
      expect(p.t).not.toBe("");
      expect(p.u).toMatch(/^https:\/\//);
      expect(p.quotes.length).toBeGreaterThan(0);
      if (p.holds) expect(p.quotes.some((q) => q.ok.length > 0)).toBe(true);
    }
  });
});

describe("find an entry", () => {
  it("matches the start of a number", () => {
    expect(find(file.entries, "32").map((e) => e.n)).toEqual(file.entries.map((e) => e.n).filter((n) => String(n).startsWith("32")));
  });
  it("needs every word, in any order and case", () => {
    const e = file.entries[10]!;
    const words = e.t.split(" ").slice(0, 3).reverse().join("  ").toUpperCase();
    expect(find(file.entries, words)).toContain(e);
  });
  it("returns nothing for an empty box", () => {
    expect(find(file.entries, "   ")).toEqual([]);
  });
});

describe("method page figures", () => {
  it("add up", () => {
    expect(method.published + method.altered + method.entries).toBe(method.items);
    expect(method.supported + method.notSupported + method.unsettled).toBe(method.checks);
    expect(Object.values(method.groups).reduce((a, b) => a + b, 0)).toBe(method.entries);
    expect(method.entryRelated + method.entryNone).toBe(method.entries);
    expect(method.audits).toBe(2 * method.items);
  });
});

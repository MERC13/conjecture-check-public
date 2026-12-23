import type { Slot } from "@/game/types";
import type { RatedQuote } from "@/replay/types";

export type Status = "related" | "split" | "unsupported" | "none";
export type CitedPaper = {
  t: string;
  a: string;
  j: string;
  y: number | null;
  u: string;
  /** Still related when only quotes a separate checker confirmed are counted. */
  holds: boolean;
  by: number[];
  slots: Partial<Record<Slot, string>>;
  quotes: RatedQuote[];
};
export type Audited = {
  n: number;
  status: Status;
  third: boolean;
  papers: CitedPaper[];
  searches: number[];
  listed: number[];
  opened: number[];
  seconds: number[];
  files: string[];
};
export type Entry = { n: number; t: string };
export type CatalogFile = { link: string; heldBack: number; groups: Record<Status, number>; entries: Entry[]; audited: Audited[] };

export const STATUSES: Status[] = ["related", "split", "unsupported", "none"];

/** Name for the key, then the headline and the explanation on an entry's card. */
export const STATUS: Record<Status, { name: string; result: string; means: string }> = {
  related: {
    name: "with related papers",
    result: "No match, but related papers",
    means: "Both agents found published work that covers part of the same ground, and a separate checker confirmed the quotes behind it. None of it reports this claim.",
  },
  split: {
    name: "with related papers, but our two checks did not agree",
    result: "No match. Related papers, but our two checks did not agree",
    means: "The agents rated papers as related. After a separate checker went through the quotes, that still held for only one of the two agents.",
  },
  unsupported: {
    name: "with related papers, not supported on re-check",
    result: "No match. Related papers, not supported on re-check",
    means: "Papers were rated as related, but when a separate checker went through the quotes, they did not support that rating.",
  },
  none: {
    name: "with nothing related",
    result: "No match, and nothing related",
    means: "Neither agent found a paper it rated as related to this claim.",
  },
};

/** Entries whose number starts with the text, or whose title has every word of it. */
export function find(entries: readonly Entry[], query: string): Entry[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  if (/^\d+$/.test(q)) return entries.filter((e) => String(e.n).startsWith(q));
  const words = q.split(/\s+/);
  return entries.filter((e) => words.every((w) => e.t.toLowerCase().includes(w)));
}

import type { Audit, Step } from "./types";

export type WellState = "empty" | "listed" | "opened" | "related" | "close";

export type Moments = {
  /** Step at which each paper was first listed or opened. */
  seen: Int32Array;
  /** Step at which it was opened, or -1. */
  opened: Int32Array;
  /** Step at which its rating shows: the first quote check on it, else the end. -1 if never rated above unrelated. */
  rated: Int32Array;
  /** How many searches and link lists named it. */
  times: Int32Array;
};

export function moments(a: Audit): Moments {
  const n = a.papers.length;
  const m: Moments = {
    seen: new Int32Array(n).fill(-1),
    opened: new Int32Array(n).fill(-1),
    rated: new Int32Array(n).fill(-1),
    times: new Int32Array(n),
  };
  const last = a.steps.length - 1;
  a.steps.forEach((s, i) => {
    for (const p of s.h ?? []) {
      if (m.seen[p] === -1) m.seen[p] = i;
      if (s.k === "search" || s.k === "links") m.times[p]!++;
    }
    if (s.o === undefined) return;
    if (m.seen[s.o] === -1) m.seen[s.o] = i;
    if (m.opened[s.o] === -1 && (s.k === "open" || s.k === "ref" || s.k === "read")) m.opened[s.o] = i;
    if (s.k === "quote" && m.rated[s.o] === -1) m.rated[s.o] = i;
  });
  a.papers.forEach((p, i) => {
    const r = p.rate?.r;
    if (r !== "close" && r !== "related") m.rated[i] = -1;
    else if (m.rated[i] === -1) m.rated[i] = last;
    if (p.rate && m.opened[i] === -1) m.opened[i] = m.rated[i] === -1 ? last : m.rated[i]!;
  });
  return m;
}

/** What paper `p` looks like once step `at` has happened. `at` = -1 is before the first step. */
export function wellAt(a: Audit, m: Moments, p: number, at: number): WellState {
  if (m.seen[p]! > at || m.seen[p] === -1) return "empty";
  if (m.rated[p] !== -1 && m.rated[p]! <= at) return a.papers[p]!.rate!.r as "close" | "related";
  if (m.opened[p] !== -1 && m.opened[p]! <= at) return "opened";
  return "listed";
}

export function tally(a: Audit, m: Moments, at: number): Record<WellState, number> {
  const t: Record<WellState, number> = { empty: 0, listed: 0, opened: 0, related: 0, close: 0 };
  for (let p = 0; p < a.papers.length; p++) t[wellAt(a, m, p, at)]++;
  return t;
}

/** Milliseconds a step stays on screen at normal speed. */
export function dwell(s: Step): number {
  if (s.f) return 280;
  if (s.k === "search") return s.h?.length ? 720 : 320;
  if (s.k === "links") return s.h?.length ? 480 : 240;
  if (s.k === "quote") return 420;
  return s.k === "done" ? 0 : 260;
}

export function clock(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

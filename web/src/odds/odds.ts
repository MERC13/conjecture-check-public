/**
 * The chance that "nothing found" is a miss.
 * published: share of claims that had been published. found: how often the search finds the paper when there is one.
 * Assumes the search never reports a match when there is nothing to find.
 */
export function missChance(published: number, found: number): number {
  const missed = published * (1 - found);
  const empty = missed + (1 - published);
  return empty === 0 ? 0 : missed / empty;
}

/** Wells to colour out of `n`: the estimate, and how far the range reaches. */
export function wells(n: number, estimate: number, high: number | null): { missed: number; maybe: number } {
  const missed = Math.round(n * estimate);
  return { missed, maybe: high === null ? 0 : Math.max(0, Math.round(n * high) - missed) };
}

/** "about 6", "fewer than 1", "none": a count a sentence can use. */
export function about(x: number): string {
  if (x === 0) return "none";
  if (x < 0.5) return "fewer than 1";
  return `about ${Math.round(x)}`;
}

/** "between 1 and 23", or one number when both ends round to it. */
export function between(lo: number, hi: number): string {
  const [a, b] = [Math.round(lo), Math.round(hi)];
  return a === b ? `about ${a}` : `between ${a} and ${b}`;
}

/** One decimal below ten, none above. */
export function amount(x: number): string {
  return x < 9.95 ? String(Math.round(x * 10) / 10) : String(Math.round(x));
}

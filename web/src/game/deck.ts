import type { Claim } from "./types";

export const ROUNDS = 10;
export const ALTERED_PER_GAME = 4;

/** The claim in the page's HTML, so there is something to answer before any script runs. */
export const FIRST_ID = "P29";

export function shuffle<T>(list: readonly T[], random: () => number): T[] {
  const out = [...list];
  for (let i = out.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1));
    [out[i], out[j]] = [out[j]!, out[i]!];
  }
  return out;
}

/**
 * Ten claims, four of them altered, unseen claims first. `first` is pinned to round one.
 * When too few unseen claims are left, seen ones fill the gap.
 */
export function makeDeck(claims: readonly Claim[], seen: ReadonlySet<string>, random: () => number, first?: string): string[] {
  const pinned = claims.find((c) => c.id === first);
  const pick = (altered: boolean, n: number) => {
    const pool = claims.filter((c) => c.altered === altered && c.id !== pinned?.id);
    const fresh = shuffle(pool.filter((c) => !seen.has(c.id)), random);
    const old = shuffle(pool.filter((c) => seen.has(c.id)), random);
    return [...fresh, ...old].slice(0, n);
  };
  const altered = ALTERED_PER_GAME - (pinned?.altered ? 1 : 0);
  const published = ROUNDS - ALTERED_PER_GAME - (pinned && !pinned.altered ? 1 : 0);
  const rest = shuffle([...pick(true, altered), ...pick(false, published)], random).map((c) => c.id);
  return pinned ? [pinned.id, ...rest] : rest;
}

export type Answer = { id: string; saidAltered: boolean; right: boolean; agentsRight: boolean };

export function mark(claim: Claim, saidAltered: boolean): Answer {
  return { id: claim.id, saidAltered, right: saidAltered === claim.altered, agentsRight: claim.agentsRight };
}

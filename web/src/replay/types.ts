import type { Rating, Slot } from "@/game/types";

export type StepKind = "search" | "ref" | "open" | "read" | "links" | "quote" | "done";

/** One line of an agent's log. h: papers listed; o: the paper it acted on; f: why it failed. */
export type Step = { s: number; k: StepKind; w?: string; x: string; h?: number[]; o?: number; f?: string; n?: number };

export type RatedQuote = { q: string; ok: Slot[]; no: Slot[] };
export type Rated = { r: Rating; slots: Partial<Record<Slot, string>>; quotes: RatedQuote[] };
export type Paper = { t: string; a: string; j: string; y: number | null; u: string; src?: 1; rate?: Rated };

export type Audit = {
  label: Rating;
  seconds: number;
  searches: number;
  refused: number;
  listed: number;
  opened: number;
  removed: number;
  steps: Step[];
  papers: Paper[];
  files: string[];
};
export type ReplayFile = { id: string; A: Audit; B: Audit };

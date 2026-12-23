export type Slot = "taxon" | "entity" | "phenomenon" | "direction";
export type Rating = "close" | "related" | "unrelated";

export type Quote = { text: string; confirms: Slot[]; file: string };
export type Source = { t: string; a: string; j: string; y: number | null; u: string };

export type Claim = {
  id: string;
  plain: string;
  claim: string;
  altered: boolean;
  change: { what: string; from: string; to: string } | null;
  source: Source;
  quote: Quote | null;
  final: Rating;
  agentsRight: boolean;
  third: boolean;
  searches: [number, number];
  listed: [number, number];
  files: string[];
};

export type Stats = {
  published: number;
  publishedFound: number;
  altered: number;
  alteredCalledClose: number;
  alteredDetailNamed: number;
  /** 95% interval for the share of published claims found. */
  foundLow: number;
  foundHigh: number;
  /** Upper end of the 95% interval for altered claims called a match. */
  alteredHigh: number;
  longestMinutes: number;
  file: string;
};

/** A quote that starts mid-sentence gets a leading ellipsis. The words themselves are never touched. */
export function lead(quote: string): string {
  return /^\p{Ll}/u.test(quote) ? `\u2026 ${quote}` : quote;
}

/** True if two texts have the same letters and digits. */
export function sameText(a: string, b: string): boolean {
  return a.toLowerCase().replace(/\W/g, "") === b.toLowerCase().replace(/\W/g, "");
}

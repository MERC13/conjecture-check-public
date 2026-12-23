import type { Slot } from "@/game/types";
import { RepoFile } from "@/repo";
import { lead } from "@/replay/text";
import type { RatedQuote } from "@/replay/types";

export const SLOT: Record<Slot, string> = {
  taxon: "Organism",
  entity: "What was studied",
  phenomenon: "What happens",
  direction: "Direction or size",
};

const VALUE: Record<string, string> = {
  same: "same",
  opposite: "opposite",
  different: "different",
  narrower: "narrower",
  broader: "broader",
  broader_including: "broader, includes it",
  broader_other: "a relative",
  not_stated: "not stated",
  not_applicable: "not compared",
};

/** How a paper compares with the claim, point by point. */
export function Slots({ slots }: { slots: Partial<Record<Slot, string>> }) {
  return (
    <dl className="slots">
      {(Object.keys(SLOT) as Slot[]).filter((s) => slots[s]).map((s) => (
        <div key={s} data-value={slots[s]}>
          <dt>{SLOT[s]}</dt>
          <dd>{VALUE[slots[s]!] ?? slots[s]}</dd>
        </div>
      ))}
    </dl>
  );
}

/** The first quote in view, the rest one click away. */
export function Quotes({ quotes }: { quotes: RatedQuote[] }) {
  return (
    <>
      {quotes.slice(0, 1).map((q) => <Quoted key={q.q} quote={q} />)}
      {quotes.length > 1 && (
        <details className="more">
          <summary>{quotes.length === 2 ? "One more quote" : `${quotes.length - 1} more quotes`}</summary>
          {quotes.slice(1).map((q) => <Quoted key={q.q} quote={q} />)}
        </details>
      )}
    </>
  );
}

function Quoted({ quote: q }: { quote: RatedQuote }) {
  return (
    <blockquote>
      <p>{lead(q.q)}</p>
      <footer>{support(q.ok, q.no)}</footer>
    </blockquote>
  );
}

function support(ok: Slot[], no: Slot[]): string {
  const names = (s: Slot[]) => s.map((x) => SLOT[x].toLowerCase()).join(", ");
  if (!ok.length && !no.length) return "The quote is in the paper. The checker could not settle what it supports.";
  const yes = ok.length ? `A separate checker agreed it supports: ${names(ok)}.` : "";
  const not = no.length ? `${ok.length ? "Not" : "A separate checker said it does not support"}: ${names(no)}.` : "";
  return [yes, not].filter(Boolean).join(" ");
}

export function Files({ files }: { files: string[] }) {
  return (
    <details className="files">
      <summary>Evidence files</summary>
      <ul>
        {files.map((f) => <li key={f}><RepoFile path={f} /></li>)}
      </ul>
    </details>
  );
}

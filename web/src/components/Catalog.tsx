"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { find, STATUS, STATUSES, type Audited, type CatalogFile, type CitedPaper, type Entry } from "@/catalog/catalog";
import { sameText } from "@/replay/text";
import type { RatedQuote } from "@/replay/types";
import { Files, Quotes, Slots } from "./Quoted";

const MOST = 40;

export function Catalog({ file }: { file: CatalogFile }) {
  const audited = useMemo(() => new Map(file.audited.map((a) => [a.n, a])), [file]);
  const [picked, setPicked] = useState(() => file.audited.find((a) => a.status === "related")!.n);
  const [query, setQuery] = useState("");
  const card = useRef<HTMLElement>(null);
  const plate = useRef<HTMLDivElement>(null);
  const hits = useMemo(() => find(file.entries, query), [file, query]);
  const lit = useMemo(() => (query.trim() ? new Set(hits.map((e) => e.n)) : null), [hits, query]);
  const at = file.entries.findIndex((e) => e.n === picked);
  const entry = file.entries[at]!;

  // A link such as /catalog/#52 opens that entry.
  useEffect(() => {
    const read = () => {
      const n = Number(window.location.hash.slice(1));
      if (file.entries.some((e) => e.n === n)) setPicked(n);
    };
    read();
    window.addEventListener("hashchange", read);
    return () => window.removeEventListener("hashchange", read);
  }, [file]);

  function pick(n: number, show = true) {
    setPicked(n);
    window.history.replaceState(null, "", `#${n}`);
    if (show && card.current) {
      const box = card.current.getBoundingClientRect();
      if (box.top > window.innerHeight - 120 || box.top < 0) card.current.scrollIntoView({ block: "start" });
    }
  }

  function onKey(e: React.KeyboardEvent) {
    if (!plate.current) return;
    const cols = getComputedStyle(plate.current).gridTemplateColumns.split(" ").length;
    const move = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: cols, ArrowUp: -cols }[e.key];
    if (!move) return;
    e.preventDefault();
    const to = file.entries[at + move];
    if (to) pick(to.n, false);
  }

  const row = (e: Entry) => (
    <li key={e.n} data-state={audited.get(e.n)?.status ?? "unsearched"}>
      <button aria-pressed={picked === e.n} onClick={() => pick(e.n)}>
        <i />
        <span className="row-n">{e.n}</span>
        <span>{e.t}</span>
      </button>
    </li>
  );

  return (
    <div className="bench bench-catalog">
      <div className="plate-wrap">
        <div className="plate">
          <div
            ref={plate}
            className="wells wells-catalog"
            role="group"
            tabIndex={0}
            aria-label={`All ${file.entries.length} catalog entries by number. Use the arrow keys to move.`}
            onKeyDown={onKey}
            onClick={(e) => {
              const b = (e.target as HTMLElement).closest<HTMLElement>("[data-n]");
              if (b) pick(Number(b.dataset.n));
            }}
          >
            {file.entries.map((e) => {
              const status = audited.get(e.n)?.status;
              return (
                <button
                  key={e.n}
                  type="button"
                  className="well"
                  data-n={e.n}
                  data-state={status ?? "unsearched"}
                  data-dim={lit && !lit.has(e.n) ? "" : undefined}
                  aria-pressed={picked === e.n}
                  tabIndex={-1}
                  aria-label={`Entry ${e.n}: ${status ? STATUS[status].name : "not searched"}`}
                >
                  <span aria-hidden="true">{e.n}</span>
                </button>
              );
            })}
          </div>
        </div>
        <ul className="key">
          <li data-state="close"><i />0 with a match</li>
          {STATUSES.map((s) => <li key={s} data-state={s}><i />{file.groups[s]} {STATUS[s].name}</li>)}
          <li data-state="unsearched"><i />{file.entries.length - file.audited.length} not searched</li>
        </ul>

        <div className="lookup">
          <label htmlFor="lookup">Find an entry by number or by words in its title</label>
          <input id="lookup" type="search" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
        {lit ? (
          <div className="rows" aria-live="polite">
            <h2>{hits.length === 0 ? "No entry fits. Try fewer words." : hits.length === 1 ? "One entry" : `${hits.length} entries`}</h2>
            <ul>{hits.slice(0, MOST).map(row)}</ul>
            {hits.length > MOST && <p>Showing {MOST} of {hits.length}. Add a word to narrow it down.</p>}
          </div>
        ) : (
          <div className="rows">
            <h2>The {file.audited.length} we searched for</h2>
            <ul>{STATUSES.flatMap((s) => file.audited.filter((a) => a.status === s)).map((a) => row(file.entries.find((e) => e.n === a.n)!))}</ul>
          </div>
        )}
      </div>
      <aside className="detail" ref={card} aria-live="polite">
        <Card key={picked} entry={entry} link={file.link + entry.n} audited={audited.get(entry.n)} />
      </aside>
    </div>
  );
}

function Card({ entry, link, audited: a }: { entry: Entry; link: string; audited: Audited | undefined }) {
  return (
    <>
      <p className="entry-n">Entry {entry.n}</p>
      <p className="paper-title"><a href={link} target="_blank" rel="noreferrer">{entry.t}</a></p>
      {a ? (
        <Result a={a} />
      ) : (
        <p>We have not searched for this one. The link opens it in Anthropic&rsquo;s catalog.</p>
      )}
    </>
  );
}

function Result({ a }: { a: Audited }) {
  const holds = a.papers.filter((p) => p.holds);
  const rest = a.papers.filter((p) => !p.holds);
  return (
    <>
      <p className="result">{STATUS[a.status].result}.</p>
      <p>{STATUS[a.status].means}</p>
      {a.third && <p>The two agents gave different answers, so a third agent settled it.</p>}
      <table className="effort">
        <thead>
          <tr><td /><th scope="col">Agent 1</th><th scope="col">Agent 2</th></tr>
        </thead>
        <tbody>
          <tr><th scope="row">Searches</th><td>{a.searches[0]}</td><td>{a.searches[1]}</td></tr>
          <tr><th scope="row">Papers listed</th><td>{a.listed[0]}</td><td>{a.listed[1]}</td></tr>
          <tr><th scope="row">Papers opened</th><td>{a.opened[0]}</td><td>{a.opened[1]}</td></tr>
        </tbody>
      </table>
      {holds.length > 0 && (
        <div className="cited">
          <h3>{holds.length === 1 ? "The related paper" : `${holds.length} related papers`}</h3>
          {holds.map((p, i) => <Cited key={p.u} paper={p} open={i === 0} />)}
        </div>
      )}
      {rest.length > 0 && (
        <div className="cited">
          <h3>{rest.length === 1 ? "One paper" : `${rest.length} papers`} not supported on re-check</h3>
          {rest.map((p) => <Cited key={p.u} paper={p} open={false} />)}
        </div>
      )}
      <Files files={a.files} />
    </>
  );
}

/** Best-supported quote first; a quote that is only the paper's title goes last. */
const net = (q: RatedQuote) => q.ok.length - q.no.length;

function Cited({ paper: p, open }: { paper: CitedPaper; open: boolean }) {
  return (
    <details open={open}>
      <summary>{p.t}</summary>
      <p className="paper-by">
        {[p.a, p.j, p.y].filter(Boolean).join(", ")}. <a href={p.u} target="_blank" rel="noreferrer">Open the paper</a>
      </p>
      <p className="paper-by">Rated related by {p.by.length === 2 ? "both agents" : `agent ${p.by[0]! + 1}`}. Compared with the entry:</p>
      <Slots slots={p.slots} />
      <Quotes quotes={[...p.quotes].sort((x, y) => Number(sameText(x.q, p.t)) - Number(sameText(y.q, p.t)) || net(y) - net(x))} />
    </details>
  );
}

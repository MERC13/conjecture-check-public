"use client";

import { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Claim } from "@/game/types";
import { clock, dwell, moments, tally, wellAt, type Moments, type WellState } from "@/replay/timeline";
import type { Audit, Paper, ReplayFile, Step } from "@/replay/types";
import { sameText } from "@/replay/text";
import { Files, Quotes, Slots } from "./Quoted";

const STATE: Record<WellState, string> = {
  empty: "not found yet",
  listed: "listed",
  opened: "opened, not relevant",
  related: "related",
  close: "a match",
};

export function Replay({ claim }: { claim: Claim }) {
  const [file, setFile] = useState<ReplayFile | null>(null);
  const [failed, setFailed] = useState(false);
  const [who, setWho] = useState<"A" | "B">("A");

  const load = useCallback(() => {
    setFailed(false);
    fetch(`/pilot/replay/${claim.id}.json`)
      .then((r) => (r.ok ? (r.json() as Promise<ReplayFile>) : Promise.reject(new Error(String(r.status)))))
      .then(setFile)
      .catch(() => setFailed(true));
  }, [claim.id]);
  useEffect(load, [load]);

  return (
    <section className="replay" aria-labelledby="replay">
      <div className="replay-head">
        <h2 id="replay">Watch the agents search</h2>
        <div className="pick" role="group" aria-label="Which agent">
          {(["A", "B"] as const).map((w, i) => (
            <button key={w} aria-pressed={who === w} onClick={() => setWho(w)}>Agent {i + 1}</button>
          ))}
        </div>
      </div>
      {file ? (
        <Player key={who} audit={file[who]} />
      ) : failed ? (
        <p>
          The search log did not load. <button className="link" onClick={load}>Load it again</button>
        </p>
      ) : (
        <p>Loading the search log.</p>
      )}
    </section>
  );
}

function Player({ audit: a }: { audit: Audit }) {
  const m = useMemo(() => moments(a), [a]);
  const end = a.steps.length - 1;
  const [at, setAt] = useState(end);
  const [playing, setPlaying] = useState(false);
  const [fast, setFast] = useState(false);
  const source = a.papers.findIndex((p) => p.src);
  const [picked, setPicked] = useState<number | null>(null);

  useEffect(() => {
    if (!playing) return;
    if (at >= end) {
      setPlaying(false);
      return;
    }
    const wait = at < 0 ? 200 : dwell(a.steps[at]!) / (fast ? 3 : 1);
    const t = setTimeout(() => setAt(at + 1), wait);
    return () => clearTimeout(t);
  }, [playing, at, end, fast, a]);

  const now = at >= 0 ? a.steps[at]! : undefined;
  const count = tally(a, m, at);
  const shown = picked ?? (at === end && source >= 0 ? source : null);

  function toggle() {
    if (playing) return setPlaying(false);
    if (at >= end) setAt(-1);
    setPicked(null);
    setPlaying(true);
  }

  return (
    <div className="player">
      <div className="controls">
        <button className="btn btn-solid" onClick={toggle}>{playing ? "Pause" : at >= end || at < 0 ? "Play the search" : "Resume"}</button>
        <input
          type="range"
          min={-1}
          max={end}
          value={at}
          aria-label="Position in the search"
          aria-valuetext={now ? `${clock(now.s)}, ${caption(now, a).title}` : "Start"}
          onChange={(e) => {
            setPlaying(false);
            setAt(Number(e.target.value));
          }}
        />
        <button className="btn" aria-pressed={fast} onClick={() => setFast(!fast)}>3x speed</button>
      </div>

      <Now step={now} audit={a} at={at} m={m} />

      <div className="bench">
        <div className="plate-wrap">
          <Plate audit={a} m={m} at={at} active={playing ? now : undefined} picked={shown} onPick={setPicked} />
          <ul className="key">
            <li data-state="listed"><i />{count.listed} listed</li>
            <li data-state="opened"><i />{count.opened} opened, not relevant</li>
            <li data-state="related"><i />{count.related} related</li>
            <li data-state="close"><i />{count.close} {count.close === 1 ? "match" : "matches"}</li>
            <li data-state="listed" data-source=""><i />the paper behind the claim</li>
          </ul>
          <Opened audit={a} m={m} at={at} picked={shown} onPick={setPicked} />
          <Files files={a.files} />
        </div>
        <aside className="detail" aria-live="polite">
          {shown !== null ? (
            <PaperCard paper={a.papers[shown]!} audit={a} m={m} n={shown} state={wellAt(a, m, shown, at)} />
          ) : (
            <p className="hint">Each well is one paper the agent saw. Pick any well to read what it is.</p>
          )}
        </aside>
      </div>

    </div>
  );
}

function caption(s: Step, a: Audit): { title: string; note: string } {
  const paper = s.o !== undefined ? a.papers[s.o]?.t : "";
  if (s.f) return { title: s.k === "search" ? `${s.w} refused the search` : `${s.w || "The paper"} did not answer`, note: s.f === "rate limited" ? "Too many requests. The agent moved on." : "" };
  switch (s.k) {
    case "search":
      return { title: `Searched ${s.w}`, note: s.x };
    case "ref":
      return { title: "Opened a paper from the claim's reference list", note: paper || "" };
    case "open":
      return { title: "Opened a paper", note: paper || "" };
    case "read":
      return { title: "Read the full text", note: paper || "" };
    case "links":
      return { title: s.x === "papers it cites" ? "Looked up the papers it cites" : "Looked up the papers that cite it", note: paper || "" };
    case "quote":
      return { title: "Checked a quote against the paper", note: paper || "" };
    case "done":
      return { title: "Filed the answer", note: a.label === "close" ? "It found a match." : a.label === "related" ? "It found related papers, but no match." : "It found nothing related." };
  }
}

function Now({ step, audit, at, m }: { step: Step | undefined; audit: Audit; at: number; m: Moments }) {
  if (!step)
    return (
      <div className="now">
        <p className="now-title">Ready</p>
        <p className="now-note">
          {audit.searches} searches, {audit.listed} papers and {clock(audit.seconds)} of real time, shortened to under a minute.
        </p>
      </div>
    );
  const c = caption(step, audit);
  const fresh = (step.h ?? []).filter((p) => m.seen[p] === at).length;
  return (
    <div className="now">
      <p className="now-title">
        {c.title}
        {step.h?.length && (step.k === "search" || step.k === "links") ? `: ${step.h.length} papers, ${fresh} new` : step.k === "search" && !step.f ? ": no papers" : ""}
      </p>
      <p className={step.o !== undefined && !step.f ? "now-note theirs" : "now-note"}>{c.note}</p>
      <p className="now-clock">{clock(step.s)} of {clock(audit.seconds)}</p>
    </div>
  );
}

const Well = memo(function Well({ i, state, hot, src, on, delay, title }: { i: number; state: WellState; hot: boolean; src: boolean; on: boolean; delay: number; title: string }) {
  return (
    <button
      type="button"
      className="well"
      data-i={i}
      data-state={state}
      data-hot={hot ? "" : undefined}
      data-source={src ? "" : undefined}
      aria-pressed={on}
      disabled={state === "empty"}
      tabIndex={-1}
      aria-label={state === "empty" ? "Empty well" : `${title || "Untitled paper"}, ${STATE[state]}`}
      style={delay ? { transitionDelay: `${delay}ms` } : undefined}
    />
  );
});

function Plate({ audit: a, m, at, active, picked, onPick }: { audit: Audit; m: Moments; at: number; active: Step | undefined; picked: number | null; onPick: (n: number) => void }) {
  const box = useRef<HTMLDivElement>(null);
  const hot = useMemo(() => new Map((active?.h ?? []).map((p, i) => [p, Math.min(i * 14, 420)])), [active]);

  function onKey(e: React.KeyboardEvent) {
    const wells = box.current;
    if (!wells) return;
    const cols = getComputedStyle(wells).gridTemplateColumns.split(" ").length;
    const move = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: cols, ArrowUp: -cols }[e.key];
    if (!move) return;
    e.preventDefault();
    const to = (picked ?? 0) + move;
    if (to >= 0 && to < a.papers.length && wellAt(a, m, to, at) !== "empty") onPick(to);
  }

  return (
    <div className="plate">
      <div
        ref={box}
        className="wells"
        role="group"
        tabIndex={0}
        aria-label="Papers the agent saw, in the order it saw them. Use the arrow keys to move."
        onKeyDown={onKey}
        onClick={(e) => {
          const b = (e.target as HTMLElement).closest<HTMLElement>("[data-i]");
          if (b) onPick(Number(b.dataset.i));
        }}
      >
        {a.papers.map((p, i) => (
          <Well
            key={i}
            i={i}
            state={wellAt(a, m, i, at)}
            hot={hot.has(i)}
            delay={m.seen[i] === at ? (hot.get(i) ?? 0) : 0}
            src={p.src === 1 && m.seen[i]! <= at}
            on={picked === i}
            title={p.t}
          />
        ))}
      </div>
    </div>
  );
}

function PaperCard({ paper: p, audit: a, m, n, state }: { paper: Paper; audit: Audit; m: Moments; n: number; state: WellState }) {
  const first = a.steps[m.seen[n]!]!;
  const rated = state === "close" || state === "related" ? p.rate : undefined;
  const quotes = (rated?.quotes ?? []).filter((q) => !sameText(q.q, p.t)).sort((x, y) => y.ok.length - y.no.length - (x.ok.length - x.no.length));
  const how = first.k === "search" ? `${first.w === "OpenAlex" ? "an" : "a"} ${first.w} search` : first.k === "links" ? "following citations" : first.k === "ref" ? "the claim's reference list" : "the agent opening it directly";
  return (
    <>
      <p className="paper-title">{p.u ? <a href={p.u} target="_blank" rel="noreferrer">{p.t || p.u}</a> : p.t}</p>
      <p className="paper-by">{[p.a, p.j, p.y].filter(Boolean).join(", ")}</p>
      <p>
        First seen at {clock(first.s)}, through {how}.{m.times[n]! > 1 ? ` It came up ${m.times[n]} times.` : ""}
        {p.src ? " This is the paper behind the claim." : ""}
      </p>
      {rated && (
        <>
          <p>The agent rated it {rated.r === "close" ? "a match" : "related, not a match"}.</p>
          <Slots slots={rated.slots} />
          <Quotes quotes={quotes} />
        </>
      )}
      {state === "opened" && <p>The agent opened it and rated it not relevant.</p>}
      {state === "listed" && <p>The agent did not open it.</p>}
    </>
  );
}

function Opened({ audit: a, m, at, picked, onPick }: { audit: Audit; m: Moments; at: number; picked: number | null; onPick: (n: number) => void }) {
  const order: WellState[] = ["close", "related", "opened"];
  const rows = a.papers
    .map((p, i) => ({ p, i, state: wellAt(a, m, i, at) }))
    .filter((r) => order.includes(r.state))
    .sort((x, y) => order.indexOf(x.state) - order.indexOf(y.state) || m.opened[x.i]! - m.opened[y.i]!);
  if (!rows.length) return null;
  return (
    <details className="opened">
      <summary>{rows.length === 1 ? "The paper" : `All ${rows.length} papers`} the agent opened</summary>
      <ul>
        {rows.map(({ p, i, state }) => (
          <li key={i} data-state={state}>
            <button aria-pressed={picked === i} onClick={() => onPick(i)}><i />{p.t || p.u}</button>
          </li>
        ))}
      </ul>
    </details>
  );
}

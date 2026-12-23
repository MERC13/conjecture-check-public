"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { FIRST_ID, makeDeck, mark, ROUNDS, type Answer } from "@/game/deck";
import type { Claim } from "@/game/types";
import { lead } from "@/replay/text";
import { Replay } from "./Replay";
import { Top } from "./Top";

const SEEN_KEY = "conjecture-check:seen";

function readSeen(): string[] {
  try {
    const v: unknown = JSON.parse(localStorage.getItem(SEEN_KEY) ?? "[]");
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
  } catch {
    return [];
  }
}

function writeSeen(ids: string[]) {
  try {
    localStorage.setItem(SEEN_KEY, JSON.stringify([...new Set(ids)]));
  } catch {
    /* private window: the game still works, it just may repeat claims */
  }
}

type Saved = { deck: string[]; answers: Answer[]; round: number; ended: boolean };
/** Kept while the visitor looks at another page and comes back. A reload starts over. */
let saved: Saved | null = null;

export function Game({ claims, longestMinutes, children }: { claims: Claim[]; longestMinutes: number; children: React.ReactNode }) {
  const byId = useMemo(() => new Map(claims.map((c) => [c.id, c])), [claims]);
  const [deck, setDeck] = useState<string[]>(() => saved?.deck ?? [FIRST_ID]);
  const [answers, setAnswers] = useState<Answer[]>(() => saved?.answers ?? []);
  const [round, setRound] = useState(() => saved?.round ?? 0);
  const [ended, setEnded] = useState(() => saved?.ended ?? false);
  const verdict = useRef<HTMLHeadingElement>(null);
  const top = useRef<HTMLElement>(null);

  const claim = byId.get(deck[round]!)!;
  const answer = answers[round];
  const tone = ended ? "pink" : answer && !claim.altered ? "yellow" : "pink";

  useEffect(() => {
    document.documentElement.dataset.tone = tone;
    return () => {
      delete document.documentElement.dataset.tone;
    };
  }, [tone]);

  useEffect(() => {
    saved = { deck, answers, round, ended };
  }, [deck, answers, round, ended]);

  useEffect(() => {
    if (answer) verdict.current?.focus({ preventScroll: true });
  }, [answer]);

  function say(saidAltered: boolean) {
    if (deck.length < ROUNDS) setDeck(makeDeck(claims, new Set(readSeen()), Math.random, FIRST_ID));
    setAnswers([...answers, mark(claim, saidAltered)]);
    writeSeen([...readSeen(), claim.id]);
  }

  function toTop() {
    top.current?.scrollIntoView({ block: "start" });
    top.current?.focus({ preventScroll: true });
  }

  function next() {
    if (round + 1 === ROUNDS) setEnded(true);
    else setRound(round + 1);
    toTop();
  }

  function again() {
    setDeck(makeDeck(claims, new Set(readSeen()), Math.random));
    setAnswers([]);
    setRound(0);
    setEnded(false);
    toTop();
  }

  return (
    <div className="page">
      <Top>
        <Scores answers={answers} />
      </Top>

      <main ref={top} tabIndex={-1}>
        {ended ? (
          <End answers={answers} byId={byId} longestMinutes={longestMinutes} onAgain={again} />
        ) : (
          <>
            <section className="round" aria-label={`Claim ${round + 1} of ${ROUNDS}`}>
              <h1>{answer ? <span className="count">Claim {round + 1} of {ROUNDS}</span> : "Has this been published?"}</h1>
              <p className={answer ? "claim claim-answered" : "claim"}>{claim.plain}</p>
              {!answer && (
                <>
                  <p className="ask">
                    Either this restates a real paper, or we took a real paper and changed one detail. Claim {round + 1} of {ROUNDS}.
                  </p>
                  <div className="answers">
                    <button className="btn btn-big" onClick={() => say(false)}>It was published</button>
                    <button className="btn btn-big" onClick={() => say(true)}>A detail was changed</button>
                  </div>
                </>
              )}
              <details className="full" key={claim.id}>
                <summary>Read the claim as the agents got it</summary>
                <p>{claim.claim}</p>
              </details>
            </section>

            {answer && (
              <>
                <Reveal claim={claim} answer={answer} headingRef={verdict}>
                  <button className="btn btn-big btn-solid" onClick={next}>
                    {round + 1 === ROUNDS ? "See your score" : "Next claim"}
                  </button>
                </Reveal>
                <Replay key={claim.id} claim={claim} />
              </>
            )}
          </>
        )}
      </main>
      {children}
    </div>
  );
}

function Scores({ answers }: { answers: Answer[] }) {
  const row = (name: string, pick: (a: Answer) => boolean) => {
    const n = answers.filter(pick).length;
    return (
      <div className="score-row">
        <span className="score-name">{name}</span>
        <span className="strip" role="img" aria-label={`${name}: ${n} right of ${answers.length}`}>
          {Array.from({ length: ROUNDS }, (_, i) => {
            const a = answers[i];
            return <i key={i} data-mark={a ? (pick(a) ? "right" : "miss") : "todo"} />;
          })}
        </span>
        <span className="score-n" aria-hidden="true">{n}</span>
      </div>
    );
  };
  return (
    <div className="scores">
      {row("You", (a) => a.right)}
      {row("Agents", (a) => a.agentsRight)}
    </div>
  );
}

const ALTERED_DETAIL: Record<string, string> = {
  "the organism": "the organism as different",
  "the direction": "the direction as opposite",
};

function agentsLine(c: Claim): string {
  if (c.altered) return `Both agents found the paper we altered and marked ${ALTERED_DETAIL[c.change!.what]}. They did not call it a match.`;
  if (c.agentsRight) return "Both agents found this paper and called it a match.";
  return "Both agents found this paper and called it a match. But a checker doubted some of their quotes, and the third agent who stepped in rested the final answer on a different paper. We count that as a miss.";
}

function Reveal({
  claim: c,
  answer,
  headingRef,
  children,
}: {
  claim: Claim;
  answer: Answer;
  headingRef: React.RefObject<HTMLHeadingElement | null>;
  children: React.ReactNode;
}) {
  return (
    <section className="reveal" aria-live="polite">
      <div className="verdict">
        <h2 ref={headingRef} tabIndex={-1}>{c.altered ? "We changed a detail." : "It was published."}</h2>
        <p>{answer.right ? "You got it." : answer.saidAltered ? "You said a detail was changed." : "You said it was published."}</p>
        <p>{agentsLine(c)}</p>
        {children}
      </div>
      <div className="paper">
        {c.change && (
          <dl className="change">
            <dt>The paper says</dt>
            <dd>{c.change.from}</dd>
            <dt>We wrote</dt>
            <dd>{c.change.to}</dd>
          </dl>
        )}
        <p className="paper-title"><a href={c.source.u} target="_blank" rel="noreferrer">{c.source.t}</a></p>
        <p className="paper-by">{[c.source.a, c.source.j, c.source.y].filter(Boolean).join(", ")}</p>
        {c.quote && (
          <blockquote>
            <p>{lead(c.quote.text)}</p>
          </blockquote>
        )}
      </div>
    </section>
  );
}

function End({ answers, byId, longestMinutes, onAgain }: { answers: Answer[]; byId: Map<string, Claim>; longestMinutes: number; onAgain: () => void }) {
  const you = answers.filter((a) => a.right).length;
  const agents = answers.filter((a) => a.agentsRight).length;
  return (
    <section className="end">
      <h1>You got {you}. The agents got {agents}.</h1>
      <p className="ask">
        {you > agents
          ? "You beat them, without reading a single paper."
          : you === agents
            ? "A tie, and you did it without reading a single paper."
            : `They took up to ${longestMinutes} minutes per claim. You had a few seconds.`}
      </p>
      <button className="btn btn-big btn-solid" onClick={onAgain}>Play ten more</button>
      <ol className="recap">
        {answers.map((a) => {
          const c = byId.get(a.id)!;
          return (
            <li key={a.id}>
              <span className="recap-mark">{a.right ? "Right" : "Missed"}</span>
              <span>
                {c.plain}{" "}
                <a href={c.source.u} target="_blank" rel="noreferrer">{c.altered ? "The paper we altered" : "The paper"}</a>
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}

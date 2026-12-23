"use client";

import { useState } from "react";
import { about, amount, between, missChance, wells } from "@/odds/odds";

const N = 100;
const pct = (x: number) => `${Math.round(x * 100)}%`;
const capital = (s: string) => s[0]!.toUpperCase() + s.slice(1);

type Props = { foundN: number; foundOf: number; low: number; high: number; altered: number; alteredHigh: number; entries: number };

export function Odds({ foundN, foundOf, low, high, altered, alteredHigh, entries }: Props) {
  const measured = foundN / foundOf;
  const [published, setPublished] = useState(0.5);
  const [own, setOwn] = useState<number | null>(null);
  const found = own ?? measured;

  const miss = missChance(published, found);
  // The range belongs to the rate we measured. A rate the visitor picks has none.
  const range = own === null ? { lo: missChance(published, high), hi: missChance(published, low) } : null;
  const w = wells(N, miss, range?.hi ?? null);
  const headline = miss === 0 ? "None of them would be misses." : `${capital(about(N * miss))} of every ${N} would be ${N * miss < 1.5 ? "a miss" : "misses"}.`;
  const reach = range ? `With only ${foundOf} test claims behind it, the real number could be ${between(N * range.lo, N * range.hi)}.` : "This uses the find rate you picked, so it has no range.";
  const missed = N * published * (1 - found);
  const nothing = N * (1 - published);

  return (
    <>
      <section className="odds" aria-labelledby="odds">
        <h1 id="odds" className="lead-in">Picture {N} claims where our search found nothing. How many had been published after all?</h1>
        <div aria-live="polite">
          <p className="big">{headline}</p>
          <p className="ask">{reach}</p>
        </div>

        <div className="plate">
          <div className="wells wells-100" role="img" aria-label={`${headline} ${reach}`}>
            {Array.from({ length: N }, (_, i) => (
              <span key={i} className="well" data-state={i < w.missed ? "close" : i < w.missed + w.maybe ? "maybe" : "listed"} />
            ))}
          </div>
        </div>
        <ul className="key">
          <li data-state="close"><i />{w.missed} published, and the search missed it</li>
          {range && <li data-state="maybe"><i />{w.maybe} more if the search is at the weak end of our range</li>}
          <li data-state="listed"><i />nothing there to find</li>
        </ul>

        <div className="dials">
          <div className="dial">
            <label htmlFor="published">Claims that had been published</label>
            <output htmlFor="published">{pct(published)}</output>
            <input id="published" type="range" min={1} max={99} value={Math.round(published * 100)} aria-valuetext={pct(published)} onChange={(e) => setPublished(Number(e.target.value) / 100)} />
            <p>Nobody has measured this for the catalog. Half is only a starting point, so set your own guess.</p>
          </div>
          <div className="dial">
            <label htmlFor="found">Published claims the search finds</label>
            <output htmlFor="found">{pct(found)}</output>
            <input id="found" type="range" min={0} max={100} value={Math.round(found * 100)} aria-valuetext={pct(found)} onChange={(e) => setOwn(Number(e.target.value) / 100)} />
            <span className="fits" aria-hidden="true" style={{ "--from": low, "--to": high } as React.CSSProperties} />
            <p>
              We measured {foundN} of {foundOf}. The bar marks the rates that fit that result, {pct(low)} to {pct(high)}.{" "}
              {own !== null && <button className="link" onClick={() => setOwn(null)}>Use our measured rate</button>}
            </p>
          </div>
        </div>
      </section>

      <section className="about" aria-labelledby="means">
        <h2 id="means">What this means for the catalog</h2>
        <div className="about-text">
          <p>
            We searched for {entries} catalog entries and found no match for any of them. At these settings, {about(entries * miss)} of
            the {entries} would be a miss{range ? `, and the range runs ${between(entries * range.lo, entries * range.hi).replace("between", "from").replace(" and ", " to ")}` : ""}.
          </p>
          <p>
            The arithmetic: of {N} claims, {amount(N * published)} had been published. The search finds {pct(found)} of those,
            so {amount(missed)} come up empty. The other {amount(nothing)} come up empty too, because there is nothing to find.
            That makes {amount(missed + nothing)} empty answers, and {amount(missed)} of them are misses.
          </p>
          <p>
            Our test claims came from paper abstracts, which makes them easier to search for than the catalog&rsquo;s own. The real find
            rate there is probably lower. Drag the second slider down to see how fast the misses grow.
          </p>
          <p>
            This assumes the search never reports a match when nothing is there. It reported none for our {altered} altered claims, but
            a rate as high as {pct(alteredHigh)} would also fit that result. The misses would then be a somewhat larger share.
          </p>
        </div>
      </section>
    </>
  );
}

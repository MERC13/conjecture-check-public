import type { Metadata } from "next";
import Link from "next/link";
import m from "../../../public/pilot/method.json";
import { RepoFile } from "@/repo";
import { Top } from "@/components/Top";

export const metadata: Metadata = {
  title: "How it works: Conjecture Check",
  description: "A blinded test of AI literature search: planted claims, two agents per claim, and a check on every quote.",
};

const n = (x: number) => x.toLocaleString("en-US");
const swapped = m.swapped.screen + m.swapped.not_buildable;

const STEPS = [
  {
    name: "Mix the claims",
    text: `${m.items} claims go in, in random order: ${m.published} restate a paper, ${m.altered} restate a paper with one detail changed, and ${m.entries} are catalog entries. The agents are not told which is which.`,
  },
  {
    name: "Two agents search",
    text: `Each works alone, through four literature databases, reference lists and citations. A typical run made ${m.searches} searches, listed ${m.listed} papers and opened ${m.opened}.`,
  },
  {
    name: "A script checks the quotes",
    text: `Every rating needs quotes, and a script looks for each one in the paper. It found ${m.quotesFound} of ${m.quotes}.`,
  },
  {
    name: "A checker reads them",
    text: `A separate agent, not shown the rating, says whether each quote supports its point. It agreed on ${n(m.supported)} of ${n(m.checks)} points, disagreed on ${m.notSupported} and could not settle ${m.unsettled}.`,
  },
  {
    name: "One answer comes out",
    text: `When the two agents differ, or their quotes for a match fall short, a third agent settles it. That happened for ${m.third} of the ${m.items}. Then we open the answer key and score.`,
  },
];

/** Two lanes that split after the first step and join at the last. Columns are fifths, like the text below. */
function Flow() {
  const x = (i: number) => `${i * 20}%`;
  const [top, mid, low] = [26, 60, 94];
  return (
    <svg className="flow" aria-hidden="true" height="120" width="100%">
      <g stroke="currentColor" strokeWidth="2">
        {[top, low].map((y) => (
          <g key={y}>
            <line x1={x(0)} y1={mid} x2={x(1)} y2={y} />
            <line x1={x(1)} y1={y} x2={x(3)} y2={y} />
            <line x1={x(3)} y1={y} x2={x(4)} y2={mid} />
          </g>
        ))}
      </g>
      <g className="flow-wells">
        <circle cx={x(0)} cy={mid} r="17" data-state="listed" />
        {[1, 2, 3].flatMap((i) => [top, low].map((y) => <circle key={`${i}-${y}`} cx={x(i)} cy={y} r="11" data-state={i === 1 ? "opened" : "related"} />))}
        <circle cx={x(4)} cy={mid} r="17" data-state="close" />
      </g>
    </svg>
  );
}

function Rack({ name, wells, children }: { name: string; wells: [state: string, count: number][]; children: React.ReactNode }) {
  return (
    <div className="rack">
      <h3>{name}</h3>
      <div className="plate" aria-hidden="true">
        <div className="wells wells-rack">
          {wells.flatMap(([state, count]) => Array.from({ length: count }, (_, i) => <span key={state + i} className="well" data-state={state} />))}
        </div>
      </div>
      <p>{children}</p>
    </div>
  );
}

export default function Page() {
  const missed = m.published - m.publishedFound;
  return (
    <div className="page">
      <Top />
      <main>
        <section className="intro">
          <h1 className="big">We tested the search on claims we had the answers to.</h1>
          <p className="ask">
            Nobody can say for sure whether a catalog entry has been published before. So we wrote
            claims from papers we had in hand, and mixed them with catalog entries so the agents would treat them all alike.
          </p>
        </section>

        <section className="part" aria-labelledby="steps">
          <h2 id="steps">What happens to a claim</h2>
          <div className="flow-wrap"><Flow /></div>
          <ol className="steps">
            {STEPS.map((s) => (
              <li key={s.name}>
                <h3>{s.name}</h3>
                <p>{s.text}</p>
              </li>
            ))}
          </ol>
        </section>

        <section className="part" aria-labelledby="results">
          <h2 id="results">What came out</h2>
          <div className="racks">
            <Rack name="Restates a paper" wells={[["close", m.publishedFound], ["maybe", missed]]}>
              The agents called all {m.published} a match, {m.publishedFound} of them on the right paper. The last rested on a different paper, so
              we count it as a miss.
            </Rack>
            <Rack name="One detail changed" wells={[["related", m.altered]]}>
              None of the {m.altered} was called a match. All were rated related, which is the right answer for a near miss.
            </Rack>
            <Rack name="Catalog entries" wells={[["related", m.groups.related], ["split", m.groups.split], ["unsupported", m.groups.unsupported], ["none", m.groups.none]]}>
              None of the {m.entries} had a match. {m.entryRelated} had related papers, and that held for both agents on {m.groups.related} after
              the quotes were re-checked. See <Link href="/catalog/">each entry</Link>.
            </Rack>
          </div>
          <ul className="key">
            <li data-state="close"><i />match on the right paper</li>
            <li data-state="maybe"><i />match on a different paper</li>
            <li data-state="related"><i />related papers</li>
            <li data-state="split"><i />related, our two checks did not agree</li>
            <li data-state="unsupported"><i />related, not supported on re-check</li>
            <li data-state="none"><i />nothing related</li>
          </ul>
        </section>

        <section className="part" aria-labelledby="limits">
          <h2 id="limits">What this does not show</h2>
          <dl className="limits">
            <div>
              <dt>The test is small</dt>
              <dd>{m.published} claims leave a wide range. <Link href="/odds/">The odds</Link> show how wide.</dd>
            </div>
            <div>
              <dt>Our claims were easier</dt>
              <dd>For {m.easy} of the {m.published}, the fixed opening searches alone listed the right paper. Catalog entries are unlikely to be that easy.</dd>
            </div>
            <div>
              <dt>The disguise was thin</dt>
              <dd>Asked to pick out the catalog entries, other agents got {m.spotted} of {m.spottedOf} right. The searching agents were not told to look for a difference, but they could have noticed one.</dd>
            </div>
            <div>
              <dt>Some papers were remembered</dt>
              <dd>Agents recognised the paper from training for {m.recognised} of the {m.published}. Of the other {m.published - m.recognised}, they found {m.unrecognisedFound}.</dd>
            </div>
            <div>
              <dt>Both agents are the same model</dt>
              <dd>Both are Claude Opus 5.5, so a paper that one overlooks, the other may overlook too.</dd>
            </div>
            <div>
              <dt>One database often refused</dt>
              <dd>Semantic Scholar turned the agents away for too many requests in {m.refused} of the {m.audits} runs. The other three answered.</dd>
            </div>
            <div>
              <dt>The entries are not a full cross-section</dt>
              <dd>A safety screen holds back {m.heldBack} of the {m.catalog}. We drew at random from {m.eligible} others, and swapped out {swapped} draws: {m.swapped.screen} failed a stricter screen and {m.swapped.not_buildable} could not be turned into a test claim.</dd>
            </div>
            <div>
              <dt>Some work is out of reach</dt>
              <dd>The test covers findings stated in paper abstracts. It says nothing about results found only in full text, or about work outside the databases we searched.</dd>
            </div>
          </dl>
        </section>

        <section className="part" aria-labelledby="check">
          <h2 id="check">Check it yourself</h2>
          <div className="about-text">
            <p>
              Every label on this site names the files behind it. The search logs, filed answers, quote checks and answer key are in{" "}
              <RepoFile path="evidence/pilot" />, with a guide to checking one claim by hand.
            </p>
            <p>
              The scoring rules were written before the claims were drawn. Every later change is dated and explained in{" "}
              <RepoFile path="protocol/m2-protocol.md" />, including the steps we missed.
            </p>
          </div>
          <details className="files">
            <summary>Files behind the numbers on this page</summary>
            <ul>{m.files.map((f) => <li key={f}><RepoFile path={f} /></li>)}</ul>
          </details>
          <p className="small">
            Papers were found through Europe PMC, PubMed, OpenAlex and Semantic Scholar, and citation details come from the same four.
            This is an independent project, not affiliated with Anthropic.
          </p>
        </section>
      </main>
    </div>
  );
}

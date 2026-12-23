import Link from "next/link";
import data from "../../public/pilot/claims.json";
import { Game } from "@/components/Game";
import type { Claim, Stats } from "@/game/types";
import { RepoFile } from "@/repo";

const claims = data.claims as unknown as Claim[];
const stats = data.stats as Stats;

export default function Home() {
  return (
    <Game claims={claims} longestMinutes={stats.longestMinutes}>
      <About />
    </Game>
  );
}

const pct = (x: number) => `${Math.round(x * 100)}%`;

function About() {
  return (
    <section className="about" aria-labelledby="about">
      <h2 id="about">When an AI search finds nothing, is nothing there?</h2>
      <div className="about-text">
        <p>
          Anthropic&rsquo;s Claude Conjectures catalog lists candidate discoveries in biology. A claim only counts as a discovery if
          nobody has published it, so everything rests on the search. This project tests that kind of search.
        </p>
        <p>
          We gave AI agents {stats.published + stats.altered} claims to look up, mixed in with real catalog entries.{" "}
          {stats.published} restate a real paper. {stats.altered} restate a real paper with one detail changed. The agents were not told
          which was which, or that any had been changed.
        </p>
        <p>
          They found the right paper for <strong>{stats.publishedFound} of {stats.published}</strong>. They called{" "}
          <strong>{stats.alteredCalledClose === 0 ? "none" : stats.alteredCalledClose} of the {stats.altered}</strong> altered claims a
          match. In all {stats.alteredDetailNamed}, both agents found the paper we had altered and marked the changed detail.
        </p>
        <p>
          It is a small test. With {stats.published} claims, the true rate could be anywhere from about
          {" "}{pct(stats.foundLow)} to {pct(stats.foundHigh)}. <Link href="/odds/">Set the odds yourself</Link> to see what that does. The claims also came
          from paper abstracts, which makes them easier to search for than the catalog&rsquo;s own.
        </p>
      </div>
      <p className="small">
        The agents are Claude Opus 5.5. This is an independent project, not affiliated with Anthropic. The scores are in{" "}
        <RepoFile path={stats.file} />.
      </p>
    </section>
  );
}

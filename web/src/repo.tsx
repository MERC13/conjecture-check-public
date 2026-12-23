/** The public copy of the code and evidence. */
export const REPO = "https://github.com/MERC13/conjecture-check-public";

/** A file or folder of the repo, linked to where it can be read. */
export function RepoFile({ path }: { path: string }) {
  return <a href={`${REPO}/blob/main/${path}`} target="_blank" rel="noreferrer"><code>{path}</code></a>;
}

// Next 16.5.3 names a page's prefetch files by swapping "/" for "." in their path. On Windows the path has "\",
// so they land in folders (__next.odds/__PAGE__.txt) while the browser asks for __next.odds.__PAGE__.txt.
// This gives them the name the browser asks for. Elsewhere there is nothing to move.
import { existsSync, readdirSync, renameSync, rmdirSync } from "node:fs";
import { join } from "node:path";

let moved = 0;

function lift(dir, prefix, to) {
  for (const f of readdirSync(dir, { withFileTypes: true })) {
    const from = join(dir, f.name);
    if (f.isDirectory()) lift(from, `${prefix}.${f.name}`, to);
    else {
      renameSync(from, join(to, `${prefix}.${f.name}`));
      moved++;
    }
  }
  rmdirSync(dir); // empty by now
}

function walk(dir) {
  for (const f of readdirSync(dir, { withFileTypes: true })) {
    if (!f.isDirectory() || f.name === "_next") continue;
    if (f.name.startsWith("__next.")) lift(join(dir, f.name), f.name, dir);
    else walk(join(dir, f.name));
  }
}

if (existsSync("out")) walk("out");
console.log(`prefetch files renamed: ${moved}`);

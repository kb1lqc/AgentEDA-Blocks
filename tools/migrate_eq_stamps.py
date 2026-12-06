#!/usr/bin/env python3
"""Move each inline `verified` of a records file into the stamp files (docs/spec/equations.md, "Stamps"). One-time.

Usage (repo root): python3 tools/migrate_eq_stamps.py [--dry-run] [--root DIR]

For blocks/<Block>/equations.toml and equations/<topic>.toml: each `verified = "human:<login> <date> equation-review
<id> hash <hash12>"` goes to stamps/blocks/<Block>/<login>.toml (or stamps/equations/<login>.toml) as
[stamp."<id>"] (date and hash12 from the line; the Claude Code comment kept when the inline line had it), and the
`verified` line is removed. Every other byte of the records file is kept. A machine (non-`human:`) value, a malformed
stamp or a stamp of another equation id is listed and nothing is written. Exit 0 = done (or nothing to move),
1 = refused, 2 = bad usage.
"""

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import eqstamps  # noqa: E402

HEADER = re.compile(r"\[equation\.([^\].\s]+)\]\s*(#.*)?$")
OTHER_TABLE = re.compile(r"\[")
VERIFIED = re.compile(r'verified\s*=\s*"((?:[^"\\]|\\.)*)"\s*(#.*)?$')
STAMP = re.compile(rf"human:({eqstamps.LOGIN}) (\d{{4}}-\d{{2}}-\d{{2}}) equation-review (\S+) hash ([0-9a-f]{{12}})")


def homes(root):
    """[(records file, block or None)]: blocks/<Block>/equations.toml and equations/<topic>.toml."""
    out = [(p, p.parent.name) for p in sorted((root / "blocks").glob("*/equations.toml"))]
    return out + [(p, None) for p in sorted((root / "equations").glob("*.toml"))]


def scan(root, path, block):
    """(stamps, drop, problems, lines) of one records file; stamps: dicts with the fields eqstamps.put needs."""
    lines = path.read_text(encoding="utf-8").split("\n")
    stamps, drop, problems = [], set(), []
    fn = None
    topic = path.stem
    for i, x in enumerate(lines):
        h = HEADER.match(x)
        if h:
            fn = h[1]
            continue
        if OTHER_TABLE.match(x):
            fn = None
            continue
        m = VERIFIED.match(x)
        if not m:
            continue
        where = f"{path.relative_to(root)}:{i + 1}"
        drop.add(i)
        if fn is None:
            problems.append(f"{where}: verified outside an [equation.<fn>] table")
            continue
        value, comment = m[1], (m[2] or "").strip()
        if not value.startswith("human:"):
            problems.append(f"{where}: machine value '{value}' (not a person's stamp): refused, move it by hand")
            continue
        s = STAMP.fullmatch(value)
        eid = f"{block}.{fn}" if block else f"eq.{topic}.{fn}"
        if not s:
            problems.append(f"{where}: malformed stamp '{value}'")
        elif s[3] != eid:
            problems.append(f"{where}: the stamp names '{s[3]}', not '{eid}'")
        else:
            stamps.append({"id": eid, "block": block, "login": s[1], "date": s[2], "h12": s[4],
                           "mark": comment == eqstamps.MARK, "where": where})
    return stamps, drop, problems, lines


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=ROOT)
    ap.add_argument("--dry-run", action="store_true", help="list what would move; write nothing")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    plan, problems, scanned = [], [], []
    for path, block in homes(root):
        stamps, drop, probs, lines = scan(root, path, block)
        problems += probs
        plan += stamps
        if drop:
            scanned.append((path, drop, lines))
    if problems:
        print(f"refused: {len(problems)} problem(s), nothing written:")
        for p in problems[:20]:
            print("  " + p)
        return 1
    for s in plan:
        dest = eqstamps._path(root, s["block"], s["login"]).relative_to(root)
        print(f"{s['where']}: {s['id']} -> {dest}" + (" (approved in Claude Code)" if s["mark"] else ""))
    if a.dry_run:
        print(f"dry run: {len(plan)} stamp(s) would move from {len(scanned)} file(s)")
        return 0
    for s in plan:
        eqstamps.put(root, s["id"], s["block"], s["login"], s["h12"], s["date"], s["mark"])
    for path, drop, lines in scanned:
        kept = [x for i, x in enumerate(lines) if i not in drop]
        path.write_text("\n".join(kept), encoding="utf-8")
    print(f"moved {len(plan)} stamp(s); removed {sum(len(d) for _, d, _ in scanned)} verified line(s) from "
          f"{len(scanned)} file(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

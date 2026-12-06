#!/usr/bin/env python3
"""Check that every human equation stamp a pull request adds names the PR author.

Usage (repo root, CI on pull requests):
  python3 tools/check_stamps.py --author LOGIN --base REF [--head REF] [--root R]
Two checks, one verdict:
  - the library's own checker (AgentEDA-Parts tools/check_stamps.py, from the checkout analysis/_zl.py pins), pointed at
    this repo's equation records: blocks/*/equations.toml and equations/*.toml. A stamp made in Claude Code
    (`equations.py stamp --approved-in-claude-code`) is held to the same rule.
  - the stamp files (stamps/blocks/<Block>/<login>.toml, stamps/equations/<login>.toml; docs/spec/equations.md,
    "Stamps"): every file the PR changes under stamps/ is a stamp file named for the PR author (login compared
    case-insensitively), never deleted, and has no ERROR from tools/eqstamps.py problems().
Exit 0 = OK, 1 = a finding or a tool error.
"""

import argparse
import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from analysis._zl import ZL  # noqa: E402
import eqstamps  # noqa: E402

PATHSPECS = (":(glob)blocks/*/equations.toml", ":(glob)equations/*.toml")
STAMP_PATH = re.compile(rf"^stamps/(?:blocks/[^/]+|equations)/({eqstamps.LOGIN})\.toml$")


def library_checker():
    src = ZL / "tools" / "check_stamps.py"
    if not src.is_file():
        raise SystemExit(f"check_stamps: FAIL: no {src} (library checkout missing or too old)")
    sys.path.insert(0, str(ZL))
    spec = importlib.util.spec_from_file_location("lib_check_stamps", src)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.PATHSPECS = PATHSPECS
    return mod


def git(root, *args):
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    if r.returncode:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout.decode("utf-8")


def stamp_findings(root, base, head, author):
    """[finding] for the stamp files the PR changes between the merge base and head, and the eqstamps ERRORs in them."""
    mb = git(root, "merge-base", base, head).strip()
    out = git(root, "diff", "--name-status", "--no-renames", "-z", mb, head, "--", "stamps")
    fields = [x for x in out.split("\0") if x]
    changed = [(fields[i][0], fields[i + 1]) for i in range(0, len(fields), 2)]
    msgs = []
    for st, path in changed:
        m = STAMP_PATH.match(path)
        if not m:
            msgs.append(f"{path}: a stamp file lives at stamps/blocks/<Block>/<login>.toml or stamps/equations/<login>.toml")
        elif m[1].casefold() != author.casefold():
            msgs.append(f"{path}: names {m[1]}, but the PR author is {author}")
        if st == "D":
            msgs.append(f"{path}: deleted (stamps are append-only; a revoke adds an entry instead)")
    paths = {p for _, p in changed}
    msgs += [msg for lvl, msg in eqstamps.problems(root) if lvl == "ERROR" and msg.split(":", 1)[0] in paths]
    return msgs


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools/check_stamps.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--author", required=True, metavar="LOGIN", help="GitHub login every added human stamp must name")
    ap.add_argument("--base", required=True, metavar="REF", help="PR base ref or SHA")
    ap.add_argument("--head", default="HEAD", metavar="REF", help="head ref or SHA (default: HEAD)")
    ap.add_argument("--root", default=os.fspath(ROOT), help="repo root (default: this repo)")
    a = ap.parse_args(argv)
    lib = library_checker()
    try:
        msgs, n = lib.check(a.root, a.base, a.head, a.author)
        msgs += stamp_findings(a.root, a.base, a.head, a.author)
    except (RuntimeError, UnicodeDecodeError, lib.ToolError) as e:
        print(f"check_stamps: FAIL: {e}")
        return 1
    if msgs:
        print("\n".join(msgs))
        return 1
    print(f"check_stamps: OK ({n} changed stamp or component file(s); every new human stamp is {a.author}'s own)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

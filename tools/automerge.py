#!/usr/bin/env python3
"""Decide whether CI may merge a pull request by itself (docs/spec/equations.md, "Stamps"; AgentEDA docs/workspace.md
rules 5 and 9). Never merges: .github/workflows/automerge.yml acts on the verdict.

Usage (repo root; CI runs main's copy of this file, never the PR's):
  python3 tools/automerge.py --main REF --head REF --author LOGIN [--root R]
REF are git revisions in this repo: --main the current main (the merge base is taken from it), --head the PR head.
Prints JSON {class, merge, reasons}. Classes:
  stamp-only  every changed file is the author's own stamp file, stamps/blocks/<Block>/<login>.toml or
              stamps/equations/<login>.toml (login compared case-insensitively), added or changed, never deleted; versus
              the merge base only entries were added (no [stamp.X] or [revoke.X] removed or changed); every added
              [stamp."<id>"] names an equation of this repo at HEAD whose hash[:12] is the stamp's hash; the file has no
              ERROR from tools/eqstamps.py problems(). Merge: yes.
  manual      anything else, including a stamp file mixed with any other change. Merge: no; a person merges.
Exit 0 with a verdict, 1 on a tool error (git failed).
"""

import argparse
import importlib.util
import io
import json
import re
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import eqstamps  # noqa: E402


def _equations_cli():
    """tools/equations.py loaded by path under one name: the repo's equations/ package would shadow `import equations`
    in a process that imported it first (as tests/test_equations.py does)."""
    name = "equations_cli"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, TOOLS / "equations.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
    return sys.modules[name]


eqt = _equations_cli()

STAMP_FILE = re.compile(rf"^stamps/(?:blocks/[^/]+|equations)/({eqstamps.LOGIN})\.toml$")
TABLES = ("stamp", "revoke")


class ToolError(Exception):
    pass


def git(root, *args, binary=False):
    r = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    if r.returncode:
        raise ToolError(f"git {' '.join(args)} failed: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout if binary else r.stdout.decode("utf-8")


def show(root, rev, path):
    """File text at rev, or None when the path does not exist there."""
    r = subprocess.run(["git", "-C", str(root), "cat-file", "-e", f"{rev}:{path}"], capture_output=True)
    return None if r.returncode else git(root, "show", f"{rev}:{path}")


def toml_at(text):
    """Parsed TOML of a file's text ({} for no text); None when it is not valid TOML."""
    if text is None:
        return {}
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return None


def changes(root, mb, head):
    """[(status letter, path, new mode)] between the merge base and head, renames as delete plus add (`--raw`)."""
    out = git(root, "diff", "--raw", "--no-renames", "--no-textconv", "--no-ext-diff", "-z", mb, head)
    f = [x for x in out.split("\0") if x]
    return [(f[i].split()[4][0], f[i + 1], f[i].split()[1]) for i in range(0, len(f), 2)]


def stamp_problems(root, mb, head, path, hashes, tree):
    """Why one changed stamp file is not append-only and hash-matched at head (empty = it is). hashes: {id: full hash}
    of this repo's own equations at head; tree: a checkout of head, for tools/eqstamps.py problems()."""
    base, now = toml_at(show(root, mb, path)), toml_at(show(root, head, path))
    if now is None or base is None:
        return [f"{path}: not valid TOML"]
    out = [f"{path}: unknown table [{t}]" for t in sorted(set(now) - set(TABLES))]
    for t in TABLES:
        b, n = base.get(t, {}), now.get(t, {})
        if not isinstance(b, dict) or not isinstance(n, dict):
            out.append(f"{path}: [{t}] is not a table")
            continue
        out += [f"{path} [{t}.{k}]: removed or changed (append-only)" for k in sorted(b) if n.get(k) != b[k]]
        if t == "stamp":
            for k in sorted(set(n) - set(b)):
                if k not in hashes:
                    out.append(f"{path} [stamp.{k}]: no equation {k} in this repo at head")
                elif not isinstance(n[k], dict) or n[k].get("hash") != hashes[k][:12]:
                    out.append(f"{path} [stamp.{k}]: hash is not the current hash of {k}")
    out += [msg for lvl, msg in eqstamps.problems(tree) if lvl == "ERROR" and msg.startswith(f"{path}:")]
    return out


def head_reasons(root, mb, head, paths):
    """Reasons from the equations and the head's stamp files. Repo runs the records' code (cases, worked cards), so the
    tree is the MERGE BASE (code already on main), never the PR head, with only the head's stamp files laid over it;
    classify() has already refused a PR that changes anything else, so the equations are the same as at head."""
    with tempfile.TemporaryDirectory(prefix="automerge-") as t:
        with tarfile.open(fileobj=io.BytesIO(git(root, "archive", mb, binary=True)), mode="r:") as tar:
            tar.extractall(t, filter="data")
        for path in paths:
            dest = Path(t) / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(show(root, head, path))
        try:
            hashes = {e.id: e.hash for e in eqt.Repo(t, eqt.default_zl(root)).own}
        except Exception as e:  # a head that does not load is a reason to wait for a person, not a crash
            return [f"equations at head do not load: {type(e).__name__}: {e}"]
        out = []
        for path in paths:
            out += stamp_problems(root, mb, head, path, hashes, Path(t))
        return out


def classify(root, main, head, author):
    mb = git(root, "merge-base", main, head).strip()
    ch = changes(root, mb, head)
    v = {"class": "manual", "merge": False, "reasons": []}
    if not ch:
        v["reasons"].append("no changes")
        return v
    stamp = []
    for st, path, mode in ch:
        m = STAMP_FILE.match(path)
        if not m:
            v["reasons"].append(f"{path}: not a stamp file (a stamp PR changes stamp files only)")
        elif m[1].casefold() != author.casefold():
            v["reasons"].append(f"{path}: not the author's ({author}) own file")
        elif st not in ("A", "M"):
            v["reasons"].append(f"{path}: {'deleted' if st == 'D' else 'type changed'} (only added or modified)")
        elif mode != "100644":
            v["reasons"].append(f"{path}: mode {mode} (a stamp file is a plain 100644 file)")
        else:
            stamp.append(path)
    if not v["reasons"]:
        v["reasons"] = head_reasons(root, mb, head, stamp)
    if not v["reasons"]:
        v.update({"class": "stamp-only", "merge": True})
    return v


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools/automerge.py", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--main", required=True, metavar="REF", help="current main")
    ap.add_argument("--head", required=True, metavar="REF", help="PR head")
    ap.add_argument("--author", required=True, metavar="LOGIN", help="PR author's GitHub login")
    ap.add_argument("--root", default=str(TOOLS.parent), help="the repo (default: this checkout)")
    a = ap.parse_args(argv)
    try:
        v = classify(a.root, a.main, a.head, a.author)
    except ToolError as e:
        print(f"automerge: FAIL: {e}", file=sys.stderr)
        return 1
    print(json.dumps(v, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())

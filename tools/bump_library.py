#!/usr/bin/env python3
"""Bump this repo to a new component-library release.

Usage (repo root):
  python3 tools/bump_library.py <version> [--library PATH] [--commit] [--skip-schematic] [--dry-run]

<version> is the library release tag (v0.9.0). Steps: analysis/_zl.py ZL_VERSION; `pcb add <dep>@<latest component
version>` for every library dependency in blocks/*/pcb.toml (latest = highest components/<Mfr>/<Value>/vA.B.C tag
reachable from the library HEAD); `pcb sync`; tools/check_env.py; per bench `pcb build -Dwarnings`,
`pcb apply schematic --no-open`, the block's analysis.py, `bind.py --write-spec`, `equations.py index`; then bind, equations check and check_reports as CI runs them; tools/schematic/export_pdf.sh.
--commit: commit the bump, stamp sheet hashes, re-export PDFs, commit again, then run check_sync.sh on explicit bench
paths and print its RESULT line (never pushes, never --no-verify).
--skip-schematic: no pcb apply, no export_pdf, no stamping (machines without KiCad); check_sync is skipped too.
--dry-run: print the planned `pcb add` lines and the version table, change nothing.
Library path: --library, else $ZENER_LIBRARY, else ../zener-library, else ../AgentEDA-Parts (as analysis/_zl.py).
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEP_RE = re.compile(r"^(github\.com/[^/]+/[^/]+)/components/([^/@]+)/([^/@]+)(?:@([^/]+))?$")
TAG_RE = re.compile(r"^components/([^/]+)/([^/]+)/v(\d+)\.(\d+)\.(\d+)$")
ZL_LINE_RE = re.compile(r'^ZL_VERSION = "([^"]*)"', re.M)
TAIL_LINES = 15


class Fail(Exception):
    pass


def parse_dep_key(key):
    """'github.com/o/r/components/Mfr/Value[@minor]' -> (prefix 'github.com/o/r', mfr, value, minor or None), else None."""
    m = DEP_RE.match(key)
    return m.groups() if m else None


def _env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def git(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=_env())
    return p.returncode, p.stdout.strip()


def latest_tags(library):
    """{(mfr, value): 'A.B.C'} from components/<Mfr>/<Value>/vA.B.C tags reachable from the library HEAD (numeric sort)."""
    rc, out = git(library, "tag", "-l", "components/*", "--merged", "HEAD")
    if rc:
        raise Fail(f"git tag failed in {library}")
    best = {}
    for tag in out.splitlines():
        m = TAG_RE.match(tag)
        if m:
            ver = tuple(int(x) for x in m.groups()[2:])
            k = (m.group(1), m.group(2))
            if k not in best or ver > best[k]:
                best[k] = ver
    return {k: ".".join(map(str, v)) for k, v in best.items()}


def read_deps(repo):
    """[(block_dir, key, prefix, mfr, value, old_version)] for every library dependency in blocks/*/pcb.toml, sorted."""
    rows = []
    for toml in sorted((repo / "blocks").glob("*/pcb.toml")):
        data = tomllib.loads(toml.read_text())
        for key, ver in sorted(data.get("dependencies", {}).items()):
            parsed = parse_dep_key(key)
            if parsed:
                prefix, mfr, value, _minor = parsed
                rows.append((toml.parent, key, prefix, mfr, value, ver))
    return rows


def plan(repo, library):
    """[(block_dir, url_without_minor, 'A.B.C', old)] and the library repo name taken from the dependency keys."""
    latest = latest_tags(library)
    out, prefixes = [], set()
    for block, _key, prefix, mfr, value, old in read_deps(repo):
        new = latest.get((mfr, value))
        if new is None:
            raise Fail(f"no tag components/{mfr}/{value}/vA.B.C in {library} (needed by {block.name})")
        prefixes.add(prefix)
        out.append((block, f"{prefix}/components/{mfr}/{value}", new, old))
    return out, prefixes


def resolve_library(arg, repo=REPO):
    if arg:
        return Path(arg).resolve()
    if os.environ.get("ZENER_LIBRARY"):
        return Path(os.environ["ZENER_LIBRARY"]).resolve()
    for name in ("zener-library", "AgentEDA-Parts"):
        if (repo.parent / name).is_dir():
            return (repo.parent / name).resolve()
    return (repo.parent / "zener-library").resolve()


def tree_errors(repo):
    """Problems with the repo working tree: any change except untracked docs/briefs."""
    rc, out = git(repo, "status", "--porcelain", "--untracked-files=all")
    if rc:
        return [f"{repo} is not a git repository"]
    dirty = [ln for ln in out.splitlines() if ln.strip() and not ln.startswith("?? docs/briefs/")]
    if dirty:
        return ["working tree not clean (commit or stash first):"] + ["  " + ln for ln in dirty[:10]]
    return []


def library_errors(library, version):
    """Problems with the library checkout: must exist, hold the tag, be at it, and be clean."""
    if not (library / "lib" / "__init__.py").exists():
        return [f"library not found at {library} (use --library or $ZENER_LIBRARY)"]
    ref = f"refs/tags/{version}^{{commit}}"
    rc_t, tag_sha = git(library, "rev-parse", "-q", "--verify", ref)
    if rc_t:
        return [f"tag {version} not found in {library}; fetch it: git -C {library} fetch --tags"]
    fix = (f"  git -C {library} worktree add ../{library.name}-{version} {version}\n"
           f"  export ZENER_LIBRARY={library.parent / (library.name + '-' + version)}")
    errs = []
    _, head = git(library, "rev-parse", "HEAD")
    if head != tag_sha:
        errs.append(f"library {library} is not at {version}; check it out at the tag, e.g.:\n{fix}")
    _, status = git(library, "status", "--porcelain")
    if any(ln.strip() and not ln.startswith("?? .claude/") for ln in status.splitlines()):
        errs.append(f"library {library} is not clean; use a clean checkout, e.g.:\n{fix}")
    return errs


def set_zl_version(repo, version):
    path = repo / "analysis" / "_zl.py"
    text = path.read_text()
    m = ZL_LINE_RE.search(text)
    if not m:
        raise Fail(f"no ZL_VERSION line in {path}")
    path.write_text(text[:m.start(1)] + version + text[m.end(1):])
    return m.group(1)


def read_zl_version(repo):
    m = ZL_LINE_RE.search((repo / "analysis" / "_zl.py").read_text())
    return m.group(1) if m else "?"


def table(rows):
    """rows [(component, old, new)] -> aligned 'component | old | new' lines."""
    rows = [("component", "old", "new")] + rows
    w = [max(len(r[i]) for r in rows) for i in range(2)]
    return [f"{a:<{w[0]}} | {b:<{w[1]}} | {c}" for a, b, c in rows]


def summary_rows(items, old_zl, version):
    agg = {}
    for _block, url, new, old in items:
        name = url.split("/components/", 1)[1]
        agg.setdefault(name, (set(), new))[0].add(old)
    rows = [("ZL_VERSION", old_zl, version)]
    rows += [(n, ",".join(sorted(o)), new) for n, (o, new) in sorted(agg.items())]
    return rows


class Runner:
    def __init__(self, repo, env, out):
        self.repo, self.env, self.out, self.n = repo, env, out, 0

    def step(self, label, cmd, cwd=None):
        self.n += 1
        self.out(f"[{self.n}] {label}")
        p = subprocess.run(cmd, cwd=cwd or self.repo, env=self.env, capture_output=True, text=True)
        text = (p.stdout + p.stderr).rstrip()
        if p.returncode:
            self.out("\n".join(text.splitlines()[-TAIL_LINES:]))
            raise Fail(f"step {self.n} failed (exit {p.returncode}): {' '.join(map(str, cmd))}")
        return text


def stage(run):
    run.step("git add tracked changes", ["git", "add", "-u"])
    run.step("git add new files under benches/", ["git", "add", "--", "benches"])


def execute(repo, library, version, items, commit, skip_schematic, out):
    env = _env()
    env["ZENER_LIBRARY"] = str(library)
    run = Runner(repo, env, out)
    py = sys.executable
    set_zl_version(repo, version)
    out(f"ZL_VERSION = {version}")
    for block, url, new, old in items:
        run.step(f"pcb add {url}@{new} (blocks/{block.name})", ["pcb", "add", f"{url}@{new}"], cwd=block)
    run.step("pcb sync", ["pcb", "sync"])
    run.step("tools/check_env.py", [py, "tools/check_env.py"])
    benches = sorted(p.relative_to(repo).as_posix() for p in (repo / "benches").glob("*/bench.zen"))
    for bench in benches:
        block = bench.split("/")[1]
        zen = bench
        run.step(f"pcb build -Dwarnings {zen}", ["pcb", "build", "-Dwarnings", zen])
        if skip_schematic:
            out("    skipped pcb apply (--skip-schematic)")
        else:
            run.step(f"pcb apply schematic --no-open {zen}", ["pcb", "apply", "schematic", "--no-open", zen])
        run.step(f"analysis blocks/{block}", [py, f"blocks/{block}/analysis.py"])
        if (repo / "blocks" / block / "topology.toml").exists():  # the generated account in spec.md names the library version
            run.step(f"tools/bind.py --write-spec {block}", [py, "tools/bind.py", "--write-spec", block])
    if (repo / "docs" / "EQUATIONS.md").exists():  # lists the library's equations: regenerate against the new release
        run.step("tools/equations.py index", [py, "tools/equations.py", "index"])
    # CI's own checks, locally: a generated file this script missed fails here with its name, not in CI
    run.step("tools/bind.py", [py, "tools/bind.py"])
    run.step("tools/equations.py check", [py, "tools/equations.py", "check"])
    run.step("tools/check_reports.py", [py, "tools/check_reports.py"])
    if skip_schematic:
        out("skipped export_pdf.sh (--skip-schematic)")
    else:
        run.step("tools/schematic/export_pdf.sh", ["zsh", "tools/schematic/export_pdf.sh"])
    if commit:
        _commit(run, repo, version, items, benches, skip_schematic, out, py)


def _commit(run, repo, version, items, benches, skip_schematic, out, py):
    name = items[0][1].split("/")[2] if items else version
    stage(run)
    run.step("git commit: pin", ["git", "commit", "-q", "-m", f"Pin {name} {version} and dependency tags"])
    if skip_schematic:
        out("skipped stamping, PDF export and check_sync.sh (--skip-schematic)")
        return
    run.step("tools/schematic/stamp_hash.py", [py, "tools/schematic/stamp_hash.py"])
    run.step("tools/schematic/export_pdf.sh", ["zsh", "tools/schematic/export_pdf.sh"])
    stage(run)
    run.step("git commit: stamp", ["git", "commit", "-q", "-m", "Stamp sheet hashes"])
    text = _check_sync(run, benches)
    out(next((ln for ln in text.splitlines() if ln.startswith("RESULT")), "RESULT line missing"))


def _check_sync(run, benches):
    return run.step("tools/schematic/check_sync.sh (explicit benches)",
                    ["zsh", "tools/schematic/check_sync.sh", *benches])


def main(argv=None, repo=REPO, out=print):
    ap = argparse.ArgumentParser(description="Bump this repo to a new component-library release.")
    ap.add_argument("version", help="library release tag, e.g. v0.9.0")
    ap.add_argument("--library")
    ap.add_argument("--commit", action="store_true")
    ap.add_argument("--skip-schematic", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    version = a.version
    if not re.fullmatch(r"v\d+\.\d+\.\d+", version):
        out(f"error: version must look like v0.9.0, got {version}")
        return 2
    library = resolve_library(a.library, repo)
    errs = tree_errors(repo) + library_errors(library, version)
    if not a.dry_run and not shutil.which("pcb"):
        errs.append("pcb not found on PATH")
    if errs:
        out("\n".join("error: " + e if not e.startswith(" ") else e for e in errs))
        return 1
    try:
        items, _prefixes = plan(repo, library)
        old_zl = read_zl_version(repo)
        rows = summary_rows(items, old_zl, version)
        if a.dry_run:
            out(f"library: {library} at {version}")
            for block, url, new, old in items:
                out(f"(cd blocks/{block.name} && pcb add {url}@{new})  # was {old}")
            out("\n".join(table(rows)))
            return 0
        execute(repo, library, version, items, a.commit, a.skip_schematic, out)
    except Fail as e:
        out(f"FAIL: {e}")
        return 1
    out("\n".join(table(rows)))
    out("done; finish with: tools/schematic/check_sync.sh benches/<Block>/bench.zen ...  (must print IN SYNC)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

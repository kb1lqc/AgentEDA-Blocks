#!/usr/bin/env python3
"""The computed board label (AgentEDA-Parts docs/spec/labels.md, "Composite"): boards/<B>/docs/label.md per board.

Usage (repo root):
  python3 tools/board_label.py [BOARD ...] [--check] [--root PATH]

Write mode writes only the files that differ from a fresh render. --check writes nothing: exit 1 and one
`board_label: FAIL <path> stale|missing` line per bad file (max 5) when a file differs; else PASS.
A board is never higher than its lowest block, and it stays DRAFT while it has non-library parts or no board analysis.
Labels are computed from the blocks' labels at the tags the root pcb.toml pins; nothing is typed.
"""

import argparse
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BLOCK_PREFIX = "github.com/kb1lqc/AgentEDA-Blocks/blocks/"
LIB_PREFIX = "github.com/kb1lqc/AgentEDA-Parts/"
RANK = {"DRAFT": 0, "CHECKED": 1, "REVIEWED": 2}
BLOCK_RE = re.compile(r"github\.com/kb1lqc/AgentEDA-Blocks/blocks/([^/\"\s]+)/")
MODULE_RE = re.compile(r"(\w+)\s*=\s*Module\(\s*\"([^\"]*)\"\s*\)")
LABEL_RE = re.compile(r"^- Label: \*\*(.*?)\*\*", re.M)
MAX_FAILURES = 5



def call_names(text, name):
    """The name="..." keyword of every call `<name>(...)` in text, wherever it sits among the arguments (calls are
    matched to their balanced closing parenthesis; strings may hold parentheses)."""
    out = []
    for m in re.finditer(rf"(?<![\w.]){re.escape(name)}\(", text):
        depth, i, quote = 1, m.end(), None
        while i < len(text) and depth:
            ch = text[i]
            if quote:
                if ch == "\\":
                    i += 1
                elif ch == quote:
                    quote = None
            elif ch in "\"'":
                quote = ch
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            i += 1
        args = text[m.end():i - 1]
        k = re.search(r"(?<![\w.])name\s*=\s*\"([^\"]*)\"", args)
        if k:
            out.append(k.group(1))
    return out

def _git(root, *args):
    p = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    return p.returncode, p.stdout


def _label_line(text):
    m = LABEL_RE.search(text) if text else None
    return m.group(1) if m else None


def _pins(root):
    """{block name: pinned version} from the root pcb.toml [dependencies]."""
    try:
        data = tomllib.loads((Path(root) / "pcb.toml").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    deps = data.get("dependencies", {})
    return {k[len(BLOCK_PREFIX):]: v for k, v in deps.items()
            if k.startswith(BLOCK_PREFIX) and isinstance(v, str)}


def board_names(root):
    """Boards are boards/<B>/<B>.zen, sorted."""
    base = Path(root) / "boards"
    if not base.is_dir():
        return []
    return sorted(d.name for d in base.iterdir() if d.is_dir() and (d / f"{d.name}.zen").is_file())


def _evaluate(root, board):
    """(label line, rendered label.md) for one board."""
    root = Path(root)
    texts = {p: p.read_text(encoding="utf-8") for p in sorted((root / "boards" / board).rglob("*.zen"))}
    blocks = sorted({b for t in texts.values() for b in BLOCK_RE.findall(t)})
    pins = _pins(root)

    rows, missing, maturities = [], [], []
    for b in blocks:
        ver = pins.get(b)
        main_path = root / "benches" / b / "docs" / "design-analysis.md"
        main_line = _label_line(main_path.read_text(encoding="utf-8")) if main_path.is_file() else None
        mat = None  # maturity at the pinned tag; None = no usable label there
        if ver is None:
            tag, at_tag = "-", "not pinned"
        else:
            tag = f"blocks/{b}/v{ver.removeprefix('v')}"
            if _git(root, "rev-parse", "-q", "--verify", f"refs/tags/{tag}")[0]:
                at_tag = "tag not found"
            else:
                rc, text = _git(root, "show", f"{tag}:benches/{b}/docs/design-analysis.md")
                line = _label_line(text) if rc == 0 else None
                at_tag = line or "none (release predates labels)"
                if line and line.split(" · ")[0] in RANK:
                    mat = line.split(" · ")[0]
        if mat is None:
            missing.append(b)
        else:
            maturities.append(mat)
        rows.append((b, tag, at_tag, main_line or "-"))

    # non-library parts: module names bound to a non-library path, instanced with name="<ref>"
    modules = {}
    for t in texts.values():
        for name, path in MODULE_RE.findall(t):
            if path.startswith((LIB_PREFIX, BLOCK_PREFIX, "./")):
                continue
            modules[name] = path
    by_path = {}
    for name, path in modules.items():
        for t in texts.values():
            for ref in call_names(t, name):
                by_path.setdefault(path, set()).add(ref)
    n_parts = sum(len(refs) for refs in by_path.values())

    analysis = (root / "boards" / board / "analysis.py").is_file()

    reasons = []
    if missing:
        reasons.append(f"{len(missing)} blocks without a label at their pinned tag")
    k_draft = sum(1 for r in rows if r[2].split(" · ")[0] == "DRAFT")
    if k_draft:
        reasons.append(f"{k_draft} blocks DRAFT")
    if n_parts:
        reasons.append(f"{n_parts} non-library parts")
    if not analysis:
        reasons.append("no board analysis")
    if not blocks:
        reasons.append("no blocks")

    if reasons:
        maturity = "DRAFT"
        line = " · ".join([maturity] + reasons)
    else:
        maturity = min(maturities, key=RANK.get)
        line = f"{maturity} · {len(blocks)} blocks"

    out = [f"# {board}: label", "",
           f"- Label: **{line}** (computed by `tools/board_label.py`; AgentEDA-Parts `docs/spec/labels.md`, \"Composite\").",
           "",
           "Computed, never typed. A board is never higher than its lowest block, and it stays DRAFT while it has parts "
           "that are not library parts or no board analysis. Regenerate with `python3 tools/board_label.py`; "
           "`tools/verify.py` fails a stale file.",
           "",
           "| Block | Pinned tag | Label at the pinned tag | Label on main |",
           "|---|---|---|---|"]
    out += [f"| {b} | {tag} | {at} | {main} |" for b, tag, at, main in rows]
    out += [""]
    if by_path:
        out += ["Non-library parts:"]
        out += [f"- {', '.join(sorted(refs))} ({path})" for path, refs in sorted(by_path.items())]
    else:
        out += ["Non-library parts: none"]
    out += ["", f"Board analysis: {f'boards/{board}/analysis.py' if analysis else 'none'}", ""]
    return line, "\n".join(out)


def labels(root):
    """{board: label line} for every board under root."""
    return {b: _evaluate(root, b)[0] for b in board_names(root)}


def render(root, board):
    """The label.md text for one board (what write mode writes and --check compares)."""
    return _evaluate(root, board)[1]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Computed board label (boards/<B>/docs/label.md).")
    ap.add_argument("boards", nargs="*", help="board names (default: every board)")
    ap.add_argument("--check", action="store_true", help="write nothing; fail on a stale or missing label.md")
    ap.add_argument("--root", default=str(ROOT), help="repo root (default: this repo)")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    known = board_names(root)
    names = a.boards or known
    unknown = [n for n in names if n not in known]
    if unknown:
        print(f"board_label: unknown board {', '.join(unknown)}", file=sys.stderr)
        return 2

    def target(b):
        return root / "boards" / b / "docs" / "label.md"

    if a.check:
        fails = []
        for b in names:
            p = target(b)
            rel = p.relative_to(root)
            if not p.is_file():
                fails.append(f"board_label: FAIL {rel} missing")
            elif p.read_text(encoding="utf-8") != render(root, b):
                fails.append(f"board_label: FAIL {rel} stale")
        if fails:
            print("\n".join(fails[:MAX_FAILURES]))
            return 1
        print(f"board_label: PASS ({len(names)} boards)")
        return 0

    wrote = same = 0
    for b in names:
        p, text = target(b), render(root, b)
        if p.is_file() and p.read_text(encoding="utf-8") == text:
            same += 1
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        wrote += 1
    print(f"board_label: wrote {wrote}, unchanged {same}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

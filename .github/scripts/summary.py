#!/usr/bin/env python3
"""Write the GitHub job summary (Markdown on stdout) for a verify run.
Usage: summary.py library <verify log>          (AgentEDA-Parts)
       summary.py blocks <verify log> [<schematic log>...]   (AgentEDA-Blocks)
The verify logs are the captured stdout of tools/verify.py; the first line is PASS: ... or FAIL: ... ."""
import re
import sys
import tomllib
from pathlib import Path


def first_line(path):
    p = Path(path)
    lines = p.read_text(errors="replace").splitlines() if p.is_file() else []
    return (lines[0] if lines else "FAIL: no output (the step did not run)"), lines


def head(ok, title):
    return [f"## {'✅' if ok else '❌'} {title}", ""]


def failure_block(lines):
    return ["", "<details open><summary>First failures</summary>", "", "```", *lines[:12], "```", "", "</details>"]


def library(log):
    line, lines = first_line(log)
    ok = line.startswith("PASS")
    tomls = sorted(Path("components").glob("*/*/component.toml"))
    rows = stamped = 0
    for t in tomls:
        params = tomllib.loads(t.read_text()).get("param", {})
        rows += len(params)
        stamped += sum(1 for p in params.values() if "verified" in p)
    families = len(list(Path("components").glob("*/*/variants.toml")))
    series = len(list(Path("components").glob("*/*/catalog.csv")))
    equations = sum(len(re.findall(r"^def [a-z]", c.read_text(), re.M)) for c in Path("components").glob("*/*/calc.py"))
    tests = re.search(r"tests (\d+)", line)
    out = head(ok, "AgentEDA-Parts: every part checked against its datasheet data")
    out += ["| | |", "|---|---|",
            f"| Gate | `tools/verify.py --all`: **{line}** |",
            f"| Components | {len(tomls)} ({families} families, {series} catalog series) |",
            f"| Datasheet rows (each with a page cite) | {rows:,} |",
            f"| Rows with a `verified` stamp | {stamped:,} ({100 * stamped / max(rows, 1):.1f} %) |",
            f"| Datasheet equations (`calc.py`) | {equations} |",
            f"| Unit tests | {tests[1] if tests else '?'} |"]
    return out + ([] if ok else failure_block(lines)), ok


def verdicts(text):
    """(PASS, FAIL) verdict rows in the report's 'Summary of key results' section."""
    m = re.search(r"^## (?:\d+\. )?Summary of key results\n(.*?)(?=^## )", text, re.M | re.S)
    passes = fails = 0
    for row in (m[1] if m else "").splitlines():
        if not row.startswith("|"):
            continue
        cells = [c.strip() for c in row.strip("|").split("|")]
        v = next((c for c in reversed(cells) if re.match(r"(ESTIMATE, )?(PASS|FAIL)\b", c)), "")
        if re.match(r"(ESTIMATE, )?PASS", v):
            passes += 1
        elif v:
            fails += 1
    return passes, fails


def label(text):
    """The report's label line ("- Label: **...**", analysis/_label.py), or "?"."""
    m = re.search(r"^- Label: \*\*(.*?)\*\*", text, re.M)
    return m[1] if m else "?"


def blocks(log, schem):
    line, lines = first_line(log)
    ok = line.startswith("PASS")
    out = head(ok, "AgentEDA-Blocks: blocks build, analyses reproduce, schematics in sync")
    out += ["| | |", "|---|---|", f"| Gate | `tools/verify.py`: **{line}** |"]
    for s in schem:
        sl, _ = first_line(s)
        ok = ok and sl.startswith("PASS")
        out.append(f"| Schematic `{Path(s).stem}` | {sl[:160]} |")
    out += ["", "| Block | Label | Judged PASS | FAIL (reported) | Input verification |", "|---|---|---|---|---|"]
    for md in sorted(Path("benches").glob("*/docs/design-analysis.md")):
        text = md.read_text()
        passes, fails = verdicts(text)
        m = re.search(r"^(\d+) library rows read; (.*?)[.:]", text, re.M)
        inputs = (f"{m[1]} rows, all verified ✅" if m and "every one" in m[2] else f"{m[1]} rows, {m[2]} ⚠️") if m else "?"
        out.append(f"| {md.parent.parent.name} | {label(text)} | {passes} | {fails} | {inputs} |")
    out += ["", "Counts are the verdict rows of each report's \"Summary of key results\"; a reported FAIL is a disclosed"
            " result (for example an uncalibrated case or an accepted risk), not a broken build. The label (DRAFT, CHECKED,"
            " REVIEWED; footprint state) is computed by lib.label (AgentEDA-Parts docs/spec/labels.md)."]
    return out + ([] if ok else failure_block(lines)), ok


if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] not in ("library", "blocks"):
        print(__doc__)
        sys.exit(2)
    text, ok = library(sys.argv[2]) if sys.argv[1] == "library" else blocks(sys.argv[2], sys.argv[3:])
    print("\n".join(text))

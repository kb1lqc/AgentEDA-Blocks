"""The report's maturity label (AgentEDA-Parts docs/spec/labels.md; AgentEDA docs/plan.md, "Maturity labels").

Usage in blocks/<Block>/analysis.py, after every part.param() read and every _eq.case():

    from analysis import _label
    FINAL = _label.apply(FINAL)   # "- Label: **...**" after the results-date bullet, and the "Label" section at the end
    ...                           # the rest of the run (values.json, cases, library inputs)
    _label.finalize(MD_PATH)      # last: recompute over every row read and case recorded, rewrite the label if it moved

The label is lib.label.composite over the library rows the analysis read (lib.read_rows()), with the equation records
it called (_eq.cases()) that lack a current human stamp counted as unstamped formulas. A composite is never higher than
its lowest input. Labels are not failures; the verdict column stays PASS or FAIL.
"""

import json
import sys
from pathlib import Path

from analysis import _eq

ROOT = Path(__file__).resolve().parent.parent


def formula_states():
    """{equation id: ledger state} for this repo's records and the library's (tools/equations.py Repo). Loading the
    records evaluates recorded cases, which read library rows and record cases: the analysis's own row record
    (lib.component) and case record (_eq) are restored afterwards, so they hold only what the analysis read."""
    from lib import component as C
    used, rows, cases = dict(C._USED), {k: dict(v) for k, v in C._ROWS.items()}, list(_eq._CASES)
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        import equations as E
        return {i: e.state for i, e in E.Repo(ROOT).by_id.items()}
    finally:
        C._USED.clear(), C._USED.update(used)
        C._ROWS.clear(), C._ROWS.update(rows)
        _eq._CASES[:] = cases


def stamps_at():
    """The formula stamp source (tools/eqstamps.py source_sha): the commit of stamps/, +dirty kept, or unknown."""
    sys.path.insert(0, str(ROOT / "tools"))
    import eqstamps
    return eqstamps.source_sha(ROOT)


def compute(extra_draft=()):
    """The composite label dict (lib.label.composite) plus "formulas": [(id, state)] of the equations this run called,
    and "formula_stamps_at": the stamp source (stamps_at())."""
    from lib import label as L
    from lib import read_rows
    states = formula_states()
    ids = sorted({c["id"] for c in _eq.cases()})
    formulas = [(i, states.get(i, "NO RECORD")) for i in ids]
    unstamped = [i for i, s in formulas if s != "HUMAN_VERIFIED"]
    lab = L.composite(read_rows(), extra_draft=extra_draft, unstamped_formulas=len(unstamped))
    lab["formulas"] = formulas
    lab["formula_stamps_at"] = stamps_at()
    lab["line"] = L.line(lab)
    return lab


def _short(value):
    """A stamp source for a report line: the first 12 hex of a commit, +dirty and unknown kept."""
    base, plus, rest = value.partition("+")
    return base[:12] + plus + rest


def header_line(lab):
    return [f"- Label: **{lab['line']}** (section Label; AgentEDA-Parts `docs/spec/labels.md`)."]


def section(lab):
    """Markdown lines for the "Label" section."""
    out = ["## Label", "", f"**{lab['line']}**", "",
           "Computed by `lib.label` from the library rows this analysis read and the equation records it called; never "
           "typed. DRAFT: a draft part (quick import, footprint not VERIFIED, library check errors) or a text-derived row "
           "feeds a result. CHECKED: no draft input, but a row or formula used has no current human stamp. REVIEWED: "
           "every row and formula used is stamped. The verdicts above stay PASS or FAIL.", ""]
    if lab["reasons"]:
        out += [f"Not higher because: {'; '.join(lab['reasons'])}.", ""]
    if lab["parts"]:
        out += ["| Part | Maturity | Footprint | Why not higher |", "|---|---|---|---|"]
        out += [f"| {v} | {p['maturity']} | {p['footprint']} | {'; '.join(p['reasons']) or '-'} |"
                for v, p in sorted(lab["parts"].items())]
        out.append("")
    if lab["formulas"]:
        k = sum(s == "HUMAN_VERIFIED" for _, s in lab["formulas"])
        out += [f"Equation records called: {len(lab['formulas'])}; human-stamped: {k}.", ""]
    out += [f"Formula stamps: AgentEDA-Blocks stamps/ at {_short(lab['formula_stamps_at'])}.", ""]
    return out


def apply(lines, extra_draft=()):
    """lines with the label bullet inserted after the "- Results date:" bullet (or first) and the section appended."""
    lab = compute(extra_draft)
    at = next((i + 1 for i, x in enumerate(lines) if x.startswith("- Results date:")), 0)
    return lines[:at] + header_line(lab) + lines[at:] + section(lab)


def finalize(md_path, extra_draft=()):
    """Recompute the label over everything the run read (rows read and cases recorded after the report was written
    count too) and rewrite the report's label bullet and section when they differ; write_report renders the PDF.
    Returns the label line."""
    from analysis.md_pdf import write_report
    md = Path(md_path)
    text = md.read_text(encoding="utf-8")
    lab = compute(extra_draft)
    lines = text[:-1].split("\n") if text.endswith("\n") else text.split("\n")  # as write_report got them
    at = lines.index("## Label") if "## Label" in lines else len(lines)
    body = [header_line(lab)[0] if x.startswith("- Label: ") else x for x in lines[:at]]
    new = "\n".join(body + section(lab)) + "\n"
    if new != text:
        write_report(md, new)
    _record_stamps(md, lab["formula_stamps_at"])
    return lab["line"]


def _record_stamps(md, value):
    """The "formula_stamps_at" key of the run's values.json (design-analysis/ beside the report). finalize runs after the
    analysis wrote it, so the key is added here: the analyses keep their own values dict as it is."""
    vj = Path(md).parent / "design-analysis" / "values.json"
    if not vj.is_file():
        return
    data = json.loads(vj.read_text(encoding="utf-8"))
    if data.get("formula_stamps_at") != value:
        data["formula_stamps_at"] = value
        vj.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

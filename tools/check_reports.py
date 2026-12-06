#!/usr/bin/env python3
"""Fail-closed check of the generated bench reports. Exit 0 = pass, 1 = any violation.

Usage (repo root): python3 tools/check_reports.py [--root DIR] [--zl DIR]

For every benches/<Block>/ (with bench.zen) the committed report is regenerated into a TEMP COPY of the repo (rsync,
never into the repo) by `python3 blocks/<Block>/analysis.py` with its defaults, then compared byte for byte:
  benches/<Block>/docs/design-analysis.md
  benches/<Block>/docs/design-analysis/values.json
  benches/<Block>/docs/design-analysis/library-inputs.json   (rows read, for the library's tools/review.py)
and, for a bound block (blocks/<Block>/topology.toml; tools/bind.py checks them against the .zen and spec.md):
  benches/<Block>/docs/design-analysis/design-outputs.json   (analysis results that set instance configs)
  benches/<Block>/docs/design-analysis/account.json          (judged results, rendered into the block spec.md)
The PDF (benches/<Block>/docs/design-analysis.pdf) is not compared: it is not byte-reproducible (known finding;
check_sync.sh verifies its embedded hash of the Markdown instead).

Rules (ids for tools/known_findings.toml):
  REP-NO-BENCHES  zero benches found
  REP-GENERATE    blocks/<Block>/analysis.py missing or exits nonzero in the copy
  REP-STALE       a committed file is missing or differs from the regenerated one
  REP-VALUES      values.json missing, not valid JSON, or empty
  REP-CASES       benches/<Block>/docs/design-analysis/equation-cases.json (written by analysis/_eq.py) differs from a fresh
                  run, or the run writes one that is not committed. A block that records no cases has none: allowed.
  REP-STALE       also when values.json's formula_stamps_at is not a commit (+dirty, unknown, missing): the report was made
                  with stamps that are not in git. Otherwise the fresh run reads the stamps at that commit (git archive),
                  so a stamp-only commit leaves the committed reports byte-identical (docs/workspace.md rule 8).
Not checked (abstained): required report sections. docs/spec/analysis-report.md lists nine content topics without fixed
heading text, and the two committed reports number and word their headings differently; any heading test would be a guess.
"""

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _findings import Finding, load_allowlist, report  # noqa: E402
from check_env import default_zl  # noqa: E402

RULES = {"REP-NO-BENCHES", "REP-GENERATE", "REP-STALE", "REP-VALUES", "REP-CASES"}
CASES = "design-analysis/equation-cases.json"
COMPARED = ("design-analysis.md", "design-analysis/values.json", "design-analysis/library-inputs.json")
BOUND = ("design-analysis/design-outputs.json", "design-analysis/account.json")  # blocks with topology.toml


def compared(root, name):
    return COMPARED + (BOUND if (Path(root) / "blocks" / name / "topology.toml").is_file() else ())


def benches(root):
    return sorted(p.parent.name for p in (root / "benches").glob("*/bench.zen"))


def copy_repo(root, dest):
    cmd = ["rsync", "-a", "--exclude", ".git", "--exclude", ".pcb", "--exclude", "*.lck", "--exclude", "__pycache__",
           f"{root}/", f"{dest}/"]
    if subprocess.run(cmd, capture_output=True).returncode:
        raise SystemExit("rsync of the repo to a temp dir failed")


def check_values(path, rel):
    if not path.is_file():
        return [Finding("REP-VALUES", rel, "", "values.json missing")]
    try:
        data = json.loads(path.read_text())
    except ValueError as e:
        return [Finding("REP-VALUES", rel, "", f"not valid JSON ({e})")]
    if not data:
        return [Finding("REP-VALUES", rel, "", "values.json is empty")]
    return []


RESULTS_DATE = re.compile(rb"^- Results date: \d{4}-\d{2}-\d{2}\.$", re.M)


def _masked(path):
    """File bytes with the report's own results-date line blanked: the only content allowed to differ between runs."""
    return RESULTS_DATE.sub(b"- Results date: <masked>.", path.read_bytes())


FULL_SHA = re.compile(r"[0-9a-f]{40}")


def stamps_source(root, docs):
    """The formula_stamps_at the committed values.json records (a string), or None when absent or unreadable."""
    try:
        value = json.loads((root / docs / "design-analysis" / "values.json").read_text()).get("formula_stamps_at")
    except (OSError, ValueError, AttributeError):
        return None
    return value if isinstance(value, str) else None


def use_stamps(root, sha, tmp):
    """Replace the temp copy's stamps/ with the stamp files at commit sha (git archive): the stamps the report was made
    with (docs/workspace.md rule 8). Raises OSError when git cannot read them."""
    dest = Path(tmp) / "stamps"
    shutil.rmtree(dest, ignore_errors=True)
    r = subprocess.run(["git", "-C", str(root), "archive", sha, "stamps/"], capture_output=True)
    if r.returncode:
        raise OSError(r.stderr.decode(errors="replace").strip() or f"git archive {sha} failed")
    if r.stdout:
        with tarfile.open(fileobj=io.BytesIO(r.stdout)) as tf:
            tf.extractall(tmp, filter="data")


def run(root, zl, python=sys.executable):
    root = Path(root)
    names = benches(root)
    if not names:
        return [Finding("REP-NO-BENCHES", "benches/*/bench.zen", "", "no benches found")], 0
    findings = []
    with tempfile.TemporaryDirectory(prefix="check_reports_") as tmp:
        copy_repo(root, tmp)
        env = dict(os.environ, AGENTEDA_PARTS=str(zl), PYTHONDONTWRITEBYTECODE="1")
        for name in names:
            docs = f"benches/{name}/docs/"
            script = Path(tmp) / "blocks" / name / "analysis.py"
            findings += check_values(root / docs / "design-analysis" / "values.json", docs + "design-analysis/values.json")
            if not script.is_file():
                findings.append(Finding("REP-GENERATE", f"blocks/{name}/analysis.py", "", "analysis.py missing"))
                continue
            sha = stamps_source(root, docs)
            if not sha or not FULL_SHA.fullmatch(sha):
                findings.append(Finding("REP-STALE", docs + "design-analysis/values.json", "",
                                        f"formula stamps source is {sha or 'not recorded'}: commit the stamps (stamps/), "
                                        f"then rerun python3 blocks/{name}/analysis.py"))
                continue
            try:
                use_stamps(root, sha, tmp)
            except OSError as e:
                findings.append(Finding("REP-STALE", docs + "design-analysis/values.json", "",
                                        f"cannot read the formula stamps at {sha}: {e}"))
                continue
            for rel in compared(root, name) + (CASES,):  # remove any committed copy so a script that writes nothing cannot pass
                (Path(tmp) / docs / rel).unlink(missing_ok=True)
            r = subprocess.run([python, str(script)], cwd=tmp, env=dict(env, AGENTEDA_EQ_STAMPS_AT=sha),
                               capture_output=True, text=True)
            if r.returncode:
                findings.append(Finding("REP-GENERATE", f"blocks/{name}/analysis.py", "",
                                        f"exit {r.returncode}: {(r.stderr or r.stdout).strip().splitlines()[-1:]}"))
                continue
            for rel in compared(root, name):
                old, new = root / docs / rel, Path(tmp) / docs / rel
                if not old.is_file():
                    findings.append(Finding("REP-STALE", docs + rel, "", "committed file missing"))
                elif not new.is_file():
                    findings.append(Finding("REP-STALE", docs + rel, "", "analysis.py did not regenerate it"))
                elif _masked(old) != _masked(new):
                    findings.append(Finding("REP-STALE", docs + rel, "",
                                            f"differs from a fresh run; run python3 blocks/{name}/analysis.py and review"))
            old, new = root / docs / CASES, Path(tmp) / docs / CASES
            if old.is_file() and not new.is_file():
                findings.append(Finding("REP-CASES", docs + CASES, "", "analysis.py did not regenerate it"))
            elif new.is_file() and not old.is_file():
                findings.append(Finding("REP-CASES", docs + CASES, "", "analysis.py writes it but it is not committed"))
            elif old.is_file() and not _cases_equal(old.read_bytes(), new.read_bytes()):
                findings.append(Finding("REP-CASES", docs + CASES, "",
                                        f"differs from a fresh run; run python3 blocks/{name}/analysis.py and review"))
    return findings, len(names)


def _cases_equal(old, new, rel=1e-9, abs_=1e-12):
    """equation-cases.json holds raw floats, whose last digits differ between platforms (libm): compare the parsed
    structure with a relative tolerance (the one the case recompute uses), everything else exactly."""
    import json
    import math

    def same(x, y):
        if isinstance(x, float) or isinstance(y, float):
            return isinstance(x, (int, float)) and isinstance(y, (int, float)) and math.isclose(x, y, rel_tol=rel, abs_tol=abs_)
        if isinstance(x, dict):
            return isinstance(y, dict) and x.keys() == y.keys() and all(same(x[k], y[k]) for k in x)
        if isinstance(x, list):
            return isinstance(y, list) and len(x) == len(y) and all(same(i, j) for i, j in zip(x, y))
        return x == y

    try:
        return same(json.loads(old), json.loads(new))
    except ValueError:
        return old == new


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--zl")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    zl = Path(a.zl).resolve() if a.zl else default_zl(root)
    findings, checked = run(root, zl)
    return report("check_reports", findings, load_allowlist(root / "tools" / "known_findings.toml"), RULES, checked)


if __name__ == "__main__":
    sys.exit(main())

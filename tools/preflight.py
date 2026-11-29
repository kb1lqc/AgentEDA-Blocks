#!/usr/bin/env python3
"""Run what CI runs, before you push: one command, one verdict.

Usage (repo root): python3 tools/preflight.py [--no-schematic] [--no-tests]

Steps, in CI's order (.github/workflows/verify.yml): `tools/verify.py`; `tools/bind.py` and `tests.test_bind`; then
`tools/verify.py --schematic <bench>` per bench (needs KiCad; --no-schematic skips it and says so). Also the unit tests
(not run by CI; a failing one is a real defect). Every step runs even after a failure, so one run lists everything.
Toolchain parity: a result from a different pcb or Python than CI's proves nothing about CI, so a difference from the
workflow's PCB_VERSION or python-version prints a WARNING and the verdict reads PARITY MISMATCH, not PASS.
Exit 0 only for PASS. Output: one line per step, the last 3 lines of a failing step, one verdict line.
"""

import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WORKFLOW = REPO / ".github" / "workflows" / "verify.yml"


def workflow_pins(text):
    """(pcb tag such as 'v0.4.105' or None, python 'major.minor' or None) from the workflow text."""
    pcb = re.search(r"^\s*PCB_VERSION:\s*(v[\d.]+)", text, re.M)
    py = re.search(r"python-version:\s*[\"']?(\d+\.\d+)", text)
    return (pcb.group(1) if pcb else None, py.group(1) if py else None)


def parity(pcb_out, workflow_text, py_version=None):
    """List of mismatch descriptions between this machine's toolchain and CI's pins."""
    want_pcb, want_py = workflow_pins(workflow_text)
    have_py = py_version or f"{sys.version_info[0]}.{sys.version_info[1]}"
    found = re.search(r"(\d+\.\d+\.\d+)", pcb_out or "")
    problems = []
    if want_pcb and (not found or "v" + found.group(1) != want_pcb):
        problems.append(f"pcb {found.group(1) if found else 'not found'} here, CI pins {want_pcb}")
    if want_py and have_py != want_py:
        problems.append(f"python {have_py} here, CI uses {want_py}")
    return problems


def unit_test_modules(tests_dir):
    """tests.<name> for every tests/test_*.py except test_bind (its own step). tests/ is a namespace package here
    (no __init__.py), so `unittest discover` cannot start from it; name the modules instead."""
    return ["tests." + p.stem for p in sorted(Path(tests_dir).glob("test_*.py")) if p.stem != "test_bind"]


def run(label, cmd):
    r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True)
    ok = r.returncode == 0
    print(f"{'PASS' if ok else 'FAIL'}  {label}")
    if not ok:
        tail = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.strip()][-3:]
        for ln in tail:
            print(f"      {ln[:200]}")
    return ok


def main(argv=None):
    args = set(sys.argv[1:] if argv is None else argv)
    if args & {"-h", "--help"}:
        print(__doc__)
        return 0
    py = sys.executable
    pcb = subprocess.run(["pcb", "--version"], capture_output=True, text=True) if _has("pcb") else None
    problems = parity(pcb.stdout if pcb else "", WORKFLOW.read_text() if WORKFLOW.exists() else "")
    for p in problems:
        print(f"WARNING  toolchain differs from CI: {p}")
    results = [run("tools/verify.py", [py, "tools/verify.py"]),
               run("tools/bind.py", [py, "tools/bind.py"]),
               run("tests.test_bind", [py, "-m", "unittest", "tests.test_bind"])]
    if "--no-tests" not in args:
        mods = unit_test_modules(REPO / "tests")
        results.append(run(f"unit tests ({len(mods)} modules)", [py, "-m", "unittest", *mods]))
    if "--no-schematic" in args:
        print("SKIP  verify.py --schematic (--no-schematic): CI runs it; run it where KiCad is installed")
    else:
        for bench in sorted(p.parent.name for p in (REPO / "benches").glob("*/bench.zen")):
            results.append(run(f"tools/verify.py --schematic benches/{bench}",
                               [py, "tools/verify.py", "--schematic", f"benches/{bench}"]))
    if not all(results):
        print("PREFLIGHT FAIL")
        return 1
    if problems:
        print("PREFLIGHT PARITY MISMATCH: every step passed, but not on CI's toolchain; do not read this as a CI pass")
        return 1
    print("PREFLIGHT PASS" + (" (schematic checks skipped)" if "--no-schematic" in args else ""))
    return 0


def _has(cmd):
    from shutil import which
    return which(cmd) is not None


if __name__ == "__main__":
    sys.exit(main())

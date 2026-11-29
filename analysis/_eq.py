"""Record the equation cases of one analysis run (docs/spec/equations.md, "Use sites").

Usage in blocks/<Block>/analysis.py, where a reported or judged number is computed:

    from analysis import _eq
    x = _eq.case("eq.shunt_selfheating.rise", args={"p_w": p, "theta": th}, result=value, key="t_element_c")
    ...
    _eq.write_cases(FIG_DIR / "equation-cases.json")

`case` returns `result`, so it can wrap the call. `tools/equations.py check` recomputes every case by calling the
registered function with `args` and compares it with `result` and with values.json[key] (1e-9 relative);
`tools/check_reports.py` byte-checks the file (rule REP-CASES). The file has no timestamps and sorted keys, so a
rerun changes nothing.
"""

import json
from pathlib import Path

_CASES = []


def _plain(x):
    """JSON-ready: tuples to lists, numbers to float or int, other numeric objects (numpy scalars) through float()."""
    if isinstance(x, (list, tuple)):
        return [_plain(i) for i in x]
    if isinstance(x, dict):
        return {str(k): _plain(v) for k, v in x.items()}
    if x is None or isinstance(x, (bool, int, float, str)):
        return x
    return float(x)


def case(eq_id, args, result, key=None):
    """Record one evaluated case and return `result` unchanged."""
    _CASES.append({"id": eq_id, "args": _plain(args), "result": _plain(result), "key": key})
    return result


def reset():
    """Forget every recorded case (a notebook kernel running the analysis twice)."""
    _CASES.clear()


def cases():
    """The recorded cases, sorted by (id, key, args): the order they are written in."""
    return sorted(_CASES, key=lambda c: (c["id"], c["key"] or "", json.dumps(c["args"], sort_keys=True)))


def write_cases(path):
    """Write the cases as sorted-key JSON (no timestamps) to `path`; returns the path."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"cases": cases()}, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    return path

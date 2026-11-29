"""Resistor worst-case resistance at temperature (docs/spec/equations.md, topic home).

The ERJ-3EKF resistance relation is the library calc.py `resistance_worst` (loaded by path below); this module composes it
with the separate TCR reference temperature. Arguments are plain floats (SI, degC); no I/O.
Open item (logged, not fixed): the module-level load_calc call reads the library's calc.py at import time, outside any function body.
"""

from lib.component import ROOT as _LIB_ROOT, load_calc as _load_calc

_ERJ = _load_calc(_LIB_ROOT / "components" / "Panasonic" / "ERJ-3EKF" / "calc.py")


def erj_worst(r0, tol, tcr, t_c, t_ref_tcr):
    """ERJ-3EKF worst-case resistance: the library resistance_worst with the TCR term left out (a zero TCR makes its
    reference temperature irrelevant, so t_c is passed), times the TCR factor referenced to t_ref_tcr."""
    return _ERJ.resistance_worst(r0, tol, 0.0, t_c, t_c) * (1.0 + tcr * (t_c - t_ref_tcr))

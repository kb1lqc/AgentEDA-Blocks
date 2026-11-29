"""Shunt resistance at temperature and self-heating (docs/spec/equations.md, topic home).

The resistance, dissipation and rated-power relations are the WSK2512 library equations (calc.py of the pinned library,
loaded by path below); this module composes them. Worst case over the tolerance and TCR rows is the largest or smallest
value over the four row corners, as wca enumerates them. The self-heating rise is an ESTIMATE: theta (degC/W) is an
argument that the caller reads off the derating curve. Arguments are plain floats (SI, degC); no I/O.
Open item (logged, not fixed): the module-level load_calc calls read the library's calc.py files at import time, outside any function body.
"""

from lib.component import ROOT as _LIB_ROOT, load_calc as _load_calc

_WSK2512 = _load_calc(_LIB_ROOT / "components" / "Vishay" / "WSK2512" / "calc.py")


def r_bound(r0, tol_min, tol_max, tcr_min, tcr_max, t_c, t_ref_c, side):
    """Largest ('hi') or smallest (any other side) shunt resistance over the four tolerance and TCR corners at t_c."""
    results = [_WSK2512.resistance_worst(r0, tol, tcr, t_c, t_ref_c)
               for tol in (tol_min, tol_max) for tcr in (tcr_min, tcr_max)]
    return max(results) if side == "hi" else min(results)


def fixed_point_rise(i, theta, ta, r_of_t, stop_degc, max_iter):
    """ESTIMATE: self-consistent self-heating rise of a resistive element at ambient ta, for any resistance model. The
    rise x solves x = theta I^2 R(ta + x), where r_of_t is a callable returning the resistance (ohm) at an element
    temperature (degC). The fixed point starts from x = 0 and stops when an update is below stop_degc. Returns
    (x, converged): converged is False when max_iter updates did not get below stop_degc, and x is then the last
    iterate. Whether that is an error is the caller's decision."""
    x = 0.0
    converged = False
    for _ in range(max_iter):
        x_new = theta * i * i * r_of_t(ta + x)
        if abs(x_new - x) < stop_degc:
            x = x_new
            converged = True
            break
        x = x_new
    return x, converged


def rise(i, theta, r0, tol_min, tol_max, tcr_min, tcr_max, ta, t_ref_c, side):
    """ESTIMATE: self-consistent self-heating rise of the shunt at ambient ta. The rise x solves x = theta I^2 R(ta + x),
    with R the r_bound corner value at the element temperature; fixed_point_rise iterates it with the constants
    `stop_degc` and `max_iter`. Returns (x, resid): resid is |theta I^2 R(ta + x) - x| at the returned x, which must
    be below `resid_max_degc`."""
    x, converged = fixed_point_rise(i, theta, ta,
                                    lambda t: r_bound(r0, tol_min, tol_max, tcr_min, tcr_max, t, t_ref_c, side),
                                    1e-10, 100)
    if not converged:
        raise RuntimeError("self-heating fixed point did not converge")
    resid = abs(theta * i * i * r_bound(r0, tol_min, tol_max, tcr_min, tcr_max, ta + x, t_ref_c, side) - x)
    if not resid < 1e-3:
        raise RuntimeError(f"self-heating residual {resid} degC")
    return x, resid


def rise_at(i, theta, r0, tol_min, tol_max, tcr_min, tcr_max, ta, t_ref_c):
    """ESTIMATE: the self-heating rise (degC) at ambient ta with the worst (largest) resistance: rise() side 'hi'."""
    return rise(i, theta, r0, tol_min, tol_max, tcr_min, tcr_max, ta, t_ref_c, "hi")[0]


def t_shunt(i, theta, r0, tol_min, tol_max, tcr_min, tcr_max, ta, t_ref_c):
    """ESTIMATE: shunt element temperature (degC) at current i and ambient ta: ambient plus the worst-resistance rise."""
    return ta + rise_at(i, theta, r0, tol_min, tol_max, tcr_min, tcr_max, ta, t_ref_c)


def t_sh_band(i, theta, r0_lo, r0_hi, tol_min, tol_max, tcr_min, tcr_max, ta_min, ta_max, t_ref_c):
    """ESTIMATE: element temperature band (degC) at current i. The low end is ta_min plus the smallest-resistance rise
    (shunt value r0_lo, side 'lo'); the high end is ta_max plus the largest-resistance rise (r0_hi, side 'hi')."""
    lo = ta_min + rise(i, theta, r0_lo, tol_min, tol_max, tcr_min, tcr_max, ta_min, t_ref_c, "lo")[0]
    hi = ta_max + rise(i, theta, r0_hi, tol_min, tol_max, tcr_min, tcr_max, ta_max, t_ref_c, "hi")[0]
    return lo, hi


def t_band(i, theta, r0, tol_min, tol_max, tcr_min, tcr_max, ta_min, ta_max, t_ref_c):
    """ESTIMATE: element temperature band (degC) for one shunt value r0: t_sh_band with r0_lo = r0_hi = r0."""
    return t_sh_band(i, theta, r0, r0, tol_min, tol_max, tcr_min, tcr_max, ta_min, ta_max, t_ref_c)


def power_worst(i, r0, tol, tcr, t_c, t_ref_c):
    """Dissipation (W) at current i with the ambient resistance at t_c: P = I^2 R (WSK2512 dissipation of
    resistance_worst). Not a datasheet relation; the datasheet rates power against ambient only."""
    return _WSK2512.dissipation(i, _WSK2512.resistance_worst(r0, tol, tcr, t_c, t_ref_c))


def p_at(i, r0, tol_min, tol_max, tcr_min, tcr_max, t_c, t_ref_c):
    """Largest dissipation (W) over the four tolerance and TCR corners at ambient t_c (ambient resistance, rating basis)."""
    return max(power_worst(i, r0, tol, tcr, t_c, t_ref_c) for tol in (tol_min, tol_max) for tcr in (tcr_min, tcr_max))


def rated_at(ta_c, p70, knee_c, zero_c, derate):
    """Rated power (W) at ambient ta_c: the WSK2512 rated_power curve, times the design derate factor."""
    return _WSK2512.rated_power(ta_c=ta_c, p70=p70, knee_c=knee_c, zero_c=zero_c) * derate

"""Equations unique to the TPS48000HighSideSwitch block (docs/spec/equations.md, block home).

Pure functions: plain floats in SI units (V, A, ohm, F, s, W; temperatures in degC), plus tuples and numpy arrays where the
analysis used them (curve tables, candidate resistor arrays). Every value the analysis kept in a design global arrives as
an argument. The relations that are a library part's (WSK2512-LOW resistance, TPS48000-Q1 timer equation) are the library
calc.py functions, loaded by path below and called, not copied. The shunt self-heating fixed point is the topic equation
eq.shunt_selfheating.fixed_point_rise (equations/shunt_selfheating.py), loaded by path. The records are in equations.toml
beside this file.
Open item (logged, not fixed): the module-level load_calc and path loads read other files at import time, outside any
function body.
"""

import importlib.util as _ilu
import itertools
import math
from pathlib import Path

import numpy as np

from lib.component import ROOT as _LIB_ROOT, load_calc as _load_calc

_WSK2512_LOW = _load_calc(_LIB_ROOT / "components" / "Vishay" / "WSK2512-LOW" / "calc.py")
_TPS48000 = _load_calc(_LIB_ROOT / "components" / "TexasInstruments" / "TPS48000QDGXQ1" / "calc.py")
_GCM188 = _load_calc(_LIB_ROOT / "components" / "Murata" / "GCM188" / "calc.py")


def _load_topic(name, stem):
    path = Path(__file__).resolve().parents[2] / "equations" / f"{stem}.py"
    spec = _ilu.spec_from_file_location(name, path)
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_SHUNT = _load_topic("eq_shunt_selfheating_tps_block", "shunt_selfheating")


def r_hi(t, r0, tol, tcr, t_ref_c, bolp, bolo):
    """Highest shunt resistance at element temperature t: tolerance, TCR (sign chosen to maximise), solder BOL. Not a DS equation."""
    direction = 1.0 if t >= t_ref_c else -1.0  # TCR sign that raises the resistance: + above the reference, - below [1]
    r_tc = _WSK2512_LOW.resistance_worst(r0, tol, direction * tcr, t, t_ref_c)  # resistance with tolerance and TCR [ohm]
    with_bol_pct = r_tc + r0 * bolp  # plus the solder beginning-of-life shift, percent part [ohm]
    return with_bol_pct + bolo  # plus the solder shift, ohm part


def r_lo(t, r0, tol, tcr, t_ref_c, bolp, bolo):
    """Lowest shunt resistance at element temperature t: tolerance, TCR (sign chosen to minimise), solder BOL. Not a DS equation."""
    direction = 1.0 if t >= t_ref_c else -1.0  # TCR sign that lowers the resistance: the same sign as r_hi, tolerance negative [1]
    r_tc = _WSK2512_LOW.resistance_worst(r0, tol, direction * tcr, t, t_ref_c)  # resistance with tolerance and TCR [ohm]
    with_bol_pct = r_tc - r0 * bolp  # minus the solder beginning-of-life shift, percent part [ohm]
    return with_bol_pct - bolo  # minus the solder shift, ohm part


def sh_elem(i, theta, ta, r0, tol, tcr, t_ref_c, bolp, bolo, side):
    """Element temperature at current i and ambient ta: x = theta I^2 R(ta + x), fixed point (ESTIMATE, theta from the
    curve). R is r_hi for side 'hi' and r_lo for any other side. The iteration is the shared fixed_point_rise with this
    block's stop and cap; a rise that has not converged at the cap is used as it stands."""
    if side == "hi":
        r_of_t = lambda t: r_hi(t, r0, tol, tcr, t_ref_c, bolp, bolo)
    else:
        r_of_t = lambda t: r_lo(t, r0, tol, tcr, t_ref_c, bolp, bolo)
    rise = _SHUNT.fixed_point_rise(i, theta, ta, r_of_t, 1e-9, 400)[0]  # element rise over ambient, x = theta I^2 R(ta + x) [degC]
    return ta + rise


def trip_i_min(vmin, ta, theta, r0, tol, tcr, t_ref_c, bolp, bolo):
    """Lowest current at which V(CS) can reach V(SCP) min: highest R at the self-heated element."""
    i_start = vmin / r_hi(ta, r0, tol, tcr, t_ref_c, bolp, bolo)  # first guess: highest R at ambient, no self-heating [A]
    i = i_start  # current at the trip once the self-heating loop settles [A]
    for _ in range(400):
        i_new = vmin / r_hi(sh_elem(i, theta, ta, r0, tol, tcr, t_ref_c, bolp, bolo, "hi"), r0, tol, tcr, t_ref_c, bolp, bolo)  # trip current for the element temperature at the present i [A]
        if abs(i_new - i) < 1e-12:
            break
        i = i_new  # the next pass uses the new current [A]
    return i


def trip_i_max(vmax, ta, theta, r0, tol, tcr, t_ref_c, bolp, bolo):
    """Highest current at which V(CS) stays below V(SCP) max: lowest R at its self-heated element (low-R heating)."""
    i_start = vmax / r_lo(ta, r0, tol, tcr, t_ref_c, bolp, bolo)  # first guess: lowest R at ambient, no self-heating [A]
    i = i_start  # current at the trip once the self-heating loop settles [A]
    for _ in range(400):
        i_new = vmax / r_lo(sh_elem(i, theta, ta, r0, tol, tcr, t_ref_c, bolp, bolo, "lo"), r0, tol, tcr, t_ref_c, bolp, bolo)  # trip current for the element temperature at the present i [A]
        if abs(i_new - i) < 1e-12:
            break
        i = i_new  # the next pass uses the new current [A]
    return i


def shunt_power(i, r):
    """Dissipation (W) in a shunt of resistance r at current i: P = I^2 R. Not a DS equation. The same relation as the
    library dissipation, with the square taken as i ** 2 (kept so the reported numbers stay bit-identical)."""
    return i ** 2 * r


def vsense_op_max_v(v_v):
    """The shunt voltage at the design current rounded UP to 0.1 mV (the v_shunt_across design output), in V. Not a DS equation."""
    return math.ceil(v_v * 1e4) / 1e4


def vsense_max_v(v_v):
    """The self-heated worst sense voltage rounded UP to 0.1 mV (the vsense_max configuration), in V. Not a DS equation."""
    return math.ceil(round(v_v * 1e4, 6)) / 1e4


def rdamp_dc_v(v_c1_max_v, ir_ohm, r2_ohm):
    """DC voltage across the damping resistor R2 (design output v_rdamp_across): C1 blocks DC, so only its leakage current
    (V(C1) / IR) flows through R2. Rounded UP to 0.1 uV, and never below 0.1 uV. Not a DS equation."""
    i_leak = v_c1_max_v / ir_ohm  # leakage current of C1 at its maximum voltage [A]
    v_rdamp = math.ceil(i_leak * r2_ohm * 1e7) / 1e7  # its drop across R2, rounded up to 0.1 uV [V]
    return max(1e-7, v_rdamp)


def rds8(tj, rds10, g25, g175, norm):
    """Rds(on) at the minimum gate drive 8.24 V and junction temperature tj. ESTIMATE, not a DS equation: the bounded 10 V
    row `rds_on_10v` max x the Tj curve (Diagram 10, typical) x the typical-ratio g = Rds(8.24 V)/Rds(10 V) interpolated
    between 25 and 175 degC. Only the 10 V maximum is a bound. norm is the curve as (Tj, normalised Rds) pairs."""
    tc = min(max(tj, 25.0), 175.0)  # junction temperature held inside the 25 to 175 degC span of the ratio [degC]
    g = g25 + (g175 - g25) * (tc - 25.0) / 150.0  # Rds(8.24 V) / Rds(10 V), interpolated between 25 and 175 degC [1]
    xs, ys = zip(*norm)
    curve = float(np.interp(tj, xs, ys))  # normalised Rds from the temperature curve (Diagram 10, typical) [1]
    return rds10 * curve * g


def tj_steady(i, ta, rthja, rds10, g25, g175, norm):
    """Self-consistent Tj = ta + RthJA I^2 Rds8(Tj) (bisection). ESTIMATE through rds8."""
    f = lambda t: ta + rthja * i * i * rds8(t, rds10, g25, g175, norm) - t  # heating minus temperature: zero at the self-consistent Tj [degC]
    lo, hi = ta, 1000.0
    if f(lo) <= 0:
        return lo
    for _ in range(200):
        mid = 0.5 * (lo + hi)  # bisection midpoint of the Tj bracket [degC]
        lo, hi = (mid, hi) if f(mid) > 0 else (lo, mid)
    return 0.5 * (lo + hi)


def zth_v(t, zt_t, zt_z, rthjc):
    """ZthJC step response (ESTIMATE, DS Diagram 5 single-pulse curve rows): log-log between rows; below 10 us the 10 us
    value; from 100 ms the RthJC max. Vectorised in t."""
    zt_t, zt_z = np.asarray(zt_t, float), np.asarray(zt_z, float)
    t = np.asarray(t, float)  # time samples [s]
    out = np.zeros_like(t)  # zero for t <= 0, the step has not started [K/W]
    pos = t > 0  # times after the step starts
    tt = np.clip(t[pos], zt_t[0], None)  # times below the first curve row use that row [s]
    z = np.exp(np.interp(np.log(tt), np.log(zt_t), np.log(zt_z)))  # log-log interpolation between the curve rows [K/W]
    out[pos] = np.where(tt >= zt_t[-1], rthjc, z)
    return out


def _loglog(pts, x):
    xs = [p[0] for p in pts]
    i = min(max(int(np.searchsorted(xs, x, side="right")) - 1, 0), len(xs) - 2)
    (x0, y0), (x1, y1) = pts[i], pts[i + 1]
    return y0 * (x / x0) ** (math.log(y1 / y0) / math.log(x1 / x0))


def soa_rect(table, lay, vds, tp):
    """ID limit (ESTIMATE, curve rows, typical only) at VDS for pulse width tp: log-log in VDS per line, then log-log in tp
    between the bracketing lines that cover VDS. Returns (ID or None, note)."""
    avail = []  # (pulse width, current limit) of every SOA line that covers VDS [s, A]
    for w, lab, _ in lay:
        pts = table.get(lab)  # the (VDS, ID) points of this SOA line, none when the table has no such line [V, A]
        if pts is None or w == math.inf or vds < pts[0][0] or vds > pts[-1][0]:
            continue
        avail.append((w, _loglog(pts, vds)))
    if not avail:
        return None, "no line covers VDS"
    if tp <= avail[0][0]:
        return avail[0][1], "shorter than the first line: first line used"
    if tp >= avail[-1][0]:
        if tp > 10 * avail[-1][0]:
            return None, "pulse more than a decade longer than the longest line covering VDS: not applicable"
        return avail[-1][1], "within a decade beyond the last finite line: that line used"
    for (w0, y0), (w1, y1) in zip(avail, avail[1:]):
        if w0 <= tp <= w1:
            return _loglog([(w0, y0), (w1, y1)], tp), "log-log between lines"
    raise AssertionError


def ramp_power(vb, s, load, t, i_des, cl):
    """Power and FET current during the ramp (vectorised in t): constant-current or resistive load from t = 0."""
    t = np.asarray(t, float)  # time samples [s]
    vout = np.minimum(s * t, vb)  # output voltage: the slew ramp, capped at the bus voltage [V]
    iload = i_des * np.ones_like(t) if load == "CC" else i_des * vout / vb  # load current: constant or resistive [A]
    i = iload + cl * s  # plus the current charging the load capacitance [A]
    return (vb - vout) * i, i


def run_case(vb, s, load, base, i_des, cl, rds10, g25, g175, norm, zt_t, zt_z, rthjc, n=200, m=200):
    """Causal superposition Tj(t) = base + sum dP_k ZthJC(t - t_k) (ESTIMATE; step response = single-pulse curve). Ramp: P per
    step is the maximum of its end values. After the ramp the FET carries the design current: P = I^2 Rds8(Tj).
    Returns (peak Tj, largest step power)."""
    T = vb / s  # ramp time [s]
    edges = np.linspace(0.0, T, n + 1)  # n equal steps across the ramp [s]
    p_edge = ramp_power(vb, s, load, edges, i_des, cl)[0]  # power at each step edge [W]
    p_step = np.maximum(p_edge[:-1], p_edge[1:])  # power per step: the larger end value [W]
    ts = list(edges[:-1])  # start time of each power step [s]
    dp = list(np.diff(np.concatenate([[0.0], p_step])))  # power change at each step [W]
    tj_pk, pprev, tj = base, p_step[-1], base
    for k in range(n):
        tj = base + float(np.dot(dp[: k + 1], zth_v(edges[k + 1] - np.array(ts[: k + 1]), zt_t, zt_z, rthjc)))  # junction temperature at the end of this ramp step: base plus the superposed responses [degC]
        tj_pk = max(tj_pk, tj)  # peak junction temperature so far [degC]
    tprev = T  # time of the last power step so far: the end of the ramp [s]
    for k in range(1, m + 1):
        t1 = T + 1e-6 * (1e6 ** (k / m))  # end time of this post-ramp step, log-spaced from 1 us after the ramp [s]
        pss = i_des ** 2 * rds8(tj, rds10, g25, g175, norm)  # steady power at the design current, Rds(on) at the latest Tj [W]
        ts.append(tprev)
        dp.append(pss - pprev)
        pprev = pss  # power of the step just added, for the next change [W]
        tj = base + float(np.dot(dp, zth_v(t1 - np.array(ts), zt_t, zt_z, rthjc)))  # junction temperature at t1: base plus all superposed responses [degC]
        tj_pk = max(tj_pk, tj)  # peak junction temperature so far [degC]
        tprev = t1  # start time of the next step [s]
    return tj_pk, float(p_step.max())


def evaluate(vb, s, load, base, tjmax, i_des, cl, rds10, g25, g175, norm, zt_t, zt_z, rthjc, soa125, lay125, soa25, lay25):
    """One turn-on case at bus voltage vb and ramp slew s: peak Tj (run_case), the equivalent SOA current against the
    TC 125 degC and 25 degC curves (soa_rect at the ramp time), peak current, ramp energy and the pass flags. Returns
    (tj, pmax, ieq, r125, r25, ipk, energy, ok_tj, ok_soa, ok_soa25)."""
    T = vb / s  # ramp time [s]
    tj, pmax = run_case(vb, s, load, base, i_des, cl, rds10, g25, g175, norm, zt_t, zt_z, rthjc)  # peak Tj and largest step power from run_case [degC]
    ts_ = np.linspace(0, T, 4001)  # fine time grid across the ramp [s]
    pk, ik = ramp_power(vb, s, load, ts_, i_des, cl)
    pmax = max(pmax, float(pk.max()))  # largest power, also over a fine time grid [W]
    ieq = pmax / vb  # equivalent SOA current at the bus voltage [A]
    r125, n125 = soa_rect(soa125, lay125, vb, T)  # SOA limit on the 125 degC curve at the ramp time [A]
    r25, n25 = soa_rect(soa25, lay25, vb, T)  # SOA limit on the 25 degC curve at the ramp time [A]
    energy = float(np.sum(0.5 * (pk[:-1] + pk[1:]) * np.diff(ts_)))  # energy of the ramp, trapezoid rule [J]
    ok_tj, ok_soa = tj <= tjmax, (r125 is not None) and ieq <= r125
    return tj, pmax, ieq, r125, r25, float(ik.max()), energy, ok_tj, ok_soa, (r25 is not None) and ieq <= r25


def largest_pass(vbs, oks):
    """Largest grid VBUS such that every grid point from the first up to it passes (contiguous). None if the first fails."""
    last = None  # largest passing voltage so far; none until the first point passes [V]
    for vb, ok in zip(vbs, oks):
        if not ok:
            break
        last = vb  # this grid voltage passes, so it is the largest passing one so far [V]
    return last


def tsc_eq8(c, r, i):
    """Latch-off delay tSC from DS eq. 8, solved for tSC: eq. 8 is linear in tSC, so tSC = C / ctmr_latch(tSC = 1 s)."""
    c_per_s = _TPS48000.ctmr_latch(1.0, r, i)  # TMR capacitance that gives a 1 s delay, from DS eq. 8 [F]
    return c / c_per_s  # the delay is linear in C [s]


def tsc_ext(c, r, i, v):
    """Not a DS equation: eq. 8 with the TMR threshold V(TMR_SC) as a variable instead of the printed 1.1 V."""
    v_fraction = v / (r * i)  # threshold as a fraction of the full ramp voltage r i [1]
    return c * r * math.log(1.0 / (1.0 - v_fraction))  # delay, DS eq. 8 with V(TMR_SC) as a variable [s]


def tj_fault_end(i, z, tj0, rds10, g25, g175, norm):
    """Tj at the end of the fault: Tj = Tj0 + I^2 Z Rds8(Tj) (fixed point, damped). FET assumed fully enhanced (ESTIMATE)."""
    t = tj0  # first guess: the start temperature [degC]
    for _ in range(3000):
        tn = tj0 + i * i * z * rds8(t, rds10, g25, g175, norm)  # next Tj estimate: start temperature plus I^2 Z Rds8 at the present Tj [degC]
        if tn > 2000.0 or abs(tn - t) < 1e-9:
            return tn
        t = 0.5 * (t + tn)  # damped update toward the new estimate [degC]
    return t


def i_fault_limit(z, tj0, tjmax, rds10, g25, g175, norm):
    """Fault current at which the Tj at the end of the fault reaches tjmax (bisection on tj_fault_end between 0 and 5000 A)."""
    lo, hi = 0.0, 5000.0
    for _ in range(100):
        mid = 0.5 * (lo + hi)  # bisection midpoint of the fault-current bracket [A]
        lo, hi = (mid, hi) if tj_fault_end(mid, z, tj0, rds10, g25, g175, norm) <= tjmax else (lo, mid)
    return lo


def e_aval(l, i, vb, vbr):
    """Not a DS equation: ideal-clamp avalanche energy E = 0.5 L I^2 x V(BR)/(V(BR) - VBUS) (clamp at V(BR) min, loop inductance
    L only; energy stored in the load and PSU capacitance excluded)."""
    stored = 0.5 * l * i * i  # energy stored in the loop inductance [J]
    return stored * vbr / (vbr - vb)  # ideal clamp at V(BR): the clamp adds the factor V(BR) / (V(BR) - VBUS) [J]


def slew_rate(vbst, c1, r1):
    """Gate ramp slew rate dV/dt of BUS_OUT: DS eq. 3 solved for IINRUSH / CLOAD: 0.63 V(BST-SRC) / (R1 C1)."""
    return 0.63 * vbst / (r1 * c1)


def nodes(vin, r1, r2, r3, iu, io):
    """KCL at the EN/UVLO and OV nodes of the ladder BUS_IN - r1 - EN/UVLO - r2 - OV - r3 - GND (iu, io: current drawn out
    of the node into the pin). Arrays allowed. Returns (V(EN/UVLO), V(OV))."""
    a, b, c = 1 / r1, 1 / r2, 1 / r3  # conductances of the three ladder resistors [S]
    m11, m12, m21, m22 = a + b, -b, b, -(b + c)
    q1, q2 = a * vin - iu, io
    det = m11 * m22 - m12 * m21  # determinant of the two node equations [S^2]
    return (q1 * m22 - m12 * q2) / det, (m11 * q2 - m21 * q1) / det


def trip_vin(vth, node, r, iu, io):
    """Bus voltage at which the EN/UVLO node ('u') or the OV node (any other) reaches the threshold vth, with the ladder r =
    (r1, r2, r3) and the pin currents iu, io. The node voltages are linear in the bus voltage, so two evaluations fix it."""
    v0, v1 = nodes(0.0, *r, iu, io), nodes(1.0, *r, iu, io)  # node voltages at a 0 V and a 1 V bus
    k = 0 if node == "u" else 1  # which node: EN/UVLO or OV
    return (vth - v0[k]) / (v1[k] - v0[k])  # bus voltage where the node reaches vth: linear in the bus voltage [V]


def windows(r1, r2, r3, f_lo, f_hi, uvr, uvf, ovr, ovf, i_en, i_ov):
    """(min, max) of the four trips (UVLO rising, UVLO falling, OV rising, OV falling) over all corners: each ladder resistor at
    f_lo and f_hi times its value, each pin leakage at both signs, each threshold at its minimum and maximum. r1..r3 may be
    numpy arrays (candidates). Returns ((uvr_min, uvr_max), (uvf_min, uvf_max), (ovr_min, ovr_max), (ovf_min, ovf_max))."""
    r1, r2, r3 = (np.asarray(x, float) for x in (r1, r2, r3))
    acc = {k: [None, None] for k in ("uvr", "uvf", "ovr", "ovf")}  # running (min, max) of each of the four trips [V]
    ths = {"uvr": ("u", uvr), "uvf": ("u", uvf), "ovr": ("o", ovr), "ovf": ("o", ovf)}  # which node and which threshold rows each trip uses
    for f in itertools.product((f_lo, f_hi), repeat=3):
        r = (r1 * f[0], r2 * f[1], r3 * f[2])  # ladder resistors at this corner [ohm]
        for su, so in itertools.product((-1, 1), repeat=2):
            for name, (node, par) in ths.items():
                for vth in par:
                    v = trip_vin(vth, node, r, su * i_en, so * i_ov)  # bus voltage of this trip at this corner [V]
                    lo, hi = acc[name]
                    acc[name][0] = v if lo is None else np.minimum(lo, v)
                    acc[name][1] = v if hi is None else np.maximum(hi, v)
    return acc["uvr"], acc["uvf"], acc["ovr"], acc["ovf"]


def pin_voltages(vbus, r_div, rf_lo, rf_hi, i_en, i_ov):
    """EN/UVLO and OV node voltages and R_top dissipation at a bus voltage, over all corners and leakage signs.
    Returns ((EN min, EN max), (OV min, OV max), largest R_top power, largest R_top voltage)."""
    vu, vo, pr = [], [], []
    for f in itertools.product((rf_lo, rf_hi), repeat=3):
        r = tuple(x * y for x, y in zip(r_div, f))  # ladder resistors at this corner: each divider value times its factor [ohm]
        for su, so in itertools.product((-1, 1), repeat=2):
            a, b = nodes(vbus, *r, su * i_en, so * i_ov)
            vu.append(a)
            vo.append(b)
            pr.append(((vbus - a) ** 2 / r[0], vbus - a))
    return (min(vu), max(vu)), (min(vo), max(vo)), max(p[0] for p in pr), max(p[1] for p in pr)


def cap_factors(dielectric, tol_min, tol_max, tc_min, tc_max, ta_max, d_min, d_max):
    """(low, high) capacitance factors of a catalog part over the ambient range: tolerance x temperature. Not a DS equation.
    X7R: tolerance and the full-range tc (+/-15 %, DS p.2) as fractions (library capacitance_worst_pct). C0G: tolerance and
    the 25 to 125 degC coefficient (library capacitance_worst_ppm, dt = 0 to 15 for ta_max up to 40 degC); below 25 degC the
    coefficient is not printed, so the Table A drift row at -10 degC (d_min, d_max; unused for X7R) bounds the 5 to 25 degC
    segment (ESTIMATE: monotonic drift between the printed points assumed)."""
    if dielectric == "X7R":
        lo = _GCM188.capacitance_worst_pct(1.0, tol_min, tc_min)  # X7R low factor: tolerance and the full-range tc [1]
        hi = _GCM188.capacitance_worst_pct(1.0, tol_max, tc_max)  # X7R high factor: tolerance and the full-range tc [1]
        return lo, hi
    hot_lo = _GCM188.capacitance_worst_ppm(1.0, tol_min, tc_min, ta_max - 25.0)  # C0G low factor at the hot end: tolerance and coefficient [1]
    hot_hi = _GCM188.capacitance_worst_ppm(1.0, tol_max, tc_max, ta_max - 25.0)  # C0G high factor at the hot end [1]
    lo = min(hot_lo, (1 + tol_min) * (1 + d_min))  # low factor: the lower of the hot end and the -10 degC drift bound [1]
    hi = max(hot_hi, (1 + tol_max) * (1 + d_max))  # high factor: the higher of the hot end and the -10 degC drift bound [1]
    return lo, hi


def vgs_range_v(v_off_max, v_on_max, v_bst_max):
    """V(G) - V(S) range (design output v_vgs): PD pulls the gate to SRC (0 V); the upper end is the highest charge-pump row
    (the largest of the OFF maximum, the ON maximum and the full-scope window maximum). Not a DS equation."""
    return 0.0, max(v_off_max, v_on_max, v_bst_max)


def cs_pair_range_v(i_fault, r_fault):
    """CS+ to CS- range (design output v_abs_cs_pair): the fault current in both directions times the highest shunt
    resistance, (-V, +V). Not a DS equation."""
    v = i_fault * r_fault  # fault current through the highest shunt resistance [V]
    return -v, v


def vds_range_v(vsd_max, vbus_hi):
    """V(D) - V(S) range in operation (design output v_vds_rating): the body-diode drop in reverse (-vsd max) up to the bus
    maximum with the output at 0 V. The turn-off avalanche transient is excluded. Not a DS equation."""
    return -vsd_max, vbus_hi

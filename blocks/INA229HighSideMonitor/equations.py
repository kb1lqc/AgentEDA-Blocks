"""Equations unique to the INA229HighSideMonitor block (docs/spec/equations.md, block home).

Pure functions: plain floats in SI units (V, A, ohm; mV where the name says so; temperatures in degC). The relations
that are a library part's (WSK2512 resistance, INA229 current error, ERJ-3EKF resistance) are the library calc.py
functions, loaded by path below and called, not copied. The records are in equations.toml beside this file.
Open item (logged, not fixed): the module-level load_calc calls read the library's calc.py files at import time, outside any function body.
"""

import math

from lib.component import ROOT as _LIB_ROOT, load_calc as _load_calc

_WSK2512 = _load_calc(_LIB_ROOT / "components" / "Vishay" / "WSK2512" / "calc.py")
_INA229 = _load_calc(_LIB_ROOT / "components" / "TexasInstruments" / "INA229AIDGS" / "calc.py")
_ERJ = _load_calc(_LIB_ROOT / "components" / "Panasonic" / "ERJ-3EKF" / "calc.py")


def vsense_round_up_mv(vs_v):
    """Self-heated worst sense voltage rounded UP to the 0.1 mV step of the bench vsense_max configuration, in mV."""
    return math.ceil(round(vs_v * 1e4, 6)) / 10


def vsense_max_v(vs_v):
    """The vsense_max configuration limit in V: vsense_round_up_mv of the sense voltage, divided by 1000."""
    return vsense_round_up_mv(vs_v) / 1e3


def fs_error(i_true, r_nom, r_tol, r_tcr, t_c, gserr, gs_drift, vos25, vos_drift, cal_gain, t_ref_c):
    """Measured minus true current (A), ambient only (shunt and INA229 both at t_c).

    Derivation: R_act = resistance_worst(r_nom, r_tol, r_tcr, t_c, t_ref_c) (shunt tolerance and TCR). The shunt carries
    i_true and develops V = i_true x R_act, so i_seen = i_true x R_act / r_nom is the current the r_nom calibration would
    report for that voltage. SHUNT_CAL is an integer, so the register scale is off by cal_gain = SHUNT_CAL / raw
    (1.0 when raw is an integer); i_seen is scaled by it. The INA229 reading is then the INA229 current_error (DS
    gain and offset terms, SPEC recipe step 2) evaluated at i_seen.
    Error = (i_seen - i_true) + current_error(i_seen, r_nom, vos25, vos_drift, gserr, gs_drift, t_c).
    Multilinearity: R_act is linear in t_c and current_error is linear in t_c, so the error is QUADRATIC in t_c: wca
    corners alone are not exact, and the caller samples interior points (SAMPLES).
    i_true: A. r_nom: ohm. r_tol: fraction. r_tcr: 1/degC. t_c: degC. gserr: fraction. gs_drift: 1/degC. vos25: V.
    vos_drift: V/degC. cal_gain: unitless. t_ref_c: degC. Returns: A (signed; positive = reads high)."""
    r_act = _WSK2512.resistance_worst(r_nom, r_tol, r_tcr, t_c, t_ref_c)
    i_seen = i_true * r_act / r_nom * cal_gain
    return (i_seen - i_true) + _INA229.current_error(i_seen, r_nom, vos25, vos_drift, gserr, gs_drift, t_c)


def fs_error_sh(i_true, r_nom, r_tol, r_tcr, t_sh, t_amb, gserr, gs_drift, vos25, vos_drift, cal_gain, t_ref_c):
    """fs_error with self-heating (ESTIMATE). The shunt resistance is evaluated at the shunt element temperature t_sh,
    and the INA229 gain and offset drift at the ambient t_amb. Same derivation as fs_error otherwise.
    Multilinearity: t_sh enters R_act linearly and t_amb enters the INA229 gain and offset linearly, and no variable
    appears squared. The function is therefore MULTILINEAR in the two separate temperatures (t_sh, t_amb), so wca
    corners are exact (checked with interior samples in the analysis).
    i_true: A. r_nom: ohm. r_tol: fraction. r_tcr: 1/degC. t_sh, t_amb, t_ref_c: degC. Returns: A (signed)."""
    r_act = _WSK2512.resistance_worst(r_nom, r_tol, r_tcr, t_sh, t_ref_c)
    i_seen = i_true * r_act / r_nom * cal_gain
    return (i_seen - i_true) + _INA229.current_error(i_seen, r_nom, vos25, vos_drift, gserr, gs_drift, t_amb)


def meas_i(i_true, r_nom, t_ref_c, tau, alpha, s_abs, t_el, t_amb, gserr, gs_drift, vos25, vos_drift, cal_gain=1.0):
    """INA229 current reading (A) before any calibration, for true current i_true. The shunt is
    resistance_worst(r_nom, tau, alpha, t_el, t_ref_c) + s_abs (initial tolerance, TCR at element temperature t_el,
    solder-heat shift). The INA229 gain and offset are current_error at ambient t_amb (DS p.5 terms). cal_gain: SHUNT_CAL
    scale. Returns: A (positive = reads high)."""
    r_act = _WSK2512.resistance_worst(r_nom, tau, alpha, t_el, t_ref_c) + s_abs
    i_seen = i_true * r_act / r_nom * cal_gain
    return i_seen + _INA229.current_error(i_seen, r_nom, vos25, vos_drift, gserr, gs_drift, t_amb)


def fs_uncal_error(i_true, r_nom, t_ref_c, tau, alpha, s_abs, t_sh, t_amb, gserr, gs_drift, vos25, vos_drift, cal_gain):
    """Uncalibrated BOL error (A), measured minus true. No calibration, so every term of meas_i stays.
    Returns: A (positive = reads high)."""
    return meas_i(i_true, r_nom, t_ref_c, tau, alpha, s_abs, t_sh, t_amb, gserr, gs_drift, vos25, vos_drift, cal_gain) - i_true


def fs_cal_error(i_true, r_nom, t_ref_c, cal_i, cal_ta, tau, alpha, s_abs, t_cal, t_sh, t_amb, gserr, gs_drift, vos25,
                 vos_drift, e_ref, q_cal):
    """Calibrated BOL error (A) after ONE-POINT GAIN calibration at cal_i and ambient cal_ta.

    At calibration the unit reads m_cal = meas_i(cal_i; element t_cal, ambient cal_ta) + q_cal (q_cal: 1 LSB quantisation
    of that reading). The reference is cal_i x (1 + e_ref). One gain k = cal_i (1 + e_ref) / m_cal is written, so the
    operating reading is k x meas_i(i_true; element t_sh, ambient t_amb) and the error is that minus i_true.

    What the gain absorbs, exactly: a term that scales the whole reading by the same factor at the cal point is removed.
    The shunt tolerance, the solder-heat shift, GSERR and the SHUNT_CAL rounding are such terms (they cancel in k x m / i,
    residual 0). What remains: e_ref; the shunt TCR between the operating element temperature and the cal element
    temperature; the INA229 gain drift relative to cal_ta; the offset drift; and the offset away from the cal point.
    The offset is NOT a gain: Vos/R adds a fixed current, so its share of the reading is Vos/(i R) at i and Vos/(cal_i R)
    at the cal point. The gain fixes only the share at cal_i, leaving Vos/(i R) - Vos/(cal_i R) at other currents.
    The 1 LSB of the operating reading is added outside this function (the stack-up totals).
    Returns: A (positive = reads high)."""
    m_cal = meas_i(cal_i, r_nom, t_ref_c, tau, alpha, s_abs, t_cal, cal_ta, gserr, gs_drift, vos25, vos_drift) + q_cal
    k = cal_i * (1.0 + e_ref) / m_cal
    return k * meas_i(i_true, r_nom, t_ref_c, tau, alpha, s_abs, t_sh, t_amb, gserr, gs_drift, vos25, vos_drift) - i_true


def vbus_error(v_true, vos_bus, vos_bus_drift, vos_bus_psrr, dvs, gberr, gb_drift, t_c):
    """Bus-voltage measurement error, measured minus true (V).

    Derivation: measured = v_true x (1 + gberr + gb_drift x (T - 25)) + vos_bus + vos_bus_drift x (T - 25)
                           + vos_bus_psrr x dVS
    where gberr = GBERR (DS p.5, VBUS voltage gain error), gb_drift = GB_DRFT (DS p.5), vos_bus = Vos_bus at 25 degC
    (DS p.5), vos_bus_drift = dVos/dT for VBUS (DS p.5), vos_bus_psrr = VBUS offset vs VS (DS p.5, mV/V converted to a
    fraction by the loader) and dVS = VS deviation from the PSRR reference, V. The linear-in-T temperature recipe is
    SPEC step 2. The result is multilinear in the wca inputs, so corners are exact.
    v_true: V. vos_bus, vos_bus_drift: V, V/degC. vos_bus_psrr: V/V. dvs: V. gberr, gb_drift: fraction, 1/degC.
    t_c: degC. Returns: V (signed; positive = reads high)."""
    gain = gberr + gb_drift * (t_c - 25.0)
    measured = v_true * (1.0 + gain) + vos_bus + vos_bus_drift * (t_c - 25.0) + vos_bus_psrr * dvs
    return measured - v_true


def power_error(i_true, v_true, r_nom, r_tol, r_tcr, gserr, gs_drift, vos25, vos_drift, cal_gain, lsb_i, vos_bus,
                vos_bus_drift, gberr, gb_drift, lsb_v, t_c, t_ref_c):
    """Fractional error of the INA229 power reading P = V x I, from the current error and the bus-voltage error combined
    at one shared ambient t_c.

    Derivation: the current reading is i_true + e_I, with e_I = fs_error (shunt tolerance and TCR, gain, offset, SHUNT_CAL
    scale; SPEC recipe step 2) + lsb_i. The bus reading is v_true + e_V, with e_V = vbus_error (gain, offset, drift;
    PSRR term excluded, typical only) + lsb_v. The power reading is (i_true + e_I) x (v_true + e_V), so the fractional
    error is (1 + e_I / i_true)(1 + e_V / v_true) - 1. Both errors are quadratic in t_c (the TCR and drift products), so
    the caller takes the min and max over the power temperature points as well as the corners.
    i_true: A. v_true: V. t_c, t_ref_c: degC. Returns: fraction (signed; positive = reads high)."""
    e_i = fs_error(i_true, r_nom, r_tol, r_tcr, t_c, gserr, gs_drift, vos25, vos_drift, cal_gain, t_ref_c) + lsb_i
    e_v = vbus_error(v_true, vos_bus, vos_bus_drift, 0.0, 0.0, gberr, gb_drift, t_c) + lsb_v
    return (i_true + e_i) * (v_true + e_v) / (i_true * v_true) - 1.0


def erj_r_worst(r0, tol, tcr, t_c, t_ref_tol, t_ref_tcr):
    """ERJ-3EKF worst-case resistance: the library resistance_worst with the TCR term left out (tolerance referenced to
    t_ref_tol), times the TCR factor referenced to t_ref_tcr."""
    return _ERJ.resistance_worst(r0, tol, 0.0, t_c, t_ref_tol) * (1.0 + tcr * (t_c - t_ref_tcr))

"""Equations unique to the INA229HighSideMonitor block (docs/spec/equations.md, block home).

Pure functions: plain floats in SI units (V, A, ohm; mV where the name says so; temperatures in degC). The relations
that are a library part's (WSK2512 resistance, INA229 current error) are the library calc.py
functions, loaded by path below and called, not copied. The records are in equations.toml beside this file.
Open item (logged, not fixed): the module-level load_calc calls read the library's calc.py files at import time, outside any function body.
"""

import math

from lib.component import ROOT as _LIB_ROOT, load_calc as _load_calc

_WSK2512 = _load_calc(_LIB_ROOT / "components" / "Vishay" / "WSK2512" / "calc.py")
_INA229 = _load_calc(_LIB_ROOT / "components" / "TexasInstruments" / "INA229AIDGS" / "calc.py")


def vsense_round_up_mv(vs_v):
    """Self-heated worst sense voltage rounded UP to the 0.1 mV step of the bench vsense_max configuration, in mV."""
    return math.ceil(round(vs_v * 1e4, 6)) / 10


def vsense_max_v(vs_v):
    """The vsense_max configuration limit in V: vsense_round_up_mv of the sense voltage, divided by 1000."""
    return vsense_round_up_mv(vs_v) / 1e3


def fs_error(i_true, r_nom, r_tol, r_tcr, t_c, gserr, gs_drift, vos25, vos_drift, cal_gain, t_ref_c):
    """Measured minus true current (A), shunt and INA229 both at ambient t_c. Error = shunt error + INA229 error.
    The error is quadratic in t_c, so the caller samples interior temperatures as well as the corners."""
    shunt_r = _WSK2512.resistance_worst(r_nom, r_tol, r_tcr, t_c, t_ref_c)  # shunt resistance with tolerance and TCR [ohm]
    i_seen = i_true * shunt_r / r_nom * cal_gain  # current the r_nom calibration reports for that shunt [A]
    shunt_error = i_seen - i_true  # error from shunt tolerance, TCR and SHUNT_CAL rounding [A]
    ina229_error = _INA229.current_error(i_seen, r_nom, vos25, vos_drift, gserr, gs_drift, t_c)  # INA229 gain and offset error at t_c [A]
    return shunt_error + ina229_error


def fs_error_sh(i_true, r_nom, r_tol, r_tcr, t_sh, t_amb, gserr, gs_drift, vos25, vos_drift, cal_gain, t_ref_c):
    """fs_error with self-heating (ESTIMATE): the shunt resistance is taken at the element temperature t_sh, the INA229
    gain and offset at ambient t_amb. Multilinear in (t_sh, t_amb), so wca corners are exact."""
    shunt_r = _WSK2512.resistance_worst(r_nom, r_tol, r_tcr, t_sh, t_ref_c)  # shunt resistance at the element temperature [ohm]
    i_seen = i_true * shunt_r / r_nom * cal_gain  # current the r_nom calibration reports for that shunt [A]
    shunt_error = i_seen - i_true  # error from shunt tolerance, TCR and SHUNT_CAL rounding [A]
    ina229_error = _INA229.current_error(i_seen, r_nom, vos25, vos_drift, gserr, gs_drift, t_amb)  # INA229 gain and offset error at ambient [A]
    return shunt_error + ina229_error


def meas_i(i_true, r_nom, t_ref_c, tau, alpha, s_abs, t_el, t_amb, gserr, gs_drift, vos25, vos_drift, cal_gain=1.0):
    """INA229 current reading (A) before any calibration, for true current i_true (positive = reads high)."""
    shunt_r_tc = _WSK2512.resistance_worst(r_nom, tau, alpha, t_el, t_ref_c)  # shunt resistance with tolerance and TCR at the element temperature [ohm]
    shunt_r = shunt_r_tc + s_abs  # plus the solder-heat shift [ohm]
    i_seen = i_true * shunt_r / r_nom * cal_gain  # current the r_nom calibration reports for that shunt [A]
    ina229_error = _INA229.current_error(i_seen, r_nom, vos25, vos_drift, gserr, gs_drift, t_amb)  # INA229 gain and offset error at ambient [A]
    return i_seen + ina229_error


def fs_uncal_error(i_true, r_nom, t_ref_c, tau, alpha, s_abs, t_sh, t_amb, gserr, gs_drift, vos25, vos_drift, cal_gain):
    """Uncalibrated beginning-of-life error (A), measured minus true: no calibration, so every term of meas_i stays."""
    reading = meas_i(i_true, r_nom, t_ref_c, tau, alpha, s_abs, t_sh, t_amb, gserr, gs_drift, vos25, vos_drift, cal_gain)  # meas_i: the uncalibrated reading [A]
    return reading - i_true


def fs_cal_error(i_true, r_nom, t_ref_c, cal_i, cal_ta, tau, alpha, s_abs, t_cal, t_sh, t_amb, gserr, gs_drift, vos25,
                 vos_drift, e_ref, q_cal):
    """Calibrated beginning-of-life error (A) after a one-point GAIN calibration at cal_i and ambient cal_ta.
    The gain removes every term that scales the whole reading at the cal point (tolerance, solder shift, GSERR,
    SHUNT_CAL rounding). It cannot remove the offset share away from the cal point, the shunt TCR between the two
    element temperatures, the INA229 drift relative to cal_ta, or the reference error e_ref."""
    cal_reading = meas_i(cal_i, r_nom, t_ref_c, tau, alpha, s_abs, t_cal, cal_ta, gserr, gs_drift, vos25, vos_drift) + q_cal  # meas_i at the cal point plus 1 LSB [A]
    gain_k = cal_i * (1.0 + e_ref) / cal_reading  # the one gain written at calibration [1]
    reading = meas_i(i_true, r_nom, t_ref_c, tau, alpha, s_abs, t_sh, t_amb, gserr, gs_drift, vos25, vos_drift)  # meas_i: uncalibrated reading in operation [A]
    corrected = gain_k * reading  # operating reading after the gain: what the calibrated device reports for i_true [A]
    return corrected - i_true


def vbus_error(v_true, vos_bus, vos_bus_drift, vos_bus_psrr, dvs, gberr, gb_drift, t_c):
    """Bus-voltage measurement error, measured minus true (V). Multilinear in the wca inputs, so corners are exact."""
    gain = gberr + gb_drift * (t_c - 25.0)  # VBUS gain error at t_c [1]
    with_gain = v_true * (1.0 + gain)  # voltage after the gain error [V]
    with_offset = with_gain + vos_bus  # plus the offset at 25 degC [V]
    with_drift = with_offset + vos_bus_drift * (t_c - 25.0)  # plus the offset drift [V]
    measured = with_drift + vos_bus_psrr * dvs  # plus the supply (PSRR) term [V]
    return measured - v_true


def power_error(i_true, v_true, r_nom, r_tol, r_tcr, gserr, gs_drift, vos25, vos_drift, cal_gain, lsb_i, vos_bus,
                vos_bus_drift, gberr, gb_drift, lsb_v, t_c, t_ref_c):
    """Fractional error of the INA229 power reading P = V x I at one shared ambient t_c. Both errors are quadratic in
    t_c, so the caller takes the min and max over the power temperature points as well as the corners."""
    current_error = fs_error(i_true, r_nom, r_tol, r_tcr, t_c, gserr, gs_drift, vos25, vos_drift, cal_gain, t_ref_c)  # fs_error: current error [A]
    e_i = current_error + lsb_i  # plus 1 LSB of the current reading [A]
    bus_error = vbus_error(v_true, vos_bus, vos_bus_drift, 0.0, 0.0, gberr, gb_drift, t_c)  # vbus_error: bus error, PSRR left out [V]
    e_v = bus_error + lsb_v  # plus 1 LSB of the bus reading [V]
    power_read = (i_true + e_i) * (v_true + e_v)  # power the INA229 reports [W]
    power_true = i_true * v_true  # true power [W]
    power_ratio = power_read / power_true  # reported power over true power [1]
    return power_ratio - 1.0

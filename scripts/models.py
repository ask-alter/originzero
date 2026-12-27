"""Shared physical models & curve fitting used by BOTH matplotlib and Origin engines.

Keeping fitting in one module guarantees that the two engines produce identical
baselines, peak components, envelopes, bandgaps, lifetimes and R² values from the
same input data. No fitting result is ever fabricated: every fitted curve is
computed from the supplied (x, y) arrays.
"""
from __future__ import annotations

import re
import numpy as np
from scipy.optimize import curve_fit
from scipy.signal import find_peaks, peak_widths, savgol_filter


def r_squared(y: np.ndarray, yhat: np.ndarray) -> float:
    y = np.asarray(y, dtype=float)
    yhat = np.asarray(yhat, dtype=float)
    m = np.isfinite(y) & np.isfinite(yhat)
    if m.sum() < 2:
        return float("nan")
    ss_res = float(np.sum((y[m] - yhat[m]) ** 2))
    ss_tot = float(np.sum((y[m] - np.mean(y[m])) ** 2))
    return 1.0 - ss_res / ss_tot if ss_tot > 1e-30 else 1.0


def _savgol_light(y: np.ndarray, frac: float = 0.03) -> np.ndarray:
    n = len(y)
    if n < 11:
        return np.asarray(y, dtype=float)
    win = max(5, int(round(n * frac)))
    if win % 2 == 0:
        win += 1
    win = min(win, n if n % 2 == 1 else n - 1)
    if win <= 5:
        return np.asarray(y, dtype=float)
    return savgol_filter(y, win, polyorder=2, mode="interp")


# ---------------------------------------------------------------------------
# XPS: iterative Shirley background + global simultaneous pseudo-Voigt fitting
# ---------------------------------------------------------------------------

def linear_baseline(x: np.ndarray, y: np.ndarray, edge_frac: float = 0.04) -> np.ndarray:
    """Linear background anchored to robust means of the two energy endpoints."""
    order = np.argsort(x)
    xs, ys = x[order], y[order]
    k = max(3, int(len(x) * edge_frac))
    xa, xb = float(np.mean(xs[:k])), float(np.mean(xs[-k:]))
    ya, yb = float(np.mean(ys[:k])), float(np.mean(ys[-k:]))
    b_asc = ya + (yb - ya) * (xs - xa) / max(xb - xa, 1e-12)
    out = np.empty_like(y, dtype=float)
    out[order] = b_asc
    return out


def iterative_shirley(x: np.ndarray, y: np.ndarray, max_iter: int = 60, tol: float = 1e-5) -> np.ndarray:
    """Converged Shirley background (ascending-x integration, mapped back to input order)."""
    order = np.argsort(x)
    xs, ys = x[order], y[order]
    xa, xb = float(xs[0]), float(xs[-1])
    ya, yb = float(np.median(ys[:max(3, len(ys)//50)])), float(np.median(ys[-max(3, len(ys)//50):]))
    if xb <= xa:
        return np.full_like(y, min(ya, yb), dtype=float)
    b = ya + (yb - ya) * (xs - xa) / (xb - xa)
    dx = np.diff(xs)
    for _ in range(max_iter):
        excess = np.maximum(ys - b, 0.0)
        # Integral from x_i to high-x end: ∫_{x_i}^{x_max} (y - b) dx (trapezoidal on reversed view)
        seg = 0.5 * (excess[1:] + excess[:-1]) * dx  # positive intervals ascending x
        from_right = np.cumsum(seg[::-1])[::-1]       # ∫_{x_{i+1}}^{x_end}
        k = np.concatenate((from_right, [0.0])) + 0.0
        # trapezoidal correction for interval [x_i, x_{i+1}] partial weight handled by from_right construction
        # Recompute exactly with consistent endpoints: K_i = sum of full segments j>=i
        k = np.concatenate((np.cumsum(seg[::-1])[::-1], [0.0]))
        total = float(k[0])
        if total < 1e-20:
            break
        # At x=xa (left), K=K_total -> b=ya; at x=xb (right), K=0 -> b=yb
        b_new = ya + (yb - ya) * (1.0 - k / total)
        diff = float(np.max(np.abs(b_new - b))) / max(float(np.max(ys) - np.min(ys)), 1e-12)
        b = b_new
        if diff < tol:
            break
    out = np.empty_like(y, dtype=float)
    out[order] = b
    return out


def pseudo_voigt_height(x: np.ndarray, amp: float, cen: float, fwhm: float, eta: float) -> np.ndarray:
    """Pseudo-Voigt profile normalized to unit PEAK HEIGHT amp at x=cen."""
    w = max(float(fwhm), 1e-6)
    z = (x - cen) / w
    g = np.exp(-4.0 * np.log(2.0) * z * z)
    l = 1.0 / (1.0 + 4.0 * z * z)
    return amp * (eta * l + (1.0 - eta) * g)


def fit_xps(
    x: np.ndarray,
    y: np.ndarray,
    baseline: str = "Shirley",
    max_peaks: int = 4,
    peak_centers: list[float] | None = None,
    peak_labels: list[str] | None = None,
    min_prom_frac: float = 0.05,
) -> dict:
    """Fit multi-component XPS narrow scan globally on the full spectral range.

    Returns arrays aligned with the ORIGINAL order of input x/y:
      baseline_eff, envelope, components (list of full-length arrays),
      centers, fwhms, labels, r2, rmse, method.
    """
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    m = np.isfinite(x) & np.isfinite(y)
    order = np.argsort(x[m])
    xs, ys = x[m][order], y[m][order]
    # Compress to unique x for fitting stability if duplicated X values exist
    ux, inv_idx, counts = np.unique(xs, return_inverse=True, return_counts=True)
    if len(ux) < len(xs):
        sums = np.bincount(inv_idx, weights=ys)
        ys = sums / counts
        xs = ux

    if len(xs) < 8 or np.ptp(ys) == 0:
        raise ValueError("XPS needs at least 8 distinct energies and varying signal")
    bkind = (baseline or "Shirley").strip().lower()
    if bkind in ("shirley", "s"):
        base = iterative_shirley(xs, ys)
        base_name = "Shirley"
    elif bkind in ("linear", "line", "l"):
        base = linear_baseline(xs, ys)
        base_name = "Linear"
    else:
        raise ValueError(f"Unsupported XPS baseline: {baseline}")

    ysub = ys - base
    ymax = float(np.max(ysub)) if len(ysub) else 1.0
    ymax = max(ymax, 1e-12)
    xspan = float(xs[-1] - xs[0])

    if peak_centers:
        centers0 = np.array(sorted(float(c) for c in peak_centers if xs[0] <= float(c) <= xs[-1]), dtype=float)
        if len(centers0) != len(peak_centers) or len(np.unique(centers0)) != len(centers0):
            raise ValueError("Peak centers must be distinct and within the measured range")
        if peak_labels and len(peak_labels) != len(peak_centers):
            raise ValueError("Supply one label per peak center")
        labels_init = list(peak_labels) if peak_labels and len(peak_labels) == len(peak_centers) else None
        if labels_init:
            pairs = sorted(zip(map(float, peak_centers), peak_labels), key=lambda p: p[0])
            labels_sorted = [p[1] for p in pairs if xs[0] <= p[0] <= xs[-1]]
        else:
            labels_sorted = None
    else:
        sm = _savgol_light(ysub, 0.025)
        min_dist = max(3, int(len(xs) * 0.035))
        pks, props = find_peaks(sm, prominence=max(ymax * min_prom_frac, 1e-12), distance=min_dist)
        if len(pks) == 0:
            pks = np.array([int(np.argmax(sm))])
            proms = np.array([float(np.max(sm))])
        else:
            proms = props["prominences"]
        # keep up to max_peaks most prominent peaks, sorted by position along spectrum
        sel = np.argsort(proms)[-max(1, int(max_peaks)):]
        centers0 = np.array(sorted(float(xs[pks[i]]) for i in sel), dtype=float)
        labels_sorted = None

    sm = _savgol_light(ysub, 0.025)
    xmid = float(np.mean(xs))

    def _width_est(c: float) -> float:
        idx = int(np.argmin(np.abs(xs - c)))
        try:
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                w_arr, _, _, _ = peak_widths(sm, [idx], rel_height=0.5)
            dx = float(np.median(np.diff(xs)))
            est = float(w_arr[0]) * abs(dx) * 1.05
            if 0.35 <= est <= min(5.5, xspan * 0.45):
                return est
        except Exception:
            pass
        return float(np.clip(xspan * 0.05, 0.8, min(2.5, xspan / 8.0)))

    def _run_fit(centers_list):
        centers_arr = np.array(sorted(centers_list), dtype=float)
        n_pk = len(centers_arr)
        min_sep = np.diff(centers_arr).min() if n_pk > 1 else xspan / 3.0
        cen_half_win = max(0.22, min(0.9, 0.32 * min_sep))
        p0, lb, ub = [], [], []
        for c in centers_arr:
            w = _width_est(c)
            amp0 = max(float(np.interp(c, xs, ysub)), ymax * 0.03)
            p0.extend([amp0, c, w, 0.5])
            lb.extend([0.0, c - cen_half_win, 0.35, 0.0])
            ub.extend([ymax * 3.0, c + cen_half_win, min(5.5, max(0.8, xspan / 4.0)), 1.0])
        p0.extend([0.0, 0.0])
        lb.extend([-0.06 * ymax, -0.05 * ymax])
        ub.extend([0.06 * ymax, 0.05 * ymax])

        def model(xx, *p):
            corr = p[-2] + p[-1] * ((xx - xmid) / max(xspan, 1e-9))
            yv = np.zeros_like(xx, dtype=float)
            for i in range(n_pk):
                a, c, w, e = p[4 * i:4 * i + 4]
                yv += pseudo_voigt_height(xx, a, c, w, e)
            return yv + corr

        try:
            popt, _ = curve_fit(model, xs, ys - base, p0=p0, bounds=(lb, ub), maxfev=60000)
        except Exception as exc:
            raise RuntimeError(f"XPS fit failed: {exc}") from exc
        corr_full = popt[-2] + popt[-1] * (xs - xmid) / max(xspan, 1e-9)
        base_eff = base + corr_full
        comps = []
        infos = []
        for i in range(n_pk):
            a, c, w, e = popt[4 * i:4 * i + 4]
            comp = pseudo_voigt_height(xs, a, c, w, e)
            comps.append(comp)
            trapz = np.trapezoid if hasattr(np, "trapezoid") else np.trapz
            infos.append({"center": float(c), "fwhm": float(w), "eta": float(e),
                          "amp": float(a), "area": float(trapz(comp, xs))})
        env = base_eff + np.sum(comps, axis=0)
        return centers_arr, base_eff, comps, env, infos

    centers_cur = [float(c) for c in centers0]
    for _round in range(3):
        centers_arr, base_eff_asc, comps_asc, env_asc, peaks_info = _run_fit(centers_cur)
        if peak_centers:  # user-specified chemical positions are respected without adding peaks
            break
        if len(centers_cur) >= int(max_peaks):
            break
        resid = ysub - (env_asc - base)
        dy_noise = np.abs(np.diff(ys))
        noise_est = max(float(np.median(dy_noise)) * 1.4826 / np.sqrt(2.0), 1e-9)
        r_pks, r_props = find_peaks(resid, prominence=max(0.03 * ymax, 4.0 * noise_est), distance=max(3, int(len(xs) * 0.02)))
        if len(r_pks) == 0:
            break
        order_prom = np.argsort(r_props["prominences"])[::-1]
        added = False
        for oi in order_prom:
            if resid[r_pks[oi]] < 4 * noise_est:
                continue
            cand_c = float(xs[r_pks[oi]])
            # Skip positions near existing components (shape misfit, not a new chemical state)
            if min(abs(cand_c - p["center"]) for p in peaks_info) < 0.5:
                continue
            centers_cur.append(cand_c)
            centers_cur.sort()
            added = True
            break
        if not added:
            break

    n_peaks = len(peaks_info)
    env_asc = base_eff_asc + np.sum(comps_asc, axis=0)
    fitted = np.interp(x[m], xs, env_asc)
    r2 = r_squared(y[m], fitted)
    rmse = float(np.sqrt(np.mean((y[m] - fitted) ** 2)))

    # Sort fitted peaks by descending BE (conventional XPS left-to-right order) for display consistency
    # Keep arrays in sorted-x for internal compute, then map back to ORIGINAL input order
    def map_back(arr_asc):
        full = np.full(len(x), np.nan)
        full[m] = np.interp(x[m], xs, arr_asc)
        return full

    peaks_sorted = sorted(enumerate(peaks_info), key=lambda t: -t[1]["center"])
    comps_full = [map_back(comps_asc[i]) for i, _ in peaks_sorted]
    peaks_out = []
    for rank, (orig_i, pinfo) in enumerate(peaks_sorted):
        lab = None
        if labels_sorted:
            lab = labels_sorted[orig_i]
        elif peak_labels and orig_i < len(peak_labels):
            lab = peak_labels[orig_i]
        info = dict(pinfo)
        info["label"] = lab or f"{pinfo['center']:.2f}"
        peaks_out.append(info)

    return {
        "baseline": map_back(base_eff_asc),
        "baseline_name": base_name,
        "envelope": map_back(env_asc),
        "components": comps_full,
        "peaks": peaks_out,
        "r2": float(r2),
        "rmse": rmse,
        "method": f"{base_name} + {n_peaks} pseudo-Voigt (global fit)",
    }


# ---------------------------------------------------------------------------
# Tauc bandgap: rising-edge segment selection (not whole-curve linear fit!)
# ---------------------------------------------------------------------------

def fit_tauc_edge(x: np.ndarray, y: np.ndarray, window_frac: float = 0.2) -> dict:
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    m = np.isfinite(x) & np.isfinite(y)
    order = np.argsort(x[m])
    xs, ys = x[m][order], y[m][order]
    n = len(xs)
    if n < 8:
        raise ValueError("Tauc fit requires at least 8 finite points")
    xspan = float(xs[-1] - xs[0])
    y_floor = float(np.median(ys[:max(3, n // 6)]))
    ypk = float(np.percentile(ys, 98))
    yspan = max(ypk - y_floor, 1e-12)

    best = None
    if not 0 < window_frac <= 1 or xspan <= 0 or np.ptp(ys) == 0:
        raise ValueError("Invalid Tauc window or constant data")
    for wf in (0.7 * window_frac, window_frac, min(1.0, 1.3 * window_frac)):
        n_win = max(8, int(n * wf))
        for start in range(0, max(1, n - n_win + 1), max(1, n // 120)):
            end = start + n_win
            xw, yw = xs[start:end], ys[start:end]
            ylo = float(np.min(yw))
            # Exclude low-signal Urbach/noise floor (start of fit window must be on rising edge)
            rise_frac = (ylo - y_floor) / yspan
            if rise_frac < 0.12:
                continue
            p = np.polyfit(xw, yw, 1)
            if p[0] <= 0:
                continue
            r2 = r_squared(yw, np.polyval(p, xw))
            mean_slope = p[0] * xspan / yspan
            center_rise = (float(np.mean(yw)) - y_floor) / yspan
            # Favor steep rising edge, high linearity, and window near absorption edge onset
            score = mean_slope * max(r2, 0.0) ** 4 * (1.0 - 0.35 * min(center_rise, 1.0))
            if best is None or score > best["score"]:
                best = {"score": score, "slope": float(p[0]), "intercept": float(p[1]),
                        "r2": float(r2), "x_start": float(xw[0]), "x_end": float(xw[-1])}
    if best is None:
        raise ValueError("No rising Tauc edge found")

    m_slope = best["slope"]
    b_int = best["intercept"]
    eg = -b_int / m_slope if abs(m_slope) > 1e-20 else float("nan")
    if not np.isfinite(eg) or eg <= 0:
        raise ValueError("Invalid Tauc intercept")
    x_ext_end = min(float(xs[-1]), max(best["x_end"], eg + 1.35 * (best["x_end"] - best["x_start"])))
    x_line = np.linspace(eg if np.isfinite(eg) else best["x_start"], x_ext_end, 120)
    y_line = m_slope * x_line + b_int

    orig_x = x[m][order]
    fit_mask_sorted = (xs >= best["x_start"]) & (xs <= best["x_end"])
    fx = xs[fit_mask_sorted]
    fy = m_slope * fx + b_int
    return {
        "eg": float(eg), "r2": float(best["r2"]), "slope": m_slope, "intercept": b_int,
        "x_start": best["x_start"], "x_end": best["x_end"],
        "x_line": x_line, "y_line": y_line,
        "fit_x": fx, "fit_y": fy,
        "fit_x_sorted": fx, "x_sorted": xs,
    }


# ---------------------------------------------------------------------------
# TRPL bi-exponential decay (Poisson-weighted NLLS on positive signal)
# ---------------------------------------------------------------------------

def fit_biexp_decay(x: np.ndarray, y: np.ndarray) -> dict:
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    m = np.isfinite(x) & np.isfinite(y)
    t = x[m]
    v = y[m]
    order = np.argsort(t)
    t, v = t[order], v[order]
    if np.unique(t).size < 5 or np.ptp(v) == 0:
        raise ValueError("TRPL requires distinct times and varying intensity")
    pos = v > 0
    if pos.sum() < 10:
        raise ValueError("Bi-exponential decay fit requires positive intensity values")

    def f(tt, a1, t1, a2, t2, c):
        return a1 * np.exp(-(tt - t[0]) / t1) + a2 * np.exp(-(tt - t[0]) / t2) + c

    span = float(np.max(t) - np.min(t))
    vmax = float(np.percentile(v, 95))
    c0 = max(float(np.percentile(v, 5)), vmax * 1e-4)
    amp = max(vmax - c0, 1e-12)
    p0 = [0.6 * amp, max(span / 12, 1e-6), 0.4 * amp, max(span / 3.5, 1e-5), c0]
    sigma = np.sqrt(np.clip(v, vmax * 1e-4, None))
    try:
        popt, _ = curve_fit(f, t, v, p0=p0, sigma=sigma, absolute_sigma=False,
                            bounds=([0, 1e-9, 0, 1e-9, 0], [np.inf, span * 100, np.inf, span * 100, max(c0 * 5, vmax)]),
                            maxfev=40000)
    except Exception as exc:
        raise RuntimeError(f"TRPL fit failed: {exc}") from exc
    # Order lifetimes short -> long, swap amplitudes accordingly
    if popt[1] > popt[3]:
        popt = np.array([popt[2], popt[3], popt[0], popt[1], popt[4]])
    a1, t1, a2, t2, c = [float(z) for z in popt]
    tau_avg = (a1 * t1 ** 2 + a2 * t2 ** 2) / max(a1 * t1 + a2 * t2, 1e-30)
    yf_full = np.full(len(x), np.nan)
    yf_full[m] = f(x[m], *popt)
    r2 = r_squared(v, f(t, *popt))
    return {"popt": popt.tolist(), "a1": a1, "t1": t1, "a2": a2, "t2": t2, "c": c,
            "tau_avg": tau_avg, "y_fit": yf_full, "r2": float(r2), "x_sorted": t}


def fit_linear(x: np.ndarray, y: np.ndarray) -> dict:
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    m = np.isfinite(x) & np.isfinite(y)
    p = np.polyfit(x[m], y[m], 1)
    yf = np.polyval(p, x)
    return {"slope": float(p[0]), "intercept": float(p[1]), "r2": float(r_squared(y[m], yf[m])), "y_fit": yf}


# ---------------------------------------------------------------------------
# Nonlinear curve fitting presets (scipy.optimize.curve_fit) & helpers
# ---------------------------------------------------------------------------

def fit_nonlinear(x: np.ndarray, y: np.ndarray, model: str = "gauss") -> dict:
    """Fit standard publication models and return dense fit curve, parameters, R2 and concise summary.

    Supported models: linear, poly2, poly3, gauss, lorentz, exp, logistic.
    """
    from scipy.optimize import curve_fit

    model = str(model or "gauss").strip().lower()
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    m = np.isfinite(x) & np.isfinite(y)
    x, y = x[m], y[m]
    if len(x) < 4:
        raise ValueError(f"Too few valid points ({len(x)}) for fitting")

    if model == "linear":
        r = fit_linear(x, y)
        xf = np.linspace(float(x.min()), float(x.max()), 300)
        yf = r["slope"] * xf + r["intercept"]
        return {"model": "linear", "x_fit": xf, "y_fit_dense": yf, "params": {"slope": r["slope"], "intercept": r["intercept"]},
                "r2": r["r2"], "summary": f"y = {r['slope']:.4g}x {'+' if r['intercept'] >= 0 else '-'} {abs(r['intercept']):.4g}\nR² = {r['r2']:.4f}"}

    if model in ("poly2", "poly3", "quadratic", "cubic"):
        deg = 2 if model in ("poly2", "quadratic") else 3
        xs = float(np.mean(x))
        xscl = max(float(np.ptp(x)) / 2.0, 1e-12)
        xn = (x - xs) / xscl
        p = np.polyfit(xn, y, deg)
        yhat_n = np.polyval(p, xn)
        r2 = float(r_squared(y, yhat_n))
        xf = np.linspace(float(x.min()), float(x.max()), 300)
        yf = np.polyval(p, (xf - xs) / xscl)
        coeffs = [float(v) for v in p]
        if deg == 2:
            eq = f"y = {coeffs[0]:.3g}u² {'+' if coeffs[1] >= 0 else '-'} {abs(coeffs[1]):.3g}u {'+' if coeffs[2] >= 0 else '-'} {abs(coeffs[2]):.3g}"
        else:
            eq = f"poly{deg} fit (u=(x-x̄)/s)"
        return {"model": deg and f"poly{deg}", "x_fit": xf, "y_fit_dense": yf, "params": {"coeffs": coeffs, "x_shift": xs, "x_scale": xscl},
                "r2": r2, "summary": f"{eq}\nR² = {r2:.4f}"}

    xspan = max(float(np.ptp(x)), 1e-12)
    yspan = max(float(np.ptp(y)), 1e-12)
    xf = np.linspace(float(x.min()), float(x.max()), 400)

    if model in ("gauss", "gaussian"):
        def f(xv, y0, a, xc, sig):
            return y0 + a * np.exp(-0.5 * ((xv - xc) / sig) ** 2)
        y0g = float(np.min(y)); ag = float(np.max(y) - y0g); xcg = float(x[int(np.argmax(y))]); sg = 0.15 * xspan
        p0 = [y0g, ag if ag > 0 else yspan, xcg, sg]
        bounds = ([-np.inf, 0.0, float(x.min()) - xspan, 1e-9], [np.inf, np.inf, float(x.max()) + xspan, 10 * xspan])
        popt, _ = curve_fit(f, x, y, p0=p0, bounds=bounds, maxfev=20000)
        yhat = f(x, *popt); yf = f(xf, *popt)
        r2 = float(r_squared(y, yhat))
        y0, a, xc, sig = [float(v) for v in popt]
        return {"model": "gauss", "x_fit": xf, "y_fit_dense": yf, "params": {"y0": y0, "A": a, "xc": xc, "sigma": sig, "fwhm": 2.35482 * sig},
                "r2": r2, "summary": f"Gaussian fit\nxc = {xc:.4g}\nFWHM = {2.35482 * sig:.4g}\nR² = {r2:.4f}"}

    if model in ("lorentz", "lorentzian"):
        def f(xv, y0, a, xc, gam):
            return y0 + a / (1.0 + ((xv - xc) / gam) ** 2)
        y0g = float(np.min(y)); ag = float(np.max(y) - y0g); xcg = float(x[int(np.argmax(y))]); gg = 0.08 * xspan
        p0 = [y0g, ag if ag > 0 else yspan, xcg, gg]
        bounds = ([-np.inf, 0.0, float(x.min()) - xspan, 1e-9], [np.inf, np.inf, float(x.max()) + xspan, 10 * xspan])
        popt, _ = curve_fit(f, x, y, p0=p0, bounds=bounds, maxfev=20000)
        yhat = f(x, *popt); yf = f(xf, *popt)
        r2 = float(r_squared(y, yhat))
        y0, a, xc, gam = [float(v) for v in popt]
        return {"model": "lorentz", "x_fit": xf, "y_fit_dense": yf, "params": {"y0": y0, "A": a, "xc": xc, "gamma": gam, "fwhm": 2.0 * gam},
                "r2": r2, "summary": f"Lorentz fit\nxc = {xc:.4g}\nFWHM = {2.0 * gam:.4g}\nR² = {r2:.4f}"}

    if model in ("exp", "exp_decay", "biexp"):
        if model == "biexp":
            x0 = float(np.min(x))
            def fb2(xv, a1, t1, a2, t2, c):
                xx = np.maximum(xv - x0, 0.0)
                return a1 * np.exp(-xx / max(t1, 1e-12)) + a2 * np.exp(-xx / max(t2, 1e-12)) + c
            # popt layout from fit_biexp_decay may differ; fit directly with clean parameterization
            a_guess = max(float(np.max(y)) - float(np.min(y)), 1e-9)
            span_t = max(float(np.max(x) - x0), 1e-9)
            p0 = [0.6 * a_guess, 0.15 * span_t, 0.3 * a_guess, 0.5 * span_t, float(np.min(y))]
            bounds = ([0.0, 1e-9, 0.0, 1e-9, -np.inf], [10 * a_guess, 100 * span_t, 10 * a_guess, 100 * span_t, np.inf])
            popt, _ = curve_fit(fb2, x, y, p0=p0, bounds=bounds, maxfev=20000)
            yf = fb2(xf, *popt)
            r2 = float(r_squared(y, fb2(x, *popt)))
            a1, t1, a2, t2, c = [float(v) for v in popt]
            return {"model": "biexp", "x_fit": xf, "y_fit_dense": yf, "params": {"a1": a1, "t1": t1, "a2": a2, "t2": t2, "c": c},
                    "r2": r2, "summary": f"τ₁ = {t1:.4g}\nτ₂ = {t2:.4g}\nR² = {r2:.4f}"}
        def fe(xv, y0, a, b):
            return y0 + a * np.exp(np.clip(b * (xv - x.min()), -500, 500))
        # Estimate initial exponential slope on log-linear positive region if decaying/rising cleanly
        p0 = [float(np.min(y)) * 0.9, float(np.max(y) - np.min(y)) or 1.0, (-1.0 if y[-1] < y[0] else 1.0) / xspan]
        popt, _ = curve_fit(fe, x, y, p0=p0, maxfev=20000)
        yf = fe(xf, *popt)
        r2 = float(r_squared(y, fe(x, *popt)))
        y0, a, b = [float(v) for v in popt]
        tau = abs(1.0 / b) if abs(b) > 1e-15 else float("inf")
        return {"model": "exp", "x_fit": xf, "y_fit_dense": yf, "params": {"y0": y0, "A": a, "b": b, "tau": tau},
                "r2": r2, "summary": f"y = {y0:.3g} + {a:.3g}·exp({b:.3g}x)\nR² = {r2:.4f}"}

    if model in ("logistic", "sigmoid", "boltzmann"):
        def fl(xv, y0, a, x0, k):
            return y0 + a / (1.0 + np.exp(np.clip(-k * (xv - x0), -500, 500)))
        y0g = float(np.min(y)); ag = float(np.max(y) - y0g) or 1.0
        kg = (4.0 / xspan) * (1.0 if y[-1] > y[0] else -1.0)
        p0 = [y0g, ag, float(np.median(x)), kg]
        bounds = ([-np.inf, -10 * abs(ag), float(x.min()) - xspan, -100 / xspan],
                  [np.inf, 10 * abs(ag), float(x.max()) + xspan, 100 / xspan])
        popt, _ = curve_fit(fl, x, y, p0=p0, bounds=bounds, maxfev=20000)
        yf = fl(xf, *popt)
        r2 = float(r_squared(y, fl(x, *popt)))
        y0, a, x0, k = [float(v) for v in popt]
        return {"model": "logistic", "x_fit": xf, "y_fit_dense": yf, "params": {"y0": y0, "A": a, "x0": x0, "k": k},
                "r2": r2, "summary": f"x₀ = {x0:.4g}\nk = {k:.4g}\nR² = {r2:.4f}"}

    raise ValueError(f"Unsupported nonlinear fit model '{model}'. Use linear, poly2, poly3, gauss, lorentz, exp, logistic.")


# ---------------------------------------------------------------------------
# Error-bar column detection & XYZ grid helpers
# ---------------------------------------------------------------------------

_ERR_RE = re.compile(r"(?:^|[\s_\-(\[\\/])(sd|err|error|std|stdev|s\.d\.)(?:$|[\s_\-)\]\\/])|误差|标准差|不确定", re.I)


def is_error_col_name(name: str) -> bool:
    return bool(_ERR_RE.search(str(name or "")))


def is_efficiency_col_name(name: str) -> bool:
    return bool(re.search(r"efficien|效率|coulombic|(?<![a-z])ce(?![a-z])", str(name or ""), re.I))


def find_error_cols(ds, xi: int, yis: list[int], yerr_cols: list | None = None) -> dict[int, int | None]:
    """Map each Y column index to its Y-error column index (or None).

    Priority: explicit yerr_cols override -> adjacent SD/err column (immediately right) -> named SD/err column nearby.
    """
    ncols = len(ds.series)
    out: dict[int, int | None] = {}
    for k, yi in enumerate(yis):
        chosen = None
        if yerr_cols and k < len(yerr_cols) and yerr_cols[k] is not None:
            v = yerr_cols[k]
            if isinstance(v, int):
                chosen = v if 0 <= v < ncols else None
            else:
                for j, nm in enumerate(ds.columns):
                    if str(nm) == str(v):
                        chosen = j
                        break
        if chosen is None:
            # candidates whose header looks like error column
            cand = [j for j in range(ncols) if j not in (xi, *yis) and is_error_col_name(ds.columns[j])]
            if not cand:
                cand = [j for j in range(ncols) if j not in (xi, *yis) and is_error_col_name(str(ds.raw_names[j]) if j < len(ds.raw_names) else "")]
            if cand:
                # Prefer immediately adjacent right column to yi, then nearest index
                after = [j for j in cand if j > yi]
                chosen = min(after, key=lambda j: j - yi) if after else min(cand, key=lambda j: abs(j - yi))
        out[yi] = chosen
    return out


def grid_xyz(x, y, z, nx: int | None = None, ny: int | None = None):
    """Return (Xg, Yg, Zg) meshgrid of shape (ny, nx) from XYZ columns.

    Handles both regular grids (in any row order, averaged on duplicate nodes) and scattered XYZ via linear griddata.
    """
    from scipy.interpolate import griddata

    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    z = np.asarray(z, dtype=float)
    m = np.isfinite(x) & np.isfinite(y) & np.isfinite(z)
    x, y, z = x[m], y[m], z[m]
    xr = np.round(x, 8); yr = np.round(y, 8)
    ux = np.unique(xr); uy = np.unique(yr)
    if nx and nx >= 4:
        nx = int(min(max(nx, 4), 400))
    if ny and ny >= 4:
        ny = int(min(max(ny, 4), 400))
    regular = (len(ux) > 2 and len(uy) > 2 and len(x) >= 0.85 * len(ux) * len(uy))
    if regular:
        # Accumulate into regular grid by averaging duplicates
        acc = np.zeros((len(uy), len(ux)), dtype=float)
        cnt = np.zeros_like(acc)
        ix = np.searchsorted(ux, xr); iy = np.searchsorted(uy, yr)
        ix = np.clip(ix, 0, len(ux) - 1); iy = np.clip(iy, 0, len(uy) - 1)
        np.add.at(acc, (iy, ix), z)
        np.add.at(cnt, (iy, ix), 1)
        Z = np.where(cnt > 0, acc / np.maximum(cnt, 1), np.nan)
        if np.isnan(Z).any():
            Xg, Yg = np.meshgrid(ux, uy)
            pts = np.column_stack([x, y])
            mask = np.isnan(Z)
            Z[mask] = griddata(pts, z, (Xg[mask], Yg[mask]), method="nearest")
        Xg, Yg = np.meshgrid(ux, uy)
        # Downsample if user requested coarser nx/ny
        if nx and len(ux) > nx:
            idx = np.linspace(0, len(ux) - 1, nx).round().astype(int)
            Xg = Xg[:, idx]; Z = Z[:, idx]
        if ny and len(uy) > ny:
            idx = np.linspace(0, len(uy) - 1, ny).round().astype(int)
            Xg = Xg[idx, :]; Yg = Yg[idx, :]; Z = Z[idx, :]
        return Xg, Yg, Z, True
    nx = int(nx or 60); ny = int(ny or 60)
    xs = np.linspace(float(x.min()), float(x.max()), nx)
    ys = np.linspace(float(y.min()), float(y.max()), ny)
    Xg, Yg = np.meshgrid(xs, ys)
    pts = np.column_stack([x, y])
    Z = griddata(pts, z, (Xg, Yg), method="linear")
    if np.isnan(Z).any():
        Zn = griddata(pts, z, (Xg, Yg), method="nearest")
        Z = np.where(np.isnan(Z), Zn, Z)
    return Xg, Yg, Z, False


def ternary_to_xy(a, b, c):
    """Convert three ternary composition arrays to Cartesian (x, y) inside unit equilateral triangle.

    Vertex convention: bottom-left = a=100%, bottom-right = b=100%, top = c=100%.
    """
    a = np.asarray(a, dtype=float); b = np.asarray(b, dtype=float); c = np.asarray(c, dtype=float)
    s = np.where(np.abs(a + b + c) > 1e-12, a + b + c, 1.0)
    an, bn, cn = a / s, b / s, c / s
    x = bn + 0.5 * cn
    y = (np.sqrt(3.0) / 2.0) * cn
    return x, y

"""Cross-platform publication-grade figure engine (matplotlib).

Exact mm page size (never uses bbox_inches='tight'), Arial + embedded TrueType 42 fonts,
four spines + inward ticks, journal-specific panel labels, physics-correct fitting via
shared `models.py`, and deterministic label/legend margin auto-fitting so labels never clip.
"""
from __future__ import annotations

import os
import re
import sys
import warnings
from typing import Any

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import AutoMinorLocator, NullFormatter, NullLocator, LogLocator

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from detect import Dataset, resolve_col_index  # noqa: E402
from spec import PALETTE, JOURNAL_DB, FigureSpec, resolve_journal  # noqa: E402
import models  # noqa: E402

MM_PER_INCH = 25.4

# Unicode -> LaTeX mathtext conversions applied only OUTSIDE existing $...$ segments
_GREEK = {
    "α": r"\alpha", "β": r"\beta", "γ": r"\gamma", "δ": r"\delta", "ε": r"\varepsilon",
    "θ": r"\theta", "λ": r"\lambda", "μ": r"\mu", "ν": r"\nu", "π": r"\pi", "σ": r"\sigma",
    "τ": r"\tau", "ω": r"\omega", "Ω": r"\Omega", "Δ": r"\Delta", "χ": r"\chi", "η": r"\eta",
    "ρ": r"\rho", "κ": r"\kappa", "φ": r"\varphi",
}
_SUP = {"⁻¹": "^{-1}", "⁻²": "^{-2}", "⁻³": "^{-3}", "⁻": "-", "⁺": "+", "²": "2", "³": "3", "¹": "1", "⁰": "0"}
_SUB = {"₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5", "₆": "6", "₇": "7", "₈": "8", "₉": "9",
        "ₛ": "s", "ₐ": "a", "ₜ": "t", "ₘ": "m"}


def _conv_plain(seg: str) -> str:
    # Multi-char superscripts first
    for k in sorted(_SUP, key=len, reverse=True):
        seg = seg.replace(k, f"$^{{{_SUP[k]}}}$")
    for k in sorted(_SUB, key=len, reverse=True):
        seg = seg.replace(k, f"$_{_SUB[k]}$")
    for k, v in _GREEK.items():
        seg = seg.replace(k, f"${v}$")
    seg = seg.replace("∥", "$\\parallel$").replace("′", "'").replace("″", "''")
    return seg


def _safe_label(s: str) -> str:
    """Convert Unicode math characters to mathtext without breaking existing $...$ math."""
    if not isinstance(s, str) or not s:
        return s or ""
    parts = s.split("$")
    out = []
    for i, p in enumerate(parts):
        out.append(p if i % 2 == 1 else _conv_plain(p))
    res = "".join(out)
    # Collapse adjacent $...$$...$ blocks cleanly (matplotlib handles them separately fine)
    return res


def _series_colors(n: int, spec: FigureSpec) -> list[str]:
    cols = list(spec.colors or PALETTE["series"]["muted_nature"])
    default_col = PALETTE["series"]["muted_nature"]
    if cols == default_col and n > 6:
        return list(PALETTE["series"]["tol_muted_10"])[:max(n, 1)]
    if not cols:
        return PALETTE["series"]["okabe_ito"]
    return cols


def _configure_mpl(spec: FigureSpec) -> None:
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": [spec.font_family, "Arial", "Helvetica", "Liberation Sans", "DejaVu Sans"],
        "font.size": spec.font_pt,
        "axes.labelsize": spec.font_pt + (0.5 if spec.journal != "Nature" else 0.0),
        "axes.titlesize": spec.font_pt + 0.5,
        "xtick.labelsize": spec.font_pt,
        "ytick.labelsize": spec.font_pt,
        "legend.fontsize": max(float(spec.extra.get("font_min_pt", 5.0)), spec.font_pt - (0.5 if spec.journal == "Nature" else 0.0)),
        "xtick.direction": "in",
        "ytick.direction": "in",
        "xtick.top": True,
        "ytick.right": True,
        "xtick.major.size": 2.6,
        "ytick.major.size": 2.6,
        "xtick.minor.size": 1.4,
        "ytick.minor.size": 1.4,
        "xtick.major.width": 0.8,
        "ytick.major.width": 0.8,
        "xtick.minor.width": 0.6,
        "ytick.minor.width": 0.6,
        "axes.linewidth": float(spec.extra.get("axis_lw", 0.8)),
        "axes.spines.top": True,
        "axes.spines.right": True,
        "legend.frameon": False,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "savefig.facecolor": "white",
        "figure.facecolor": "white",
        "mathtext.fontset": "custom",
        "mathtext.rm": f"{spec.font_family}:regular",
        "mathtext.it": f"{spec.font_family}:italic",
        "mathtext.bf": f"{spec.font_family}:bold",
        "axes.unicode_minus": False,
    })


def _panel_text(raw: str, spec: FigureSpec) -> str:
    cfg = spec.extra.get("panel_label_cfg", {"case": "lower", "bold": True, "size_pt": 8})
    s = str(raw or "")
    mode = str(cfg.get("case", "lower")).lower()
    if mode == "upper":
        s = s.upper()
    else:
        s = s.lower()
    return s


def _add_panel_label(ax, label: str, spec: FigureSpec, inside: bool = False) -> None:
    if not label:
        return
    cfg = spec.extra.get("panel_label_cfg", {"case": "lower", "bold": True, "size_pt": 8})
    txt = _panel_text(label, spec)
    sz = float(cfg.get("size_pt", 8))
    if inside:
        t = ax.text(0.04, 0.96, txt, transform=ax.transAxes, fontsize=sz,
                    fontweight="bold" if cfg.get("bold", True) else "normal",
                    va="top", ha="left", color="#000000", zorder=20)
    else:
        t = ax.text(-0.16, 1.03, txt, transform=ax.transAxes, fontsize=sz,
                    fontweight="bold" if cfg.get("bold", True) else "normal",
                    va="bottom", ha="left", color="#000000", zorder=20)
    ax._panel_label_artist = t  # tracked by margin auto-fit


def _style_axes(ax, spec: FigureSpec, xlabel: str = "", ylabel: str = "",
                hide_y_numbers: bool = False, log_minor: bool = True) -> None:
    ax_lw = float(spec.extra.get("axis_lw", 0.8))
    for s in ax.spines.values():
        s.set_linewidth(ax_lw)
        s.set_color("#000000")
        s.set_visible(True)
    is3d = hasattr(ax, "plot_surface")
    if spec.log_x:
        ax.set_xscale("log")
    if spec.log_y:
        ax.set_yscale("log")
    # Idempotent axis direction handling (never double-invert)
    cur_lo, cur_hi = ax.get_xlim()
    if spec.reverse_x and cur_lo < cur_hi:
        ax.set_xlim(cur_hi, cur_lo)
    elif not spec.reverse_x and cur_lo > cur_hi:
        ax.set_xlim(cur_hi, cur_lo)

    if not is3d:
        ax.tick_params(which="both", direction="in", top=True, right=True,
                       length=2.6, width=ax_lw, labelsize=spec.font_pt, colors="#000000")
        ax.tick_params(which="minor", length=1.4, width=max(0.45, ax_lw * 0.75))
        if not spec.log_x:
            ax.xaxis.set_minor_locator(AutoMinorLocator(4 if (ax.get_xlim()[1] - ax.get_xlim()[0]) != 0 else 5))
        elif log_minor:
            ax.xaxis.set_minor_locator(LogLocator(subs=np.arange(2, 10)))
        if not spec.log_y:
            ax.yaxis.set_minor_locator(AutoMinorLocator(4))
        if hide_y_numbers:
            ax.yaxis.set_major_formatter(NullFormatter())
        ax.grid(False)

    if xlabel:
        ax.set_xlabel(_safe_label(xlabel), labelpad=float(spec.extra.get("labelpad", 2.2)))
    if ylabel:
        ax.set_ylabel(_safe_label(ylabel), labelpad=float(spec.extra.get("labelpad", 2.2)))
    if spec.title:
        ax.set_title(_safe_label(spec.title), fontsize=spec.font_pt + 0.5, pad=4)


def _valid_pairs(ds: Dataset, xi: int = 0, yi: int = 1):
    x = np.asarray(ds.series[xi], dtype=float)
    y = np.asarray(ds.series[yi], dtype=float)
    n = min(len(x), len(y))
    x, y = x[:n], y[:n]
    m = np.isfinite(x) & np.isfinite(y)
    return x[m], y[m]


def _pick_x_y_indices(ds: Dataset, spec: FigureSpec, default_ys: list[int] | None = None) -> tuple[int, list[int]]:
    xi = resolve_col_index(ds, spec.extra.get("x_col")) if spec.extra.get("x_col") is not None else None
    if xi is None:
        xi = 0
        # Avoid choosing a numeric group/curve ID column (few distinct integers, followed by monotonic X)
        if len(ds.series) >= 3:
            s0 = ds.series[0]
            fin = s0[np.isfinite(s0)]
            uniq_ratio = len(np.unique(np.round(fin, 8))) / max(len(fin), 1)
            if uniq_ratio < 0.05 and re.search(r"曲线|编号|sample\s*id|group|specimen|no\.?", ds.columns[0], re.I):
                xi = 1
    if spec.extra.get("y_cols") is not None:
        yis = []
        for k in spec.extra["y_cols"]:
            yi = resolve_col_index(ds, k)
            if yi is not None and yi != xi and yi not in yis:
                yis.append(yi)
    else:
        non_err = [j for j in range(len(ds.series)) if j != xi and not models.is_error_col_name(ds.columns[j])]
        yis = non_err or [j for j in range(len(ds.series)) if j != xi]
        if default_ys is not None:
            yis = [j for j in default_ys if j != xi and j in yis] or [j for j in default_ys if j < len(ds.series)]
    return xi, yis


def _nice_legend_label(raw: str, kind: str = "") -> str:
    s = str(raw).strip()
    # Turn scan-rate column names like '50mV_s', '50 mV/s' into '50 mV s⁻¹'
    m = re.match(r"^([\d.]+)\s*(m?V)[\s_/-]*s([⁻\d-]*)$", s, re.I)
    if m:
        unit = m.group(2)
        suffix = "⁻¹" if not m.group(3) else m.group(3)
        return f"{m.group(1)} {unit} s{suffix}"
    m = re.match(r"^([\d.]+)\s*(A/g|mA/g|C/g|mA\s*cm-2)$", s, re.I)
    if m:
        return s
    return s


def _want_legend(spec: FigureSpec, n_labeled_handles: int, stacked_with_labels: bool = False) -> bool:
    if spec.legend is not None:
        return bool(spec.legend)
    if stacked_with_labels and spec.extra.get("curve_labels", True):
        return False
    return n_labeled_handles > 1


def _apply_legend(ax, spec: FigureSpec, handles=None, labels=None, default_loc="best", force_above=False) -> Any:
    if handles is None:
        handles, labels = ax.get_legend_handles_labels()
    # Filter out empty labels or explicit underscore labels; run labels through _safe_label for Arial math glyphs
    pairs = [(h, _safe_label(str(l))) for h, l in zip(handles, labels) if l and not str(l).startswith("_")]
    if not pairs:
        return None
    hs, ls = zip(*pairs)
    n = len(pairs)
    ncol = int(spec.extra.get("legend_ncol", 0)) or (1 if n <= 4 else (2 if n <= 8 else 3 if n <= 15 else 4))
    loc_opt = spec.extra.get("legend_loc")
    above = force_above or loc_opt == "above"
    fs = max(float(spec.extra.get("font_min_pt", 5.0)), spec.font_pt - (0.5 if spec.journal == "Nature" else 0.0))
    if above:
        leg = ax.legend(hs, ls, loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=min(ncol, max(1, n)),
                        frameon=False, handlelength=1.7, handletextpad=0.5, columnspacing=1.0,
                        labelspacing=0.25, fontsize=fs, borderaxespad=0.0)
    else:
        loc = loc_opt if loc_opt and loc_opt != "above" else default_loc
        crowded = n > 6 or bool(spec.extra.get("legend_backing", False))
        leg = ax.legend(hs, ls, loc=loc, ncol=ncol if n > 4 else 1,
                        frameon=True if crowded else False, handlelength=1.6 if n <= 8 else 1.3, handletextpad=0.5,
                        columnspacing=0.9, labelspacing=0.28 if n > 6 else 0.35,
                        fontsize=fs, borderaxespad=0.3,
                        facecolor="white", edgecolor="none", framealpha=0.88) if crowded else ax.legend(
                        hs, ls, loc=loc, ncol=ncol if n > 4 else 1, frameon=False,
                        handlelength=1.6 if n <= 8 else 1.3, handletextpad=0.5,
                        columnspacing=0.9, labelspacing=0.28 if n > 6 else 0.35,
                        fontsize=fs, borderaxespad=0.3)
    return leg


# ---------------------------------------------------------------------------
# Specialized drawers
# ---------------------------------------------------------------------------

def _draw_xps_narrow(ax, x, y, spec: FigureSpec, colors: list[str]):
    r = models.fit_xps(
        x, y, baseline=spec.baseline or "Shirley",
        max_peaks=int(spec.extra.get("max_peaks", 4)),
        peak_centers=spec.extra.get("peak_centers"),
        peak_labels=spec.extra.get("peak_labels"),
        min_prom_frac=float(spec.extra.get("min_prom_frac", 0.045)),
    )
    b = r["baseline"]
    fills = list(PALETTE.get("xps_fills", ["#7FC8A9", "#F4A261", "#E76F51", "#8ECAE6", "#C77DFF"]))
    # Sort x ascending for clean fill_between geometry (fills work either way, but ensure baseline alignment)
    for i, comp in enumerate(r["components"]):
        pk = r["peaks"][i]
        col = fills[i % len(fills)]
        # Offset fill to global baseline min + (b - b) -> fill above Shirley baseline line
        ax.fill_between(x, b, b + comp, color=col, alpha=0.55, linewidth=0, zorder=2)
        ax.plot(x, b + comp, color=col, lw=0.75, alpha=0.95, zorder=3)

    ax.plot(x, b, color=PALETTE["semantic"]["baseline"], lw=0.85, ls=":", zorder=4, label=r["baseline_name"] + " baseline")
    ax.plot(x, r["envelope"], color=PALETTE["semantic"]["envelope"], lw=1.35, zorder=5, label="Envelope (fit)")
    # Raw experimental data as open circles sampled evenly so points are distinguishable (not a black blob)
    n_mark = int(spec.extra.get("raw_marker_count", 70))
    step_mk = max(1, len(x) // max(n_mark, 10))
    ax.plot(x, y, linestyle="none", marker="o", ms=2.7, mfc="white", mec="#333333", mew=0.65,
            markevery=step_mk, zorder=6, label="Raw data")

    # Component legend labels (chemical state if provided, else binding energy) placed above peaks without collision
    lab_handles = []
    for i, pk in enumerate(r["peaks"]):
        col = fills[i % len(fills)]
        txt = str(pk["label"]) if pk["label"] else f"{pk['center']:.1f}"
        lab_handles.append((pk, txt))

    # Compute display positions to avoid label overlaps along x
    ax_xlim_lo, ax_xlim_hi = x.min(), x.max()
    xs_sorted = np.sort(x)
    # 1D spreading in normalized [0,1] position space
    u_pos = sorted([(pk["center"] - ax_xlim_lo) / max(ax_xlim_hi - ax_xlim_lo, 1e-12) for pk, _ in lab_handles])
    # Order left-to-right on screen: for reverse_x, larger BE is left; sort by screen fraction
    # Bind each label to its OWN component curve (avoid index mismatch after spatial sorting)
    screen_items = []
    for pk, txt in lab_handles:
        comp_idx = r["peaks"].index(pk)
        comp_arr = r["components"][comp_idx]
        u = ((ax_xlim_hi - pk["center"]) / max(ax_xlim_hi - ax_xlim_lo, 1e-12)
             if spec.reverse_x else (pk["center"] - ax_xlim_lo) / max(ax_xlim_hi - ax_xlim_lo, 1e-12))
        screen_items.append((u, pk, txt, comp_arr))
    screen_items.sort(key=lambda t: t[0])
    min_gap = min(0.24, max(0.095, 0.017 * max(len(t[2]) + 4 for t in screen_items)))
    us = [it[0] for it in screen_items]
    for _ in range(30):
        for k in range(1, len(us)):
            if us[k] - us[k - 1] < min_gap:
                mid = 0.5 * (us[k] + us[k - 1])
                us[k - 1] = mid - min_gap / 2
                us[k] = mid + min_gap / 2
        # clamp with margin from edges
        span_u = max(min_gap * (len(us) - 1), 0.0)
        shift = 0.0
        if us[0] < 0.04:
            shift = 0.04 - us[0]
        elif us[-1] > 0.96:
            shift = 0.96 - us[-1]
        us = [min(0.96, max(0.04, u + shift)) for u in us]

    y_data_min = float(np.nanmin(y))
    y_data_max = float(np.nanmax(np.concatenate([y, r["envelope"]])))
    yspan = max(y_data_max - y_data_min, 1e-12)
    band_y = y_data_max + 0.06 * yspan
    for k, (u0, pk, txt, comp_arr) in enumerate(screen_items):
        u = us[k]
        x_txt = ax_xlim_hi - u * (ax_xlim_hi - ax_xlim_lo) if spec.reverse_x else ax_xlim_lo + u * (ax_xlim_hi - ax_xlim_lo)
        idx = int(np.argmin(np.abs(x - pk["center"])))
        y_apex = float(b[idx] + comp_arr[idx])
        y_txt = band_y + (0.065 * yspan if abs(u - u0) > 0.04 and k % 2 else 0.0)
        is_pure_num = txt.replace(".", "").isdigit()
        label_txt = f"{txt}\n{pk['center']:.1f}" if not is_pure_num else f"{pk['center']:.1f}"
        ax.plot([x_txt, pk["center"]], [y_txt - 0.018 * yspan, y_apex + 0.012 * yspan],
                color="#B8B8B8", lw=0.55, zorder=6, clip_on=False)
        ax.text(x_txt, y_txt, _safe_label(label_txt),
                ha="center", va="bottom", fontsize=max(float(spec.extra.get("font_min_pt", 5.0)), spec.font_pt - 0.5),
                color="#222222", zorder=9, linespacing=1.05)

    ax.set_ylim(y_data_min - 0.04 * yspan, band_y + (0.49 if spec.extra.get("show_fit_stats", True) else 0.22) * yspan)
    ax.margins(x=0.02)
    handles = [
        Line2D([0], [0], marker="o", color="none", mfc="white", mec="#333333", mew=0.7, ms=3.4, label="Raw data"),
        Line2D([0], [0], color="#1A1A1A", lw=1.3, label="Envelope"),
        Line2D([0], [0], color=PALETTE["semantic"]["baseline"], lw=0.85, ls=":", label=f"{r['baseline_name']} bg"),
    ]
    if len(lab_handles) <= 5 and spec.legend is not False:
        for i, (pk, txt) in enumerate(lab_handles):
            if pk["label"] and not txt.replace(".", "").isdigit():
                handles.append(Line2D([0], [0], color=fills[i % len(fills)], lw=2.2, label=str(txt)))
    leg = None
    if spec.legend is True or (spec.legend is None and len(handles) > 3 and spec.extra.get("xps_component_legend", False)):
        leg = _apply_legend(ax, spec, handles=handles, default_loc="upper left", force_above=bool(spec.extra.get("legend_above")))
    if spec.extra.get("show_fit_stats", True):
        ax.text(0.03, 0.95, f"$R^2$ = {r['r2']:.3f}",
                transform=ax.transAxes, va="top", ha="left", fontsize=spec.font_pt, color="#444444")
    _style_axes(ax, spec, spec.xlabel or "Binding Energy (eV)", spec.ylabel or "Intensity (a.u.)")
    # _style_axes preserves direction; enforce x range tightly around data with padding
    xpad = 0.02 * (x.max() - x.min())
    if spec.reverse_x:
        ax.set_xlim(x.max() + xpad, x.min() - xpad)
    else:
        ax.set_xlim(x.min() - xpad, x.max() + xpad)
    # Reset ylim after _style_axes (style doesn't change ylim)
    ax._fit_quality = {"kind": "XPS_NARROW", "r2": r["r2"], "centers": [round(p["center"], 3) for p in r["peaks"]],
                       "fwhms": [round(p["fwhm"], 3) for p in r["peaks"]]}
    return leg


def y_apex_approx(r, x, cen):
    idx = int(np.argmin(np.abs(x - cen)))
    return float(r["baseline"][idx])


def _draw_stacked_or_spectra(ax, x_cols_y: list[tuple[np.ndarray, np.ndarray, str]], spec: FigureSpec, colors: list[str]):
    stack = spec.stack
    curve_labels = bool(spec.extra.get("curve_labels", stack)) and stack
    n = len(x_cols_y)
    norm_on = bool(spec.extra.get("stack_normalize", stack))
    stack_step_opt = spec.extra.get("stack_step")

    # Compute normalized/plotted curves and offsets starting at 0 for first curve
    plot_items = []
    ranges = []
    prepped = []
    for x, y, lab in x_cols_y:
        yv = np.asarray(y, dtype=float)
        xv = np.asarray(x, dtype=float)
        m = np.isfinite(xv) & np.isfinite(yv)
        xv, yv = xv[m], yv[m]
        b0 = float(np.percentile(yv, 8)) if stack and norm_on else 0.0
        yc = yv - b0 if stack and norm_on else yv
        scale = float(np.percentile(np.abs(yc), 99.2)) or (float(np.max(np.abs(yc))) or 1.0)
        if stack and norm_on:
            yn = yc / max(scale, 1e-12)
        else:
            yn = yv
        span = float(np.percentile(yn, 99.5) - np.percentile(yn, 2)) or (float(yn.max() - yn.min()) or 1.0)
        prepped.append((xv, yn, lab, span))
        ranges.append(span)

    step = float(stack_step_opt) if stack_step_opt is not None else (1.28 * float(np.median(ranges)) if stack else 0.0)
    offsets = []
    for i, (xv, yn, lab, span) in enumerate(prepped):
        off = i * step if stack else 0.0
        offsets.append(off)
        col = colors[i % len(colors)]
        ls = spec.extra.get("line_style", "-") if i < len(colors) else "-"
        if i >= len(colors):
            ls = ["-", "--", "-.", ":"][(i // len(colors)) % 4]
        ax.plot(xv, yn + off, color=col, lw=float(spec.extra.get("data_lw", 1.1)), ls=ls, zorder=3, label=lab)
        plot_items.append((xv, yn + off, off, lab))

    if stack:
        top_val = max(float(np.max(yp)) for _, yp, _, _ in plot_items)
        bot_val = min(float(np.min(yp)) for _, yp, _, _ in plot_items)
        pad_y = (top_val - bot_val) * 0.09
        ax.set_ylim(bot_val - (top_val - bot_val) * 0.04, top_val + pad_y + 0.10 * max(top_val - bot_val, 1.0) * 0.4)

        # Vertical guide lines: user-specified positions or auto shared characteristic peaks
        guide_pos = spec.extra.get("guide_lines") or spec.extra.get("peak_guides_list")
        guide_labels_on = bool(spec.extra.get("guide_labels", False))
        if guide_pos is None and spec.extra.get("peak_guides", False):
            # Reference = mean of min-max normalized curves interpolated on common ascending x
            gx_max = max(float(xv.max()) for xv, _, _, _ in prepped)
            gx_lo = min(float(xv.min()) for xv, _, _, _ in prepped)
            grid = np.linspace(gx_lo, gx_max, 800)
            acc = np.zeros_like(grid)
            for xv, yn, _, _ in prepped:
                o = np.argsort(xv)
                v = np.interp(grid, xv[o], yn[o])
                v = v - np.percentile(v, 5)
                mx = np.max(v) or 1.0
                acc += v / mx
            acc /= n
            from scipy.signal import find_peaks
            pks, props = find_peaks(acc, prominence=0.12 * acc.max(), distance=max(15, len(grid) // 35))
            if len(pks):
                sel = np.argsort(props["prominences"])[-min(5, len(pks)):]
                guide_pos = sorted(float(grid[pks[i]]) for i in sel)
            else:
                guide_pos = []
        if guide_pos:
            for gp in guide_pos:
                ax.axvline(float(gp), color=PALETTE["semantic"]["guide_line"], lw=0.6, ls=(0, (3, 3)), zorder=1)
            if guide_labels_on:
                lo, hi = ax.get_ylim()
                span_y = hi - lo
                # Place guide labels near top inside frame, stagger if close in data coords
                g_sorted = sorted(float(g) for g in guide_pos)
                # Keep each label exactly on its guide line x; avoid collisions via vertical levels only
                levels_y = [0.025, 0.075, 0.125, 0.175]
                last_x_at_level = [None] * len(levels_y)
                min_dx = 0.045 * abs(ax.get_xlim()[1] - ax.get_xlim()[0])
                fmt = (lambda v: f"{v:.1f}") if max(abs(g) for g in g_sorted) < 200 else (lambda v: f"{v:.0f}")
                for g in g_sorted:
                    chosen = 0
                    for lv_i in range(len(levels_y)):
                        lx = last_x_at_level[lv_i]
                        if lx is None or abs(g - lx) >= min_dx:
                            chosen = lv_i
                            break
                    else:
                        chosen = len(levels_y) - 1
                    last_x_at_level[chosen] = g
                    ax.text(g, hi - span_y * levels_y[chosen], fmt(g),
                            ha="center", va="top", fontsize=max(float(spec.extra.get("font_min_pt", 5.0)), spec.font_pt - 1.0),
                            color="#555555", rotation=0,
                            bbox=dict(boxstyle="square,pad=0.1", fc="white", ec="none", alpha=0.9), zorder=8)

    xlabel = spec.xlabel or "x"
    ylabel = spec.ylabel or "Intensity (a.u.)"
    _style_axes(ax, spec, xlabel, ylabel, hide_y_numbers=(stack and not spec.extra.get("stack_y_numbers", False)))
    # Set final data limits explicitly and idempotently (reverse_x preserved here)
    lo_x = min(float(np.min(xv)) for xv, _, _ in x_cols_y)
    hi_x = max(float(np.max(xv)) for xv, _, _ in x_cols_y)
    xpad_x = 0.012 * max(hi_x - lo_x, 1e-12)
    if spec.reverse_x:
        ax.set_xlim(hi_x + xpad_x, lo_x - xpad_x)
    else:
        ax.set_xlim(lo_x - xpad_x, hi_x + xpad_x)
    if stack:
        top_val = max(float(np.max(yp)) for _, yp, _, _ in plot_items)
        bot_val = min(float(np.min(yp)) for _, yp, _, _ in plot_items)
        span_y_all = max(top_val - bot_val, 1e-12)
        ax.set_ylim(bot_val - span_y_all * 0.04, top_val + span_y_all * 0.12)

    # Curve-side labels placed AFTER final limits so target_x maps to exact screen position
    if stack and curve_labels:
        cur_xlim = ax.get_xlim()
        screen_left_x, screen_right_x = cur_xlim[0], cur_xlim[1]  # in display order (from > to when reversed)
        ux = float(spec.extra.get("label_x_frac", 0.035))
        target_x = screen_left_x + ux * (screen_right_x - screen_left_x)
        for i, (xv, yp, off, lab) in enumerate(plot_items):
            idx = int(np.argmin(np.abs(xv - target_x)))
            w_win = max(2, len(xv) // 100)
            y_loc = float(np.max(yp[max(0, idx - w_win):min(len(yp), idx + w_win + 1)]))
            ha = "left" if ux < 0.5 else "right"
            ax.annotate(_safe_label(str(lab)), xy=(target_x, y_loc), xytext=(0 if ha == "left" else -2, 5),
                        textcoords="offset points", ha=ha, va="bottom",
                        fontsize=spec.font_pt, color=colors[i % len(colors)] if spec.extra.get("label_colored", False) else "#222222",
                        bbox=dict(boxstyle="square,pad=0.08", fc="white", ec="none", alpha=0.88), zorder=10)

    # XRD-specific: standard card reference vertical sticks in bottom strip + non-overlapping 2θ peak labels
    if kind_xrd := (spec.kind == "XRD_STACK"):
        from scipy.signal import find_peaks
        top_val = max(float(np.max(yp)) for _, yp, _, _ in plot_items)
        bot_val = min(float(np.min(yp)) for _, yp, _, _ in plot_items)
        span_y_all = max(top_val - bot_val, 1e-9)
        card_pos = spec.extra.get("card_positions")
        if card_pos is None and spec.extra.get("card_lines", True):
            xv0, yv0, _, _ = prepped[0]
            yb = yv0 - np.percentile(yv0, 5)
            pks, props = find_peaks(yb, prominence=0.10 * (np.max(yb) - np.min(yb) + 1e-12), distance=max(5, len(xv0) // 80))
            if len(pks):
                top_idx = np.argsort(props["prominences"])[-min(12, len(pks)):]
                card_pos = sorted(float(xv0[pks[i]]) for i in top_idx)
        if card_pos and spec.extra.get("card_lines", True):
            # Reserve clean reference strip below lowest stacked curve
            ax.set_ylim(bot_val - 0.20 * span_y_all, top_val + 0.14 * span_y_all)
            for xp in card_pos:
                if min(lo_x, hi_x) <= float(xp) <= max(lo_x, hi_x):
                    ax.plot([float(xp), float(xp)], [bot_val - 0.175 * span_y_all, bot_val - 0.045 * span_y_all],
                            color="#444444", lw=0.8, zorder=2)
            if spec.extra.get("card_label"):
                xl_scr = screen_left_x_for_lbl = ax.get_xlim()[0]
                xspan_scr = ax.get_xlim()[1] - ax.get_xlim()[0]
                ax.text(ax.get_xlim()[0] + 0.025 * xspan_scr, bot_val - 0.11 * span_y_all,
                        str(spec.extra["card_label"]), ha="left", va="center", fontsize=spec.font_pt - 0.5, color="#444444",
                        bbox=dict(boxstyle="square,pad=0.1", fc="white", ec="none", alpha=0.9), zorder=9)

        if spec.extra.get("peak_position_labels", True):
            # Choose up to N strongest peaks on top-most curve (or explicit peak_positions_2theta)
            pk_pos = spec.extra.get("peak_positions_2theta")
            xtop, ytop, _, _ = plot_items[-1]
            if pk_pos is None:
                yt0 = ytop - np.percentile(ytop, 5)
                pks2, pr2 = find_peaks(yt0, prominence=0.10 * (np.max(yt0) - np.min(yt0) + 1e-12), distance=max(4, len(xtop) // 90))
                if len(pks2):
                    sel = np.argsort(pr2["prominences"])[-min(int(spec.extra.get("max_2theta_labels", 6)), len(pks2)):]
                    pk_pos = [float(xtop[pks2[i]]) for i in sel]
            if pk_pos:
                # Build (xpos, label, peak_y) sorted in screen-left to screen-right display order
                xlim0, xlim1 = ax.get_xlim()
                screen_lo, screen_hi = (xlim0, xlim1) if xlim0 < xlim1 else (xlim1, xlim0)
                items_pk = []
                for xv_p in pk_pos:
                    fx = (float(xv_p) - screen_lo) / max(screen_hi - screen_lo, 1e-12)
                    idx = int(np.argmin(np.abs(xtop - float(xv_p))))
                    py_pk = float(ytop[idx])
                    fmt = f"{float(xv_p):.1f}" if abs(float(xv_p)) < 1000 else f"{float(xv_p):.0f}"
                    items_pk.append([fx, fmt, py_pk])
                items_pk.sort(key=lambda t: t[0])
                # Minimum horizontal separation estimated conservatively from text length and axis width mm
                fw_mm = float(spec.width_mm) * 0.72
                min_dx_f = max(0.075, max((len(it[1]) + 1) * (spec.font_pt - 0.5) * 0.3528 * 0.62 / max(fw_mm, 20.0) for it in items_pk))
                us = [it[0] for it in items_pk]
                for _ in range(60):
                    moved = False
                    for j in range(1, len(us)):
                        if us[j] - us[j - 1] < min_dx_f:
                            mid = 0.5 * (us[j] + us[j - 1])
                            us[j - 1] = mid - min_dx_f / 2.0
                            us[j] = mid + min_dx_f / 2.0
                            moved = True
                    # clamp within [0.03, 0.97] while preserving spacing
                    shift = max(0.03 - us[0], 0.0)
                    if us[-1] + shift > 0.97:
                        shift = 0.97 - us[-1]
                    if abs(shift) > 1e-9:
                        us = [u + shift for u in us]
                    if not moved:
                        break
                # Widen top ylim to fit 2 label rows above highest peak
                max_pk_y = max(it[2] for it in items_pk)
                ax.set_ylim(bot_val - (0.20 if (card_pos and spec.extra.get("card_lines", True)) else 0.05) * span_y_all,
                            max(top_val, max_pk_y) + 0.26 * span_y_all)
                ylo_l, yhi_l = ax.get_ylim()
                for k, (u_fx, lbl_s, py_pk) in enumerate(items_pk):
                    lx = screen_lo + u_fx * (screen_hi - screen_lo)
                    level = k % 2 if len(items_pk) > 3 and min_dx_f < 0.14 else 0
                    ly_frac = 0.895 + 0.065 * level if level == 0 else 0.955
                    # map fraction of ylim span directly
                    ly = ylo_l + (0.88 if level == 0 else 0.955) * (yhi_l - ylo_l)
                    ax.plot([float(xv_p), lx], [py_pk + 0.01 * span_y_all, ly - 0.022 * span_y_all],
                            color="#999999", lw=0.45, zorder=7)
                    ax.text(lx, ly, lbl_s, ha="center", va="bottom", fontsize=max(float(spec.extra.get("font_min_pt", 5.0)), spec.font_pt - 1.0),
                            color="#222222", bbox=dict(boxstyle="square,pad=0.05", fc="white", ec="none", alpha=0.88), zorder=10)

    leg = None
    if not curve_labels or spec.legend is True:
        leg = _apply_legend(ax, spec, force_above=bool(spec.extra.get("legend_above")) or n > 6)
    return leg


def _draw_eis_inset_clean(ax, spec: FigureSpec):
    """Frameless clean Randles equivalent-circuit schematic drawn with primitives in axes coords."""
    x0, y0 = float(spec.extra.get("circuit_x", 0.07)), float(spec.extra.get("circuit_y", 0.68))
    col = "#333333"
    lw = 0.85

    def seg(xa, ya, xb, yb):
        ax.plot([xa, xb], [ya, yb], transform=ax.transAxes, color=col, lw=lw, zorder=12, clip_on=False)

    # Main branch y=0.85 from u=0.06 to u=0.42; parallel loop between u=0.20 and u=0.34 (top=0.90, bot=0.68)
    yt, ym, yb = y0 + 0.20, y0 + 0.11, y0 + 0.02
    u0 = x0
    # Left terminal wire
    seg(u0, ym, u0 + 0.03, ym)
    # Rs resistor horizontal (u0+0.03 .. u0+0.11)
    xs = np.linspace(u0 + 0.03, u0 + 0.11, 9)
    ys = np.array([ym] + [ym + (0.022 if i % 2 else -0.022) for i in range(1, 8)] + [ym])
    ax.plot(xs, ys, transform=ax.transAxes, color=col, lw=lw, zorder=12, clip_on=False)
    # Wire to parallel block left rail
    uB, uC = u0 + 0.13, u0 + 0.29
    seg(u0 + 0.11, ym, uB, ym)
    seg(uB, yt, uB, yb)  # left vertical rail
    seg(uC, yt, uC, yb)  # right vertical rail
    # Upper parallel branch: Rct resistor
    seg(uB, yt, uB + 0.035, yt)
    xs2 = np.linspace(uB + 0.035, uB + 0.105, 9)
    ys2 = np.array([yt] + [yt + (0.022 if i % 2 else -0.022) for i in range(1, 8)] + [yt])
    ax.plot(xs2, ys2, transform=ax.transAxes, color=col, lw=lw, zorder=12, clip_on=False)
    seg(uB + 0.105, yt, uC, yt)
    # Lower parallel branch: CPE capacitor plates
    uc = 0.5 * (uB + uC)
    seg(uB, yb, uc - 0.012, yb)
    seg(uc - 0.012, yb - 0.035, uc - 0.012, yb + 0.035)
    seg(uc + 0.012, yb - 0.035, uc + 0.012, yb + 0.035)
    seg(uc + 0.012, yb, uC, yb)
    # Right output wire
    seg(uC, ym, uC + 0.05, ym)

    fs = float(spec.extra.get("font_min_pt", 5.0)) + 0.5 if spec.font_pt < 6.5 else float(spec.font_pt)
    ax.text(u0 + 0.07, ym + 0.04, r"$R_s$", transform=ax.transAxes, ha="center", va="bottom", fontsize=fs, color=col)
    ax.text(uB + 0.075, yt + 0.035, r"$R_{ct}$", transform=ax.transAxes, ha="center", va="bottom", fontsize=fs, color=col)
    ax.text(uc, yb - 0.05, "CPE", transform=ax.transAxes, ha="center", va="top", fontsize=fs, color=col)


def _draw_eis(ax, ds: Dataset, xi: int, yis: list[int], spec: FigureSpec, colors: list[str]):
    from detect import eis_columns
    yis, fi = eis_columns(ds, xi, yis, spec.extra)
    neg_opt = spec.extra.get("negate_y")
    traces = []
    for k, yidx in enumerate(yis):
        xk, zk = _valid_pairs(ds, xi, yidx)
        if not len(zk):
            raise ValueError("No finite EIS pairs")
        negate = np.median(zk) < 0 if neg_opt is None else neg_opt
        zk_p = -zk if negate else zk
        traces.append((xk, zk_p, negate))
        col = colors[k % len(colors)]
        ms = float(spec.extra.get("marker_size", 3.6))
        default_labs = ["EIS"] * len(yis) if len(yis) == 1 else [ds.columns[y] for y in yis]
        lab = spec.extra.get("legend_labels", default_labs)
        label = lab[k] if k < len(lab) else default_labs[k]
        if spec.extra.get("linesymbol", True):
            ax.plot(xk, zk_p, "-", color=col, lw=0.9, alpha=0.85, zorder=2)
        ax.plot(xk, zk_p, linestyle="none", marker="o", ms=ms, mfc="white", mec=col, mew=0.9, zorder=3, label=_nice_legend_label(label))

    x, z_plot, negate = traces[0]
    if spec.extra.get("fit_randles"):
        if fi is None or len(x) <= 15 or len(traces) != 1:
            raise ValueError("Randles fit requires a frequency column and one spectrum with >15 points")
        try:
            from scipy.optimize import least_squares
            raw_x, raw_z, freq = (np.asarray(ds.series[k]) for k in (xi, yis[0], fi))
            n = min(len(raw_x), len(raw_z), len(freq))
            valid = np.isfinite(raw_x[:n]) & np.isfinite(raw_z[:n]) & np.isfinite(freq[:n]) & (freq[:n] > 0)
            f = freq[:n][valid]
            zr_m = raw_x[:n][valid]
            zi_m = raw_z[:n][valid]
            if negate:
                zi_m = -zi_m
            if len(f) < 5:
                raise ValueError("Insufficient valid frequencies")
            w = 2 * np.pi * f

            def res(p):
                Rs, Rct, C, alpha = p
                jw = 1j * w
                Z = Rs + Rct / (1.0 + (jw * Rct * C) ** alpha)
                return np.concatenate((Z.real - zr_m, -Z.imag - zi_m))

            zr_scale = max(zr_m.max(), 1e-3)
            p0 = [max(float(np.min(zr_m)), 1e-6), zr_scale * 0.5, 1e-3, 0.85]
            sol = least_squares(res, p0, bounds=([0, 1e-9, 1e-12, 0.4], [zr_scale * 2, zr_scale * 10, 10.0, 1.0]))
            if not sol.success:
                raise RuntimeError(sol.message)
            Rs, Rct, C, alpha = sol.x
            f_dense = np.logspace(np.log10(f.min()), np.log10(f.max()), 400)
            w_dense = 2 * np.pi * f_dense
            Zd = Rs + Rct / (1.0 + (1j * w_dense * Rct * C) ** alpha)
            ax.plot(Zd.real, -Zd.imag, "--", color=PALETTE["semantic"]["fit_line"], lw=1.2, zorder=4, label="Randles fit")
            ax.text(0.05, 0.94, f"$R_s$={Rs:.2f} Ω\n$R_{{ct}}$={Rct:.2f} Ω", transform=ax.transAxes,
                    va="top", ha="left", fontsize=spec.font_pt, color="#333333")
        except Exception as e:
            raise RuntimeError(f"EIS Randles fit failed: {e}") from e

    x = np.concatenate([pair[0] for pair in traces])
    z_plot = np.concatenate([pair[1] for pair in traces])
    ylo = min(0.0, float(np.min(z_plot)) - 0.05 * max(z_plot.max() - z_plot.min(), 1.0))
    yhi = float(np.max(z_plot)) + 0.22 * max(float(np.ptp(z_plot)), 1e-9)
    ax.set_xlim(left=float(np.min(x)) - 0.04 * max(float(np.ptp(x)), 1e-9))
    ax.set_ylim(ylo, yhi)
    if spec.extra.get("eis_equal_aspect", False):
        ax.set_aspect("equal", adjustable="box")
    _style_axes(ax, spec, spec.xlabel or "Z′ (Ω)", spec.ylabel or "-Z″ (Ω)")
    ax.set_ylim(ylo, yhi)
    if spec.extra.get("inset_circuit", False):
        _draw_eis_inset_clean(ax, spec)
    if spec.legend is True or (spec.legend is None and len(yis) > 1):
        ax._legend_artist = _apply_legend(ax, spec, default_loc="upper left", force_above=True)


def _fit_r2_str(s: str, val: float) -> str:
    return f"{s} = {val:.4f}"


def _draw_tauc(ax, x, y, spec: FigureSpec, colors: list[str]):
    r = models.fit_tauc_edge(x, y, window_frac=float(spec.extra.get("tauc_window_frac", 0.2)))
    col = colors[0]
    ax.plot(x, y, "-", color=col, lw=float(spec.extra.get("data_lw", 1.2)), label="Data")
    ax.plot(r["x_line"], r["y_line"], "--", color=PALETTE["semantic"]["fit_line"], lw=1.3, zorder=4, label="Linear fit")
    # Thin vertical guide from (Eg, 0) if helpful, and mark fit window lightly
    yspan = float(np.max(y) - np.min(y)) or 1.0
    ax.set_ylim(bottom=min(float(np.min(y)), 0.0) - 0.04 * yspan, top=float(np.max(y)) * 1.12 + 0.02 * yspan)
    xlo, xhi = float(np.min(x)), float(np.max(x))
    eg = r["eg"]
    # Ensure intercept visible on x axis within plot view
    left_lim = min(xlo, eg) - 0.04 * (xhi - xlo)
    ax.set_xlim(left=left_lim, right=xhi + 0.03 * (xhi - xlo))
    ax.axhline(0, color="#999999", lw=0.6, ls=":", zorder=1)
    ax.text(0.05, 0.94, f"$E_g$ = {eg:.2f} eV\n$R^2$ = {r['r2']:.4f}", transform=ax.transAxes,
            va="top", ha="left", fontsize=spec.font_pt, color="#222222", linespacing=1.25)
    _style_axes(ax, spec, spec.xlabel or "hν (eV)", spec.ylabel or "(αhν)² (a.u.)")
    ax.set_ylim(bottom=min(float(np.min(y)), 0.0) - 0.04 * yspan)
    ax.set_xlim(left=left_lim)
    ax._fit_quality = {"kind": "TAUC", "eg": eg, "r2": r["r2"], "window": [r["x_start"], r["x_end"]]}


def _draw_trpl(ax, x, y, spec: FigureSpec, colors: list[str]):
    r = models.fit_biexp_decay(x, y)
    pos = y[np.isfinite(y) & (y > 0)]
    y_min, y_max = float(np.min(pos)), float(np.max(pos))
    ax.plot(x, y, linestyle="none", marker="o", ms=2.2, mfc="white", mec=colors[0], mew=0.7,
            markevery=max(1, len(x) // 140), label="Data", zorder=2)
    ax.plot(x, r["y_fit"], "-", color=PALETTE["semantic"]["envelope"], lw=1.3, label="Bi-exp. fit", zorder=3)
    _style_axes(ax, spec, spec.xlabel or "Time (ns)", spec.ylabel or "PL Intensity (a.u.)")
    ax.set_yscale("log")
    ax.set_ylim(y_min * 0.7, y_max * 2.8)
    unit = "ns"
    m_u = re.search(r"\(([^)]+)\)", spec.xlabel or "")
    if m_u and len(m_u.group(1)) <= 6:
        unit = m_u.group(1).replace("μ", "µ")
    u_lbl = f" {_safe_label(unit)}" if unit not in ("a.u.",) else ""
    txt = (f"$\\tau_1$ = {r['t1']:.2f}{u_lbl}\n"
           f"$\\tau_2$ = {r['t2']:.2f}{u_lbl}\n"
           f"$\\tau_{{avg}}$ = {r['tau_avg']:.2f}{u_lbl}")
    ax.text(0.97, 0.95, txt, transform=ax.transAxes, va="top", ha="right", fontsize=spec.font_pt, color="#222222", linespacing=1.25)
    if spec.legend is not False:
        _apply_legend(ax, spec, default_loc="lower left")
    ax._fit_quality = {"kind": "TRPL", "t1": r["t1"], "t2": r["t2"], "tau_avg": r["tau_avg"], "r2": r["r2"]}


def _draw_dual_y(ax, ds: Dataset, xi: int, yis: list[int], spec: FigureSpec, colors: list[str]):
    ax2 = ax.twinx()
    handles, labels = [], []
    n = len(yis)
    for k, yi in enumerate(yis):
        x, y = _valid_pairs(ds, xi, yi)
        on_right = (k == n - 1 and n >= 2) or (spec.extra.get("right_cols") and (yi in spec.extra["right_cols"]))
        target = ax2 if on_right else ax
        col = colors[k % len(colors)]
        ls = ["-", "--", "-."][k % 3] if on_right else "-"
        default_labs = ["TG", "DTG"] if spec.kind == "TGA_DTG" else [ds.columns[yi] for yi in yis]
        lab = spec.extra.get("legend_labels", default_labs)
        lbl = lab[k] if k < len(lab) else default_labs[k]
        ln = target.plot(x, y, color=col, ls=ls, lw=float(spec.extra.get("data_lw", 1.15)), marker=("o" if spec.extra.get("scatter") else "none"), ms=2.6, markevery=max(1, len(x)//35), label=_nice_legend_label(lbl))
        handles.extend(ln)
        labels.append(_nice_legend_label(lbl))
        # Color-match axis label & tick labels to its curve (literature rule)
        if on_right:
            ax2.yaxis.label.set_color(col)
            ax2.tick_params(axis="y", colors=col, labelsize=spec.font_pt, direction="in")
            ax2.spines["right"].set_color(col)
            ax2.spines["right"].set_linewidth(float(spec.extra.get("axis_lw", 0.8)))
        else:
            ax.yaxis.label.set_color(col if n == 2 else "#000000")
            ax.tick_params(axis="y", colors=col if n == 2 else "#000000")
    xlabel = spec.xlabel or ds.columns[xi]
    ylabel_l = spec.ylabel or ds.columns[yis[0]]
    ylabel_r = spec.y2label or (ds.columns[yis[-1]] if n >= 2 else "")
    _style_axes(ax, spec, xlabel, ylabel_l)
    ax2.set_ylabel(_safe_label(ylabel_r), fontsize=spec.font_pt + (0.5 if spec.journal != "Nature" else 0.0), color=colors[min(n - 1, len(colors) - 1)])
    ax2.tick_params(axis="y", direction="in", labelsize=spec.font_pt, colors=colors[min(n - 1, len(colors) - 1)])
    ax2.tick_params(axis="y", which="minor", direction="in")
    for s in ax2.spines.values():
        s.set_linewidth(float(spec.extra.get("axis_lw", 0.8)))
    ax2.spines["top"].set_color("#000000")
    # Left spine colored if left label colored; restore bottom/top black
    ax.spines["bottom"].set_color("#000000")
    ax.spines["top"].set_color("#000000")
    if n >= 2 and not spec.extra.get("left_axis_black", False):
        ax.spines["left"].set_color(colors[0])
    ax2.spines["left"].set_visible(False)
    # Ensure y=0 not cropped weirdly; margin padding
    ax.margins(x=0.02, y=0.08)
    ax2.margins(y=0.08)
    if spec.log_y:
        ax2.set_yscale("log")
    if spec.log_x:
        ax2.set_xscale("log")
        ax2.xaxis.set_minor_formatter(NullFormatter())
        ax.xaxis.set_minor_formatter(NullFormatter())
    ax._legend_artist = _apply_legend(ax, spec, handles=handles, labels=labels,
                                      default_loc="best", force_above=bool(spec.extra.get("legend_above", True)))
    ax._twin_ax = ax2


def _draw_stats_box_violin_bar(ax, ds: Dataset, spec: FigureSpec, kind: str, colors: list[str]):
    """Replicate-aware BAR (mean ± SD/SEM + scatter points), BOX, VIOLIN.

    Supports:
      - wide replicate format: each Y column is one group, rows down are replicates.
      - long format: ds.first_cat_labels present -> group values by category label.
    """
    groups, labels, group_colors = [], [], []
    if ds.first_cat_labels is not None and len(ds.series) >= 1:
        # Value in series[0] or first non-id numeric series
        vals = ds.series[-1] if len(ds.series) >= 2 and "id" in ds.columns[0].lower() else ds.series[0]
        cats = list(ds.first_cat_labels)
        uniq_c = list(dict.fromkeys(cats))
        for c in uniq_c:
            arr = np.array([vals[i] for i, cc in enumerate(cats) if cc == c], dtype=float)
            arr = arr[np.isfinite(arr)]
            if len(arr):
                groups.append(arr)
                labels.append(str(c))
    else:
        # columns 1..N are replicate groups (column 0 index/X ignored) unless only 1 series -> treat series[0] as single group
        if len(ds.series) >= 2:
            cols_idx = list(range(1, len(ds.series)))
            if spec.extra.get("y_cols"):
                yis = [resolve_col_index(ds, k) for k in spec.extra["y_cols"]]
                cols_idx = [i for i in yis if i is not None] or cols_idx
            for j in cols_idx:
                arr = np.asarray(ds.series[j], dtype=float)
                groups.append(arr[np.isfinite(arr)])
                labels.append(ds.columns[j])
        else:
            arr = np.asarray(ds.series[0], dtype=float)
            groups.append(arr[np.isfinite(arr)])
            labels.append(ds.columns[0])

    groups = [g for g in groups if len(g) > 0]
    labels = labels[:len(groups)] or [f"G{i+1}" for i in range(len(groups))]
    if not groups:
        return
    n = len(groups)
    xs = np.arange(1, n + 1)
    col_list = colors if len(colors) >= n else (colors * ((n // len(colors)) + 1))[:n]
    fs = spec.font_pt

    if kind == "BAR":
        means = [float(np.mean(g)) for g in groups]
        mode = str(spec.extra.get("error_mode", "SD")).upper()
        errs = []
        for g in groups:
            sd = float(np.std(g, ddof=1)) if len(g) > 1 else 0.0
            errs.append(sd / np.sqrt(len(g)) if mode == "SEM" and len(g) > 1 else sd)
        bars = ax.bar(xs, means, yerr=errs, width=float(spec.extra.get("bar_width", 0.58)),
                      color=col_list, edgecolor="#222222", linewidth=0.85, capsize=2.6,
                      error_kw=dict(lw=0.85, ecolor="#222222", capthick=0.85), alpha=0.88, zorder=2)
        # Overlay individual replicate points (jittered deterministic) — literature standard
        if spec.extra.get("show_points", True):
            rng = np.random.default_rng(42)
            for i, g in enumerate(groups):
                jit = rng.uniform(-0.11, 0.11, len(g))
                ax.scatter(np.full(len(g), xs[i]) + jit, g, s=9, color="#222222", alpha=0.8, zorder=4, linewidths=0)
        ymin, ymax = min(0.0, min(means) - max(errs)), max(means) + max(errs)
        _style_axes(ax, spec, spec.xlabel or "", spec.ylabel or ("Mean ± " + mode))
        ax.set_xticks(xs)
        ax.set_xticklabels([_safe_label(l) for l in labels])
        ax.xaxis.set_minor_locator(NullLocator())
        ax.tick_params(axis="x", which="minor", bottom=False, top=False)
        if ymin >= -1e-12 and spec.extra.get("zero_baseline", True):
            ax.set_ylim(0, ymax * 1.18 + 1e-9)
        else:
            ax.set_ylim(ymin - (ymax - ymin) * 0.12, ymax * 1.18)

    elif kind in ("BOX", "VIOLIN"):
        positions = xs
        if kind == "BOX":
            bp = ax.boxplot(groups, positions=positions, widths=0.55, patch_artist=True, showfliers=False,
                            boxprops=dict(facecolor="#DDE7F0", edgecolor="#222222", lw=0.85),
                            medianprops=dict(color="#D55E00", lw=1.25),
                            whiskerprops=dict(color="#222222", lw=0.85), capprops=dict(color="#222222", lw=0.85))
            for i, box in enumerate(bp["boxes"]):
                box.set_facecolor(col_list[i % len(col_list)])
                box.set_alpha(0.55)
        else:
            vp = ax.violinplot(groups, positions=positions, showmedians=True, showextrema=False, widths=0.75)
            for i, body in enumerate(vp["bodies"]):
                body.set_facecolor(col_list[i % len(col_list)])
                body.set_alpha(0.55)
                body.set_edgecolor("#222222")
                body.set_linewidth(0.8)
            vp["cmedians"].set_color("#222222")
            vp["cmedians"].set_linewidth(1.1)
        if spec.extra.get("show_points", True):
            rng = np.random.default_rng(7)
            for i, g in enumerate(groups):
                jit = rng.uniform(-0.14, 0.14, len(g))
                ax.scatter(np.full(len(g), positions[i]) + jit, g, s=7, color="#222222", alpha=0.65, zorder=5, linewidths=0)
        _style_axes(ax, spec, spec.xlabel or "", spec.ylabel or "Value")
        ax.set_xlim(0.4, n + 0.6)
        ax.set_xticks(list(positions))
        ax.set_xticklabels([_safe_label(l) for l in labels])
        ax.xaxis.set_minor_locator(NullLocator())
        ax.tick_params(axis="x", which="minor", bottom=False, top=False)


def _draw_bet(ax, ds: Dataset, spec: FigureSpec, colors: list[str]):
    """N2 adsorption/desorption isotherm (supports 3-col [P/P0, ads, des] or 4-col [x1,ads,x2,des])."""
    cols_l = [c.lower() for c in ds.columns]
    ads_i = next((i for i, c in enumerate(cols_l) if "ads" in c and "des" not in c), 1 if len(ds.series) >= 2 else 0)
    des_i = next((i for i, c in enumerate(cols_l) if "des" in c), None)
    xi = 0
    if des_i is not None:
        x1, ya = _valid_pairs(ds, xi, ads_i)
        x2, yd = _valid_pairs(ds, xi if des_i - 1 == xi else des_i - 1, des_i)
        ax.plot(x1, ya, "-o", ms=3.0, mfc="white", mec=colors[0], mew=0.8, color=colors[0], lw=1.0, markevery=max(1, len(x1)//30), label="Adsorption")
        ax.plot(x2, yd, "-s", ms=2.8, mfc="white", mec=colors[1 % len(colors)], mew=0.8, color=colors[1 % len(colors)], lw=1.0, markevery=max(1, len(x2)//30), label="Desorption")
    else:
        # Generic plot of all Y columns vs chosen X
        xi, yis = _pick_x_y_indices(ds, spec)
        for k, yi in enumerate(yis):
            xx, yy = _valid_pairs(ds, xi, yi)
            ax.plot(xx, yy, "-o", ms=3.0, mfc="white", mec=colors[k % len(colors)], mew=0.8,
                    color=colors[k % len(colors)], lw=1.0, markevery=max(1, len(xx)//25), label=_nice_legend_label(ds.columns[yi]))
    _style_axes(ax, spec, spec.xlabel or "Relative Pressure (P/P$_0$)", spec.ylabel or "Quantity Adsorbed (cm³ g⁻¹)")
    ax.set_xlim(-0.02, 1.03)
    if spec.legend is not False:
        _apply_legend(ax, spec, default_loc="upper left")


def _draw_main(ax, ds: Dataset, spec: FigureSpec) -> None:
    kind = spec.kind
    colors = _series_colors(max(len(ds.series) - 1, 1), spec)
    if spec.extra.get("curves"):
        colors = _series_colors(len(spec.extra["curves"]), spec)

    # Grouped multi-curve instrument data (tensile specimens etc.)
    curves = spec.extra.get("curves")
    if curves:
        x_scale = 100.0 if spec.extra.get("x_scale_percent") else 1.0
        n = len(curves)
        styles = ["-", "--", "-.", ":"]
        for i, c in enumerate(curves):
            x = np.asarray(c["x"], dtype=float) * x_scale
            y = np.asarray(c["y"], dtype=float)
            col = colors[i % len(colors)]
            ls = "-" if i < len(colors) or n > 6 else styles[(i // len(colors)) % len(styles)]
            if n > 8 and i >= len(colors):
                ls = styles[(i // len(colors)) % len(styles)]
            lab = str(c.get("label", f"S{i+1}"))
            prefix = spec.extra.get("legend_prefix", "")
            lbl = f"{prefix}{lab}" if prefix else (lab if spec.extra.get("labels_are_names", True) else f"{prefix}S{lab}")
            ax.plot(x, y, color=col, ls=ls, lw=float(spec.extra.get("data_lw", 1.15)), label=lbl, zorder=3)
            if spec.extra.get("annotate_peak_marker"):
                px, py = c["peak"][0] * x_scale, c["peak"][1]
                ax.plot(px, py, "o", ms=2.4, color=col, zorder=5)

        _style_axes(ax, spec, spec.xlabel or "Strain (%)", spec.ylabel or "Stress (MPa)")
        # Nice origin-anchored axis for tensile curves (start near 0 unless user set xlim)
        if "xlim" not in spec.extra and not spec.log_x:
            xmax_all = max(float(np.max(np.asarray(c["x"], dtype=float))) for c in curves) * x_scale
            ax.set_xlim(left=0 if float(np.min(np.asarray(curves[0]["x"], dtype=float))) >= -0.02 else None,
                        right=xmax_all * 1.04)
        if "ylim" not in spec.extra:
            ymin_all = min(float(np.min(np.asarray(c["y"], dtype=float))) for c in curves)
            ymax_all = max(float(np.max(np.asarray(c["y"], dtype=float))) for c in curves)
            ax.set_ylim(bottom=min(0.0, ymin_all * 1.05) if ymin_all >= -0.1 * abs(ymax_all) else None,
                        top=ymax_all * 1.10 + 1e-9)
        if spec.extra.get("xlim"):
            ax.set_xlim(*spec.extra["xlim"])
        if spec.extra.get("ylim"):
            ax.set_ylim(*spec.extra["ylim"])
        leg = None
        if spec.legend is not False and (spec.legend is True or n > 1):
            leg = _apply_legend(ax, spec, default_loc=spec.extra.get("legend_loc") or "upper left",
                                force_above=bool(spec.extra.get("legend_above")) or (n > 6 and spec.extra.get("legend_above")))
        if spec.extra.get("inset_zoom") or (spec.extra.get("auto_low_strain_inset") and spec.kind == "STRESS_STRAIN"):
            _add_zoom_inset(ax, curves, spec, colors, is_curves=True, x_scale=x_scale)
        if spec.extra.get("corner_text"):
            ax.text(0.04, 0.94, _safe_label(str(spec.extra["corner_text"])), transform=ax.transAxes,
                    va="top", ha="left", fontsize=spec.font_pt, color="#222222")
        ax._legend_artist = leg
        return

    # Heatmap / contour / image / 3D field family
    if kind in ("HEATMAP", "SURFACE_3D", "CONTOUR", "IMAGE", "PHASE", "WIREFRAME_3D", "SCATTER_3D", "BAR_3D") or (kind == "PHASE" and spec.extra.get("contour")):
        _draw_field_v3(ax, ds, spec, colors)
        return

    if kind in ("BAR", "BOX", "VIOLIN"):
        _draw_stats_box_violin_bar(ax, ds, spec, kind, _series_colors(len(ds.series), spec))
        return

    if kind == "PSD":
        vals = ds.series[1 if len(ds.series) > 1 else 0]
        vals = vals[np.isfinite(vals)]
        ax.hist(vals, bins="auto", density=True, color=colors[0], alpha=0.55, edgecolor="#333333", lw=0.8, label="Histogram")
        from scipy.stats import norm
        mu, sd = float(np.mean(vals)), max(float(np.std(vals, ddof=1)), 1e-9)
        gx = np.linspace(vals.min(), vals.max(), 300)
        ax.plot(gx, norm.pdf(gx, mu, sd), color=PALETTE["semantic"]["fit_line"], lw=1.3, label=f"Gaussian (μ={mu:.2f})")
        _style_axes(ax, spec, spec.xlabel or ds.columns[0], spec.ylabel or "Probability Density")
        _apply_legend(ax, spec, default_loc="upper right")
        return

    if kind == "BET":
        _draw_bet(ax, ds, spec, colors)
        return

    xi, yis = _pick_x_y_indices(ds, spec)
    xlabel = spec.xlabel or ds.columns[xi]
    ylabel = spec.ylabel or (ds.columns[yis[0]] if yis else "Y")

    # Advanced / specialized kinds with dedicated drawers
    if kind == "POLAR":
        _draw_polar_mpl(ax, ds, xi, yis, spec, colors)
        return
    if kind == "TERNARY":
        _draw_ternary_mpl(ax, ds, spec, colors)
        return
    if kind == "SMITH":
        _draw_smith_mpl(ax, ds, spec, colors)
        return
    if kind == "CYCLING":
        _draw_cycling_mpl(ax, ds, xi, yis, spec, colors)
        return
    if kind == "BODE":
        _draw_bode_mpl(ax, ds, xi, yis, spec, colors)
        return
    if kind == "MULTI_Y" or spec.extra.get("multi_y"):
        _draw_multi_y_mpl(ax, ds, xi, yis, spec, colors)
        return
    if kind == "MH":
        _draw_mh_mpl(ax, ds, xi, yis, spec, colors)
        return
    if kind == "ENVELOPE":
        _draw_envelope_mpl(ax, ds, xi, yis, spec, colors)
        return
    if kind == "RANK":
        _draw_rank_mpl(ax, ds, spec, colors)
        return
    if kind == "NONLINEAR_FIT" or (kind == "SCATTER_FIT" and (spec.extra.get("fit_model") or (spec.fit and spec.fit != "linear"))):
        if yis:
            x, y = _valid_pairs(ds, xi, yis[0])
            _draw_fit_curve_mpl(ax, x, y, spec, colors)
            return
    if kind == "DIELECTRIC" and len(yis) >= 2 and spec.extra.get("dual_y", True):
        _draw_dual_y(ax, ds, xi, yis, spec, colors)
        return

    # FTIR Transmittance -> Absorbance automatic physical conversion (peaks upward, unit-clean)
    if kind == "FTIR" and spec.extra.get("auto_ftir_absorbance", True):
        unit_hint = (ylabel + " " + " ".join(ds.columns)).lower()
        if "transmittance" in unit_hint or "透过" in unit_hint:
            new_series = []
            for arr in ds.series:
                a = np.asarray(arr, dtype=float)
                # only convert Y columns, leave X untouched
                new_series.append(a)
            t_first = np.asarray(ds.series[yis[0]], dtype=float)
            if np.nanmax(t_first) > 2.0:
                # percentage transmittance 0–100
                if np.nanmax(t_first) <= 105:
                    ds = Dataset(ds.path, list(ds.columns), [ds.series[j] if j == xi else -np.log10(np.clip(np.asarray(ds.series[j], dtype=float) / 100.0, 1e-4, 10.0)) for j in range(len(ds.series))],
                                 note=ds.note + "; FTIR T(%) converted to Absorbance", raw_names=ds.raw_names, col_orig_idx=ds.col_orig_idx, first_cat_labels=ds.first_cat_labels)
            ylabel = spec.ylabel if spec.ylabel and "transmittance" not in spec.ylabel.lower() else "Absorbance (a.u.)"

    if kind == "EIS_NYQUIST":
        _draw_eis(ax, ds, xi, yis, spec, colors)
        return
    if kind == "TAUC" and len(yis) >= 1:
        x, y = _valid_pairs(ds, xi, yis[0])
        _draw_tauc(ax, x, y, spec, colors)
        return
    if kind == "TRPL" and len(yis) >= 1:
        x, y = _valid_pairs(ds, xi, yis[0])
        _draw_trpl(ax, x, y, spec, colors)
        return
    if kind == "XPS_NARROW" and len(yis) >= 1:
        x, y = _valid_pairs(ds, xi, yis[0])
        leg = _draw_xps_narrow(ax, x, y, spec, colors)
        ax._legend_artist = leg
        return

    dual = bool(spec.extra.get("dual_y")) and len(yis) >= 2
    if dual:
        _draw_dual_y(ax, ds, xi, yis, spec, colors)
        return

    # Standard XY / spectra / CV / GCD / etc.
    pairs = [(*_valid_pairs(ds, xi, yi), _nice_legend_label(ds.columns[yi])) for yi in yis]
    pairs = [p for p in pairs if len(p[0]) > 0]
    if not pairs:
        raise ValueError("No valid (x, y) pairs after NaN filtering")

    if spec.stack and len(pairs) > 1:
        leg = _draw_stacked_or_spectra(ax, pairs, spec, _series_colors(len(pairs), spec))
        ax._legend_artist = leg
        return

    # Non-stacked multi-series line/scatter/linesymbol plot
    scatter_only = bool(spec.extra.get("scatter")) and not spec.extra.get("linesymbol") and kind in ("SCATTER", "EIS_NYQUIST")
    line_symbol = bool(spec.extra.get("line_symbol")) or kind in ("CV",)
    n = len(pairs)
    cols_use = _series_colors(n, spec)
    for i, (x, y, lab) in enumerate(pairs):
        col = cols_use[i % len(cols_use)]
        ls = "-" if i < len(cols_use) else ["-", "--", "-.", ":"][(i // len(cols_use)) % 4]
        lbl = lab
        custom_labs = spec.extra.get("legend_labels")
        if custom_labs and i < len(custom_labs):
            lbl = custom_labs[i]
        if scatter_only:
            ax.plot(x, y, linestyle="none", marker=PALETTE["markers"][i % len(PALETTE["markers"])], ms=3.2,
                    mfc="white" if spec.extra.get("open_markers", True) else col, mec=col, mew=0.85, label=lbl, zorder=3)
        elif spec.extra.get("linesymbol") or (kind == "SCATTER_FIT") or (kind == "CYCLING"):
            mk = PALETTE["markers"][i % len(PALETTE["markers"])]
            step_m = max(1, len(x) // 25)
            ax.plot(x, y, "-", color=col, lw=float(spec.extra.get("data_lw", 1.1)), label=lbl, zorder=3) if kind != "SCATTER_FIT" else None
            ax.plot(x, y, linestyle="none" if kind == "SCATTER_FIT" else None, marker=mk, ms=3.3,
                    mfc="white" if spec.extra.get("open_markers", False) else "none" if kind != "SCATTER_FIT" else col,
                    mec=col, mew=0.85, markevery=step_m if len(x) > 40 else 1, label=lbl if kind == "SCATTER_FIT" else None, zorder=4)
            if kind == "SCATTER_FIT":
                r = models.fit_linear(x, y)
                ax.plot(x, r["y_fit"], "-", color=col, lw=1.2, label=None, zorder=3)
                ax.text(0.05 + 0.25 * i, 0.93 - 0.1 * i, f"$R^2$ = {r['r2']:.3f}", transform=ax.transAxes, fontsize=spec.font_pt, color=col)
        else:
            ax.plot(x, y, color=col, ls=ls if len(pairs) > 6 else "-",
                    lw=float(spec.extra.get("data_lw", 1.15)), label=lbl, zorder=3)
            if kind == "XPS_SURVEY" and i == 0:
                ax.plot(x, y, "-", color=col, lw=0.95, zorder=2)

    # Kind-specific overlays
    if kind == "DSC" and spec.extra.get("heatflow_arrow", True):
        ax.annotate("Endo ↑" if spec.extra.get("endo_up", True) else "Exo ↑", xy=(0.06, 0.94), xytext=(0.06, 0.94),
                    textcoords="axes fraction", fontsize=spec.font_pt, color="#333333", va="top")
    if kind == "CV" and spec.extra.get("zero_line", True):
        ymin_all = min(float(np.min(y)) for _, y, _ in pairs)
        ymax_all = max(float(np.max(y)) for _, y, _ in pairs)
        if ymin_all < 0 < ymax_all:
            ax.axhline(0, color="#AAAAAA", lw=0.6, ls="--", zorder=1)
    if kind == "ARRHENIUS" and len(pairs) >= 1:
        x, y, _ = pairs[0]
        r = models.fit_linear(x, y)
        ax.plot(x, r["y_fit"], "--", color=PALETTE["semantic"]["fit_line"], lw=1.3, label="Linear fit")
        ax.text(0.05, 0.92, f"slope = {r['slope']:.3g}\n$R^2$ = {r['r2']:.4f}", transform=ax.transAxes, va="top", fontsize=spec.font_pt)
    elif spec.fit == "linear" and kind not in ("TAUC", "SCATTER_FIT", "ARRHENIUS") and len(pairs) >= 1:
        x, y, _ = pairs[0]
        r = models.fit_linear(x, y)
        ax.plot(x, r["y_fit"], "--", color=PALETTE["semantic"]["fit_line"], lw=1.2, label="Linear fit")
        ax.text(0.05, 0.92, f"$R^2$ = {r['r2']:.4f}", transform=ax.transAxes, va="top", fontsize=spec.font_pt)

    # Peak / characteristic annotations on single top curve for survey/UVVIS/XPS survey
    if kind == "XPS_SURVEY" and pairs:
        from scipy.signal import find_peaks
        x, y, _ = pairs[0]
        pks, props = find_peaks(y - np.percentile(y, 5), prominence=0.12 * (y.max() - y.min()), distance=max(5, len(x)//40))
        if len(pks):
            sel = np.argsort(props["prominences"])[-min(6, len(pks)):]
            for pk in pks[sel]:
                ax.annotate(f"{x[pk]:.0f}", xy=(x[pk], y[pk]), xytext=(0, 4), textcoords="offset points",
                            ha="center", fontsize=max(float(spec.extra.get("font_min_pt", 5.0)), spec.font_pt - 1.0), color="#333333")

    # Inset zoom (connected rectangle so reader knows the magnified region)
    if spec.extra.get("inset_zoom") or spec.extra.get("auto_low_strain_inset"):
        _add_zoom_inset(ax, pairs, spec, cols_use, is_curves=False)

    xlabel_final = spec.xlabel or ds.columns[xi]
    ylabel_final = spec.ylabel or (ds.columns[yis[0]] if yis else ylabel)
    if kind == "TAUC":
        xlabel_final = spec.xlabel or xlabel_final
    _style_axes(ax, spec, xlabel_final, ylabel_final)
    if spec.extra.get("xlim"):
        ax.set_xlim(*spec.extra["xlim"])
    if spec.extra.get("ylim"):
        ax.set_ylim(*spec.extra["ylim"])

    leg = None
    if spec.legend is True or (spec.legend is None and n > 1):
        default_loc = "best"
        leg = _apply_legend(ax, spec, default_loc=default_loc, force_above=bool(spec.extra.get("legend_above")))
    ax._legend_artist = leg
    ax._main_title_done = True


def _add_zoom_inset(ax, data_items, spec: FigureSpec, colors: list[str], is_curves=False, x_scale=1.0):
    if is_curves:
        pairs = [(np.asarray(c["x"], dtype=float) * x_scale, np.asarray(c["y"], dtype=float), str(c.get("label", i+1)))
                 for i, c in enumerate(data_items)]
    else:
        pairs = [(np.asarray(p[0], dtype=float), np.asarray(p[1], dtype=float), p[2] if len(p) > 2 else "") for p in data_items]
    _draw_inset_axes(ax, pairs, spec, colors)


def _draw_field(ax, ds: Dataset, spec: FigureSpec) -> None:
    kind = spec.kind
    x, y, z = ds.series[0], ds.series[1], ds.series[2] if len(ds.series) > 2 else ds.series[0]
    nx = len(np.unique(np.round(x[np.isfinite(x)], 8)))
    ny = len(np.unique(np.round(y[np.isfinite(y)], 8)))
    cmap = spec.extra.get("cmap") or PALETTE["colormaps"]["heatmap"]
    if kind == "PHASE":
        cmap = spec.extra.get("cmap") or PALETTE["colormaps"]["sequential"]
    if nx * ny == len(z) and nx > 2 and ny > 2:
        X_u = np.unique(np.round(x, 8))
        Y_u = np.unique(np.round(y, 8))
        Z = np.asarray(z, dtype=float).reshape(ny, nx)
        Xg, Yg = np.meshgrid(X_u, Y_u)
        if kind == "SURFACE_3D":
            im = ax.plot_surface(Xg, Yg, Z, cmap=cmap, linewidth=0, antialiased=True)
            ax.set_xlabel(_safe_label(spec.xlabel or ds.columns[0]), labelpad=4)
            ax.set_ylabel(_safe_label(spec.ylabel or ds.columns[1]), labelpad=4)
            ax.tick_params(labelsize=max(4.5, spec.font_pt - 1))
        elif kind == "PHASE" or spec.extra.get("contour"):
            im = ax.contourf(Xg, Yg, Z, levels=24, cmap=cmap)
            ax.contour(Xg, Yg, Z, levels=8, colors="#333333", linewidths=0.3, alpha=0.4)
            cb = ax.figure.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
            cb.ax.tick_params(labelsize=spec.font_pt - 0.5, direction="in")
            cb.outline.set_linewidth(0.7)
        else:
            im = ax.pcolormesh(X_u, Y_u, Z, cmap=cmap, shading="auto")
            cb = ax.figure.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
            cb.ax.tick_params(labelsize=spec.font_pt - 0.5, direction="in")
            cb.outline.set_linewidth(0.7)
        if kind != "SURFACE_3D":
            _style_axes(ax, spec, spec.xlabel or ds.columns[0], spec.ylabel or ds.columns[1])
    else:
        sc = ax.scatter(x, y, c=z, cmap=cmap, s=10, edgecolors="none")
        cb = ax.figure.colorbar(sc, ax=ax, fraction=0.046, pad=0.04)
        cb.outline.set_linewidth(0.7)
        _style_axes(ax, spec, spec.xlabel or ds.columns[0], spec.ylabel or ds.columns[1])


# ---------------------------------------------------------------------------
# Layout margin auto-fit (keeps exact physical page size, never clips labels)
# ---------------------------------------------------------------------------

def _iter_artists_bbox_texts(fig, axes_main: list, fig_bbox_inv):
    left_vals, right_vals, bot_vals, top_vals = [], [], [], []
    for ax in axes_main:
        apos = ax.get_position()
        cands_l, cands_r, cands_b, cands_t = [], [], [], []
        for t in ax.get_yticklabels():
            if t.get_visible() and t.get_text():
                bb = t.get_window_extent(fig.canvas.get_renderer()).transformed(fig_bbox_inv)
                if bb.width > 0 and bb.height > 0:
                    cands_l.append(bb.x0)
                    cands_t.append(bb.y1)
        for t in [ax.yaxis.label]:
            if t.get_visible() and t.get_text():
                bb = t.get_window_extent(fig.canvas.get_renderer()).transformed(fig_bbox_inv)
                if bb.width > 0 and bb.height > 0:
                    cands_l.append(bb.x0)
        for t in ax.get_xticklabels():
            if t.get_visible() and t.get_text():
                bb = t.get_window_extent(fig.canvas.get_renderer()).transformed(fig_bbox_inv)
                if bb.width > 0 and bb.height > 0:
                    cands_b.append(bb.y0)
                    cands_l.append(bb.x0)
                    cands_r.append(bb.x1)
        for t in [ax.xaxis.label]:
            if t.get_visible() and t.get_text():
                bb = t.get_window_extent(fig.canvas.get_renderer()).transformed(fig_bbox_inv)
                if bb.width > 0 and bb.height > 0:
                    cands_b.append(bb.y0)
        if hasattr(ax, "_panel_label_artist") and ax._panel_label_artist is not None:
            bb = ax._panel_label_artist.get_window_extent(fig.canvas.get_renderer()).transformed(fig_bbox_inv)
            if bb.width > 0 and bb.height > 0:
                cands_l.append(bb.x0)
                cands_t.append(bb.y1)
        # Legend placed above axes extends top
        leg = getattr(ax, "_legend_artist", None)
        if leg is not None and leg.get_visible():
            bb = leg.get_window_extent(fig.canvas.get_renderer()).transformed(fig_bbox_inv)
            if bb.width > 0 and bb.height > 0:
                cands_t.append(bb.y1)
        if cands_l:
            left_vals.append(min(cands_l))
        if cands_r:
            right_vals.append(max(cands_r))
        if cands_b:
            bot_vals.append(min(cands_b))
        if cands_t:
            top_vals.append(max(cands_t))

    # Also check right twin axis labels if present
    for ax in list(axes_main):
        for o in ax.get_children():
            pass
    return left_vals, right_vals, bot_vals, top_vals


def _autofit_margins(fig, main_axes: list, all_axes: list, width_mm: float, height_mm: float,
                     pad_mm: float = 2.0, bottom_pad_mm: float = 2.2, top_pad_mm: float = 2.2) -> None:
    inv = fig.transFigure.inverted()
    pad_fx = pad_mm / width_mm
    pad_fy = bottom_pad_mm / height_mm
    pad_ty = top_pad_mm / height_mm

    # Effective axes: include twin axes & extra multi-Y axes & paired colorbars owned by main axes
    eff_axes = []
    seen_ids = set()
    for a in list(main_axes) + list(all_axes):
        if id(a) not in seen_ids:
            seen_ids.add(id(a)); eff_axes.append(a)
    for ax in list(main_axes):
        for extra in ([getattr(ax, "_twin_ax", None)] + list(getattr(ax, "_extra_axes", []))):
            if extra is not None and id(extra) not in seen_ids:
                seen_ids.add(id(extra)); eff_axes.append(extra)

    # Colorbar widths/gaps in figure fraction
    cb_gap_fx = 2.6 / width_mm
    cb_w_fx = max(0.018, 3.2 / width_mm)

    for it in range(7):
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        left_edges, right_edges, bottom_edges, top_edges = [], [], [], []

        # Per-axis overhang map keyed by rounded position for wspace/hspace estimation
        ax_over = {}
        for ax in eff_axes:
            if ax in [getattr(m, "_paired_colorbar", None) for m in main_axes]:
                continue
            c_l, c_b, c_r, c_t = [], [], [], []
            for t in ax.get_yticklabels():
                if t.get_visible() and t.get_text().strip():
                    bb = t.get_window_extent(renderer).transformed(inv)
                    if bb.width > 1e-4:
                        c_l.append(bb.x0); c_r.append(bb.x1); c_t.append(bb.y1); c_b.append(bb.y0)
            yl = ax.yaxis.label
            if yl.get_visible() and yl.get_text().strip():
                bb = yl.get_window_extent(renderer).transformed(inv)
                if bb.width > 1e-4:
                    c_l.append(bb.x0); c_r.append(bb.x1)
            for t in ax.get_xticklabels():
                if t.get_visible() and t.get_text().strip():
                    bb = t.get_window_extent(renderer).transformed(inv)
                    if bb.width > 1e-4:
                        c_b.append(bb.y0); c_l.append(bb.x0); c_r.append(bb.x1); c_t.append(bb.y1)
            xl = ax.xaxis.label
            if xl.get_visible() and xl.get_text().strip():
                bb = xl.get_window_extent(renderer).transformed(inv)
                if bb.width > 1e-4:
                    c_b.append(bb.y0)
            # 3D z tick labels / zlabel
            if hasattr(ax, "get_zticklabels"):
                for t in ax.get_zticklabels():
                    if t.get_visible() and t.get_text().strip():
                        bb = t.get_window_extent(renderer).transformed(inv)
                        if bb.width > 1e-4:
                            c_l.append(bb.x0); c_r.append(bb.x1); c_b.append(bb.y0); c_t.append(bb.y1)
                zl = getattr(ax.zaxis, "label", None) if hasattr(ax, "zaxis") else None
                if zl is not None and zl.get_visible() and zl.get_text().strip():
                    bb = zl.get_window_extent(renderer).transformed(inv)
                    if bb.width > 1e-4:
                        c_l.append(bb.x0); c_r.append(bb.x1); c_b.append(bb.y0)
            pl = getattr(ax, "_panel_label_artist", None)
            if pl is not None and pl.get_visible():
                bb = pl.get_window_extent(renderer).transformed(inv)
                if bb.width > 1e-4:
                    c_l.append(bb.x0); c_t.append(bb.y1)
            leg = getattr(ax, "_legend_artist", None)
            if leg is not None and leg.get_visible():
                bb = leg.get_window_extent(renderer).transformed(inv)
                if bb.width > 1e-4 and bb.y0 >= ax.get_position().y1 - 0.02:
                    c_t.append(bb.y1)

            pos = ax.get_position()
            lo = max(0.0, pos.x0 - min(c_l)) if c_l else 0.0
            bo = max(0.0, pos.y0 - min(c_b)) if c_b else 0.0
            ro = max(0.0, max(c_r) - pos.x1) if c_r else 0.0
            to = max(0.0, max(c_t) - pos.y1) if c_t else 0.0
            left_edges.append(lo); bottom_edges.append(bo); right_edges.append(ro); top_edges.append(to)
            ax_over[id(ax)] = (lo, bo, ro, to)

        # Colorbar label right overhang relative to owner main axis
        for m in main_axes:
            cb = getattr(m, "_paired_colorbar", None)
            if cb is None:
                continue
            mpos = m.get_position()
            mx = []
            for t in cb.get_yticklabels():
                if t.get_visible() and t.get_text().strip():
                    bb = t.get_window_extent(renderer).transformed(inv)
                    mx.append(bb.x1)
            cl = cb.yaxis.label
            if cl is not None and cl.get_visible() and cl.get_text().strip():
                bb = cl.get_window_extent(renderer).transformed(inv)
                mx.append(bb.x1)
            if mx:
                right_edges.append(max(0.0, max(mx) - mpos.x1))
                # also compute label width distance from main right edge for wspace

        new_l = min(0.46, max(0.09, (max(left_edges) if left_edges else 0.06) + pad_fx))
        new_r = max(0.45, min(0.965, 1.0 - ((max(right_edges) if right_edges else 0.01) + pad_fx)))
        new_b = min(0.38, max(0.12, (max(bottom_edges) if bottom_edges else 0.08) + pad_fy))
        new_t = max(0.55, min(0.955, 1.0 - ((max(top_edges) if top_edges else 0.01) + pad_ty)))

        # Group main_axes into rows (top row first) and compute needed wspace/hspace
        axes_sorted = sorted(main_axes, key=lambda a: (-a.get_position().y0, a.get_position().x0))
        rows = []
        for a in axes_sorted:
            if not rows or abs(a.get_position().y0 - rows[-1][0].get_position().y0) > 0.03:
                rows.append([a])
            else:
                rows[-1].append(a)
        for r in rows:
            r.sort(key=lambda a: a.get_position().x0)
        nrows_g = len(rows)
        ncols_g = max(len(r) for r in rows)

        cur_ws, cur_hs = (0.42 if ncols_g > 1 else 0.2), (0.5 if nrows_g > 1 else 0.2)
        # measure current per-axis position geometry for gap comparison
        pos_info = {id(a): (a.get_position(), ax_over.get(id(a), (0, 0, 0, 0))) for a in main_axes}
        max_ws_need = 0.0
        mean_w_f = np.mean([pos_info[id(a)][0].width for a in main_axes]) if main_axes else 0.6
        for r in rows:
            for i in range(len(r) - 1):
                pa = pos_info[id(r[i])][0]
                pb = pos_info[id(r[i + 1])][0]
                # right overhang of left panel (or its colorbar) and left overhang of right panel
                ro_a = pos_info[id(r[i])][1][2]
                cb_a = getattr(r[i], "_paired_colorbar", None)
                if cb_a is not None:
                    # reserve space for colorbar width + labels
                    ro_a = max(ro_a, (cb_a.get_position().width + 0.06))
                lo_b = pos_info[id(r[i + 1])][1][0]
                need_gap_f = lo_b + ro_a + 2.6 / width_mm
                if need_gap_f > max_ws_need:
                    max_ws_need = need_gap_f
        if ncols_g > 1 and mean_w_f > 0:
            cur_ws = min(1.1, max(cur_ws, max_ws_need / mean_w_f))

        max_hs_need = 0.0
        mean_h_f = np.mean([pos_info[id(a)][0].height for a in main_axes]) if main_axes else 0.6
        for ri in range(len(rows) - 1):
            bo_up = max(pos_info[id(a)][1][1] for a in rows[ri])
            to_dn = max(pos_info[id(a)][1][3] for a in rows[ri + 1])
            # Note: overhang values from positions may slightly vary with resizing; conservative sum
            need_vgap_f = bo_up + to_dn + 3.2 / height_mm
            if need_vgap_f > max_hs_need:
                max_hs_need = need_vgap_f
        if nrows_g > 1 and mean_h_f > 0:
            cur_hs = min(1.2, max(cur_hs, max_hs_need / mean_h_f))

        # Numerical safety guards for unusual (e.g. 3D) label extents
        if new_l >= new_r - 0.12:
            mid_lr = 0.5 * (new_l + new_r)
            new_l = max(0.04, min(0.20, mid_lr - 0.20))
            new_r = max(new_l + 0.30, min(0.95, mid_lr + 0.20))
        if new_b >= new_t - 0.12:
            new_b, new_t = 0.14, 0.90
        fig.subplots_adjust(left=new_l, right=new_r, bottom=new_b, top=new_t, wspace=cur_ws, hspace=cur_hs)
        # Sync twin / multi-Y axes and paired colorbars after each subplots_adjust
        for ax in main_axes:
            pos = ax.get_position()
            for extra in ([getattr(ax, "_twin_ax", None)] + list(getattr(ax, "_extra_axes", []))):
                if extra is not None:
                    extra.set_position(pos)
            cb = getattr(ax, "_paired_colorbar", None)
            if cb is not None:
                cb.set_position([pos.x1 + cb_gap_fx, pos.y0, cb_w_fx, pos.height])


def _panel_proj_for_kind(kind: str):
    if kind in ("SURFACE_3D", "WIREFRAME_3D", "SCATTER_3D", "BAR_3D"):
        return "3d"
    if kind == "POLAR":
        return "polar"
    return None


def render(ds: Dataset, spec: FigureSpec, out_dir: str, stem: str | None = None) -> dict[str, str]:
    """Render figure to vector PDF (+ optional EPS) and true-dpi TIFF/PNG. Returns path dict."""
    os.makedirs(out_dir, exist_ok=True)
    stem = stem or os.path.splitext(os.path.basename(ds.path))[0]
    _configure_mpl(spec)

    # Optional UV-Vis baseline flattening (opt-in): subtract constant baseline from flattest non-absorbing tail window
    # (Never use endpoint-to-endpoint diagonal lines on band-edge spectra — that creates unphysical negative absorbance.)
    if spec.kind == "UVVIS" and (spec.extra.get("flatten_baseline") or spec.baseline == "flatten"):
        new_ser = []
        xi_u = 0
        full_x0 = np.asarray(ds.series[xi_u], dtype=float)
        x_lo, x_hi = float(np.min(full_x0)), float(np.max(full_x0))
        br = spec.extra.get("baseline_range")
        if br:
            win_mask = (full_x0 >= min(br)) & (full_x0 <= max(br))
        else:
            n_edge = max(5, int(0.15 * len(full_x0)))
            # choose leftmost or rightmost window by index after sorting x ascending
            x_sorted_idx = np.argsort(full_x0)
            left_w_idx = x_sorted_idx[:n_edge]
            right_w_idx = x_sorted_idx[-n_edge:]
            y_probe = np.asarray(ds.series[1 if len(ds.series) > 1 else 0], dtype=float)
            # UV-Vis non-absorbing reference window is the LOWER-absorbance tail (transparent long-wave region),
            # not the high-absorption plateau (which can also look flat and would shift spectrum negative if subtracted).
            l_med = float(np.median(y_probe[left_w_idx]))
            r_med = float(np.median(y_probe[right_w_idx]))
            chosen = right_w_idx if r_med <= l_med else left_w_idx
            win_mask = np.zeros(len(full_x0), dtype=bool)
            win_mask[chosen] = True
        b_const = float(np.median(np.asarray(ds.series[1], dtype=float)[win_mask])) if len(ds.series) > 1 else 0.0
        offsets_info = []
        for j, arr in enumerate(ds.series):
            a = np.asarray(arr, dtype=float)
            if j != xi_u:
                bj = float(np.median(a[win_mask]))
                offsets_info.append(bj)
                new_ser.append(a - bj)
            else:
                new_ser.append(a)
        ds = Dataset(ds.path, list(ds.columns), new_ser, note=ds.note + f"; baseline flattened (offset subtracted: {[round(v,4) for v in offsets_info]})")

    w_mm = float(spec.width_mm)
    h_mm = float(spec.height_mm)
    w_in, h_in = w_mm / MM_PER_INCH, h_mm / MM_PER_INCH

    # BET + BJH combined figure (side-by-side default, or BJH as inset inside BET)
    if spec.kind == "BET_BJH" or (spec.kind == "BET" and spec.extra.get("bjh")):
        layout = str(spec.extra.get("layout", "side")).lower()
        if layout == "inset":
            from mpl_toolkits.axes_grid1.inset_locator import inset_axes
            fig = plt.figure(figsize=(w_in, h_in))
            ax = fig.add_subplot(111)
            s_bet = FigureSpec.from_dict(spec.to_dict()); s_bet.extra = dict(spec.extra)
            s_bet.kind = "BET"; s_bet.stack = False
            s_bet.xlabel = spec.xlabel or "Relative Pressure (P/P$_0$)"
            s_bet.ylabel = spec.ylabel or "Quantity Adsorbed (cm³ g⁻¹)"
            _draw_bet(ax, ds, s_bet, _series_colors(4, spec))
            axin = ax.inset_axes([float(spec.extra.get("bjh_inset_x0", 0.22)), 0.55, 0.34, 0.34])
            s_bjh = FigureSpec.from_dict(spec.to_dict())
            fmin_b = float(spec.extra.get("font_min_pt", 5.0))
            s_bjh.font_pt = max(fmin_b, spec.font_pt - 1.2)
            s_bjh.extra = dict(s_bjh.extra)
            s_bjh.extra["bjh_compact"] = True
            s_bjh.extra["bjh_xlabel"] = "D (nm)"
            s_bjh.extra["bjh_ylabel"] = "dV/dlogD"
            _draw_bjh_psd_ax(axin, ds, s_bjh, _series_colors(4, spec))
            if spec.panel_label:
                _add_panel_label(ax, spec.panel_label, spec)
            _autofit_margins(fig, [ax], [ax], w_mm, h_mm, pad_mm=2.0)
            return _save_outputs(fig, spec, out_dir, stem)
        fig = plt.figure(figsize=(w_in, h_in))
        ax1 = fig.add_subplot(1, 2, 1)
        ax2 = fig.add_subplot(1, 2, 2)
        s_bet = FigureSpec.from_dict(spec.to_dict()); s_bet.extra = dict(spec.extra)
        s_bet.kind = "BET"; s_bet.stack = False
        s_bet.xlabel = spec.xlabel or "Relative Pressure (P/P$_0$)"
        s_bet.ylabel = spec.ylabel or "Quantity Adsorbed (cm³ g⁻¹)"
        _draw_bet(ax1, ds, s_bet, _series_colors(4, spec))
        s_bjh = FigureSpec.from_dict(spec.to_dict())
        _draw_bjh_psd_ax(ax2, ds, s_bjh, _series_colors(4, spec))
        _add_panel_label(ax1, "a", spec)
        _add_panel_label(ax2, "b", spec)
        _autofit_margins(fig, [ax1, ax2], [ax1, ax2], w_mm, h_mm, pad_mm=2.0)
        return _save_outputs(fig, spec, out_dir, stem)

    # Band structure + DOS composite
    if spec.kind == "BAND_DOS" and not spec.extra.get("single_dos"):
        fig = plt.figure(figsize=(w_in, h_in))
        main_axes, all_axes = _draw_band_dos_fig(fig, ds, spec, w_mm, h_mm, w_in, h_in)
        _autofit_margins(fig, main_axes, all_axes, w_mm, h_mm, pad_mm=2.0)
        return _save_outputs(fig, spec, out_dir, stem)

    # Composite multi-panel layout: explicit panel_specs OR auto-split single dataset Y columns into panels
    panels = spec.extra.get("panel_specs")
    if spec.kind == "MULTI_PANEL" and not panels and not spec.extra.get("curves"):
        xi, yis = _pick_x_y_indices(ds, spec)
        p_ks = spec.extra.get("panel_kinds") or []
        p_xls = spec.extra.get("panel_xlabels") or []
        p_yls = spec.extra.get("panel_ylabels") or []
        p_logx = spec.extra.get("panel_log_x") or []
        panels = []
        for i, yi in enumerate(yis):
            pk = str(p_ks[i]) if i < len(p_ks) else ("SCATTER" if spec.extra.get("scatter") else "LINE")
            sub_ds = Dataset(ds.path, [ds.columns[xi], ds.columns[yi]], [ds.series[xi], ds.series[yi]])
            s_sub = make_sub_panel_spec(spec, pk, "", "")
            s_sub.kind = pk
            s_sub.xlabel = str(p_xls[i]) if i < len(p_xls) else (spec.xlabel or ds.columns[xi])
            s_sub.ylabel = str(p_yls[i]) if i < len(p_yls) else ds.columns[yi]
            s_sub.y2label = ""
            s_sub.panel_label = ""
            s_sub.stack = False
            s_sub.log_x = bool(p_logx[i]) if i < len(p_logx) else bool(spec.log_x and pk not in ("BODE",))
            s_sub.legend = False
            s_sub.extra = dict(s_sub.extra)
            s_sub.extra.pop("dual_y", None)
            s_sub.extra.pop("inset_zoom", None)
            s_sub.extra.pop("contour", None)
            panels.append({"ds": sub_ds, "spec": s_sub})
    elif spec.kind == "MULTI_PANEL":
        panels = spec.extra.get("panel_specs")

    if spec.kind == "MULTI_PANEL" and panels:
        n = len(panels)
        ncols = int(spec.extra.get("ncols", 2 if n > 1 else 1))
        nrows = int(np.ceil(n / ncols))
        fig = plt.figure(figsize=(w_in, h_in))
        flat = []
        used_axes = []
        for i in range(n):
            p = panels[i]
            p_ds = p["ds"]
            p_spec = p["spec"]
            if not isinstance(p_ds, Dataset) and isinstance(p_ds, dict):
                p_ds = Dataset.from_jsonable(p_ds)
            if not isinstance(p_spec, FigureSpec) and isinstance(p_spec, dict):
                p_spec = FigureSpec.from_dict(p_spec)
            proj = _panel_proj_for_kind(p_spec.kind)
            ax = fig.add_subplot(nrows, ncols, i + 1, projection=proj)
            _draw_main(ax, p_ds, p_spec)
            _add_panel_label(ax, p_spec.panel_label or chr(ord("a") + i), spec)
            used_axes.append(ax)
            flat.append(ax)
        _autofit_margins(fig, used_axes, list(used_axes), w_mm, h_mm, pad_mm=2.0)
        return _save_outputs(fig, spec, out_dir, stem)

    # Stacked Panel (vertical stack of independent-Y panels sharing X, ticks/labels on bottom panel)
    if spec.kind == "STACKED_PANEL":
        xi, yis = _pick_x_y_indices(ds, spec)
        groups = spec.extra.get("panel_groups") or [[yi] for yi in yis]
        n = len(groups)
        share_x = bool(spec.extra.get("stack_share_x", True))
        fig = plt.figure(figsize=(w_in, h_in))
        used_axes = []
        prev_ax = None
        p_yls = spec.extra.get("panel_ylabels") or []
        for k in range(n):
            ax = fig.add_subplot(n, 1, k + 1, sharex=(prev_ax if share_x else None))
            prev_ax = ax
            ys_k = groups[k] if isinstance(groups[k], (list, tuple)) else [groups[k]]
            ys_idx = []
            for yv in ys_k:
                idx = resolve_col_index(ds, yv) if not isinstance(yv, int) else yv
                if idx is not None and idx != xi:
                    ys_idx.append(idx)
            if not ys_idx:
                ys_idx = [yis[min(k, len(yis) - 1)]]
            for j2, yi in enumerate(ys_idx):
                x, y = _valid_pairs(ds, xi, yi)
                ax.plot(x, y, "-", color=_series_colors(len(ys_idx), spec)[j2 % len(_series_colors(len(ys_idx), spec))],
                        lw=float(spec.extra.get("data_lw", 1.1)), label=_nice_legend_label(ds.columns[yi]))
            xb = spec.xlabel if (k == n - 1 or not share_x) else ""
            xb = xb if xb else (ds.columns[xi] if (k == n - 1 or not share_x) else "")
            yb = str(p_yls[k]) if k < len(p_yls) else (ds.columns[ys_idx[0]] if len(ys_idx) == 1 else (spec.ylabel or "Signal"))
            _style_axes(ax, spec, xb, yb)
            ax.tick_params(axis="both", labelsize=max(float(spec.extra.get("font_min_pt", 5.0)), spec.font_pt - 0.5), direction="in")
            ax.margins(x=0.02, y=0.12)
            _add_panel_label(ax, chr(ord("a") + k), spec)
            used_axes.append(ax)
        if share_x and n > 1:
            # Keep upper X tick labels explicitly hidden (and ticks minimal on inner borders)
            for ax in used_axes[:-1]:
                ax.tick_params(labelbottom=False)
        _autofit_margins(fig, used_axes, list(used_axes), w_mm, h_mm, pad_mm=2.0)
        return _save_outputs(fig, spec, out_dir, stem)

    two_panel = (not spec.extra.get("curves")) and bool(spec.extra.get("dual_panel")) and len(ds.series) >= 4 and spec.kind != "DUAL_Y"
    ds2 = spec.extra.get("ds2")
    fig = plt.figure(figsize=(w_in, h_in))
    main_axes = []
    all_axes = []

    if ds2 is not None or two_panel:
        ax1 = fig.add_subplot(1, 2, 1)
        ax2 = fig.add_subplot(1, 2, 2)
        if ds2 is not None:
            _draw_main(ax1, ds, spec)
            s2 = FigureSpec.from_dict(spec.to_dict())
            s2.kind = str(spec.extra.get("panel2_kind", "LINE"))
            s2.panel_label = ""
            s2.title = ""
            s2.extra = dict(spec.extra)
            for k in ("dual_panel", "ds2", "dual_y", "inset_zoom"):
                s2.extra.pop(k, None)
            s2.xlabel = str(spec.extra.get("panel2_xlabel", ds2.columns[0] if ds2.columns else ""))
            s2.ylabel = str(spec.extra.get("panel2_ylabel", ds2.columns[1] if len(ds2.columns) > 1 else ""))
            _draw_main(ax2, ds2, s2)
        else:
            dsa = Dataset(ds.path, [ds.columns[0], ds.columns[1]], [ds.series[0], ds.series[1]])
            dsb = Dataset(ds.path, [ds.columns[2], ds.columns[3]], [ds.series[2], ds.series[3]])
            s1 = FigureSpec.from_dict(spec.to_dict()); s1.extra = {k: v for k, v in spec.extra.items() if k not in ("dual_panel",)}
            s2 = FigureSpec.from_dict(spec.to_dict()); s2.extra = {k: v for k, v in spec.extra.items() if k not in ("dual_panel",)}
            s1.stack = False; s2.stack = False
            s1.xlabel = s2.xlabel = s1.xlabel or ds.columns[0]
            s1.ylabel = s2.ylabel = s1.ylabel or ds.columns[1]
            s2.ylabel = str(spec.extra.get("panel2_ylabel", ds.columns[3]))
            _draw_main(ax1, dsa, s1)
            _draw_main(ax2, dsb, s2)
        for i, ax in enumerate((ax1, ax2)):
            _add_panel_label(ax, ax.panel_label if ax.panel_label else chr(ord("a") + i), spec, inside=False)
            main_axes.append(ax)
        _autofit_margins(fig, main_axes, list(main_axes), w_mm, h_mm, pad_mm=2.0)
    else:
        proj = _panel_proj_for_kind(spec.kind)
        ax = fig.add_subplot(111, projection=proj)
        _draw_main(ax, ds, spec)
        if spec.panel_label:
            _add_panel_label(ax, spec.panel_label, spec, inside=bool(spec.extra.get("panel_label_inside", False)))
        if proj == "3d":
            # Deterministic clean 3D layout (avoids 2D overhang loop miscalculating rotated 3D label bboxes)
            has_cb = getattr(ax, "_paired_colorbar", None) is not None
            ax.set_position([0.01 if has_cb else 0.04, 0.18, 0.64 if has_cb else 0.78, 0.74])
            cb_ax = getattr(ax, "_paired_colorbar", None)
            if cb_ax is not None:
                cb_ax.set_position([0.86, 0.26, 0.032, 0.50])
        elif spec.kind == "TERNARY":
            fig.subplots_adjust(left=0.03, right=0.97, bottom=0.03, top=0.97)
        elif spec.kind == "SMITH":
            fig.subplots_adjust(left=0.06, right=0.94, bottom=0.05, top=0.95)
            ax.set_aspect("equal")
        elif spec.kind == "POLAR":
            fig.subplots_adjust(left=0.13, right=0.87, bottom=0.10, top=0.88 if ax._legend_artist is not None else 0.90)
        else:
            _autofit_margins(fig, [ax], [ax], w_mm, h_mm, pad_mm=2.0)

    return _save_outputs(fig, spec, out_dir, stem)


def make_sub_panel_spec(spec: FigureSpec, kind: str, xlabel: str = "", ylabel: str = "", xi: int = 0) -> FigureSpec:
    s = FigureSpec.from_dict(spec.to_dict())
    s.extra = {k: v for k, v in spec.extra.items() if k not in ("panel_specs", "curves", "dual_y", "inset_zoom", "stack_normalize", "card_lines", "peak_position_labels")}
    s.kind = kind
    s.stack = False
    s.xlabel = xlabel
    s.ylabel = ylabel
    return s


def _save_outputs(fig, spec: FigureSpec, out_dir: str, stem: str) -> dict[str, str]:
    pdf = os.path.join(out_dir, stem + ".pdf")
    tif = os.path.join(out_dir, stem + ".tif")
    png = os.path.join(out_dir, stem + ".png")
    fig.savefig(pdf, format="pdf", bbox_inches=None, dpi=spec.dpi)
    fig.savefig(tif, format="tiff", dpi=spec.dpi, pil_kwargs={"compression": "tiff_lzw"})
    fig.savefig(png, format="png", dpi=spec.dpi)
    out = {"pdf": pdf, "tiff": tif, "png": png, "engine": "matplotlib",
           "width_mm": float(spec.width_mm), "height_mm": float(spec.height_mm), "dpi": int(spec.dpi)}
    if spec.extra.get("eps"):
        eps = os.path.join(out_dir, stem + ".eps")
        fig.savefig(eps, format="eps", bbox_inches=None)
        out["eps"] = eps
    # Attach fit metadata for tests/reporting
    for ax in fig.axes:
        fq = getattr(ax, "_fit_quality", None)
        if fq:
            out["fit_quality"] = fq
            break
    plt.close(fig)
    return out


# ===========================================================================
# Advanced & additional scientific figure drawers (v3)
# ===========================================================================

def _auto_ylim(vals: np.ndarray, pad_lo: float = 0.08, pad_hi: float = 0.12) -> tuple[float, float]:
    v = np.asarray(vals, dtype=float)
    v = v[np.isfinite(v)]
    lo, hi = float(np.min(v)), float(np.max(v))
    span = (hi - lo) or (abs(hi) * 0.1) or 1.0
    return lo - pad_lo * span, hi + pad_hi * span


def _draw_cycling_mpl(ax, ds: Dataset, xi: int, yis: list[int], spec: FigureSpec, colors: list[str]):
    """Cycling stability / rate performance: optional dual-Y (capacity left, efficiency right) with real error bars."""
    has_eff = any(models.is_efficiency_col_name(ds.columns[yi]) for yi in yis)
    use_dual = (bool(spec.extra.get("dual_y")) or (spec.extra.get("cycling_auto_dual", True) and has_eff and len(yis) >= 2)) and len(yis) >= 2
    yerr_map = models.find_error_cols(ds, xi, yis, spec.extra.get("yerr_cols"))
    draw_err = bool(spec.get_errorbar() if hasattr(spec, "get_errorbar") else spec.errorbar)
    lw = float(spec.extra.get("data_lw", 1.15))
    fs = spec.font_pt

    if not use_dual:
        handles = []
        for k, yi in enumerate(yis):
            x, y = _valid_pairs(ds, xi, yi)
            col = colors[k % len(colors)]
            lab = _nice_legend_label(ds.columns[yi])
            ei = yerr_map.get(yi)
            if draw_err and ei is not None and ei < len(ds.series):
                ye = np.asarray(ds.series[ei], dtype=float)[:len(y)]
                m = np.isfinite(x) & np.isfinite(y) & np.isfinite(ye)
                x, y, ye = x[m], y[m], ye[m]
                every = max(1, len(x) // int(spec.extra.get("err_points", 20)))
                ax.errorbar(x, y, yerr=ye, fmt="-", color=col, lw=lw, elinewidth=0.65, capsize=2.0,
                            capthick=0.65, errorevery=every, label=lab, zorder=3)
            else:
                ax.plot(x, y, "-", color=col, lw=lw, label=lab, zorder=3)
        _style_axes(ax, spec, spec.xlabel or ds.columns[xi], spec.ylabel or ds.columns[yis[0]])
        ax.margins(x=0.03, y=0.10)
        if spec.legend is True or (spec.legend is None and len(yis) > 1):
            ax._legend_artist = _apply_legend(ax, spec, default_loc="best", force_above=bool(spec.extra.get("legend_above")))
        ax._fit_quality = {"kind": "CYCLING", "dual_y": False, "errorbar_drawn": bool(draw_err and any(yerr_map.get(yi) is not None for yi in yis))}
        return

    # Dual Y: left capacity, right efficiency
    eff_ys = [yi for yi in yis if models.is_efficiency_col_name(ds.columns[yi])]
    right_yi = eff_ys[-1] if eff_ys else yis[-1]
    left_candidates = [yi for yi in yis if yi != right_yi and not models.is_efficiency_col_name(ds.columns[yi])]
    left_yi = left_candidates[0] if left_candidates else [yi for yi in yis if yi != right_yi][0]
    # Additional left Y columns beyond first are also drawn on left axis
    other_lefts = [yi for yi in yis if yi != right_yi and yi != left_yi]
    left_ys = [left_yi] + other_lefts

    ax2 = ax.twinx()
    handles, labels = [], []
    y1_all, e1_all, y2_vals = [], [], []
    err_drawn = False
    for k, yi in enumerate(left_ys):
        x, y = _valid_pairs(ds, xi, yi)
        col = colors[k % len(colors)] if k > 0 else colors[0]
        lab = _nice_legend_label(ds.columns[yi])
        ei = yerr_map.get(yi)
        if draw_err and ei is not None and ei < len(ds.series):
            ye = np.asarray(ds.series[ei], dtype=float)
            n = min(len(x), len(ye))
            x, y, ye = x[:n], y[:n], ye[:n]
            m = np.isfinite(x) & np.isfinite(y) & np.isfinite(ye)
            x, y, ye = x[m], y[m], ye[m]
            every = max(1, len(x) // int(spec.extra.get("err_points", 22)))
            ln = ax.errorbar(x, y, yerr=ye, fmt="-", color=col, lw=lw, elinewidth=0.65, capsize=2.0,
                             capthick=0.65, errorevery=every, label=lab, zorder=3)
            handles.append(ln); labels.append(lab)
            y1_all.extend([y - ye, y + ye])
            err_drawn = True
        else:
            ln = ax.plot(x, y, "-", color=col, lw=lw, label=lab, zorder=3)
            handles.append(ln[0]); labels.append(lab)
            y1_all.append(y)

    x2, y2r = _valid_pairs(ds, xi, right_yi)
    colr = colors[1 % len(colors)]
    labr = _nice_legend_label(ds.columns[right_yi])
    eir = yerr_map.get(right_yi)
    if draw_err and eir is not None and eir < len(ds.series):
        ye2 = np.asarray(ds.series[eir], dtype=float)
        n = min(len(x2), len(ye2))
        x2, y2r, ye2 = x2[:n], y2r[:n], ye2[:n]
        m = np.isfinite(x2) & np.isfinite(y2r) & np.isfinite(ye2)
        x2, y2r, ye2 = x2[m], y2r[m], ye2[m]
        every = max(1, len(x2) // int(spec.extra.get("err_points", 22)))
        ln2 = ax2.errorbar(x2, y2r, yerr=ye2, fmt="-", color=colr, lw=lw * 0.95, elinewidth=0.65, capsize=2.0,
                           capthick=0.65, errorevery=every, label=labr, zorder=3)
        handles.append(ln2); labels.append(labr)
        y2_vals.extend([y2r - ye2, y2r + ye2])
        err_drawn = True
    else:
        ln2 = ax2.plot(x2, y2r, "--", color=colr, lw=lw, label=labr, zorder=3)
        handles.append(ln2[0]); labels.append(labr)
        y2_vals.append(y2r)

    xlabel = spec.xlabel or ds.columns[xi]
    ylabel_l = spec.ylabel or ds.columns[left_yi]
    ylabel_r = spec.y2label or ds.columns[right_yi]
    _style_axes(ax, spec, xlabel, ylabel_l)
    ax2.set_yscale("linear")
    ax2.set_ylabel(_safe_label(ylabel_r), color=colr, fontsize=spec.font_pt + (0.5 if spec.journal != "Nature" else 0.0))
    ax2.tick_params(axis="y", direction="in", colors=colr, labelsize=fs)
    ax2.tick_params(axis="y", which="minor", direction="in", colors=colr)
    ax2.spines["right"].set_color(colr)
    ax2.spines["left"].set_visible(False)
    ax.spines["left"].set_color(colors[0])
    ax.tick_params(axis="y", colors=colors[0])
    ax.yaxis.label.set_color(colors[0])
    for a in (ax, ax2):
        for sp in ("top", "bottom"):
            if sp in a.spines:
                a.spines[sp].set_color("#000000")
    ylo, yhi = _auto_ylim(np.concatenate([np.asarray(a, dtype=float).ravel() for a in y1_all]), 0.08, 0.12)
    ax.set_ylim(ylo, yhi)
    ax.set_xlim(float(np.min(x)) - 0.02 * (float(np.ptp(x)) or 1), float(np.max(x)) * 1.03)
    r2lo, r2hi = _auto_ylim(np.concatenate([np.asarray(a, dtype=float).ravel() for a in y2_vals]), 0.08, 0.10)
    # Keep efficiency axis within physical [0, 105] when data is percentage-like
    if 80 < r2lo and r2hi < 102:
        r2lo = max(80.0, min(r2lo, r2lo - 0.5))
        r2hi = min(100.5, r2hi)
        if r2hi - r2lo < 1.0:
            r2hi = min(100.5, r2lo + 1.5)
    ax2.set_ylim(r2lo, r2hi)
    ax2.spines["top"].set_visible(True)
    ax._legend_artist = None
    if spec.legend is not False and spec.extra.get("legend_labels_on_plot", True) and False:
        pass
    if spec.legend is True or spec.extra.get("force_legend", False):
        ax._legend_artist = _apply_legend(ax, spec, handles=handles, labels=labels, default_loc="best",
                                          force_above=bool(spec.extra.get("legend_above", True)))
    ax._twin_ax = ax2
    ax._extra_axes = [ax2]
    ax._fit_quality = {"kind": "CYCLING", "dual_y": True, "left_col": ds.columns[left_yi], "right_col": ds.columns[right_yi],
                       "errorbar_drawn": err_drawn}


def _draw_bode_mpl(ax, ds: Dataset, xi: int, yis: list[int], spec: FigureSpec, colors: list[str]):
    """Bode plot: log10 frequency X, left |Z| (linear or log via log_y), right linear Phase (deg), colored axes."""
    phase_ys = [yi for yi in yis if re.search(r"phase|相位", ds.columns[yi], re.I)]
    right_yi = phase_ys[0] if phase_ys else yis[-1]
    left_ys = [yi for yi in yis if yi != right_yi] or yis[:1]
    left_yi = left_ys[0]
    ax2 = ax.twinx()
    col_l, col_r = colors[0], colors[1 % len(colors)]

    x1, z1 = _valid_pairs(ds, xi, left_yi)
    ax.plot(x1, z1, "-", color=col_l, lw=float(spec.extra.get("data_lw", 1.2)), label=_nice_legend_label(ds.columns[left_yi]))
    x2, p2 = _valid_pairs(ds, xi, right_yi)
    ax2.plot(x2, p2, "-", color=col_r, lw=float(spec.extra.get("data_lw", 1.2)), label=_nice_legend_label(ds.columns[right_yi]))

    # Log X with clean major-decade labels only (no minor labels crowding)
    ax.set_xscale("log")
    ax2.set_xscale("log")
    ax.xaxis.set_major_locator(LogLocator(base=10.0))
    ax.xaxis.set_minor_locator(LogLocator(base=10.0, subs=np.arange(2, 10)))
    ax.xaxis.set_minor_formatter(NullFormatter())
    ax2.xaxis.set_minor_formatter(NullFormatter())

    if spec.log_y and np.all(z1 > 0):
        ax.set_yscale("log")
        ax.yaxis.set_minor_formatter(NullFormatter())
    else:
        ax.set_yscale("linear")
        ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(5))
    ax2.set_yscale("linear")
    ax2.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(6))

    fs = spec.font_pt
    ax.set_xlabel(_safe_label(spec.xlabel or "Frequency (Hz)"))
    ax.set_ylabel(_safe_label(spec.ylabel or ds.columns[left_yi]), color=col_l)
    ax2.set_ylabel(_safe_label(spec.y2label or ds.columns[right_yi]), color=col_r)
    ax.tick_params(axis="y", colors=col_l, direction="in", labelsize=fs)
    ax2.tick_params(axis="y", colors=col_r, direction="in", labelsize=fs)
    ax.tick_params(axis="x", direction="in", top=True, labelsize=fs)
    ax2.tick_params(axis="x", which="both", bottom=False, top=False, labelbottom=False)
    ax.spines["left"].set_color(col_l)
    ax2.spines["right"].set_color(col_r)
    ax2.spines["left"].set_visible(False)
    for a in (ax, ax2):
        a.spines["top"].set_color("#000000")
        a.spines["bottom"].set_color("#000000")
    for a in (ax, ax2):
        for s in a.spines.values():
            s.set_linewidth(float(spec.extra.get("axis_lw", 0.8)))
    ax.set_xlim(float(np.min(x1)) * 0.92, float(np.max(x1)) * 1.08)
    ax.set_ylim(*_auto_ylim(z1, 0.08, 0.12))
    ax2.set_ylim(*_auto_ylim(p2, 0.10, 0.10))
    handles = [matplotlib.lines.Line2D([0], [0], color=col_l, lw=1.3), matplotlib.lines.Line2D([0], [0], color=col_r, lw=1.3)]
    labs = [_nice_legend_label(ds.columns[left_yi]), _nice_legend_label(ds.columns[right_yi])]
    ax._legend_artist = None
    if spec.legend is True:
        ax._legend_artist = _apply_legend(ax, spec, handles=handles, labels=labs, default_loc="best", force_above=True)
    ax._twin_ax = ax2
    ax._extra_axes = [ax2]
    ax._fit_quality = {"kind": "BODE", "dual_y": True, "log_x": True}


def _draw_multi_y_mpl(ax, ds: Dataset, xi: int, yis: list[int], spec: FigureSpec, colors: list[str]):
    """Multiple Y axes (>2): left axis for first Y, remaining Y axes on right with outward spine offsets."""
    ax_list = [ax]
    for _ in range(len(yis) - 1):
        ax_list.append(ax.twinx())
    handles, labels = [], []
    offset_step_pt = float(spec.extra.get("axis_offset_pt", 28.0))
    fig = ax.figure
    right_offsets_pt = [0.0] * len(yis)
    for k, yi in enumerate(yis):
        target = ax_list[k]
        x, y = _valid_pairs(ds, xi, yi)
        col = colors[k % len(colors)]
        ln = target.plot(x, y, "-", color=col, lw=float(spec.extra.get("data_lw", 1.15)), label=_nice_legend_label(ds.columns[yi]))
        handles.append(ln[0]); labels.append(_nice_legend_label(ds.columns[yi]))
        target.set_ylabel(_safe_label(ds.columns[yi]), color=col, fontsize=spec.font_pt, labelpad=5)
        target.yaxis.label.set_color(col)
        target.tick_params(axis="y", direction="in", colors=col, labelsize=max(float(spec.extra.get("font_min_pt", 5.0)), spec.font_pt - 0.5))
        if k == 0:
            target.spines["left"].set_color(col)
        else:
            target.spines["right"].set_position(("outward", right_offsets_pt[k]))
            target.spines["right"].set_color(col)
            target.spines["right"].set_visible(True)
            target.spines["left"].set_visible(False)
            target.tick_params(axis="x", which="both", bottom=False, top=False, labelbottom=False)
            target.spines["bottom"].set_color("#000000")
            # Measure this outward axis's rightmost tick/label extent and place NEXT outward spine beyond it
            fig.canvas.draw()
            renderer = fig.canvas.get_renderer()
            main_right_px = ax.get_position().x1 * fig.bbox.width
            spine_x_px = main_right_px + right_offsets_pt[k] * (fig.dpi / 72.0)
            max_right_px = spine_x_px
            for t in target.get_yticklabels():
                if t.get_visible() and t.get_text().strip():
                    max_right_px = max(max_right_px, t.get_window_extent(renderer).x1)
            if target.yaxis.label.get_visible() and target.yaxis.label.get_text().strip():
                max_right_px = max(max_right_px, target.yaxis.label.get_window_extent(renderer).x1)
            overhang_pt = max(0.0, (max_right_px - main_right_px) * 72.0 / fig.dpi)
            if k + 1 < len(yis):
                right_offsets_pt[k + 1] = overhang_pt + 8.0
        target.spines["top"].set_color("#000000")
        for s in target.spines.values():
            s.set_linewidth(float(spec.extra.get("axis_lw", 0.8)))
        target.margins(x=0.03, y=0.10)
    ax.spines["top"].set_color("#000000")
    ax.spines["bottom"].set_color("#000000")
    ax.set_xlabel(_safe_label(spec.xlabel or ds.columns[xi]))
    ax.tick_params(axis="x", direction="in", top=True)
    ncol = int(spec.extra.get("legend_ncol", 0)) or min(3, len(handles))
    ax._legend_artist = None
    if spec.legend is not False:
        leg = ax.legend(handles, labels, loc="lower center", bbox_to_anchor=(0.5, 1.01), ncol=ncol,
                        frameon=False, handlelength=1.6, columnspacing=0.9, handletextpad=0.5, fontsize=spec.font_pt - 0.5)
        ax._legend_artist = leg
    ax._extra_axes = ax_list[1:]
    ax._fit_quality = {"kind": "MULTI_Y", "n_y_axes": len(yis)}


def _draw_inset_axes(ax, pairs: list, spec: FigureSpec, colors: list[str], labels: list[str] | None = None):
    """Magnified inset with multiple curves sharing zoom window, auto y-limits from visible data, and indicator lines."""
    from mpl_toolkits.axes_grid1.inset_locator import inset_axes
    if not pairs:
        return None
    all_x = np.concatenate([np.asarray(p[0], dtype=float) for p in pairs])
    xmin, xmax = float(np.min(all_x)), float(np.max(all_x))
    span_x = (xmax - xmin) or 1.0
    xr = spec.extra.get("inset_xrange")
    if xr:
        lo, hi = float(xr[0]), float(xr[1])
    else:
        c_lo, c_hi = spec.extra.get("inset_center_frac", (0.18, 0.52))
        lo, hi = xmin + float(c_lo) * span_x, xmin + float(c_hi) * span_x
    loc = spec.extra.get("inset_loc", "upper right")
    size = spec.extra.get("inset_size_frac", (42, 36))
    axin = inset_axes(ax, width=f"{float(size[0]):.1f}%", height=f"{float(size[1]):.1f}%", loc=loc, borderpad=1.5)
    vis_ys = []
    for i, p in enumerate(pairs[:8]):
        x, y = np.asarray(p[0], dtype=float), np.asarray(p[1], dtype=float)
        m = (x >= min(lo, hi)) & (x <= max(lo, hi)) & np.isfinite(x) & np.isfinite(y)
        if m.sum() >= 2:
            xx, yy = x[m], y[m]
            vis_ys.append(yy)
            col = colors[i % len(colors)]
            axin.plot(xx, yy, "-", lw=1.0, color=col)
        elif len(x) >= 2:
            axin.plot(x, y, "-", lw=1.0, color=colors[i % len(colors)])
    axin.set_xlim(lo, hi)
    if spec.extra.get("inset_yrange"):
        axin.set_ylim(*spec.extra["inset_yrange"])
    elif vis_ys:
        cat = np.concatenate(vis_ys)
        lo_y, hi_y = _auto_ylim(cat, 0.12, 0.12)
        axin.set_ylim(lo_y, hi_y)
    axin.tick_params(labelsize=max(float(spec.extra.get("font_min_pt", 5.0)), spec.font_pt - 1.5), direction="in",
                     length=1.8, width=0.6, pad=1.5)
    axin.minorticks_off()
    for s in axin.spines.values():
        s.set_linewidth(0.7)
    if spec.extra.get("inset_connectors", True):
        try:
            ax.indicate_inset_zoom(axin, edgecolor="#666666", lw=0.65, alpha=0.9)
        except Exception:
            pass
    ax._inset_ax = axin
    return axin


def _draw_field_v3(ax, ds: Dataset, spec: FigureSpec, colors: list[str]):
    """Contour / Heatmap / Image / 3D surface / wireframe / bar3d / scatter3d with clean Viridis defaults and colorbar."""
    kind = spec.kind
    cmap = spec.extra.get("cmap") or "viridis"
    fs = spec.font_pt

    if kind == "IMAGE" and spec.extra.get("image_file"):
        img = plt.imread(str(spec.extra["image_file"]))
        ax.imshow(img, aspect="auto" if spec.extra.get("stretch_image") else "equal")
        if spec.extra.get("image_axis_off", True):
            ax.axis("off")
        else:
            ax.set_xticks([]); ax.set_yticks([])
            for s in ax.spines.values():
                s.set_linewidth(0.8); s.set_color("#000000")
            if spec.xlabel: ax.set_xlabel(_safe_label(spec.xlabel))
            if spec.ylabel: ax.set_ylabel(_safe_label(spec.ylabel))
        return

    # Matrix input via extra['matrix'] or XYZ columns (first 3 series)
    mat = spec.extra.get("matrix")
    if mat is not None:
        Zm = np.asarray(mat, dtype=float)
        ny, nx = Zm.shape
        Xg, Yg = np.meshgrid(np.arange(nx), np.arange(ny))
        x_lab, y_lab, z_lab = spec.xlabel or "X", spec.ylabel or "Y", spec.extra.get("zlabel") or "Z"
    else:
        if len(ds.series) < 3:
            raise ValueError(f"{kind} requires XYZ 3 columns or extra.matrix / image_file")
        xi = resolve_col_index(ds, spec.extra["x_col"]) if spec.extra.get("x_col") is not None else 0
        yi = resolve_col_index(ds, spec.extra["y_col"]) if spec.extra.get("y_col") is not None else 1
        zi = resolve_col_index(ds, spec.extra["z_col"]) if spec.extra.get("z_col") is not None else 2
        for cand in range(len(ds.series)):
            if cand in (xi, yi, zi) and cand != zi and len({xi, yi, zi}) < 3:
                zi = cand
        xv, yv, zv = ds.series[xi], ds.series[yi], ds.series[zi]
        x_lab, y_lab, z_lab = spec.xlabel or ds.columns[xi], spec.ylabel or ds.columns[yi], spec.extra.get("zlabel") or ds.columns[zi]

        if kind == "SCATTER_3D":
            m = np.isfinite(xv) & np.isfinite(yv) & np.isfinite(zv)
            xv, yv, zv = np.asarray(xv)[m], np.asarray(yv)[m], np.asarray(zv)[m]
            by_z = bool(spec.extra.get("color_by_z", True))
            sc = ax.scatter(xv, yv, zv, c=zv if by_z else colors[0], cmap=cmap if by_z else None, s=float(spec.extra.get("point_size", 13)),
                            alpha=0.88, edgecolors="none", depthshade=True)
            ax.set_xlabel(_safe_label(x_lab), labelpad=11); ax.set_ylabel(_safe_label(y_lab), labelpad=11)
            ax.set_zlabel(_safe_label(z_lab), labelpad=6)
            ax.view_init(elev=float(spec.extra.get("elev", 24)), azim=float(spec.extra.get("azim", -58)))
            ax.tick_params(labelsize=max(float(spec.extra.get("font_min_pt", 5.0)), fs - 1.5), pad=1)
            ax.grid(bool(spec.extra.get("grid_3d", False)))
            if by_z:
                cb = ax.figure.colorbar(sc, ax=ax, shrink=0.62, pad=0.08, aspect=22)
                cb.ax.tick_params(labelsize=max(float(spec.extra.get("font_min_pt", 5.0)), fs - 1.5))
                cb.outline.set_linewidth(0.6)
                if spec.extra.get("show_cbar_label", True):
                    cb.set_label(_safe_label(z_lab), fontsize=fs)
                ax._paired_colorbar = cb.ax
            ax._fit_quality = {"kind": "SCATTER_3D", "n_points": int(len(xv))}
            return

        if kind == "BAR_3D":
            # Coarse bars: keep up to max_bar_side per axis (default 6) using mean aggregation / coarse sampling
            max_side = int(spec.extra.get("max_bar_side", 6))
            # Build regular coarse grid of categorical centers
            xg, yg, zg, _ = models.grid_xyz(xv, yv, zv, nx=90, ny=90)
            nx_b = min(max_side, 8)
            ny_b = min(max_side, 8)
            bx_edges = np.linspace(float(xg.min()), float(xg.max()), nx_b + 1)
            by_edges = np.linspace(float(yg.min()), float(yg.max()), ny_b + 1)
            xc = 0.5 * (bx_edges[:-1] + bx_edges[1:])
            yc = 0.5 * (by_edges[:-1] + by_edges[1:])
            Zc = np.zeros((ny_b, nx_b), dtype=float)
            for j in range(ny_b):
                for i in range(nx_b):
                    m = (xg >= bx_edges[i]) & (xg <= bx_edges[i + 1]) & (yg >= by_edges[j]) & (yg <= by_edges[j + 1])
                    Zc[j, i] = float(np.mean(zg[m])) if np.any(m) else float(zg[min(j * zg.shape[0] // ny_b, zg.shape[0]-1), min(i * zg.shape[1] // nx_b, zg.shape[1]-1)])
            dx = (bx_edges[1] - bx_edges[0]) * 0.68
            dy = (by_edges[1] - by_edges[0]) * 0.68
            XX, YY = np.meshgrid(xc, yc)
            z0 = min(0.0, float(np.min(Zc)))
            dz = Zc - z0
            norm_c = matplotlib.colors.Normalize(vmin=float(Zc.min()), vmax=float(Zc.max()))
            cols_face = matplotlib.cm.get_cmap(cmap)(norm_c(Zc.ravel())) if hasattr(matplotlib.cm, "get_cmap") else plt.get_cmap(cmap)(norm_c(Zc.ravel()))
            ax.bar3d(XX.ravel() - dx / 2, YY.ravel() - dy / 2, np.full(XX.size, z0), np.full(XX.size, dx), np.full(XX.size, dy),
                     dz.ravel(), color=cols_face, shade=True, edgecolor="#444444", linewidth=0.25)
            ax.set_xlabel(_safe_label(x_lab), labelpad=5); ax.set_ylabel(_safe_label(y_lab), labelpad=5)
            ax.set_zlabel(_safe_label(z_lab), labelpad=4)
            ax.set_xticks(xc); ax.set_yticks(yc)
            ax.set_xticklabels([f"{v:.2g}" for v in xc]); ax.set_yticklabels([f"{v:.2g}" for v in yc])
            ax.view_init(elev=float(spec.extra.get("elev", 28)), azim=float(spec.extra.get("azim", -55)))
            ax.tick_params(labelsize=max(float(spec.extra.get("font_min_pt", 5.0)), fs - 1.5), pad=1)
            ax._fit_quality = {"kind": "BAR_3D", "grid_shape": [ny_b, nx_b]}
            return

        nxg = int(spec.extra.get("grid_nx", 64)) if spec.extra.get("grid_nx") else None
        nyg = int(spec.extra.get("grid_ny", 64)) if spec.extra.get("grid_ny") else None
        Xg, Yg, Z, is_reg = models.grid_xyz(xv, yv, zv, nx=nxg, ny=nyg)

    if kind in ("WIREFRAME_3D",):
        rs = max(1, Z.shape[0] // int(spec.extra.get("max_grid_lines", 26)))
        cs = max(1, Z.shape[1] // int(spec.extra.get("max_grid_lines", 26)))
        ax.plot_wireframe(Xg, Yg, Z, rstride=rs, cstride=cs, color=colors[0], linewidth=0.7)
        ax.set_xlabel(_safe_label(x_lab), labelpad=4); ax.set_ylabel(_safe_label(y_lab), labelpad=4)
        ax.set_zlabel(_safe_label(z_lab), labelpad=4)
        ax.view_init(elev=float(spec.extra.get("elev", 26)), azim=float(spec.extra.get("azim", -58)))
        ax.tick_params(labelsize=max(float(spec.extra.get("font_min_pt", 5.0)), fs - 1.5), pad=1)
        ax.grid(bool(spec.extra.get("grid_3d", False)))
        ax._fit_quality = {"kind": "WIREFRAME_3D"}
        return

    if kind == "SURFACE_3D":
        surf = ax.plot_surface(Xg, Yg, Z, cmap=cmap, linewidth=0, antialiased=True, shade=True, rcount=80, ccount=80)
        ax.set_xlabel(_safe_label(x_lab), labelpad=10); ax.set_ylabel(_safe_label(y_lab), labelpad=10)
        ax.set_zlabel(_safe_label(z_lab), labelpad=6)
        ax.view_init(elev=float(spec.extra.get("elev", 28)), azim=float(spec.extra.get("azim", -55)))
        ax.tick_params(labelsize=max(float(spec.extra.get("font_min_pt", 5.0)), fs - 1.5), pad=1)
        ax.grid(bool(spec.extra.get("grid_3d", False)))
        if spec.extra.get("cbar_3d", True):
            cb = ax.figure.colorbar(surf, ax=ax, shrink=0.62, pad=0.08, aspect=22)
            cb.ax.tick_params(labelsize=max(float(spec.extra.get("font_min_pt", 5.0)), fs - 1.2))
            cb.outline.set_linewidth(0.6)
            if spec.extra.get("show_cbar_label", False):
                cb.set_label(_safe_label(z_lab), fontsize=fs)
            ax._paired_colorbar = cb.ax
        ax._fit_quality = {"kind": "SURFACE_3D", "shape": list(Z.shape)}
        return

    # 2D field plots: CONTOUR, PHASE (contour), HEATMAP, IMAGE
    if kind in ("CONTOUR", "PHASE") or spec.extra.get("contour"):
        levels = spec.extra.get("contour_levels", 18)
        im = ax.contourf(Xg, Yg, Z, levels=levels, cmap=cmap)
        if spec.extra.get("contour_lines", True):
            ax.contour(Xg, Yg, Z, levels=min(8, max(4, levels // 2)), colors="#333333", linewidths=0.35, alpha=0.45)
    else:
        im = ax.pcolormesh(Xg, Yg, Z, cmap=cmap, shading="auto", rasterized=False)
    _style_axes(ax, spec, x_lab, y_lab)
    ax.xaxis.set_major_locator(matplotlib.ticker.MaxNLocator(5))
    ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(5))
    cb = ax.figure.colorbar(im, ax=ax, fraction=0.045, pad=0.035)
    cb.ax.tick_params(labelsize=max(float(spec.extra.get("font_min_pt", 5.0)), fs - 0.5), direction="in")
    cb.outline.set_linewidth(0.65)
    if spec.extra.get("show_cbar_label", True):
        cb.set_label(_safe_label(z_lab), fontsize=fs, labelpad=4)
    cb.locator = matplotlib.ticker.MaxNLocator(6)
    cb.update_ticks()
    ax._paired_colorbar = cb.ax
    ax._fit_quality = {"kind": kind, "regular_grid": bool(is_reg)}


def _draw_polar_mpl(ax, ds: Dataset, xi: int, yis: list[int], spec: FigureSpec, colors: list[str]):
    handles = []
    for k, yi in enumerate(yis):
        th, rr = _valid_pairs(ds, xi, yi)
        th_rad = np.deg2rad(th) if np.nanmax(np.abs(th)) > 6.3 else th
        col = colors[k % len(colors)]
        ax.plot(th_rad, rr, "-", color=col, lw=float(spec.extra.get("data_lw", 1.35)), label=_nice_legend_label(ds.columns[yi]), zorder=3)
        if spec.extra.get("polar_markers", False):
            ax.plot(th_rad, rr, linestyle="none", marker="o", ms=3.0, color=col, zorder=4)
        handles.append(matplotlib.lines.Line2D([0], [0], color=col, lw=1.35))
    ax.set_theta_zero_location(str(spec.extra.get("polar_zero_loc", "E")))
    ax.set_theta_direction(-1 if spec.extra.get("polar_clockwise") else 1)
    deg_ticks = np.arange(0, 360, int(spec.extra.get("theta_step_deg", 30)))
    ax.set_thetagrids(deg_ticks, labels=[str(int(d)) for d in deg_ticks], fontsize=spec.font_pt)
    ax.set_rlabel_position(float(spec.extra.get("rlabel_position_deg", 112.5)))
    # Clean radial ticks
    r_all = np.concatenate([np.asarray(_valid_pairs(ds, xi, yi)[1], dtype=float) for yi in yis])
    rmax_data = float(np.max(r_all))
    rmin_data = 0.0 if float(np.min(r_all)) >= -0.05 * max(rmax_data, 1e-9) else float(np.min(r_all)) * 1.05
    ax.set_ylim(rmin_data, rmax_data * 1.12 + 1e-9)
    rt = matplotlib.ticker.MaxNLocator(4).tick_values(rmin_data, ax.get_ylim()[1])
    ax.set_yticks(rt)
    ax.set_yticklabels([f"{v:.2g}" for v in rt], fontsize=max(float(spec.extra.get("font_min_pt", 5.0)), spec.font_pt - 1.0))
    ax.tick_params(axis="both", labelsize=spec.font_pt, pad=4)
    ax.grid(True, color="#CCCCCC", lw=0.5)
    ax.spines["polar"].set_color("#000000")
    ax.spines["polar"].set_linewidth(float(spec.extra.get("axis_lw", 0.8)))
    ax._legend_artist = None
    if spec.legend is True or (spec.legend is None and len(yis) > 1):
        labs = [_nice_legend_label(ds.columns[yi]) for yi in yis]
        ax._legend_artist = _apply_legend(ax, spec, handles=handles, labels=labs, default_loc="upper right", force_above=True)
    ax._fit_quality = {"kind": "POLAR"}


def _draw_ternary_mpl(ax, ds: Dataset, spec: FigureSpec, colors: list[str]):
    """Ternary composition diagram (pure numpy/matplotlib, exact barycentric coordinates, clean edge scales)."""
    tc = spec.extra.get("ternary_cols")
    if tc and len(tc) == 3:
        cidx = [resolve_col_index(ds, c) for c in tc]
        cidx = [c if c is not None else i for i, c in enumerate(cidx)]
    else:
        cidx = [0, 1, 2]
    if len(ds.series) < 3:
        raise ValueError("TERNARY requires 3 composition columns (A, B, C)")
    a = np.asarray(ds.series[cidx[0]], dtype=float)
    b = np.asarray(ds.series[cidx[1]], dtype=float)
    c = np.asarray(ds.series[cidx[2]], dtype=float)
    m = np.isfinite(a) & np.isfinite(b) & np.isfinite(c)
    a, b, c = a[m], b[m], c[m]
    px, py = models.ternary_to_xy(a, b, c)

    h = np.sqrt(3.0) / 2.0
    ax.set_aspect("equal")
    ax.axis("off")
    # Draw internal ternary grid every 20%
    for f in (0.2, 0.4, 0.6, 0.8):
        # constant c (horizontal lines)
        ax.plot([0.5 * f, 1 - 0.5 * f], [h * f, h * f], color="#D8D8D8", lw=0.5, zorder=1)
        # constant a lines (parallel to right edge): P = a*vL + b*vR + c*vTop with a=f -> param along b in [0,1-f]
        # b from 0..(1-f): x = b + 0.5*f, y = h*f? No: for fixed a=f, varying c from 0..1-f: x = b + 0.5*c = (1-f-c)+0.5c = 1-f-0.5c
        cs = np.array([0.0, 1 - f])
        xs = (1 - f - cs) + 0.0  # b + 0.5c with b=1-f-c -> 1-f-c+0.5c = 1-f-0.5c
        xs = 1 - f - 0.5 * cs
        ys = h * cs
        ax.plot(xs, ys, color="#D8D8D8", lw=0.5, zorder=1)
        # constant b lines: b = f -> a + c = 1-f, point = b*vR + a*vL + c*vTop -> x = f + 0.5*c, y = h*c
        xs_b = f + 0.5 * cs
        ys_b = h * cs
        ax.plot(xs_b, ys_b, color="#D8D8D8", lw=0.5, zorder=1)

    # Triangle border
    ax.plot([0, 1, 0.5, 0], [0, 0, h, 0], color="#000000", lw=1.0, zorder=3)
    # Data points
    ax.scatter(px, py, s=float(spec.extra.get("point_size", 18)), color=colors[0], alpha=0.85, edgecolors="none", zorder=5)

    # Clean edge scales & titles (positions in data units, all well inside axis limits)
    fs_t = spec.font_pt - 0.3
    for bv in (0, 20, 40, 60, 80, 100):
        xb = bv / 100.0
        ax.plot([xb, xb], [0, -0.015], color="#000000", lw=0.6, clip_on=False, zorder=4)
        ax.text(xb, -0.038, f"{bv}", ha="center", va="top", fontsize=fs_t, color="#000000")
    ax.text(0.5, -0.175, _safe_label(spec.xlabel or ds.columns[cidx[1]]), ha="center", va="top", fontsize=spec.font_pt, color="#000000")

    nL = np.array([-h, 0.5]); nL /= np.linalg.norm(nL)
    nR = np.array([h, 0.5]); nR /= np.linalg.norm(nR)
    for av in (100, 80, 60, 40, 20, 0):
        af = av / 100.0
        P = af * np.array([0.0, 0.0]) + (1 - af) * np.array([0.5, h])
        Pt = P + 0.026 * nL
        ax.plot([P[0], (P + 0.016 * nL)[0]], [P[1], (P + 0.016 * nL)[1]], color="#000000", lw=0.6, clip_on=False, zorder=4)
        ax.text(Pt[0], Pt[1], f"{av}", ha="right", va="center", fontsize=fs_t, color="#000000")
    tl_pos = np.array([0.25, 0.5 * h]) + 0.29 * nL
    ax.text(tl_pos[0], tl_pos[1], _safe_label(spec.ylabel or ds.columns[cidx[0]]), ha="center", va="center",
            fontsize=spec.font_pt, color="#000000", rotation=60, rotation_mode="anchor")

    for cv in (0, 20, 40, 60, 80, 100):
        cf = cv / 100.0
        P = cf * np.array([0.5, h]) + (1 - cf) * np.array([1.0, 0.0])
        Pt = P + 0.032 * nR
        ax.plot([P[0], (P + 0.016 * nR)[0]], [P[1], (P + 0.016 * nR)[1]], color="#000000", lw=0.6, clip_on=False, zorder=4)
        ax.text(Pt[0], Pt[1], f"{cv}", ha="left", va="center", fontsize=fs_t, color="#000000")
    tr_pos = np.array([0.75, 0.5 * h]) + 0.29 * nR
    ax.text(tr_pos[0], tr_pos[1], _safe_label(spec.y2label or ds.columns[cidx[2]]), ha="center", va="center",
            fontsize=spec.font_pt, color="#000000", rotation=-60, rotation_mode="anchor")

    ax.set_xlim(-0.46, 1.46)
    ax.set_ylim(-0.30, h + 0.16)
    ax._fit_quality = {"kind": "TERNARY", "n_points": int(len(px))}


def _segments_mask(mask: np.ndarray):
    """Yield (start, end) index slices of contiguous True runs."""
    idx = np.where(mask)[0]
    if len(idx) == 0:
        return []
    breaks = np.where(np.diff(idx) > 1)[0]
    starts = np.concatenate(([idx[0]], idx[breaks + 1]))
    ends = np.concatenate((idx[breaks] + 1, [idx[-1]]))
    return [(int(s), int(e) + 1) for s, e in zip(starts, ends) if e > s]


def _draw_smith_mpl(ax, ds: Dataset, spec: FigureSpec, colors: list[str]):
    """Clean Smith chart (pure Python geometry) supporting impedance Zl=R+jX (default), Gamma Re/Im, or Mag/Angle."""
    s_in = spec.extra.get("smith_input")
    if s_in is None:
        header0 = ds.columns[0] if ds.columns else ""
        s_in = "gamma" if re.search(r"gamma|Γ|re.*s11", header0, re.I) else "z"
    s_in = str(s_in).lower()

    if s_in == "gamma":
        xc, yc = ds.series[0], ds.series[1]
        m = np.isfinite(xc) & np.isfinite(yc)
        gam = np.asarray(xc[m]) + 1j * np.asarray(yc[m])
        gam_list = [gam]
    elif s_in in ("mag_angle", "magangle", "db_angle"):
        mag = np.asarray(ds.series[0], dtype=float)
        ang = np.asarray(ds.series[1], dtype=float)
        m = np.isfinite(mag) & np.isfinite(ang)
        mag, ang = mag[m], ang[m]
        if s_in == "db_angle" or np.min(mag) < 0:
            mag = 10 ** (mag / 20.0)
        gam_list = [mag * np.exp(1j * np.deg2rad(ang))]
    else:
        # Impedance Zl = R + jX: col 0 = R, columns 1..N (or y_cols override) = X traces
        xi = resolve_col_index(ds, spec.extra["x_col"]) if spec.extra.get("x_col") is not None else 0
        yis = spec.extra.get("smith_y_cols") or list(range(1, len(ds.series)))
        yis = [resolve_col_index(ds, k) if not isinstance(k, int) else k for k in yis]
        yis = [k for k in yis if k is not None and k != xi]
        gam_list = []
        rr = np.asarray(ds.series[xi], dtype=float)
        for yi in yis[:8]:
            xx = np.asarray(ds.series[yi], dtype=float)
            n = min(len(rr), len(xx))
            r_sub, x_sub = rr[:n], xx[:n]
            m = np.isfinite(r_sub) & np.isfinite(x_sub)
            zz = r_sub[m] + 1j * x_sub[m]
            gam_list.append((zz - 1.0) / (zz + 1.0))

    # Draw Smith grid geometry
    phi = np.linspace(0, 2 * np.pi, 600)
    ax.plot(np.cos(phi), np.sin(phi), color="#000000", lw=1.0, zorder=2)
    ax.plot([-1, 1], [0, 0], color="#666666", lw=0.6, zorder=1)

    for r in (0.2, 0.5, 1.0, 2.0, 5.0):
        c0 = r / (1.0 + r)
        rad = 1.0 / (1.0 + r)
        ax.plot(c0 + rad * np.cos(phi), rad * np.sin(phi), color="#888888", lw=0.5, zorder=1)

    for xv in (-5, -2, -1, -0.5, -0.2, 0.2, 0.5, 1, 2, 5):
        cy = 1.0 / xv
        rad = abs(cy)
        px = 1.0 + rad * np.cos(phi)
        py = cy + rad * np.sin(phi)
        inside = (px ** 2 + py ** 2) <= 1.0005
        for s, e in _segments_mask(inside):
            ax.plot(px[s:e], py[s:e], color="#888888", lw=0.5, zorder=1)

    # Non-overlapping grid labels (wide spacing verified geometrically)
    fs_g = max(float(spec.extra.get("font_min_pt", 5.0)), spec.font_pt - 0.8)
    for r in (0.2, 0.5, 1.0, 2.0, 5.0):
        gx = (r - 1.0) / (r + 1.0)
        ax.text(gx, -0.045, f"{r:g}", ha="center", va="top", fontsize=fs_g, color="#444444", zorder=6)
    for xv in (0.5, 1.0, 2.0, -0.5, -1.0, -2.0):
        ang = 2.0 * np.arctan(xv)
        lx, ly = 1.09 * np.cos(ang), 1.09 * np.sin(ang)
        ax.text(lx, ly, f"{xv:g}", ha="center", va="center", fontsize=fs_g, color="#444444", zorder=6)

    # Plot S-parameter / impedance traces clipped cleanly to unit circle
    for k, g in enumerate(gam_list):
        col = colors[k % len(colors)]
        inside = (g.real ** 2 + g.imag ** 2) <= 1.000001
        xs = np.where(inside, g.real, np.nan)
        ys = np.where(inside, g.imag, np.nan)
        ax.plot(xs, ys, "-", color=col, lw=float(spec.extra.get("data_lw", 1.4)), zorder=5,
                label=f"Trace {k+1}" if len(gam_list) > 1 else None)

    ax.set_aspect("equal")
    ax.set_xlim(-1.24, 1.24)
    ax.set_ylim(-1.24, 1.24)
    ax.axis("off")
    ax._legend_artist = None
    if len(gam_list) > 1 and spec.legend is not False:
        handles = [matplotlib.lines.Line2D([0], [0], color=colors[k % len(colors)], lw=1.3) for k in range(len(gam_list))]
        labels = [f"Trace {k+1}" for k in range(len(gam_list))]
        ax._legend_artist = _apply_legend(ax, spec, handles=handles, labels=labels, default_loc="upper center", force_above=True)
    ax._fit_quality = {"kind": "SMITH", "smith_input": s_in, "n_traces": len(gam_list)}


def _draw_fit_curve_mpl(ax, x, y, spec: FigureSpec, colors: list[str]):
    model = spec.extra.get("fit_model") or spec.fit or ("linear" if spec.kind == "SCATTER_FIT" else "gauss")
    if model == "exp_decay":
        model = "exp"
    r = models.fit_nonlinear(x, y, str(model))
    col = colors[0]
    fcol = spec.extra.get("fit_color") or PALETTE["semantic"].get("fit_line", "#D55E00")
    ax.plot(x, y, linestyle="none", marker="o", ms=float(spec.extra.get("marker_size", 2.8)),
            mfc="white" if spec.extra.get("open_markers", True) else col, mec=col, mew=0.75, label="Data", zorder=3)
    ax.plot(r["x_fit"], r["y_fit_dense"], "-", color=fcol, lw=float(spec.extra.get("fit_lw", 1.35)), label="Fit", zorder=4)
    _style_axes(ax, spec, spec.xlabel or "X", spec.ylabel or "Y")
    all_y = np.concatenate([np.asarray(y), np.asarray(r["y_fit_dense"])])
    ax.set_xlim(float(np.min(x)) - 0.05 * (float(np.ptp(x)) or 1), float(np.max(x)) + 0.05 * (float(np.ptp(x)) or 1))
    lo, hi = _auto_ylim(all_y, 0.10, 0.26)
    ax.set_ylim(lo, hi)
    # Place summary text on side away from curve maximum to avoid covering peak
    peak_x_frac = (float(x[int(np.argmax(y))]) - ax.get_xlim()[0]) / max(ax.get_xlim()[1] - ax.get_xlim()[0], 1e-12)
    if peak_x_frac < 0.58:
        tx, ha = 0.95, "right"
    else:
        tx, ha = 0.05, "left"
    sum_txt = str(r["summary"]).replace("R²", "$R^2$")
    ax.text(tx, 0.95, _safe_label(sum_txt), transform=ax.transAxes, va="top", ha=ha, fontsize=spec.font_pt,
            color="#222222", linespacing=1.3, bbox=dict(boxstyle="square,pad=0.18", fc="white", ec="none", alpha=0.85), zorder=10)
    ax._legend_artist = None
    if spec.legend is not False:
        # put small legend at bottom center inside axes to avoid summary text
        handles = [matplotlib.lines.Line2D([0], [0], marker="o", color="w", mfc="white", mec=col, mew=0.85, ms=4, label="Data"),
                   matplotlib.lines.Line2D([0], [0], color=fcol, lw=1.35, label="Fit")]
        ax._legend_artist = _apply_legend(ax, spec, handles=handles, labels=["Data", "Fit"], default_loc="lower right")
    ax._fit_quality = {"kind": spec.kind, "model": r["model"], "r2": float(r["r2"]), "params": r["params"]}


def _draw_envelope_mpl(ax, ds: Dataset, xi: int, yis: list[int], spec: FigureSpec, colors: list[str]):
    x0, _ = _valid_pairs(ds, xi, yis[0])
    xg = np.sort(x0)
    cols_y = []
    for yi in yis:
        xv, yv = _valid_pairs(ds, xi, yi)
        o = np.argsort(xv)
        xs, ys = xv[o], yv[o]
        if len(xs) > 2:
            cols_y.append(np.interp(xg, xs, ys))
    Y = np.vstack(cols_y)
    mean = np.mean(Y, axis=0)
    mode = str(spec.extra.get("band_mode", "sd")).lower()
    if mode == "minmax" or Y.shape[0] < 2:
        lo, hi = np.min(Y, axis=0), np.max(Y, axis=0)
        bl = "Min–max"
    elif mode == "sem":
        se = np.std(Y, axis=0, ddof=1) / np.sqrt(Y.shape[0])
        lo, hi = mean - se, mean + se
        bl = "±SEM"
    else:
        sd = np.std(Y, axis=0, ddof=1)
        lo, hi = mean - sd, mean + sd
        bl = "±SD"
    if spec.extra.get("show_replicates", False):
        for r_row in Y[:min(len(Y), 12)]:
            ax.plot(xg, r_row, "-", color="#AAAAAA", lw=0.5, alpha=0.45, zorder=1)
    ax.fill_between(xg, lo, hi, color=colors[0], alpha=0.22, lw=0, label=bl, zorder=2)
    ax.plot(xg, mean, "-", color=colors[0], lw=1.4, label="Mean", zorder=3)
    _style_axes(ax, spec, spec.xlabel or ds.columns[xi], spec.ylabel or ds.columns[yis[0]])
    ax.margins(x=0.02, y=0.08)
    ax._legend_artist = None
    if spec.legend is not False:
        ax._legend_artist = _apply_legend(ax, spec, default_loc="best")
    ax._fit_quality = {"kind": "ENVELOPE", "n_replicates": int(Y.shape[0]), "band_mode": bl}


def _draw_rank_mpl(ax, ds: Dataset, spec: FigureSpec, colors: list[str]):
    yi = resolve_col_index(ds, spec.extra["y_col"]) if spec.extra.get("y_col") is not None else None
    if yi is None:
        _, yis = _pick_x_y_indices(ds, spec)
        yi = yis[0]
    vals = np.asarray(ds.series[yi], dtype=float)
    vals = np.sort(vals[np.isfinite(vals)])[::-1]
    ranks = np.arange(1, len(vals) + 1)
    ms = 3.0 if len(vals) <= 80 else 0.0
    ax.plot(ranks, vals, "-", marker="o" if ms > 0 else None, ms=ms, mfc="white", mec=colors[0], mew=0.8,
            color=colors[0], lw=1.05, zorder=3)
    _style_axes(ax, spec, spec.xlabel or "Rank", spec.ylabel or ds.columns[yi])
    ax.set_xlim(0, len(vals) * 1.04 + 1)
    ax.margins(y=0.08)
    ax._fit_quality = {"kind": "RANK", "n_items": int(len(vals)), "max_value": float(vals[0]), "min_value": float(vals[-1])}


def _draw_mh_mpl(ax, ds: Dataset, xi: int, yis: list[int], spec: FigureSpec, colors: list[str]):
    pairs = []
    for k, yi in enumerate(yis):
        x, y = _valid_pairs(ds, xi, yi)
        col = colors[k % len(colors)]
        ax.plot(x, y, "-", color=col, lw=float(spec.extra.get("data_lw", 1.15)), label=_nice_legend_label(ds.columns[yi]), zorder=3)
        pairs.append((x, y, _nice_legend_label(ds.columns[yi])))
    all_x = np.concatenate([p[0] for p in pairs]); all_y = np.concatenate([p[1] for p in pairs])
    if spec.extra.get("symmetric_axes", True):
        xm = max(abs(float(np.min(all_x))), abs(float(np.max(all_x)))) * 1.06
        ym = max(abs(float(np.min(all_y))), abs(float(np.max(all_y)))) * 1.12
        ax.set_xlim(-xm, xm); ax.set_ylim(-ym, ym)
    _style_axes(ax, spec, spec.xlabel or ds.columns[xi] or "Field", spec.ylabel or ds.columns[yis[0]])
    if spec.extra.get("inset_zoom", True) or spec.kind == "MH" and spec.extra.get("mh_default_inset", True):
        xr = spec.extra.get("inset_xrange") or (-0.16 * xm, 0.16 * xm)
        s2 = FigureSpec.from_dict(spec.to_dict())
        s2.extra = dict(spec.extra)
        s2.extra["inset_xrange"] = xr
        s2.extra.setdefault("inset_loc", "lower right")
        s2.extra.setdefault("inset_size_frac", (40, 34))
        _draw_inset_axes(ax, pairs, s2, colors)
    ax._legend_artist = None
    if spec.legend is True or (spec.legend is None and len(pairs) > 1):
        ax._legend_artist = _apply_legend(ax, spec, default_loc="lower right")
    ax._fit_quality = {"kind": "MH"}


def _find_bjh_data(ds: Dataset):
    """Find (pore_diameter_col, dVdD_col) indices from headers if instrument BJH table already in dataset."""
    pd_col, dv_col = None, None
    for j, nm in enumerate(ds.columns):
        s = str(nm).lower()
        if pd_col is None and re.search(r"pore.*(diam|size)|孔径|bjh.*(diam|d\b)|diameter.*\(nm", s):
            pd_col = j
        if dv_col is None and re.search(r"dv\s*/\s*d|dV/d|dv/dlog|dlog|孔容.*分布|pore.*vol.*rate", s, re.I):
            dv_col = j
    return pd_col, dv_col


def _compute_bjh_from_isotherm(ds: Dataset, spec: FigureSpec):
    """Simplified Kelvin (BJH-consistent) pore size distribution from desorption branch of N2 isotherm (77 K).

    Uses Kelvin radius r_K = -2γVm/(RT ln(P/P0)) with 2γVm/RT ≈ 0.95 nm for N2 at 77 K and Halsey film
    thickness correction D = 2 r_K + t. Used when explicit BJH pore distribution columns are not in the file.
    """
    cols_l = [c.lower() for c in ds.columns]
    des_i = next((i for i, c in enumerate(cols_l) if "des" in c), None)
    ads_i = next((i for i, c in enumerate(cols_l) if "ads" in c and "des" not in c), 1)
    xi = 0
    v_i = des_i if des_i is not None else ads_i
    if des_i is not None and des_i - 1 > xi and np.all(np.isfinite(ds.series[des_i - 1])) and np.max(ds.series[des_i - 1]) <= 1.05 and np.min(ds.series[des_i - 1]) >= -0.05:
        x_col = des_i - 1
    else:
        x_col = xi
    p, v = _valid_pairs(ds, x_col, v_i)
    m = (p > 0.02) & (p < 0.995) & (v >= 0)
    p, v = p[m], v[m]
    # convert STP gas volume (cm3/g) to liquid volume factor ~0.001547 cm3 liquid / cm3 STP
    vliq = v * 0.001547
    rk = -0.95 / np.log(np.clip(p, 0.02, 0.995))
    t = 0.354 * np.power(-5.0 / np.log(np.clip(p, 0.02, 0.995)), 1.0 / 3.0)
    diam = 2.0 * rk + t
    order = np.argsort(diam)
    D, V = diam[order], vliq[order]
    keep = np.concatenate(([True], np.diff(D) > 1e-4))
    D, V = D[keep], V[keep]
    if len(D) < 10:
        return np.linspace(2, 30, 50), np.zeros(50)
    dv = np.abs(np.gradient(V, np.log10(np.maximum(D, 1e-6))))
    if len(dv) >= 11:
        from scipy.signal import savgol_filter
        dv = savgol_filter(dv, 11 if len(dv) % 2 == 11 or 11 <= len(dv) else 9, 3)
        dv = np.maximum(dv, 0.0)
    # Restrict to mesopore window 1.5–100 nm for clean display (or full if data narrower)
    sel = (D >= 1.5) & (D <= min(100.0, float(np.percentile(D, 99))))
    if sel.sum() >= 10:
        D, dv = D[sel], dv[sel]
    return D, dv


def _draw_bjh_psd_ax(ax, ds: Dataset, spec: FigureSpec, colors: list[str]):
    pd_col, dv_col = _find_bjh_data(ds)
    if pd_col is not None and dv_col is not None:
        x, y = _valid_pairs(ds, pd_col, dv_col)
        note = "instrument BJH columns"
    else:
        x, y = _compute_bjh_from_isotherm(ds, spec)
        note = "Kelvin/Halsey estimate from isotherm"
    ax.plot(x, y, "-", color=colors[0], lw=1.2, zorder=3)
    ax.fill_between(x, 0, y, color=colors[0], alpha=0.16, lw=0, zorder=2)
    _style_axes(ax, spec, spec.extra.get("bjh_xlabel") or "Pore Diameter (nm)",
                spec.extra.get("bjh_ylabel") or "dV/dlog(D) (cm³ g⁻¹)")
    ax.set_xlim(left=0)
    ax.set_ylim(bottom=0)
    ax.margins(x=0.02, y=0.08)
    ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(4))
    ax.xaxis.set_major_locator(matplotlib.ticker.MaxNLocator(5))
    if spec.extra.get("bjh_compact"):
        ax.yaxis.label.set_fontsize(max(float(spec.extra.get("font_min_pt", 5.0)), spec.font_pt))
        ax.xaxis.label.set_fontsize(max(float(spec.extra.get("font_min_pt", 5.0)), spec.font_pt))
        ax.yaxis.labelpad = 1.2
        ax.xaxis.labelpad = 1.5
        from matplotlib.ticker import FormatStrFormatter
        ax.yaxis.set_major_formatter(FormatStrFormatter("%.2g"))
        ax.xaxis.set_major_formatter(FormatStrFormatter("%.3g"))
        ax.tick_params(axis="both", labelsize=max(float(spec.extra.get("font_min_pt", 5.0)), spec.font_pt), pad=1.2, length=1.8, width=0.6)
    ax._fit_quality = {"kind": "BJH_PSD", "source": note}


def _draw_band_dos_fig(fig, ds: Dataset, spec: FigureSpec, w_mm: float, h_mm: float, w_in: float, h_in: float):
    """Band structure (panel a) + DOS (panel b) composite, or single DOS plot when only 2 columns."""
    colors = _series_colors(max(len(ds.series), 4), spec)
    ax1 = fig.add_subplot(1, 2, 1)
    ax2 = fig.add_subplot(1, 2, 2)
    # Band structure: x = k path col 0, bands = y_cols or all Y except last reserved DOS? Default bands = cols 1..k where k = len-1?
    # Allow explicit band_y_cols and dos_x_col/dos_y_cols overrides for clean separation
    b_ycols = spec.extra.get("band_y_cols")
    if b_ycols is not None:
        b_ycols = [resolve_col_index(ds, c) for c in b_ycols]
        b_ycols = [c for c in b_ycols if c is not None]
    else:
        # Use first half of Y columns as band set and second half or dedicated DOS columns for DOS
        all_y = list(range(1, len(ds.series)))
        half = max(1, len(all_y) // 2)
        b_ycols = all_y[:half] if len(all_y) > 2 else all_y
    xb = np.asarray(ds.series[0], dtype=float)
    ef = float(spec.extra.get("fermi_energy", 0.0))
    for yi in b_ycols:
        m = np.isfinite(xb) & np.isfinite(ds.series[yi])
        ax1.plot(xb[m], np.asarray(ds.series[yi])[m] - ef, "-", color=colors[0], lw=1.05, zorder=3)
    ax1.axhline(0.0, color="#888888", lw=0.65, ls="--", zorder=2)
    # High symmetry k vertical lines
    klabs = spec.extra.get("k_labels")
    if klabs and isinstance(klabs, (list, tuple)):
        kpos = np.linspace(float(np.min(xb)), float(np.max(xb)), len(klabs)) if not isinstance(klabs[0], (tuple, list)) else [float(k[0]) for k in klabs]
        knames = [str(k[1]) for k in klabs] if isinstance(klabs[0], (tuple, list)) else [str(k) for k in klabs]
        knames = [r"$\Gamma$" if k in ("G", "Gamma", "γ", "Γ") else _safe_label(k) for k in knames]
        for kp in kpos:
            ax1.axvline(kp, color="#CCCCCC", lw=0.55, zorder=1)
        ax1.set_xticks(kpos); ax1.set_xticklabels(knames)
        ax1.xaxis.set_minor_locator(NullLocator())
        ax1.tick_params(axis="x", which="minor", bottom=False, top=False)
    _style_axes(ax1, spec, spec.xlabel or "k-path", spec.ylabel or "Energy (eV)")
    if spec.extra.get("ylim_band"):
        ax1.set_ylim(*spec.extra["ylim_band"])

    # DOS panel
    dx_i = resolve_col_index(ds, spec.extra["dos_x_col"]) if spec.extra.get("dos_x_col") is not None else 0
    d_ycols = spec.extra.get("dos_y_cols")
    if d_ycols is not None:
        d_ycols = [resolve_col_index(ds, c) for c in d_ycols]
        d_ycols = [c for c in d_ycols if c is not None]
    else:
        all_y = list(range(1, len(ds.series)))
        d_ycols = [yi for yi in all_y if yi not in b_ycols] or all_y[:1]
    for k, yi in enumerate(d_ycols[:3]):
        xd, yd = _valid_pairs(ds, dx_i, yi)
        col = colors[k % len(colors)]
        yd_shift = np.asarray(yd) - (ef if spec.extra.get("dos_x_is_energy", False) else 0.0)
        ax2.plot(xd, yd_shift, "-", color=col, lw=1.15, label=_nice_legend_label(ds.columns[yi]) if len(d_ycols) > 1 else None, zorder=3)
        ax2.fill_between(xd, 0, yd_shift, color=col, alpha=0.14, lw=0, zorder=2)
    ax2.axvline(0.0, color="#888888", lw=0.65, ls="--", zorder=2)
    _style_axes(ax2, spec, spec.extra.get("dos_xlabel") or "Energy - E$_F$ (eV)", spec.extra.get("dos_ylabel") or "DOS (states eV⁻¹)")
    ax2.set_xlim(left=float(np.min(xd)))
    ax2.set_ylim(bottom=0)
    if len(d_ycols) > 1:
        _apply_legend(ax2, spec, default_loc="upper left")
    for i, ax in enumerate((ax1, ax2)):
        _add_panel_label(ax, chr(ord("a") + i), spec)
    return [ax1, ax2], [ax1, ax2]



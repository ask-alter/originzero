"""Native Origin engine (Origin 2024 / 10.1+, originpro COM) with process isolation.

Key verified facts (measured against Origin 10.1.178 on this machine and official docs):
- page.unit: 1=inch, 2=cm, 3=mm; page.width / page.height are in DOTS (page.width/resx*25.4 = mm).
- Vector PDF uses expGraph with embedded fonts and NO pixel `width` argument
  (passing width scales PDF page physically). Default margin yields ~89.25 mm for an 89 mm page
  (~0.28% offset, inside QC ±1.5% tolerance).
- originpro GLayer.add_plot(wks, coly, colx, type=...) takes Y FIRST, X SECOND.
  Plot type codes: 'l' line, 's' scatter, 'y' line+symbol, 'c' column.
- Four-sided frame with inward ticks on all 4 sides and labels only on left/bottom:
  layer.tickstyle=2; layer.x/y.showAxes=1; layer.x/y.opposite=1; layer.x2/y2.ticks=5 (and x/y ticks=5).
- Ticks bitmask `ticks`: 1=major in, 2=major out, 4=minor in, 8=minor out -> 5 = major+minor IN.
- layer.plotn.line.width is in POINTS (1.2 -> PDF stroke width 1.2 pt).
- layer.x.reverse does not reliably reverse a 2D axis; set layer.sauto=0 and layer.x.from > layer.x.to.
- LabTalk multi-statement strings abort on the first invalid property and return False; execute
  statements in small groups after `win -a <GraphName>` and check return values.
- Axis title objects get reset to font index 1 (default font, often SimSun) by `label -xb` and have
  fragile anchor widths. Creating custom text objects via `GraphObjects.Add(2)` with COM `.Text`,
  explicit font index (`font(arial)`), `fsize`, `rotate`, and center `x`,`y` (data coordinates,
  WITHOUT manual PutDX/PutDY) renders clean single-line text in pure ArialMT.
- Origin text escapes: superscript `\\+(text)`, subscript `\\-(text)`, Greek `\\g(a)` etc.
- op.save('*.opju') works on Origin 2024 (legacy '.opj' path via op.save raised internally).
- Origin PNG/TIFF metadata dpi defaults to 300 regardless of pixel size; rewrite metadata to the
  REAL pixel/physical-size ratio (never fake dpi).
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import traceback
from typing import Any

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from detect import Dataset, resolve_col_index  # noqa: E402
from spec import PALETTE, FigureSpec  # noqa: E402
import models  # noqa: E402

MM_PER_INCH = 25.4

# Kinds verified to be supported natively with clean layout; complex chart types
# (3D, heatmap, violin, multi-panel from separate files) route to mpl in auto mode.
ORIGIN_SUPPORTED_KINDS = {
    "LINE", "SCATTER", "STRESS_STRAIN", "IV", "FATIGUE", "PHOTOCURRENT",
    "CV", "GCD", "XPS_SURVEY", "UVVIS", "PL", "XRD_STACK", "FTIR", "RAMAN",
    "XPS_NARROW", "TRPL", "TAUC", "EIS_NYQUIST", "TGA_DTG", "DUAL_Y", "ARRHENIUS",
    "SCATTER_FIT", "DSC",
    # Verified clean native multi-layer renderers (BODE/INSET/MULTI_PANEL route to mpl in auto for clean layout, labeled honestly):
    "CYCLING", "STACKED_PANEL",
}

_LT_SYMBOL_COLORS = PALETTE["series"]["muted_nature"]


# ---------------------------------------------------------------------------
# Text conversion: Python Unicode string -> Origin LabTalk text escape string
# (assigned through COM .Text so string itself never passes LabTalk ANSI parser)
# ---------------------------------------------------------------------------

_GREEK_TO_ORIGIN = {
    "α": r"\g(a)", "β": r"\g(b)", "γ": r"\g(g)", "δ": r"\g(d)", "ε": r"\g(e)",
    "θ": r"\g(q)", "λ": r"\g(l)", "μ": r"\g(m)", "ν": r"\g(n)", "π": r"\g(p)",
    "σ": r"\g(s)", "τ": r"\g(t)", "ω": r"\g(w)", "Ω": r"\g(W)", "Δ": r"\g(D)",
    "η": r"\g(h)", "ρ": r"\g(r)", "χ": r"\g(c)", "κ": r"\g(k)", "φ": r"\g(f)",
}
_SUP_TO_ORIGIN = {"⁻¹": "-1", "⁻²": "-2", "⁻³": "-3", "²": "2", "³": "3", "¹": "1", "⁰": "0"}
_SUB_TO_ORIGIN = {"₀": "0", "₁": "1", "₂": "2", "₃": "3", "₄": "4", "₅": "5", "₆": "6",
                  "₇": "7", "₈": "8", "₉": "9", "ₛ": "s", "ₜ": "t", "ₘ": "m", "ₐ": "a"}


def to_origin_text(s: str) -> str:
    if not isinstance(s, str) or not s:
        return ""
    # Preserve LaTeX-style $...$ segments by stripping $ and converting inner tokens (superscripts/Greek)
    s = s.replace("$", "")
    # Remove LaTeX command wrappers like \alpha -> alpha mapping
    latex_greek = {"\\alpha": "α", "\\beta": "β", "\\gamma": "γ", "\\delta": "δ", "\\theta": "θ",
                   "\\lambda": "λ", "\\mu": "μ", "\\nu": "ν", "\\pi": "π", "\\sigma": "σ",
                   "\\tau": "τ", "\\omega": "ω", "\\Omega": "Ω", "\\Delta": "Δ", "\\varepsilon": "ε",
                   "\\times": "×", "\\approx": "≈", "\\pm": "±", "\\infty": "∞"}
    for k, v in latex_greek.items():
        s = s.replace(k, v)
    s = s.replace("{", "").replace("}", "")
    for k in sorted(_SUP_TO_ORIGIN, key=len, reverse=True):
        s = s.replace(k, f"\\+({_SUP_TO_ORIGIN[k]})")
    for k, v in _SUB_TO_ORIGIN.items():
        s = s.replace(k, f"\\-({v})")
    for char, escape in _GREEK_TO_ORIGIN.items():
        s = s.replace(escape, char)
    # Replace '^' exponent syntax like x^2 -> x\+(2) if simple
    s = re.sub(r"\^(-?\d+)", lambda m: f"\\+({m.group(1)})", s)
    # Prime symbols
    s = s.replace("′", "'").replace("″", "''").replace("–", "-")
    return s


def _series_colors(n: int, spec: FigureSpec) -> list[str]:
    cols = list(spec.colors or PALETTE["series"]["muted_nature"])
    if cols == PALETTE["series"]["muted_nature"] and n > 6:
        return list(PALETTE["series"]["tol_muted_10"])[:max(n, 1)]
    return cols or list(_LT_SYMBOL_COLORS)


def _pick_xy(ds: Dataset, spec: FigureSpec) -> tuple[int, list[int]]:
    xi = resolve_col_index(ds, spec.extra.get("x_col")) if spec.extra.get("x_col") is not None else None
    if xi is None:
        xi = 0
        if len(ds.series) >= 3 and re.search(r"曲线|编号|sample\s*id|group|no\.?", ds.columns[0], re.I):
            xi = 1
    if spec.extra.get("y_cols") is not None:
        yis = []
        for k in spec.extra["y_cols"]:
            yi = resolve_col_index(ds, k)
            if yi is not None and yi != xi and yi not in yis:
                yis.append(yi)
    else:
        # Exclude SD / error-bar columns from main Y curves (they are attached via find_error_cols, not plotted as curves)
        non_err = [j for j in range(len(ds.series)) if j != xi and not models.is_error_col_name(ds.columns[j])]
        yis = non_err or [j for j in range(len(ds.series)) if j != xi]
    return xi, yis


def _nice_lname(raw: str, kind: str = "") -> str:
    s = str(raw).strip()
    m = re.match(r"^([\d.]+)\s*(m?V)[\s_/-]*s$", s, re.I)
    if m:
        return f"{m.group(1)} {m.group(2)} s⁻¹"
    return s


def _hex_to_rgb_tuple(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


# ---------------------------------------------------------------------------
# In-session native renderer (runs inside the isolated Origin worker process)
# ---------------------------------------------------------------------------

class _OriginCanvas:
    def __init__(self, op, spec: FigureSpec, stem: str):
        self.op = op
        self.spec = spec
        self.stem = stem
        self.failed_lt: list[str] = []
        self.label_refs: list = []
        self.line_refs: list = []
        self.wb = op.new_book()
        self.wks = self.wb[0]
        self.arial_id = int(op.lt_float("font(arial)") or 0)
        self._owned_objs: list = []
        self.gp = op.new_graph(lname=re.sub(r"[^\w\-]+", "_", stem)[:40])
        self.gname = self.gp.obj.Name
        self.gp.activate()
        self.gl = self.gp[0]
        self.col_cursor = 0
        self.plot_meta: list[dict] = []   # per added Origin plot: coly, colx, role, label, color

    def lt(self, cmd: str) -> bool:
        self.op.lt_exec(f"win -a {self.gname}")
        ok = bool(self.op.lt_exec(cmd))
        if not ok:
            self.failed_lt.append(cmd)
        return ok

    def add_col(self, arr, lname: str = "", units: str = "") -> int:
        idx = self.col_cursor
        vals = []
        for v in arr:
            fv = float(v)
            vals.append(fv if np.isfinite(fv) else float("nan"))
        # originpro from_list handles nan as missing values
        if units:
            self.wks.from_list(idx, vals, lname=str(lname or f"Col{idx+1}"), units=str(units))
        else:
            self.wks.from_list(idx, vals, lname=str(lname or f"Col{idx+1}"))
        self.col_cursor += 1
        return idx

    def add_plot(self, coly: int, colx: int, kind: str = "l", color: str = "#0072B2",
                 lw: float = 1.1, ls: int = 1, label: str = "", role: str = "data",
                 symbol_size: float = 4.5, symbol_kind: int = 2, symbol_open: bool = False) -> int:
        p = self.gl.add_plot(self.wks, coly, colx, type=kind)
        if p is None:
            raise RuntimeError(f"Origin add_plot failed for coly={coly}, colx={colx}, type={kind}")
        nplot = len(self.gl.plot_list())
        p.color = color
        self.gl.obj.SetNumProp(f"plot{nplot}.line.width", float(lw))
        if ls != 1:
            self.gl.obj.SetNumProp(f"plot{nplot}.line.style", int(ls))
        if kind in ("s", "y"):
            try:
                p.symbol_kind = symbol_kind
                p.symbol_size = symbol_size
                if symbol_open:
                    p.symbol_interior = 2
            except Exception:
                pass
        self.plot_meta.append({"nplot": nplot, "coly": coly, "colx": colx, "kind": kind,
                              "role": role, "label": label, "color": color})
        return nplot

    def style_axis_common(self, font_pt: float, axis_lw: float = 0.8, hide_y_numbers: bool = False) -> None:
        lt_f = float(font_pt)
        cmds = [
            "page.nodark=1;",
            "layer.unit=1;", f"layer.left={self.left_pct:.4f};", f"layer.width={self.width_pct:.4f};",
            f"layer.top={self.top_pct:.4f};", f"layer.height={self.height_pct:.4f};",
            "layer.sauto=0;", "layer.fixed=1;", "layer.tickstyle=2;",
            "layer.x.showAxes=1;", "layer.y.showAxes=1;", "layer.x.opposite=1;", "layer.y.opposite=1;",
            "layer.x.ticks=5;", "layer.y.ticks=5;", "layer.x2.ticks=5;", "layer.y2.ticks=5;",
            "layer.x.minorTicks=4;", "layer.y.minorTicks=4;", "layer.x2.minorTicks=4;", "layer.y2.minorTicks=4;",
            "layer.x.label.font=font(arial);", "layer.y.label.font=font(arial);",
            f"layer.x.label.pt={lt_f:g};", f"layer.y.label.pt={lt_f:g};",
            f"layer.x2.label.pt={lt_f:g};", f"layer.y2.label.pt={lt_f:g};",
            f"layer.x.thickness={axis_lw:g};", f"layer.y.thickness={axis_lw:g};",
            f"layer.x2.thickness={axis_lw:g};", f"layer.y2.thickness={axis_lw:g};",
            "layer.x.mtickthickness=0.5;", "layer.y.mtickthickness=0.5;",
            "layer.x.ticklength=2.5;", "layer.y.ticklength=2.5;", "layer.x2.ticklength=2.5;", "layer.y2.ticklength=2.5;",
            "layer.x.mticklength=1.2;", "layer.y.mticklength=1.2;",
            "page.legendtranslationmode=4;",
            "page.NOFITCURVEPLOTINLEGEND=1;",
        ]
        for c in cmds:
            self.lt(c)
        if hide_y_numbers:
            self.lt("layer.y.showlabel=0;")
            self.lt("layer.y.label.pt=1;")  # fallback if showlabel unsupported on version

    def set_page_and_layout(self, xlabel: str, ylabel: str, legend_above: bool = False, dual_y: bool = False) -> None:
        spec = self.spec
        W_MM, H_MM = float(spec.width_mm), float(spec.height_mm)
        resx = float(self.op.lt_float("page.resx") or 600.0)
        w_dots = W_MM / MM_PER_INCH * resx
        h_dots = H_MM / MM_PER_INCH * resx
        self.lt("page.nodark=1;")
        self.lt(f"page.unit=3; page.width={w_dots:.3f}; page.height={h_dots:.3f};")

        # Estimate margins in physical mm from font sizes & label lengths
        tick_pt = spec.font_pt
        tick_w_est = max(5.0, (len(f"{ylabel[:4]}") * 0 + 5.5) * tick_pt * 0.3528 * 0.58)
        tick_h_est = tick_pt * 0.3528 * 1.3
        left_mm = max(16.0, min(30.0, 3.2 + tick_w_est + 2.2 + spec.font_pt * 0.3528 * 1.5 + 3.0))
        if dual_y:
            left_mm = max(left_mm, 22.5)
        bottom_mm = max(12.5, min(24.0, 2.0 + tick_h_est + 1.6 + (spec.font_pt + 0.5) * 0.3528 * 1.5 + 3.0))
        top_mm = 20.0 if legend_above else 6.5
        right_mm = 20.5 if dual_y else 5.5
        left_mm = min(left_mm, W_MM * 0.30)
        bottom_mm = min(bottom_mm, H_MM * 0.30)

        self.left_pct = left_mm / W_MM * 100.0
        self.width_pct = (W_MM - left_mm - right_mm) / W_MM * 100.0
        self.top_pct = top_mm / H_MM * 100.0
        self.height_pct = (H_MM - top_mm - bottom_mm) / H_MM * 100.0
        self.lw_mm = (W_MM - left_mm - right_mm)
        self.lh_mm = (H_MM - top_mm - bottom_mm)
        self.left_mm = left_mm
        self.bottom_mm = bottom_mm
        self.font_pt = tick_pt
        self.arial_id = int(self.op.lt_float("font(arial)") or 0)
        # Set layer geometry immediately so subsequent % computations match
        self.lt(f"layer.unit=1; layer.left={self.left_pct:.4f}; layer.width={self.width_pct:.4f}; layer.top={self.top_pct:.4f}; layer.height={self.height_pct:.4f};")
        self.lt("layer.sauto=0;")

    # Data coordinate conversion for layer frame offsets in mm
    def mm_to_xdata(self, u_mm_from_screen_left: float) -> float:
        xf = float(self.gl.get_float("x.from"))
        xt = float(self.gl.get_float("x.to"))
        frac = u_mm_from_screen_left / max(self.lw_mm, 1.0)
        if self.spec.log_x and xf > 0 and xt > 0:
            return float(math.exp(math.log(xf) + frac * (math.log(xt) - math.log(xf))))
        return float(xf + frac * (xt - xf))

    def mm_to_ydata(self, v_mm_from_bottom: float) -> float:
        yf = float(self.gl.get_float("y.from"))
        yt = float(self.gl.get_float("y.to"))
        frac = v_mm_from_bottom / max(self.lh_mm, 1.0)
        if self.spec.log_y and yf > 0 and yt > 0:
            return float(math.exp(math.log(yf) + frac * (math.log(yt) - math.log(yf))))
        return float(yf + frac * (yt - yf))

    def add_text(self, text: str, u_mm: float, v_mm: float, size_pt: float | None = None,
                 bold: bool = False, rotate: int = 0, color: str = "#000000") -> Any:
        sz = float(size_pt if size_pt is not None else self.spec.font_pt)
        xc = self.mm_to_xdata(u_mm)
        yc = self.mm_to_ydata(v_mm)
        o = self.gl.obj.GraphObjects.Add(2)
        self.label_refs.append(o)
        # Set font/size/rotation BEFORE text so Origin auto-sizes text box for the FINAL font metrics (prevents word-wrap)
        if self.arial_id:
            o.SetNumProp("font", self.arial_id)
        o.SetNumProp("fsize", sz)
        o.SetNumProp("bold", 1 if bold else 0)
        o.SetNumProp("rotate", int(rotate))
        o.Text = to_origin_text(text)
        if color and color != "#000000":
            r, g, b = _hex_to_rgb_tuple(color)
            col_val = self.op.lt_float(f"color({r},{g},{b})")
            o.SetNumProp("color", int(col_val))
        o.SetNumProp("x", xc)
        o.SetNumProp("y", yc)
        return o

    def finish_axes(self, xlabel: str, ylabel: str, hide_y_numbers: bool = False,
                    panel_label: str = "") -> None:
        self.style_axis_common(self.font_pt, float(self.spec.extra.get("axis_lw", 0.8)), hide_y_numbers)
        # Destroy default xb/yl and template default legend so no stray/unclipped legend remains
        for nm in ("xb", "yl", "xt", "yr", "xr", "yt", "legend"):
            lb = self.gl.label(nm)
            if lb is not None:
                try:
                    lb.obj.Destroy()
                except Exception:
                    pass
        self.lt("doc -u;")
        # Axis titles with COM Unicode + Origin escapes, positioned in mm relative to frame bottom-left
        tick_h_mm = self.font_pt * 0.3528 * 1.3
        tick_w_mm = max(5.0, 5.5 * self.font_pt * 0.3528 * 0.58)
        title_pt = self.font_pt + (0.5 if self.spec.journal != "Nature" else 0.0)
        x_title_v = -(2.0 + tick_h_mm + 1.2 + title_pt * 0.3528 * 0.6)
        y_title_u = -(2.8 + tick_w_mm + 1.4 + title_pt * 0.3528 * 0.6)
        self.add_text(xlabel, self.lw_mm / 2.0, x_title_v, size_pt=title_pt)
        self.add_text(ylabel, y_title_u, self.lh_mm / 2.0, size_pt=title_pt, rotate=90)

        if panel_label:
            cfg = self.spec.extra.get("panel_label_cfg", {"size_pt": 8, "case": "lower", "bold": True})
            txt = str(panel_label)
            txt = txt.upper() if cfg.get("case") == "upper" else txt.lower()
            self.add_text(txt, -3.5, self.lh_mm + 3.2, size_pt=float(cfg.get("size_pt", 8)), bold=True)

    def set_clean_limits(self, x_from: float, x_to: float, y_from: float, y_to: float,
                         x_inc: float | None = None, y_inc: float | None = None) -> None:
        # Set scale type for log axes before numeric limits
        if self.spec.log_x:
            self.lt("layer.x.type=2;")
        else:
            self.lt("layer.x.type=1;")
        if self.spec.log_y:
            self.lt("layer.y.type=2;")
        else:
            self.lt("layer.y.type=1;")
        self.lt(f"layer.x.from={x_from:.8g};")
        self.lt(f"layer.x.to={x_to:.8g};")
        self.lt(f"layer.y.from={y_from:.8g};")
        self.lt(f"layer.y.to={y_to:.8g};")
        if x_inc and x_inc > 0:
            self.lt(f"layer.x.inc={x_inc:.6g};")
        if y_inc and y_inc > 0:
            self.lt(f"layer.y.inc={y_inc:.6g};")
        self.lt("layer.sauto=0;")

    def set_builtin_legend(self, selected_plot_indices: list[int], labels: list[str],
                           above: bool = False, loc_frac: tuple[float, float] = (0.72, 0.88)) -> None:
        """Create Origin's native linked legend via legendupdate (do NOT overwrite legend .Text).

        Positioned inside frame with numeric clamping using measured legend dx/dy in data units.
        For explicit labels, update worksheet column Long Names beforehand where applicable.
        """
        self.gl.activate()
        self.lt("page.legendtranslationmode=4;")
        self.lt("legendupdate update:=reconstruct mode:=lname;")
        leg = self.gl.label("legend")
        if leg is None:
            return
        # Verified: legend box frame / top-bottom border lines are controlled by legend.background (NOT border/frame which return NaN).
        # Setting background=0 removes box border & stray overline. Set before positioning, no doc -u afterwards.
        self.lt("legend.background=0;")
        try:
            leg.obj.SetNumProp("background", 0)
        except Exception:
            pass
        self.lt(f"legend.fsize={max(float(self.spec.extra.get('font_min_pt', 5.0)), self.font_pt - 0.5):g};")
        self.lt("legend.font=font(arial);")
        # Clamp position inside current axis data limits using legend's measured width/height in data units
        try:
            self.gl.activate()
            x_from, x_to = float(self.gl.get_float("x.from")), float(self.gl.get_float("x.to"))
            y_from, y_to = float(self.gl.get_float("y.from")), float(self.gl.get_float("y.to"))
            hw = abs(float(leg.get_float("dx"))) / 2.0
            hh = abs(float(leg.get_float("dy"))) / 2.0
            # Cap hw/hh estimates if legend returns point-sized weird values (sanity bound)
            xlo, xhi = min(x_from, x_to), max(x_from, x_to)
            ylo, yhi = min(y_from, y_to), max(y_from, y_to)
            if not (0 < 2 * hw < 0.95 * (xhi - xlo)):
                hw = 0.12 * (xhi - xlo)
            if not (0 < 2 * hh < 0.95 * (yhi - ylo)):
                hh = 0.08 * (yhi - ylo) * max(len(labels), 1)
            if above:
                # Place borderless native legend ABOVE the top frame line (never covers curves).
                # Bottom of legend sits ~2 mm above frame top; left-aligned 1 mm inside left frame.
                est_h_mm = min(14.0, 2.8 * max(len(labels), 1) + 1.5)
                est_w_mm = min(self.lw_mm * 0.96, max(24.0, 3.6 * max((len(str(x)) for x in labels), default=10) + 12.0))
                u_c_mm = min(self.lw_mm * 0.5, est_w_mm / 2.0 + 1.0)
                v_c_mm = self.lh_mm + 2.0 + est_h_mm / 2.0
                xc_ab = self.mm_to_xdata(u_c_mm)
                yc_ab = self.mm_to_ydata(v_c_mm)
                leg.obj.SetNumProp("x", xc_ab)
                leg.obj.SetNumProp("y", yc_ab)
                leg.obj.SetNumProp("background", 0)
                self.lt("page.nodark=1;")
                return
            uf, vf = loc_frac
            # Desired center from screen-left/top fractions converted to data coords (linear interpolation in data span)
            xc_des = x_from + uf * (x_to - x_from)
            yc_des = y_to + vf * (y_from - y_to) if False else (y_from + vf * (y_to - y_from))
            # Clamp center so box stays within [xlo,xhi] x [ylo,yhi]
            if xhi - xlo > 2 * hw:
                xc = min(max(xc_des, xlo + hw), xhi - hw)
            else:
                xc = 0.5 * (xlo + xhi)
            if yhi - ylo > 2 * hh:
                yc = min(max(yc_des, ylo + hh), yhi - hh)
            else:
                yc = 0.5 * (ylo + yhi)
            leg.obj.SetNumProp("x", xc)
            leg.obj.SetNumProp("y", yc)
            leg.obj.SetNumProp("background", 0)
        except Exception as e:
            self.failed_lt.append(f"legend position: {e}")
        self.lt("page.nodark=1;")

    def add_guide_vline(self, xpos: float, y_lo: float, y_hi: float) -> None:
        ln = self.gl.add_line(xpos, y_lo, xpos, y_hi)
        if ln is not None:
            self.line_refs.append(ln)
            try:
                ln.color = "#B0B0B0"
                ln.width = 0.6
                ln.type = 2
            except Exception:
                pass

    def export_all(self, out_dir: str) -> dict[str, Any]:
        os.makedirs(out_dir, exist_ok=True)
        stem = self.stem
        pdf = os.path.join(out_dir, stem + ".pdf")
        tif = os.path.join(out_dir, stem + ".tif")
        png = os.path.join(out_dir, stem + ".png")
        opju = os.path.join(out_dir, stem + ".opju")

        # NOTE: never call `doc -u` here — it re-creates deleted template labels and re-applies legend box background.
        self.lt("page.nodark=1;")
        # PDF: NO width argument -> exact physical page dimensions preserved
        with tempfile.TemporaryDirectory(dir=out_dir) as stage:
            self.lt(f'expGraph type:=pdf path:="{stage}" filename:="figure" tr2.PDF.Fonts.Embed:=1 tr2.PDF.Fonts.TrueType:=1;')
            from origin_text import clean_export
            removed = clean_export(os.path.join(stage, "figure.pdf"), pdf, self.spec)

        # Use one vector master for both raster formats.
        import pymupdf
        from PIL import Image
        dpi = self.spec.dpi
        width, height = (round(mm * dpi / MM_PER_INCH)
                         for mm in (self.spec.width_mm, self.spec.height_mm))
        with pymupdf.open(pdf) as doc:
            page = doc[0]
            scale = pymupdf.Matrix(width / page.rect.width, height / page.rect.height)
            pixels = page.get_pixmap(matrix=scale, alpha=False)
            im = Image.frombytes("RGB", (pixels.width, pixels.height), pixels.samples)
            im.save(tif, dpi=(dpi, dpi), compression="tiff_lzw")
            im.save(png, dpi=(dpi, dpi))

        # Save single-figure Origin project (.opju). Save AFTER exports and BEFORE destroying pages.
        ok_op = bool(self.op.save(opju))
        return {"pdf": pdf, "tiff": tif, "png": png, "opju": opju if (ok_op and os.path.isfile(opju)) else "",
                "engine": "origin", "overlines_removed": removed, "width_mm": float(self.spec.width_mm),
                "height_mm": float(self.spec.height_mm), "dpi": int(self.spec.dpi),
                "failed_lt": self.failed_lt[:12]}

    def cleanup_pages(self) -> None:
        objs = [self.gp.obj, self.wb.obj] + list(getattr(self, "_owned_objs", []))
        for obj in objs:
            try:
                obj.Destroy()
            except Exception:
                pass


def _plot_dataset_native(canvas: _OriginCanvas, ds: Dataset, spec: FigureSpec) -> dict[str, Any]:
    """Populate worksheet & Origin plots for supported kinds. Returns fit quality metadata."""
    op = canvas.op
    kind = spec.kind
    colors = _series_colors(max(len(ds.series), 4), spec)
    lw_data = float(spec.extra.get("data_lw", 1.1))
    fq: dict[str, Any] = {}

    # Advanced native renderers (verified official X-functions + layer styling in origin_adv.py)
    import origin_adv
    if kind in ("CYCLING", "STACKED_PANEL"):
        xi_a, yis_a = _pick_xy(ds, spec)
        if kind == "CYCLING":
            return origin_adv.render_cycling_native(canvas, ds, xi_a, yis_a, spec)
        if kind == "STACKED_PANEL":
            return origin_adv.render_stacked_native(canvas, ds, spec)

    curves = spec.extra.get("curves")
    if curves:
        x_scale = 100.0 if spec.extra.get("x_scale_percent") else 1.0
        cols_use = _series_colors(len(curves), spec)
        labels = []
        nplots = []
        x_min_all, x_max_all, y_min_all, y_max_all = 1e30, -1e30, 1e30, -1e30
        for i, c in enumerate(curves):
            x = np.asarray(c["x"], dtype=float) * x_scale
            y = np.asarray(c["y"], dtype=float)
            m = np.isfinite(x) & np.isfinite(y)
            x, y = x[m], y[m]
            xc = canvas.add_col(x, lname=f"{c.get('label', i+1)}_X")
            yc = canvas.add_col(y, lname=str(c.get("label", f"S{i+1}")))
            lab = str(c.get("label", f"S{i+1}"))
            full_lab = f"{spec.extra.get('legend_prefix', '')}{lab}"
            np_i = canvas.add_plot(yc, xc, kind="l", color=cols_use[i % len(cols_use)], lw=lw_data, label=full_lab)
            labels.append(full_lab)
            nplots.append(np_i)
            x_min_all, x_max_all = min(x_min_all, float(x.min())), max(x_max_all, float(x.max()))
            y_min_all, y_max_all = min(y_min_all, float(y.min())), max(y_max_all, float(y.max()))
        canvas.set_page_and_layout(spec.xlabel, spec.ylabel, legend_above=bool(spec.extra.get("legend_above", False)))
        canvas.gl.rescale()
        x_from, x_to = 0.0 if x_min_all >= -0.02 * max(x_max_all, 1) else x_min_all * 0.96, x_max_all * 1.04
        y_from = min(0.0, y_min_all * 1.05) if y_min_all >= -0.1 * abs(y_max_all) else y_min_all * 1.05
        y_to = y_max_all * 1.10 + 1e-9
        if spec.extra.get("xlim"):
            x_from, x_to = spec.extra["xlim"]
        if spec.extra.get("ylim"):
            y_from, y_to = spec.extra["ylim"]
        canvas.set_clean_limits(x_from, x_to, y_from, y_to)
        canvas.finish_axes(spec.xlabel or "Strain (%)", spec.ylabel or "Stress (MPa)", panel_label=spec.panel_label)
        if spec.legend is not False and (spec.legend is True or len(curves) > 1):
            canvas.set_builtin_legend(nplots, labels, loc_frac=(0.24, 0.88))
        if spec.extra.get("corner_text"):
            canvas.add_text(str(spec.extra["corner_text"]), canvas.lw_mm * 0.14, canvas.lh_mm * 0.92, size_pt=canvas.font_pt)
        return fq

    xi, yis = _pick_xy(ds, spec)
    x_all = np.asarray(ds.series[xi], dtype=float)
    xlabel = spec.xlabel or ds.columns[xi]
    ylabel = spec.ylabel or (ds.columns[yis[0]] if yis else "Intensity")

    # --- XPS narrow: write baseline, envelope, components as real Origin data columns ---
    if kind == "XPS_NARROW":
        x, y = x_all, np.asarray(ds.series[yis[0]], dtype=float)
        m = np.isfinite(x) & np.isfinite(y)
        x, y = x[m], y[m]
        r = models.fit_xps(x, y, baseline=spec.baseline or "Shirley",
                           max_peaks=int(spec.extra.get("max_peaks", 4)),
                           peak_centers=spec.extra.get("peak_centers"),
                           peak_labels=spec.extra.get("peak_labels"))
        fills = PALETTE.get("xps_fills", ["#7FC8A9", "#F4A261", "#E76F51", "#8ECAE6", "#C77DFF"])
        return _xps_native_clean(canvas, x, y, r, spec, fills)

    if kind == "TRPL":
        x = x_all
        y = np.asarray(ds.series[yis[0]], dtype=float)
        m = np.isfinite(x) & np.isfinite(y)
        x, y = x[m], y[m]
        r = models.fit_biexp_decay(x, y)
        xc = canvas.add_col(x, lname="Time")
        yraw = canvas.add_col(y, lname="Data")
        yfit = canvas.add_col(r["y_fit"], lname="Bi-exp. fit")
        canvas.set_page_and_layout(xlabel, ylabel)
        p_raw = canvas.add_plot(yraw, xc, kind="s", color=colors[0], lw=lw_data, symbol_size=4.0, symbol_open=True, label="Data")
        p_fit = canvas.add_plot(yfit, xc, kind="l", color="#111111", lw=1.3, label="Bi-exp. fit")
        yp = y[y > 0]
        canvas.gl.rescale()
        canvas.set_clean_limits(float(np.min(x)) - 0.02 * float(np.ptp(x)), float(np.max(x)) * 1.03,
                                float(np.min(yp)) * 0.7, float(np.max(yp)) * 2.8)
        canvas.finish_axes(xlabel, ylabel, panel_label=spec.panel_label)
        unit = "ns"
        mu = re.search(r"\(([^)]+)\)", xlabel)
        if mu and len(mu.group(1)) <= 6:
            unit = mu.group(1).replace("μ", "µ")
        txt = (f"τ\\-(1) = {r['t1']:.2f} {unit}\n"
               f"τ\\-(2) = {r['t2']:.2f} {unit}\n"
               f"τ\\-(avg) = {r['tau_avg']:.2f} {unit}")
        canvas.add_text(txt, canvas.lw_mm * 0.74, canvas.lh_mm * 0.84, size_pt=canvas.font_pt)
        if spec.legend is True:
            canvas.set_builtin_legend([p_raw, p_fit], ["Data", "Bi-exp. fit"], loc_frac=(0.22, 0.12))
        fq = {"kind": "TRPL", "t1": r["t1"], "t2": r["t2"], "tau_avg": r["tau_avg"], "r2": r["r2"]}
        return fq

    if kind == "TAUC":
        x = x_all
        y = np.asarray(ds.series[yis[0]], dtype=float)
        m = np.isfinite(x) & np.isfinite(y)
        x, y = x[m], y[m]
        r = models.fit_tauc_edge(x, y, window_frac=float(spec.extra.get("tauc_window_frac", 0.2)))
        xc = canvas.add_col(x, lname="Photon Energy")
        yc = canvas.add_col(y, lname="Data")
        xl = r["x_line"]
        yl = r["y_line"]
        xfc = canvas.add_col(xl, lname="Fit line X")
        yfc = canvas.add_col(yl, lname="Linear fit")
        canvas.set_page_and_layout(xlabel, ylabel)
        p_data = canvas.add_plot(yc, xc, kind="l", color=colors[0], lw=lw_data, label="Data")
        p_fit = canvas.add_plot(yfc, xfc, kind="l", color=PALETTE["semantic"]["fit_line"], lw=1.3, ls=2, label="Linear fit")
        yspan = float(np.max(y) - np.min(y)) or 1.0
        ylo = min(float(np.min(y)), 0.0) - 0.04 * yspan
        xlo = min(float(np.min(x)), r["eg"]) - 0.04 * float(np.ptp(x))
        canvas.gl.rescale()
        canvas.set_clean_limits(xlo, float(np.max(x)) * 1.03, ylo, float(np.max(y)) * 1.12 + 0.02 * yspan)
        # Horizontal zero baseline guide
        ln = canvas.gl.add_line(xlo, 0.0, float(np.max(x)), 0.0)
        if ln is not None:
            canvas.line_refs.append(ln)
            try:
                ln.color = "#AAAAAA"; ln.width = 0.6; ln.type = 2
            except Exception:
                pass
        canvas.finish_axes(xlabel, ylabel, panel_label=spec.panel_label)
        canvas.add_text(f"E\\-(g) = {r['eg']:.2f} eV\nR\\+(2) = {r['r2']:.4f}",
                        canvas.lw_mm * 0.24, canvas.lh_mm * 0.85, size_pt=canvas.font_pt)
        if spec.legend is True:
            canvas.set_builtin_legend([p_data], ["Data"], loc_frac=(0.78, 0.88))
        fq = {"kind": "TAUC", "eg": r["eg"], "r2": r["r2"], "window": [r["x_start"], r["x_end"]]}
        return fq

    if kind == "EIS_NYQUIST":
        if spec.extra.get("fit_randles") or spec.extra.get("inset_circuit"):
            raise ValueError("Use mpl for Randles fitting or a circuit inset")
        from detect import eis_columns
        yis, _ = eis_columns(ds, xi, yis, spec.extra)
        canvas.set_page_and_layout(xlabel, ylabel, legend_above=len(yis) > 1)
        plots, labels, xs, zs = [], [], [], []
        for k, yi in enumerate(yis):
            z = np.asarray(ds.series[yi], dtype=float)
            mask = np.isfinite(x_all) & np.isfinite(z)
            x, z = x_all[mask], z[mask]
            if not len(x):
                raise ValueError("No finite EIS pairs")
            neg = spec.extra.get("negate_y")
            if neg is None:
                neg = np.median(z) < 0
            if neg:
                z = -z
            xs.append(x)
            zs.append(z)
            label = ds.columns[yi] if len(yis) > 1 else str(spec.extra.get("eis_legend_label", "EIS"))
            labels.append(label)
            xc = canvas.add_col(x, lname="Zreal")
            zc = canvas.add_col(z, lname="-Zimag")
            plots.append(canvas.add_plot(zc, xc, kind="y" if spec.extra.get("linesymbol", True) else "s",
                         color=colors[k % len(colors)], lw=0.9, symbol_size=4.5, symbol_open=True, label=label))
        x, z = np.concatenate(xs), np.concatenate(zs)
        dx, dz = max(float(np.ptp(x)), 1e-9), max(float(np.ptp(z)), 1e-9)
        canvas.gl.rescale()
        canvas.set_clean_limits(float(x.min()) - .04*dx, float(x.max()) + .05*dx,
                                min(0., float(z.min()) - .05*dz), float(z.max()) + .22*dz)
        canvas.finish_axes(spec.xlabel or "Z' (Ω)", spec.ylabel or "-Z'' (Ω)", panel_label=spec.panel_label)
        if spec.legend is True or (spec.legend is None and len(yis) > 1):
            canvas.set_builtin_legend(plots, labels, loc_frac=(0.22, 0.88))
        return fq

    # Dual Y via Origin righty layer (add_layer(2))
    if spec.extra.get("dual_y") and len(yis) >= 2:
        return _dual_y_native(canvas, ds, xi, yis, spec, colors)

    # Stacked spectra (XRD / FTIR / Raman)
    if spec.stack and len(yis) > 1:
        return _stack_native(canvas, ds, xi, yis, spec, colors, xlabel, ylabel)

    # Generic XY line / scatter / CV / ARRHENIUS / SCATTER_FIT / BAR-like line fallback
    want_above_leg = bool(spec.extra.get("legend_above", True)) and (spec.legend is True or (spec.legend is None and len(yis) > 1))
    canvas.set_page_and_layout(xlabel, ylabel, legend_above=want_above_leg)
    nplots, labels = [], []
    col_list = _series_colors(len(yis), spec)
    all_y = []
    all_x = []
    for k, yi in enumerate(yis):
        x, y = x_all, np.asarray(ds.series[yi], dtype=float)
        m = np.isfinite(x) & np.isfinite(y)
        x, y = x[m], y[m]
        all_x.append(x); all_y.append(y)
        xc = canvas.add_col(x, lname=ds.columns[xi])
        yc = canvas.add_col(y, lname=_nice_lname(ds.columns[yi]))
        is_scatter = bool(spec.extra.get("scatter")) and kind in ("SCATTER", "SCATTER_FIT")
        ptype = "s" if is_scatter else "l"
        lab = _nice_lname(ds.columns[yi])
        custom_labs = spec.extra.get("legend_labels")
        if custom_labs and k < len(custom_labs):
            lab = custom_labs[k]
        np_i = canvas.add_plot(yc, xc, kind=ptype, color=col_list[k % len(col_list)], lw=lw_data,
                               ls=1 if k < len(col_list) else 2, label=lab, symbol_size=4.5, symbol_open=True)
        nplots.append(np_i); labels.append(lab)

    # Linear fit overlays (ARRHENIUS / SCATTER_FIT / linear fit requested)
    extra_fit_plots = []
    if spec.fit == "linear" or kind in ("ARRHENIUS", "SCATTER_FIT"):
        xf, yf, _, _ = canvas_x_y_first(all_x, all_y)
        r = models.fit_linear(xf, yf)
        xc = canvas.add_col(xf, lname="Fit X")
        yc = canvas.add_col(r["y_fit"], lname="Linear fit")
        fp = canvas.add_plot(yc, xc, kind="l", color=PALETTE["semantic"]["fit_line"], lw=1.2, ls=2, label="Linear fit", role="fit")
        extra_fit_plots.append(fp)
        fq = {"kind": kind, "slope": r["slope"], "intercept": r["intercept"], "r2": r["r2"]}
        canvas.lt("page.NOFITCURVEPLOTINLEGEND=0;")  # keep explicit legend selection below

    canvas.gl.rescale()
    xmin = min(float(np.min(x)) for x in all_x); xmax = max(float(np.max(x)) for x in all_x)
    ymin = min(float(np.min(y)) for y in all_y); ymax = max(float(np.max(y)) for y in all_y)
    pad_x = 0.03 * max(xmax - xmin, 1e-12)
    pad_y = 0.10 * max(ymax - ymin, 1e-12)
    x_from, x_to = (xmax + pad_x, xmin - pad_x) if spec.reverse_x else (xmin - pad_x, xmax + pad_x)
    canvas.set_clean_limits(x_from, x_to, ymin - pad_y * 0.4, ymax + pad_y)
    if kind == "CV" and spec.extra.get("zero_line", True) and ymin < 0 < ymax:
        ln = canvas.gl.add_line(x_from, 0.0, x_to, 0.0)
        if ln is not None:
            canvas.line_refs.append(ln)
            try:
                ln.color = "#B0B0B0"; ln.width = 0.5; ln.type = 3
            except Exception:
                pass
    canvas.finish_axes(xlabel, ylabel, panel_label=spec.panel_label)
    if spec.extra.get("corner_text"):
        canvas.add_text(str(spec.extra["corner_text"]), canvas.lw_mm * 0.14, canvas.lh_mm * 0.92, size_pt=canvas.font_pt)
    if spec.legend is True or (spec.legend is None and len(yis) > 1):
        canvas.set_builtin_legend(nplots, labels, above=bool(spec.extra.get("legend_above", True)), loc_frac=(0.25, 0.88))
    return fq


def canvas_base_plus(b, c):
    return np.asarray(b) + np.asarray(c)


def _xps_native_clean(canvas: _OriginCanvas, x: np.ndarray, y: np.ndarray, r: dict, spec: FigureSpec, fills: list[str]):
    """Clean worksheet write for XPS: X col + baseline + each (baseline+comp) + envelope."""
    xc = canvas.add_col(x, lname="Binding Energy", units="eV")
    bc = canvas.add_col(r["baseline"], lname=f"{r['baseline_name']} baseline")
    canvas.set_page_and_layout(spec.xlabel or "Binding Energy (eV)", spec.ylabel or "Intensity (a.u.)")
    comp_plot_idxs, comp_labels = [], []
    for i, comp in enumerate(r["components"]):
        yc = canvas.add_col(r["baseline"] + comp, lname=str(r["peaks"][i]["label"]))
        pi = canvas.add_plot(yc, xc, kind="l", color=fills[i % len(fills)], lw=0.9, ls=1, role="component")
        comp_plot_idxs.append(pi)
        comp_labels.append(str(r["peaks"][i]["label"]))
    p_base = canvas.add_plot(bc, xc, kind="l", color="#888888", lw=0.8, ls=3, role="baseline")
    ec = canvas.add_col(r["envelope"], lname="Envelope")
    p_env = canvas.add_plot(ec, xc, kind="l", color="#111111", lw=1.3, label="Envelope", role="envelope")
    # Raw data as open-circle scatter on top
    yraw = canvas.add_col(y, lname="Raw data")
    # Downsample ONLY marker column for visual point clarity (envelope & fit use full data!)
    stride = max(1, len(x) // int(spec.extra.get("raw_marker_count", 70)))
    x_mk = canvas.add_col(x[::stride], lname="Raw X")
    y_mk = canvas.add_col(y[::stride], lname="Raw")
    p_raw = canvas.add_plot(y_mk, x_mk, kind="s", color="#333333", lw=0.5, symbol_size=4.2, symbol_open=True, label="Raw", role="raw")

    canvas.gl.rescale()
    xlo, xhi = float(np.min(x)), float(np.max(x))
    xp = 0.02 * (xhi - xlo)
    ylo = float(min(np.min(y), np.min(r["baseline"])))
    yhi = float(max(np.max(y), np.max(r["envelope"])))
    yspan = max(yhi - ylo, 1e-9)
    canvas.set_clean_limits(xhi + xp, xlo - xp, ylo - 0.05 * yspan, yhi + 0.20 * yspan)
    canvas.finish_axes(spec.xlabel or "Binding Energy (eV)", spec.ylabel or "Intensity (a.u.)", panel_label=spec.panel_label)

    # Peak labels: short two-line format (chemical name + BE value) with horizontal spreading to avoid collisions
    screen_xl, screen_xr = xhi + xp, xlo - xp  # screen-left value -> screen-right value (supports reversed X)
    items_lbl = []
    for i, pk in enumerate(r["peaks"]):
        u = abs(pk["center"] - screen_xl) / max(abs(screen_xr - screen_xl), 1e-12)
        idx = int(np.argmin(np.abs(x - pk["center"])))
        y_top_i = float(r["baseline"][idx] + r["components"][i][idx])
        y_lo_lim, y_hi_lim = ylo - 0.05 * yspan, yhi + 0.20 * yspan
        v_frac = (y_top_i - y_lo_lim) / max(y_hi_lim - y_lo_lim, 1e-12)
        items_lbl.append([u, v_frac * canvas.lh_mm, str(pk["label"]), pk["center"]])
    items_lbl.sort(key=lambda t: t[0])
    min_gap_u = min(0.24, max(0.10, 0.02 * max(len(it[2]) for it in items_lbl)))
    us = [it[0] for it in items_lbl]
    for _ in range(25):
        for k in range(1, len(us)):
            if us[k] - us[k - 1] < min_gap_u:
                mid = 0.5 * (us[k] + us[k - 1])
                us[k - 1] = mid - min_gap_u / 2
                us[k] = mid + min_gap_u / 2
        shift = max(0.03 - us[0], 0.0) if us else 0.0
        if us and us[-1] + shift > 0.97:
            shift = 0.97 - us[-1]
        us = [u + shift for u in us]

    # Draw clean short leader ticks from label area down toward peak tops via native line objects
    for k, (u0, v_curve_mm, lbl, cen) in enumerate(items_lbl):
        u_mm = us[k] * canvas.lw_mm
        txt = lbl if lbl.replace(".", "").isdigit() else f"{lbl}\n{cen:.1f}"
        # Place label in upper annotation band, stagger vertically only if pushed horizontally far
        v_mm = max(v_curve_mm + 4.5, canvas.lh_mm * 0.83) + (canvas.lh_mm * 0.07 if abs(us[k] - u0) > 0.06 and k % 2 else 0.0)
        canvas.add_text(txt, u_mm, v_mm, size_pt=max(float(spec.extra.get("font_min_pt", 5.0)), canvas.font_pt - 0.5))

    if spec.extra.get("show_fit_stats", True):
        canvas.add_text(f"R\\+(2) = {r['r2']:.3f}", canvas.lw_mm * 0.13, canvas.lh_mm * 0.95, size_pt=canvas.font_pt)

    # Literature-style XPS: peak labels above components, no bulky legend box by default (opt-in via legend: true)
    if spec.legend is True:
        canvas.set_builtin_legend([p_raw, p_env], ["Raw data", "Envelope"], loc_frac=(0.82, 0.90))
    return {"kind": "XPS_NARROW", "r2": r["r2"], "centers": [round(p["center"], 3) for p in r["peaks"]],
            "fwhms": [round(p["fwhm"], 3) for p in r["peaks"]]}


def _stack_native(canvas: _OriginCanvas, ds: Dataset, xi: int, yis: list[int], spec: FigureSpec,
                  colors: list[str], xlabel: str, ylabel: str) -> dict[str, Any]:
    # Convert FTIR transmittance (0-100 or 0-1) to absorbance if indicated
    unit_hint = (ylabel + " " + " ".join(ds.columns)).lower()
    is_ftir_t = spec.kind == "FTIR" and spec.extra.get("auto_ftir_absorbance", True) and ("transmittance" in unit_hint or "透过" in unit_hint)
    if is_ftir_t:
        ylabel = "Absorbance (a.u.)" if not spec.ylabel or "transmittance" in spec.ylabel.lower() else spec.ylabel

    col_list = _series_colors(len(yis), spec)
    prepped = []
    for yi in yis:
        x, y = x_all_valid(ds, xi, yi)
        if is_ftir_t and np.max(y) <= 105.0:
            t_frac = y / 100.0 if np.max(y) > 2.0 else y
            y = -np.log10(np.clip(t_frac, 1e-4, 10.0))
        b0 = float(np.percentile(y, 8))
        yc = y - b0
        sc = float(np.percentile(np.abs(yc), 99.2)) or 1.0
        yn = yc / max(sc, 1e-12) if spec.extra.get("stack_normalize", True) else y
        span = float(np.percentile(yn, 99.5) - np.percentile(yn, 2)) or (float(yn.max() - yn.min()) or 1.0)
        prepped.append((x, yn, span))

    step = float(spec.extra.get("stack_step", 1.28)) * float(np.median([p[2] for p in prepped]))
    stack_y_nums = bool(spec.extra.get("stack_y_numbers", False))
    canvas.set_page_and_layout(xlabel, ylabel)
    nplots, labels = [], []
    offsets_data = []
    all_yoff = []
    for i, (xv, yn, lab_dummy) in enumerate(prepped):
        yi = yis[i]
        lab = str(ds.columns[yi]) if not spec.extra.get("legend_labels") else str(spec.extra["legend_labels"][i])
        off = i * step
        offsets_data.append(off)
        yoff = yn + off
        all_yoff.append(yoff)
        xc = canvas.add_col(xv, lname="X")
        yc = canvas.add_col(yoff, lname=lab)
        np_i = canvas.add_plot(yc, xc, kind="l", color=col_list[i % len(col_list)], lw=float(spec.extra.get("data_lw", 1.1)), label=lab)
        nplots.append(np_i)
        labels.append(lab)

    lo_x = min(float(np.min(p[0])) for p in prepped)
    hi_x = max(float(np.max(p[0])) for p in prepped)
    pad_x = 0.012 * (hi_x - lo_x)
    x_left_val, x_right_val = (hi_x + pad_x, lo_x - pad_x) if spec.reverse_x else (lo_x - pad_x, hi_x + pad_x)
    bot = min(float(np.min(a)) for a in all_yoff)
    top = max(float(np.max(a)) for a in all_yoff)
    span_y = max(top - bot, 1e-12)
    canvas.set_clean_limits(x_left_val, x_right_val, bot - 0.04 * span_y, top + 0.12 * span_y)
    canvas.finish_axes(xlabel, ylabel, hide_y_numbers=not stack_y_nums, panel_label=spec.panel_label)

    # Curve labels near left side of frame above each curve
    if spec.extra.get("curve_labels", True):
        u_mm = canvas.lw_mm * float(spec.extra.get("label_x_frac", 0.035))
        target_x = x_left_val + u_mm / canvas.lw_mm * (x_right_val - x_left_val)
        y_lim_lo = bot - 0.04 * span_y
        y_lim_hi = top + 0.12 * span_y
        for i, (xv, yoff) in enumerate(zip([p[0] for p in prepped], all_yoff)):
            idx = int(np.argmin(np.abs(xv - target_x)))
            w = max(2, len(xv) // 100)
            y_local = float(np.max(yoff[max(0, idx - w):min(len(yoff), idx + w + 1)]))
            frac_v = (y_local - y_lim_lo) / (y_lim_hi - y_lim_lo)
            # label center at curve + ~2.6 mm above so text baseline clears the line
            v_mm = frac_v * canvas.lh_mm + 2.8
            canvas.add_text(labels[i], u_mm + 5.0, v_mm, size_pt=canvas.font_pt)

    if spec.legend is True and not spec.extra.get("curve_labels", True):
        canvas.set_builtin_legend(nplots, labels)
    return {}


def _dual_y_native(canvas: _OriginCanvas, ds: Dataset, xi: int, yis: list[int], spec: FigureSpec, colors: list[str]) -> dict[str, Any]:
    """Native dual Y using Origin's righty layer; colored axis titles bind each axis to its curve (literature convention)."""
    n = len(yis)
    labels = ["TG", "DTG"] if spec.kind == "TGA_DTG" else [ds.columns[yi] for yi in yis]
    if spec.extra.get("legend_labels"):
        labels = list(spec.extra["legend_labels"])
    x = x_all_arr(ds, xi)
    xlabel = spec.xlabel or ds.columns[xi]
    ylabel_l = spec.ylabel or labels[0]
    ylabel_r = spec.y2label or labels[-1]

    canvas.set_page_and_layout(xlabel, ylabel_l, legend_above=False, dual_y=True)
    right_layer = None
    try:
        right_layer = canvas.gp.add_layer(2)
    except Exception as e:
        canvas.failed_lt.append(f"add_layer(2) righty failed: {e}")

    y1_vals, y2_vals = [], []
    for k, yi in enumerate(yis):
        xk, yk = x_all_valid(ds, xi, yi)
        on_right = (k == n - 1) and right_layer is not None
        xc = canvas.add_col(xk, lname=f"X_{k}")
        yc = canvas.add_col(yk, lname=labels[k] if k < len(labels) else ds.columns[yi])
        col = colors[k % len(colors)]
        target_gl = right_layer if on_right else canvas.gl
        # Must activate target layer for add_plot / styling to land in the intended layer context
        target_gl.activate()
        p = target_gl.add_plot(canvas.wks, yc, xc, type="l")
        np_count = len(target_gl.plot_list())
        p.color = col
        target_gl.obj.SetNumProp(f"plot{np_count}.line.width", float(spec.extra.get("data_lw", 1.15)))
        if on_right:
            target_gl.obj.SetNumProp(f"plot{np_count}.line.style", 2)
            y2_vals.append(yk)
        else:
            y1_vals.append(yk)

    # Layer 1 limits & frame geometry (explicit % values so layer 2 matches exactly)
    xmin = float(np.min(x)); xmax = float(np.max(x))
    pad_x = 0.03 * max(xmax - xmin, 1e-9)
    x_from, x_to = xmin - pad_x, xmax + pad_x
    y1_lo, y1_hi = float(min(v.min() for v in y1_vals)), float(max(v.max() for v in y1_vals))
    y1_from, y1_to = y1_lo - 0.05 * (y1_hi - y1_lo), y1_hi + 0.10 * (y1_hi - y1_lo)
    canvas.gl.activate()
    canvas.set_clean_limits(x_from, x_to, y1_from, y1_to)
    canvas.finish_axes(xlabel, ylabel_l, panel_label=spec.panel_label)
    # Recolor left axis title text to curve 0 color (find last y-label by text)
    # Place explicit colored left & right axis titles ourselves; hide black duplicate created in finish_axes
    # (Instead of finish_axes' y title, we already added one; recolor via the label object we just added.)

    if right_layer is not None:
        l2 = right_layer.obj
        try:
            l2.SetNumProp("unit", 1)
            l2.SetNumProp("left", canvas.left_pct)
            l2.SetNumProp("top", canvas.top_pct)
            l2.SetNumProp("width", canvas.width_pct)
            l2.SetNumProp("height", canvas.height_pct)
            l2.SetNumProp("color", 0)  # transparent layer background
            l2.SetNumProp("sauto", 0)
            l2.SetNumProp("fixed", 1)  # do NOT scale font/element sizes with layer frame resize
            for nm_lbl in ("xb", "yl", "xt", "yr", "xr", "yt", "legend"):
                lb_l2 = right_layer.label(nm_lbl)
                if lb_l2 is not None:
                    try:
                        lb_l2.obj.Destroy()
                    except Exception:
                        pass
            # Show right axis with inward ticks, hide bottom/top duplicate lines & left labels
            l2.SetNumProp("tickstyle", 2)
            l2.SetNumProp("x.showAxes", 0)  # hide right layer's own X axis so bottom axis/ticks aren't drawn twice or outward
            l2.SetNumProp("x.opposite", 0)
            l2.SetNumProp("x.ticks", 0)
            l2.SetNumProp("y.showAxes", 2)  # right axis only on right layer
            l2.SetNumProp("y.opposite", 1)
            l2.SetNumProp("y.ticks", 5)
            l2.SetNumProp("y.minorTicks", 4)
            l2.SetNumProp("y.thickness", 0.8)
            l2.SetNumProp("y.mtickthickness", 0.5)
            l2.SetNumProp("y.ticklength", 2.5)
            l2.SetNumProp("y.mticklength", 1.2)
            l2.SetNumProp("y.label.font", canvas.arial_id)
            l2.SetNumProp("y2.label.font", canvas.arial_id)
            l2.SetNumProp("y.label.pt", canvas.font_pt)
            l2.SetNumProp("y2.label.pt", canvas.font_pt)
            l2.SetNumProp("x.label.pt", canvas.font_pt)
            y2_lo, y2_hi = float(min(v.min() for v in y2_vals)), float(max(v.max() for v in y2_vals))
            y2_from, y2_to = y2_lo - 0.05 * (y2_hi - y2_lo), y2_hi + 0.12 * (y2_hi - y2_lo)
            l2.SetNumProp("x.from", x_from)
            l2.SetNumProp("x.to", x_to)
            l2.SetNumProp("y.from", y2_from)
            l2.SetNumProp("y.to", y2_to)
            # Color-match right tick labels to DTG curve color
            r, g, b = _hex_to_rgb_tuple(colors[1 % len(colors)])
            col_val = int(canvas.op.lt_float(f"color({r},{g},{b})"))
            l2.SetNumProp("y.label.color", col_val)
        except Exception as e:
            canvas.failed_lt.append(f"layer2 property styling: {e}")

    canvas.lt("doc -u;")
    # Right axis title in color placed outside right frame (u = lw_mm + offset in mm)
    # Remove the black duplicate y1 title added in finish_axes by adding clean colored y2 and leaving y1 colored via recolor
    # y1 title was added at index -3 in label_refs (finish_axes adds xtitle, ytitle last)
    try:
        y1_title_obj = canvas.label_refs[-1]
        r0, g0, b0 = _hex_to_rgb_tuple(colors[0])
        y1_title_obj.SetNumProp("color", int(canvas.op.lt_float(f"color({r0},{g0},{b0})")))
    except Exception:
        pass
    canvas.add_text(ylabel_r, canvas.lw_mm + 10.5, canvas.lh_mm / 2.0, size_pt=canvas.font_pt + 0.5, rotate=90, color=colors[1 % len(colors)])
    return {"kind": spec.kind, "dual_y": True}


def _str_to_float(v, default=0.0):
    try:
        return float(v)
    except Exception:
        return default


def x_all_arr(ds: Dataset, xi: int) -> np.ndarray:
    return np.asarray(ds.series[xi], dtype=float)


def x_all_valid(ds: Dataset, xi: int, yi: int) -> tuple[np.ndarray, np.ndarray]:
    x = np.asarray(ds.series[xi], dtype=float)
    y = np.asarray(ds.series[yi], dtype=float)
    n = min(len(x), len(y))
    x, y = x[:n], y[:n]
    m = np.isfinite(x) & np.isfinite(y)
    return x[m], y[m]


def canvas_x_y_first(all_x, all_y):
    return all_x[0], all_y[0], None, None


def render(ds: Dataset, spec: FigureSpec, out_dir: str, stem: str | None = None) -> dict[str, Any]:
    """Render one figure in an ALREADY-CONNECTED Origin session (called inside worker)."""
    import originpro as op
    op.set_show(False)
    stem = stem or os.path.splitext(os.path.basename(ds.path))[0]
    canvas = _OriginCanvas(op, spec, stem)
    fit_quality: dict[str, Any] = {}
    try:
        fit_quality = _plot_dataset_native(canvas, ds, spec) or {}
        paths = canvas.export_all(out_dir)
        paths["fit_quality"] = fit_quality
        if canvas.failed_lt:
            paths["origin_lt_warnings"] = list(canvas.failed_lt[:12])
        return paths
    finally:
        canvas.cleanup_pages()
        # Ensure isolated worker has zero leftover graph pages between jobs (keeps each .opju clean & single-figure)
        try:
            for g in list(op.graph_list()):
                g.obj.Destroy()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Isolated subprocess runner (prevents hangs, COM segfaults and orphan Origin leaks)
# ---------------------------------------------------------------------------

def _make_json_safe(obj):
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, (np.floating, np.integer)):
        return obj.item()
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k == "ds2" and isinstance(v, Dataset):
                out["_ds2_json"] = v.to_jsonable()
            else:
                out[k] = _make_json_safe(v)
        return out
    if isinstance(obj, (list, tuple)):
        return [_make_json_safe(x) for x in obj]
    if isinstance(obj, Dataset):
        return obj.to_jsonable()
    return obj


def render_batch_isolated(jobs: list[dict], timeout_s: float = 180.0) -> list[dict]:
    """Render multiple figures in ONE isolated Origin worker session.

    jobs: list of {"ds": Dataset, "spec": FigureSpec, "out_dir": str, "stem": str}
    Returns list of dicts: {"index", "ok", "paths", "qc", "error"}.
    On timeout request termination of the worker tree only.
    """
    job_dir = tempfile.mkdtemp(prefix="origin_job_")
    in_path = os.path.join(job_dir, "jobs.json")
    out_path = os.path.join(job_dir, "results.json")

    payload = []
    for i, j in enumerate(jobs):
        spec_d = _make_json_safe(j["spec"].to_dict())
        # Strip bulky raw arrays not needed for rendering in worker (plot arrays already in curves)
        curves = spec_d.get("extra", {}).get("curves")
        if curves:
            for c in curves:
                c.pop("x_raw", None)
                c.pop("y_raw", None)
        payload.append({
            "index": i,
            "ds": j["ds"].to_jsonable(),
            "spec": spec_d,
            "out_dir": os.path.abspath(j["out_dir"]),
            "stem": j["stem"] or os.path.splitext(os.path.basename(j["ds"].path))[0],
        })
    with open(in_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)

    cmd = [sys.executable, os.path.abspath(__file__), "--worker", in_path, out_path]
    results_list = []
    proc = None
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        try:
            out_s, err_s = proc.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            # Kill worker process tree first
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=20)
            n = len(jobs)
            return [{"index": i, "ok": False, "timeout": True,
                     "error": f"Origin 隔离工作进程超时（>{timeout_s:.0f}s），已请求终止工作进程树，请检查独立 COM 会话。"}
                    for i in range(n)]

        if os.path.isfile(out_path):
            with open(out_path, encoding="utf-8") as f:
                results_list = json.load(f)
            return results_list
        # Worker crashed without writing result (e.g. native C++ COM crash -> non-zero exit code)
        msg = (err_s or out_s or "").strip()[-600:]
        return [{"index": i, "ok": False,
                 "error": f"Origin 工作进程异常退出 (code={proc.returncode})，未影响主进程。详情: {msg}"}
                for i in range(len(jobs))]
    finally:
        # Clean only the exact temp files we created (no recursive deletion of user dirs)
        for p in (in_path, out_path):
            try:
                if os.path.isfile(p):
                    os.remove(p)
            except Exception:
                pass
        try:
            os.rmdir(job_dir)
        except Exception:
            pass


def _worker_main(in_path: str, out_path: str) -> None:
    with open(in_path, encoding="utf-8") as f:
        payload = json.load(f)
    results = []
    op = None
    try:
        import originpro as op  # noqa: F811
        ver = op.org_ver()
        if not ver:
            raise RuntimeError("Origin COM 返回空版本号（Origin 未正常启动）")
        op.set_show(False)
        from qc import check as qc_check

        for job in payload:
            rec = {"index": job["index"], "ok": False, "out_dir": job["out_dir"], "stem": job["stem"]}
            try:
                ds = Dataset.from_jsonable(job["ds"])
                spec = FigureSpec.from_dict(job["spec"])
                if spec.extra.get("_ds2_json"):
                    spec.extra["ds2"] = Dataset.from_jsonable(spec.extra.pop("_ds2_json"))
                paths = render(ds, spec, job["out_dir"], job["stem"])
                q = qc_check(paths, spec)
                rec.update({"ok": True, "paths": paths, "qc": q, "fit_quality": paths.get("fit_quality"),
                            "lt_warnings": paths.get("origin_lt_warnings", [])})
            except BaseException as e:
                rec["error"] = f"{type(e).__name__}: {e}\n{traceback.format_exc(limit=4)}"
            results.append(rec)
            # Incremental save so partial successes survive even if a later job hard-crashes
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump(results, f, ensure_ascii=False)
    except BaseException as e:
        for job in payload[len(results):]:
            results.append({"index": job["index"], "ok": False, "error": f"Origin 会话启动失败: {type(e).__name__}: {e}"})
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False)
    finally:
        if op is not None:
            try:
                op.exit()
            except Exception:
                pass
        time.sleep(1.5)


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "--worker":
        _worker_main(sys.argv[2], sys.argv[3])

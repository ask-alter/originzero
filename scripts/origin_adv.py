"""Verified native Origin advanced figure renderers (run inside isolated Origin worker).

Verified Origin 2024 / originpro mechanics (measured with real PDF vector & PNG checks):
- Set page size (page.unit=3 mm, page.width/height in DOTS at page.resx) BEFORE laying out layers.
- Text/legend GraphObjects report type == 0 (internal metadata objects type >= 3). Delete template
  text labels AFTER setting limits and AFTER rescale, then add custom COM text objects. Never run
  `doc -u` after deleting labels or setting legend.background=0 (it recreates template defaults).
- Legend border/overline box removed via legend.background=0 (LabTalk + COM).
- Right Y layer on a 2-layer dual-Y graph: layer2.color=0 (transparent; color 1 is black!),
  x.showAxes=0, x.opposite=0, x.ticks=0, x.showlabel=0; y.showAxes=2 AND y.opposite=1; tick labels
  via y.label.pt / y2.label.pt; colored ticks via y.label.color and y2.label.color.
- Error bars: write sparse SD column with axis='E' designation (SetColDesignations via from_list)
  and plot with `plotxy iy:=(x,y,err_col) plot:=200 ogl:=[gname]layer! legend:=0` into pre-created
  layer, then set explicit xlim/ylim WITHOUT rescale afterwards. Without axis='E' Origin treats
  the error column as a regular Y series and corrupts axis limits; `add_plot(colyerr=...)` has a
  trailing-comma bug. Sparse NaN entries space caps cleanly (no black wall).
- Log X axis label positions in mm must convert mm->data in log space (linear x data interpolation
  on a log axis produces negative data coordinates that place text off-page).
- Log X tick labels use scientific `10^n` notation (`layer.x.label.numdisp=2`) so 6-digit Hz labels
  do not collide on a narrow single-column frame.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from detect import Dataset, resolve_col_index
from spec import PALETTE, FigureSpec
import models

_OP = None


def _op():
    global _OP
    if _OP is None:
        import originpro as _originpro
        _OP = _originpro
    return _OP


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------

def find_obj(lay, name: str):
    t = str(name).lower()
    for ob in lay.obj.GraphObjects:
        try:
            if str(ob.Name).lower() == t:
                return ob
        except Exception:
            pass
    return None


def del_lbl(lay, name: str) -> bool:
    ob = find_obj(lay, name)
    if ob is not None:
        try:
            ob.Destroy()
            return True
        except Exception:
            pass
    return False


def del_all_text(lay, keep=()):
    keep_l = {str(k).lower() for k in keep}
    obs = []
    for ob in list(lay.obj.GraphObjects):
        try:
            if int(ob.GetNumProp("type")) in (0, 2) and str(ob.Name).lower() not in keep_l:
                obs.append(ob)
        except Exception:
            pass
    for ob in obs:
        try:
            ob.Destroy()
        except Exception:
            pass


def lt_graph(op, gp, cmd: str) -> bool:
    op.lt_exec(f"win -a {gp.obj.Name};")
    return bool(op.lt_exec(cmd))


def set_mm_page(op, gp, w_mm: float, h_mm: float) -> None:
    resx = float(op.lt_float("page.resx") or 600.0)
    op.lt_exec(f"win -a {gp.obj.Name};")
    op.lt_exec("page.nodark=1; page.unit=3;")
    op.lt_exec(f"page.width={w_mm / 25.4 * resx:.3f}; page.height={h_mm / 25.4 * resx:.3f};")


def geom_mm(lay, left_mm: float, top_mm: float, w_mm: float, h_mm: float, pw: float, ph: float) -> None:
    o = lay.obj
    o.SetNumProp("sauto", 0)
    o.SetNumProp("fixed", 1)
    o.SetNumProp("unit", 1)
    o.SetNumProp("left", float(left_mm / pw * 100.0))
    o.SetNumProp("top", float(top_mm / ph * 100.0))
    o.SetNumProp("width", float(w_mm / pw * 100.0))
    o.SetNumProp("height", float(h_mm / ph * 100.0))


def style_2d_layer(gp, n: int, pt: float = 7.0, y_left: bool = True, y_right: bool = False,
                   show_x: bool = True, box: bool = True, x_ticks: int = 5,
                   x_showlabel: int = 1, y_showlabel: int = 1, minor: int = 4) -> None:
    ys = 1 if y_left else (2 if y_right else 0)
    xsh = 1 if show_x else 0
    xop = 1 if box else 0
    yop = 1 if (y_left or y_right) else 0
    stmts = [
        f"layer{n}.sauto=0", f"layer{n}.fixed=1", f"layer{n}.tickstyle=2",
        f"layer{n}.x.showAxes={xsh}", f"layer{n}.x.opposite={xop}",
        f"layer{n}.x.ticks={x_ticks}", f"layer{n}.x.minorTicks={minor if x_ticks else 0}",
        f"layer{n}.x.thickness=0.8", f"layer{n}.x.mtickthickness=0.5",
        f"layer{n}.x.ticklength=2.5", f"layer{n}.x.mticklength=1.2",
        f"layer{n}.y.showAxes={ys}", f"layer{n}.y.opposite={yop}",
        f"layer{n}.y.ticks=5", f"layer{n}.y.minorTicks={minor}",
        f"layer{n}.y.thickness=0.8", f"layer{n}.y.mtickthickness=0.5",
        f"layer{n}.y.ticklength=2.5", f"layer{n}.y.mticklength=1.2",
        f"layer{n}.x.label.font=font(arial)", f"layer{n}.y.label.font=font(arial)",
        f"layer{n}.x.label.pt={pt:g}", f"layer{n}.y.label.pt={pt:g}",
        f"layer{n}.x2.label.font=font(arial)", f"layer{n}.y2.label.font=font(arial)",
        f"layer{n}.x2.label.pt={pt:g}", f"layer{n}.y2.label.pt={pt:g}",
        f"layer{n}.x2.ticks={5 if (box and show_x) else 0}",
        f"layer{n}.x.showlabel={x_showlabel}", f"layer{n}.y.showlabel={y_showlabel}",
    ]
    op = _op()
    op.lt_exec(f"win -a {gp.obj.Name};")
    for s in stmts:
        op.lt_exec(s + ";")


def add_col_designated(canvas, arr, lname: str, axis: str = "") -> int:
    """Write a worksheet column on canvas with explicit plotting designation (axis in X/Y/E...)."""
    idx = canvas.col_cursor
    vals = [float(v) if np.isfinite(float(v)) else float("nan") for v in arr]
    if axis:
        canvas.wks.from_list(idx, vals, lname=str(lname), axis=axis)
    else:
        canvas.wks.from_list(idx, vals, lname=str(lname))
    canvas.col_cursor += 1
    return idx


def add_text_data(lay, txt: str, x: float, y: float, arial_id: int, pt: float = 7.5, bold: bool = False,
                  rot: int = 0, color_hex: str | None = None):
    o = lay.obj
    to = o.GraphObjects.Add(2)
    to.SetNumProp("font", int(arial_id))
    to.SetNumProp("fsize", float(pt))
    to.SetNumProp("bold", 1 if bold else 0)
    to.SetNumProp("rotate", int(rot))
    to.SetNumProp("background", 0)
    if color_hex and color_hex != "#000000":
        r, g, b = int(color_hex[1:3], 16), int(color_hex[3:5], 16), int(color_hex[5:7], 16)
        to.SetNumProp("color", int(_op().lt_float(f"color({r},{g},{b})")))
    from engine_origin import to_origin_text
    to.Text = to_origin_text(str(txt))
    to.SetNumProp("x", float(x))
    to.SetNumProp("y", float(y))
    return to


def mm_to_data(lay, u_mm_from_left: float, v_mm_from_bottom: float, fw_mm: float, fh_mm: float) -> tuple[float, float]:
    o = lay.obj
    xf, xt = float(o.GetNumProp("x.from")), float(o.GetNumProp("x.to"))
    yf, yt = float(o.GetNumProp("y.from")), float(o.GetNumProp("y.to"))
    fx = u_mm_from_left / fw_mm
    fy = v_mm_from_bottom / fh_mm
    if int(o.GetNumProp("x.type")) == 2 and xf > 0 and xt > 0:
        xv = math.exp(math.log(xf) + fx * (math.log(xt) - math.log(xf)))
    else:
        xv = xf + fx * (xt - xf)
    if int(o.GetNumProp("y.type")) == 2 and yf > 0 and yt > 0:
        yv = math.exp(math.log(yf) + fy * (math.log(yt) - math.log(yf)))
    else:
        yv = yf + fy * (yt - yf)
    return xv, yv


def add_titles_mm(lay, xlabel: str, ylabel: str, fw_mm: float, fh_mm: float, arial_id: int, pt: float = 7.5,
                  ycolor: str | None = None, y_off_mm: float = 13.0, x_off_mm: float = 8.5):
    if xlabel:
        x, y = mm_to_data(lay, fw_mm / 2.0, -x_off_mm, fw_mm, fh_mm)
        add_text_data(lay, xlabel, x, y, arial_id, pt=pt)
    if ylabel:
        x, y = mm_to_data(lay, -y_off_mm, fh_mm / 2.0, fw_mm, fh_mm)
        add_text_data(lay, ylabel, x, y, arial_id, pt=pt, rot=90, color_hex=ycolor)


def add_panel_tag(lay, tag: str, fw_mm: float, fh_mm: float, arial_id: int, size_pt: float = 8.5, case: str = "lower"):
    s = tag.upper() if str(case).lower() == "upper" else str(tag).lower()
    x, y = mm_to_data(lay, -4.0, fh_mm + 3.6, fw_mm, fh_mm)
    add_text_data(lay, s, x, y, arial_id, pt=size_pt, bold=True)


def _series_cols(n: int, spec: FigureSpec) -> list[str]:
    cols = list(spec.colors or PALETTE["series"]["muted_nature"])
    if not cols:
        cols = ["#0072B2", "#D55E00", "#009E73", "#CC79A7"]
    return [cols[i % len(cols)] for i in range(max(n, 1))]


def _valid_xy(ds: Dataset, xi: int, yi: int) -> tuple[np.ndarray, np.ndarray]:
    x = np.asarray(ds.series[xi], dtype=float)
    y = np.asarray(ds.series[yi], dtype=float)
    n = min(len(x), len(y))
    x, y = x[:n], y[:n]
    m = np.isfinite(x) & np.isfinite(y)
    return x[m], y[m]


def _pick_xy(ds: Dataset, spec: FigureSpec) -> tuple[int, list[int]]:
    xi = resolve_col_index(ds, spec.extra["x_col"]) if spec.extra.get("x_col") is not None else 0
    if xi is None:
        xi = 0
    if spec.extra.get("y_cols"):
        yis = [resolve_col_index(ds, k) for k in spec.extra["y_cols"]]
        yis = [y for y in yis if y is not None and y != xi]
    else:
        yis = [j for j in range(len(ds.series)) if j != xi and not models.is_error_col_name(ds.columns[j])]
        if not yis:
            yis = [j for j in range(len(ds.series)) if j != xi]
    return xi, yis


def add_native_legend(gp, lay, pt: float = 6.5, uf: float = 0.25, vf: float = 0.86):
    op = _op()
    op.lt_exec(f"win -a {gp.obj.Name};")
    lay.activate()
    op.lt_exec("legendupdate update:=reconstruct mode:=lname;")
    op.lt_exec("legend.background=0;")
    op.lt_exec(f"legend.font=font(arial); legend.fsize={pt:g};")
    leg = find_obj(lay, "legend")
    if leg is None:
        return
    leg.SetNumProp("background", 0)
    o = lay.obj
    xf, xt = float(o.GetNumProp("x.from")), float(o.GetNumProp("x.to"))
    yf, yt = float(o.GetNumProp("y.from")), float(o.GetNumProp("y.to"))
    dx, dy = abs(float(leg.GetNumProp("dx"))), abs(float(leg.GetNumProp("dy")))
    hw = dx / 2.0 if dx > 0 else abs(xt - xf) * 0.12
    hh = dy / 2.0 if dy > 0 else abs(yt - yf) * 0.06
    xlo, xhi = min(xf, xt), max(xf, xt)
    ylo, yhi = min(yf, yt), max(yf, yt)
    xc = min(max(xf + uf * (xt - xf), xlo + hw), xhi - hw) if (xhi - xlo) > 2 * hw else (xlo + xhi) / 2.0
    yc = min(max(yf + vf * (yt - yf), ylo + hh), yhi - hh) if (yhi - ylo) > 2 * hh else (ylo + yhi) / 2.0
    leg.SetNumProp("x", xc)
    leg.SetNumProp("y", yc)


# ---------------------------------------------------------------------------
# Dual Y with optional error bars (verified dualerr_plotxy recipe)
# ---------------------------------------------------------------------------

def render_dual_y_v3(canvas, ds: Dataset, xi: int, yis: list[int], spec: FigureSpec,
                     yerr_arrays: list | None = None, ylabel_r: str | None = None) -> dict[str, Any]:
    op = canvas.op
    colors = _series_cols(4, spec)
    arial = canvas.arial_id
    gp = canvas.gp
    gn = gp.obj.Name
    W_MM, H_MM = float(spec.width_mm), float(spec.height_mm)
    n = len(yis)
    xlabel = spec.xlabel or ds.columns[xi]
    ylabel_l = spec.ylabel or ds.columns[yis[0]]
    ylabel_r_f = ylabel_r or spec.y2label or ds.columns[yis[-1]]

    canvas.set_page_and_layout(xlabel, ylabel_l, legend_above=False, dual_y=True)
    left_mm = 24.0 if W_MM >= 85.0 else max(19.0, W_MM * 0.25)
    right_mm = 21.0
    top_mm, bot_mm = 8.0, 15.0
    if W_MM - left_mm - right_mm < 32.0:
        left_mm, right_mm = 20.0, 19.0
    fw_mm = W_MM - left_mm - right_mm
    fh_mm = H_MM - top_mm - bot_mm

    l1 = gp[0]
    l2 = gp.add_layer(2)
    wref = canvas.wks.lt_range(False)
    data_lw = float(spec.extra.get("data_lw", 1.15))

    for k, yi in enumerate(yis):
        xk, yk = _valid_xy(ds, xi, yi)
        on_right = (k == n - 1 and n >= 2)
        lay = l2 if on_right else l1
        lay_num = 2 if on_right else 1
        # Write explicit columns at end of worksheet with clear designations
        xc = add_col_designated(canvas, xk, f"X{k}_{yi}", axis="X")
        yc = add_col_designated(canvas, yk, f"Y{k}_{yi}", axis="Y")
        ye_arr = yerr_arrays[k] if yerr_arrays and k < len(yerr_arrays) else None
        lay.activate()
        if ye_arr is not None:
            ye = np.asarray(ye_arr, dtype=float)[:len(yk)]
            step = max(1, len(yk) // int(spec.extra.get("err_points", 22)))
            sp = [float(ye[i]) if i % step == 0 and np.isfinite(ye[i]) else float("nan") for i in range(len(yk))]
            ec = add_col_designated(canvas, sp, f"SD_{yi}", axis="E")  # axis='E' is essential!
            lt_graph(op, gp, f"plotxy iy:={wref}!({xc+1},{yc+1},{ec+1}) plot:=200 ogl:=[{gn}]{lay_num}! legend:=0;")
        else:
            lay.add_plot(canvas.wks, yc, xc, type="l")

    # Set explicit layer geometry & v2-verified axis properties via COM SetNumProp on each layer
    geom_mm(l1, left_mm, top_mm, fw_mm, fh_mm, W_MM, H_MM)
    geom_mm(l2, left_mm, top_mm, fw_mm, fh_mm, W_MM, H_MM)
    l2o, l1o = l2.obj, l1.obj
    l2o.SetNumProp("color", 0)
    l2o.SetNumProp("sauto", 0); l2o.SetNumProp("fixed", 1); l2o.SetNumProp("tickstyle", 2)
    l2o.SetNumProp("x.showAxes", 0); l2o.SetNumProp("x.opposite", 0); l2o.SetNumProp("x.ticks", 0)
    l2o.SetNumProp("y.showAxes", 2); l2o.SetNumProp("y.opposite", 1)
    l2o.SetNumProp("y.ticks", 5); l2o.SetNumProp("y.minorTicks", 4)
    l2o.SetNumProp("y.thickness", 0.8); l2o.SetNumProp("y.mtickthickness", 0.5)
    l2o.SetNumProp("y.ticklength", 2.5); l2o.SetNumProp("y.mticklength", 1.2)
    l2o.SetNumProp("y.label.font", arial); l2o.SetNumProp("y2.label.font", arial)
    l2o.SetNumProp("y.label.pt", spec.font_pt); l2o.SetNumProp("y2.label.pt", spec.font_pt)
    l2o.SetNumProp("x.label.pt", spec.font_pt); l2o.SetNumProp("x2.label.pt", spec.font_pt)
    style_2d_layer(gp, 1, pt=spec.font_pt, y_left=True, y_right=False, show_x=True, box=True)

    # Color curves & error bars per layer; set line widths
    for k, lay in ((0, l1), (1, l2)):
        col_h = colors[k % len(colors)]
        pls = lay.plot_list()
        for idx, p in enumerate(pls):
            try:
                p.color = col_h
            except Exception:
                pass
        if pls:
            lt_graph(op, gp, f"range rmain=[{gn}]{k+1}!1; set rmain -wp {data_lw:g};")
            for eidx in range(2, len(pls) + 1):
                lt_graph(op, gp, f"range rerr=[{gn}]{k+1}!{eidx}; set rerr -wp 0.6;")

    # Axis limits & scale types (set BEFORE final geometry re-assert; NO rescale after this)
    all_x = [_valid_xy(ds, xi, yi)[0] for yi in yis]
    xmin = min(float(np.min(x)) for x in all_x); xmax = max(float(np.max(x)) for x in all_x)
    pad_x = 0.03 * max(xmax - xmin, 1e-9)
    x_from, x_to = xmin - pad_x, xmax + pad_x
    y1s = [_valid_xy(ds, xi, yi)[1] for k, yi in enumerate(yis) if not (k == n - 1 and n >= 2)]
    y1lo, y1hi = min(float(np.min(v)) for v in y1s), max(float(np.max(v)) for v in y1s)
    y1sp = (y1hi - y1lo) or max(abs(y1hi), 1.0)
    y2v = _valid_xy(ds, xi, yis[-1])[1]
    y2lo, y2hi = float(np.min(y2v)), float(np.max(y2v))
    y2sp = (y2hi - y2lo) or max(abs(y2hi), 1.0)
    y1_from, y1_to = y1lo - 0.08 * y1sp, y1hi + 0.12 * y1sp
    y2_from, y2_to = y2lo - 0.10 * y2sp, y2hi + 0.12 * y2sp
    if spec.extra.get("xlim"):
        x_from, x_to = spec.extra["xlim"]
    if spec.extra.get("ylim"):
        y1_from, y1_to = spec.extra["ylim"]
    if spec.extra.get("ylim2"):
        y2_from, y2_to = spec.extra["ylim2"]
    if spec.kind == "CYCLING" and 80 < y2_from and y2_to < 102:
        y2_from = max(85.0, y2_from - 0.2)
        y2_to = min(100.5, y2_to + 0.15)

    if spec.log_x:
        # Verified bode_ld clean recipe: LabTalk sets log type AFTER geometry/plots, inc=1 decade, default tick label format
        # (Do NOT override x.label.numdisp and do NOT call set_xlim after x.type=2 — both distort log labels.)
        x_pt = max(float(spec.font_pt) - 0.5, float(spec.extra.get("font_min_pt", 5.0)) + 0.5)
        ltl(op, gp, f"layer1.x.type=2; layer1.x.sauto=0; layer1.x.from={x_from:g}; layer1.x.to={x_to:g}; layer1.x.inc=1; layer1.x.minorticks=4; layer1.x.label.pt={x_pt:g};")
        ltl(op, gp, f"layer2.x.type=2; layer2.x.sauto=0; layer2.x.from={x_from:g}; layer2.x.to={x_to:g}; layer2.x.inc=1; layer2.x.minorticks=4;")
        ltl(op, gp, f"layer1.y.from={y1_from:g}; layer1.y.to={y1_to:g}; layer2.y.from={y2_from:g}; layer2.y.to={y2_to:g};")
    else:
        l1.set_xlim(x_from, x_to); l2.set_xlim(x_from, x_to)
        l1.set_ylim(y1_from, y1_to); l2.set_ylim(y2_from, y2_to)
        if spec.log_y:
            l1.axis("y").scale = "log10"
    l1.obj.SetNumProp("sauto", 0); l2.obj.SetNumProp("sauto", 0)
    l1.obj.SetNumProp("fixed", 1); l2.obj.SetNumProp("fixed", 1)
    geom_mm(l1, left_mm, top_mm, fw_mm, fh_mm, W_MM, H_MM)
    geom_mm(l2, left_mm, top_mm, fw_mm, fh_mm, W_MM, H_MM)
    ltl(op, gp, "layer2.color=0; layer2.y.showAxes=2; layer2.y.opposite=1; layer2.x.showAxes=0; layer2.x.showlabel=0; layer2.x.ticks=0;")
    l1o.SetNumProp("x.opposite", 1)
    l1o.SetNumProp("y.opposite", 1)
    l2o.SetNumProp("y.opposite", 1)

    col0_int = int(op.lt_float(f"color({int(colors[0][1:3],16)},{int(colors[0][3:5],16)},{int(colors[0][5:7],16)})"))
    col1_int = int(op.lt_float(f"color({int(colors[1][1:3],16)},{int(colors[1][3:5],16)},{int(colors[1][5:7],16)})"))
    l1o.SetNumProp("y.label.color", col0_int)
    l2o.SetNumProp("y.label.color", col1_int)
    l2o.SetNumProp("y2.label.color", col1_int)

    # Delete template labels/legends AFTER limits & geometry, then add clean custom titles
    del_all_text(l1)
    del_all_text(l2)
    title_pt = float(spec.font_pt) + (0.5 if spec.journal != "Nature" else 0.0)
    add_titles_mm(l1, xlabel, ylabel_l, fw_mm, fh_mm, arial, pt=title_pt, ycolor=colors[0], y_off_mm=13.0, x_off_mm=8.5)
    xr, yr_ = mm_to_data(l1, fw_mm + 13.5, fh_mm / 2.0, fw_mm, fh_mm)
    add_text_data(l1, ylabel_r_f, xr, yr_, arial, pt=title_pt, rot=90, color_hex=colors[1 % len(colors)])

    if spec.legend is True:
        add_native_legend(gp, l1, pt=max(float(spec.extra.get("font_min_pt", 5.0)), spec.font_pt - 0.5), uf=0.24, vf=0.86)
    lt_graph(op, gp, "page.nodark=1;")
    return {"kind": spec.kind, "dual_y": True, "l1_plots": len(l1.plot_list()), "l2_plots": len(l2.plot_list())}


def ltl(op, gp, cmd: str):
    op.lt_exec(f"win -a {gp.obj.Name};")
    op.lt_exec(cmd)


def render_cycling_native(canvas, ds: Dataset, xi: int, yis: list[int], spec: FigureSpec) -> dict[str, Any]:
    has_eff = any(models.is_efficiency_col_name(ds.columns[yi]) for yi in yis)
    use_dual = (bool(spec.extra.get("dual_y")) or (spec.extra.get("cycling_auto_dual", True) and has_eff and len(yis) >= 2)) and len(yis) >= 2
    yerr_map = models.find_error_cols(ds, xi, yis, spec.extra.get("yerr_cols")) if spec.errorbar else {}
    if use_dual:
        eff_ys = [yi for yi in yis if models.is_efficiency_col_name(ds.columns[yi])]
        right_yi = eff_ys[-1] if eff_ys else yis[-1]
        left_cands = [yi for yi in yis if yi != right_yi and not models.is_efficiency_col_name(ds.columns[yi])]
        left_yi = left_cands[0] if left_cands else [yi for yi in yis if yi != right_yi][0]
        sel_yis = [left_yi, right_yi]
        yerr_arrays = []
        for yi in sel_yis:
            ei = yerr_map.get(yi)
            yerr_arrays.append(np.asarray(ds.series[ei], dtype=float) if ei is not None and ei < len(ds.series) else None)
        return render_dual_y_v3(canvas, ds, xi, sel_yis, spec, yerr_arrays=yerr_arrays)

    # Single-Y cycling with optional error bars via plotxy on layer 1
    op = canvas.op
    l1 = canvas.gp[0]
    W_MM, H_MM = float(spec.width_mm), float(spec.height_mm)
    left_mm, right_mm, top_mm, bot_mm = 24.0, 10.0, 8.0, 16.0
    fw_mm, fh_mm = W_MM - left_mm - right_mm, H_MM - top_mm - bot_mm
    colors = _series_cols(len(yis), spec)
    wref = canvas.wks.lt_range(False)
    canvas.set_page_and_layout(spec.xlabel or ds.columns[xi], spec.ylabel or ds.columns[yis[0]], dual_y=False)
    for k, yi in enumerate(yis):
        xk, yk = _valid_xy(ds, xi, yi)
        xc = add_col_designated(canvas, xk, f"X_{k}", axis="X")
        yc = add_col_designated(canvas, yk, f"Y_{k}", axis="Y")
        ei = yerr_map.get(yi)
        if ei is not None and ei < len(ds.series):
            ye = np.asarray(ds.series[ei], dtype=float)[:len(yk)]
            step = max(1, len(yk) // 22)
            sp = [float(ye[i]) if i % step == 0 and np.isfinite(ye[i]) else float("nan") for i in range(len(yk))]
            ec = add_col_designated(canvas, sp, f"SD_{k}", axis="E")
            lt_graph(op, canvas.gp, f"plotxy iy:={wref}!({xc+1},{yc+1},{ec+1}) plot:=200 ogl:=[{canvas.gname}]1! legend:=0;")
        else:
            l1.add_plot(canvas.wks, yc, xc, type="l")
    style_2d_layer(canvas.gp, 1, pt=spec.font_pt)
    for p in l1.plot_list():
        p.color = colors[0]
    l1.obj.SetNumProp("sauto", 0)
    geom_mm(l1, left_mm, top_mm, fw_mm, fh_mm, W_MM, H_MM)
    # limits from data
    all_x = np.concatenate([_valid_xy(ds, xi, yi)[0] for yi in yis])
    all_y = np.concatenate([_valid_xy(ds, xi, yi)[1] for yi in yis])
    xsp = (float(np.max(all_x)) - float(np.min(all_x))) or 1.0
    ysp = (float(np.max(all_y)) - float(np.min(all_y))) or 1.0
    l1.set_xlim(float(np.min(all_x)) - 0.03 * xsp, float(np.max(all_x)) + 0.03 * xsp)
    l1.set_ylim(float(np.min(all_y)) - 0.1 * ysp, float(np.max(all_y)) + 0.12 * ysp)
    del_all_text(l1)
    add_titles_mm(l1, spec.xlabel or ds.columns[xi], spec.ylabel or ds.columns[yis[0]], fw_mm, fh_mm, canvas.arial_id, pt=spec.font_pt + 0.5, y_off_mm=13.0)
    return {"kind": "CYCLING", "dual_y": False}


def render_bode_native(canvas, ds: Dataset, xi: int, yis: list[int], spec: FigureSpec) -> dict[str, Any]:
    import re
    phase_ys = [yi for yi in yis if re.search(r"phase|相位", ds.columns[yi], re.I)]
    right_yi = phase_ys[0] if phase_ys else yis[-1]
    left_yi = next((yi for yi in yis if yi != right_yi), yis[0])
    spec.log_x = True
    return render_dual_y_v3(canvas, ds, xi, [left_yi, right_yi], spec, ylabel_r=(spec.y2label or ds.columns[right_yi]))


# ---------------------------------------------------------------------------
# Inset (native inset layer with white bg, small fonts, zoom indicator rectangle)
# ---------------------------------------------------------------------------

def render_inset_native(canvas, ds: Dataset, spec: FigureSpec) -> dict[str, Any]:
    op = canvas.op
    arial = canvas.arial_id
    colors = _series_cols(4, spec)
    xi, yis = _pick_xy(ds, spec)
    if not yis and not spec.extra.get("curves"):
        raise ValueError("INSET requires at least one Y column")

    pairs = []
    if spec.extra.get("curves"):
        for c in spec.extra["curves"]:
            pairs.append((np.asarray(c["x"], dtype=float) * (100.0 if spec.extra.get("x_scale_percent") else 1.0),
                          np.asarray(c["y"], dtype=float)))
    else:
        pairs = [_valid_xy(ds, xi, yi) for yi in yis[:4]]

    gp = canvas.gp
    l1 = gp[0]
    W_MM, H_MM = float(spec.width_mm), float(spec.height_mm)
    left_mm, top_mm = 24.0, 8.0
    right_mm, bot_mm = 12.0, 16.0
    fw_mm, fh_mm = W_MM - left_mm - right_mm, H_MM - top_mm - bot_mm

    set_mm_page(op, gp, W_MM, H_MM)
    for k, (xv, yv) in enumerate(pairs):
        xc = add_col_designated(canvas, xv, f"IX_{k}", axis="X")
        yc = add_col_designated(canvas, yv, f"IY_{k}", axis="Y")
        p = l1.add_plot(canvas.wks, yc, xc, type="l")
        p.color = colors[k % len(colors)]
        l1.obj.SetNumProp(f"plot{k+1}.line.width", float(spec.extra.get("data_lw", 1.1)))

    style_2d_layer(gp, 1, pt=spec.font_pt)
    l1.rescale()
    all_x = np.concatenate([p[0] for p in pairs]); all_y = np.concatenate([p[1] for p in pairs])
    xmin, xmax = float(np.min(all_x)), float(np.max(all_x))
    ymin, ymax = float(np.min(all_y)), float(np.max(all_y))
    xpad = 0.04 * (xmax - xmin or 1.0)
    ypad = 0.12 * (ymax - ymin or 1.0)
    xf, xt = xmin - xpad, xmax + xpad
    yf, yt = min(0.0 if ymin >= 0 else ymin, ymin - ypad * 0.3), ymax + ypad
    if spec.extra.get("xlim"):
        xf, xt = spec.extra["xlim"]
    if spec.extra.get("ylim"):
        yf, yt = spec.extra["ylim"]
    l1.set_xlim(xf, xt); l1.set_ylim(yf, yt)
    l1.obj.SetNumProp("sauto", 0)
    geom_mm(l1, left_mm, top_mm, fw_mm, fh_mm, W_MM, H_MM)
    del_all_text(l1)
    add_titles_mm(l1, spec.xlabel or (ds.columns[xi] if not spec.extra.get("curves") else "X"),
                  spec.ylabel or (ds.columns[yis[0]] if yis else "Y"), fw_mm, fh_mm, arial, pt=spec.font_pt + 0.5, y_off_mm=13.0)

    l1.activate()
    lt_graph(op, gp, "layadd type:=inset;")
    nlayers = int(gp.obj.Layers.GetCount())
    l2 = gp[nlayers - 1]
    ln2 = nlayers
    l2.activate()
    op.lt_exec("layer.link=0;")
    op.lt_exec("layer.color=color(255,255,255);")

    xr = spec.extra.get("inset_xrange")
    if xr:
        lo, hi = float(xr[0]), float(xr[1])
    else:
        lo, hi = xmin + 0.15 * (xmax - xmin), xmin + 0.45 * (xmax - xmin)
    loc = str(spec.extra.get("inset_loc", "upper right"))
    il_w_mm = min(31.0, fw_mm * 0.44)
    il_h_mm = min(23.0, fh_mm * 0.44)
    # Keep inset frame and its small labels well inside main box (>=10 mm inside main spines)
    il_left_mm = (left_mm + fw_mm - il_w_mm - 12.0) if ("right" in loc) else (left_mm + 14.0)
    il_top_mm = (top_mm + 10.0) if "upper" in loc else (top_mm + fh_mm - il_h_mm - 14.0)
    geom_mm(l2, il_left_mm, il_top_mm, il_w_mm, il_h_mm, W_MM, H_MM)
    lt_graph(op, gp, f"layer{ln2}.sauto=0; layer{ln2}.fixed=1; layer{ln2}.color=color(255,255,255); layer{ln2}.link=0;")
    ipt = max(float(spec.extra.get("font_min_pt", 5.0)), spec.font_pt - 1.0)  # 6.0 pt default -> above font_min WARN threshold
    style_2d_layer(gp, ln2, pt=ipt, minor=1)
    lt_graph(op, gp, f"layer{ln2}.x.thickness=0.7; layer{ln2}.y.thickness=0.7; layer{ln2}.x.minorTicks=1; layer{ln2}.y.minorTicks=1;")

    vis_ys = []
    for k, (xv, yv) in enumerate(pairs):
        m = (xv >= min(lo, hi)) & (xv <= max(lo, hi))
        if m.sum() >= 2:
            vis_ys.append(yv[m])
        xc2 = add_col_designated(canvas, xv, f"IN_X{k}", axis="X")
        yc2 = add_col_designated(canvas, yv, f"IN_Y{k}", axis="Y")
        pi = l2.add_plot(canvas.wks, yc2, xc2, type="l")
        pi.color = colors[k % len(colors)]
        l2.obj.SetNumProp(f"plot{k+1}.line.width", 1.2)

    l2.rescale()
    l2.set_xlim(lo, hi)
    vylo, vyhi = None, None
    if vis_ys:
        vy = np.concatenate(vis_ys)
        vylo, vyhi = float(np.min(vy)), float(np.max(vy))
        vsp = (vyhi - vylo) or 1.0
        l2.set_ylim(vylo - 0.12 * vsp, vyhi + 0.12 * vsp)
    if spec.extra.get("inset_yrange"):
        l2.set_ylim(*spec.extra["inset_yrange"])
        vylo, vyhi = float(spec.extra["inset_yrange"][0]), float(spec.extra["inset_yrange"][1])
    l2.obj.SetNumProp("sauto", 0)
    geom_mm(l2, il_left_mm, il_top_mm, il_w_mm, il_h_mm, W_MM, H_MM)
    del_all_text(l2)

    # Zoom rectangle on main layer
    if vylo is not None and vyhi is not None:
        for (xa, ya, xb, yb) in [(lo, vylo, hi, vylo), (hi, vylo, hi, vyhi), (hi, vyhi, lo, vyhi), (lo, vyhi, lo, vylo)]:
            ln = l1.add_line(xa, ya, xb, yb)
            if ln is not None:
                canvas.line_refs.append(ln)
                try:
                    ln.color = "#555555"; ln.width = 0.7; ln.type = 2
                except Exception:
                    pass
    lt_graph(op, gp, "page.nodark=1;")
    return {"kind": "INSET", "inset_xrange": [lo, hi], "n_layers": len(gp)}


# ---------------------------------------------------------------------------
# Multi-panel & Stacked Panel via newpanel with unlinked layers (link=0)
# ---------------------------------------------------------------------------

def _build_newpanel_on_canvas(canvas, ncols: int, nrows: int):
    op = _op()
    from originpro.utils import po
    var = f"__np_{canvas.stem[:8]}$"
    po.LT_set_str(var, "")
    op.lt_exec(f'newpanel col:={ncols} row:={nrows} result:={var};')
    name = po.LT_get_str(var)
    gp = op.find_graph(name) if name else None
    if gp is None:
        gp = op.graph_list()[-1]
    old_g = canvas.gp
    canvas.gp = gp
    canvas.gname = gp.obj.Name
    canvas.gl = gp[0]
    if old_g.obj.Name != gp.obj.Name:
        try:
            old_g.obj.Destroy()
        except Exception:
            pass
    return gp


def render_multipanel_native(canvas, ds: Dataset, spec: FigureSpec) -> dict[str, Any]:
    op = _op()
    arial = canvas.arial_id
    colors = _series_cols(6, spec)
    W_MM, H_MM = float(spec.width_mm), float(spec.height_mm)

    panels_data = []
    raw_panels = spec.extra.get("panel_specs")
    if raw_panels:
        for i, p in enumerate(raw_panels):
            p_ds = p["ds"]
            if isinstance(p_ds, dict):
                p_ds = Dataset.from_jsonable(p_ds)
            p_spec = p.get("spec")
            if isinstance(p_spec, dict):
                p_spec = FigureSpec.from_dict(p_spec)
            xi_p = resolve_col_index(p_ds, spec.extra.get("x_col")) if spec.extra.get("x_col") is not None else 0
            if xi_p is None:
                xi_p = 0
            y_p = next((j for j in range(len(p_ds.series)) if j != xi_p and not models.is_error_col_name(p_ds.columns[j])), 1 if len(p_ds.series) > 1 else 0)
            xv, yv = _valid_xy(p_ds, xi_p, y_p)
            labs = p_spec.panel_label if (p_spec and p_spec.panel_label) else chr(ord("a") + i)
            panels_data.append((xv, yv, (p_spec.xlabel or p_ds.columns[xi_p]) if p_spec else p_ds.columns[xi_p],
                                (p_spec.ylabel or p_ds.columns[y_p]) if p_spec else p_ds.columns[y_p],
                                bool(p_spec.log_x) if p_spec else False, labs))
    else:
        xi, yis = _pick_xy(ds, spec)
        p_ks = spec.extra.get("panel_kinds") or []
        for i, yi in enumerate(yis):
            xv, yv = _valid_xy(ds, xi, yi)
            pk = str(p_ks[i]) if i < len(p_ks) else "LINE"
            is_lx = (pk == "BODE") or bool(spec.log_x and pk != "BODE")
            panels_data.append((xv, yv, spec.xlabel or ds.columns[xi], ds.columns[yi], is_lx, chr(ord("a") + i)))

    n = len(panels_data)
    ncols = int(spec.extra.get("ncols", 2 if n > 1 else 1))
    nrows = int(math.ceil(n / ncols))
    gp = _build_newpanel_on_canvas(canvas, ncols, nrows)
    set_mm_page(op, gp, W_MM, H_MM)
    lt_graph(op, gp, "page.nodark=1;")
    nl = int(gp.obj.Layers.GetCount())
    for k in range(1, nl + 1):
        lt_graph(op, gp, f"layer{k}.link=0;")

    margin_l = max(22.0, W_MM * 0.12)
    col_step = (W_MM - margin_l - 8.0) / max(ncols, 1)
    fw_mm = col_step - max(23.0, W_MM * 0.11) if ncols > 1 else (W_MM - margin_l - 12.0)
    fw_mm = max(28.0, fw_mm)
    top_m = 14.0
    bot_m = 15.0
    vgap_mm = 19.0
    fh_mm = max(22.0, (H_MM - top_m - bot_m - vgap_mm * (nrows - 1)) / nrows)

    for i, (xv, yv, xl, yl_s, logx, tag) in enumerate(panels_data[:nl]):
        r, c = divmod(i, ncols)
        lay = gp[i]
        left_mm = margin_l + c * col_step
        top_mm = top_m + r * (fh_mm + vgap_mm)
        lt_graph(op, gp, f"layer{i+1}.link=0;")
        geom_mm(lay, left_mm, top_mm, fw_mm, fh_mm, W_MM, H_MM)
        style_2d_layer(gp, i + 1, pt=spec.font_pt)
        xc = add_col_designated(canvas, xv, f"PX_{i+1}", axis="X")
        yc = add_col_designated(canvas, yv, f"PY_{i+1}", axis="Y")
        lay.activate()
        p = lay.add_plot(canvas.wks, yc, xc, type="l")
        p.color = colors[i % len(colors)]
        lay.obj.SetNumProp(f"plot{len(lay.plot_list())}.line.width", float(spec.extra.get("data_lw", 1.1)))
        lay.rescale()
        xlo, xhi = float(np.min(xv)), float(np.max(xv))
        ylo, yhi = float(np.min(yv)), float(np.max(yv))
        if logx:
            lt_graph(op, gp, f"layer{i+1}.x.type=2;")
        xsp = (xhi - xlo) or 1.0
        ysp = (yhi - ylo) or 1.0
        lay.set_xlim(xlo - 0.04 * xsp, xhi + 0.04 * xsp)
        lay.set_ylim(ylo - 0.08 * ysp, yhi + 0.12 * ysp)
        lt_graph(op, gp, f"layer{i+1}.sauto=0; layer{i+1}.fixed=1;")
        geom_mm(lay, left_mm, top_mm, fw_mm, fh_mm, W_MM, H_MM)
        del_all_text(lay)
        add_titles_mm(lay, str(xl), str(yl_s), fw_mm, fh_mm, arial, pt=spec.font_pt, y_off_mm=11.5, x_off_mm=8.0)
        add_panel_tag(lay, tag, fw_mm, fh_mm, arial,
                      size_pt=float(spec.extra.get("panel_label_cfg", {}).get("size_pt", 8.5)),
                      case=str(spec.extra.get("panel_label_cfg", {}).get("case", "lower")))

    lt_graph(op, gp, "page.nodark=1;")
    return {"kind": "MULTI_PANEL", "n_panels": len(panels_data), "n_layers": len(gp)}


def render_stacked_native(canvas, ds: Dataset, spec: FigureSpec) -> dict[str, Any]:
    op = _op()
    arial = canvas.arial_id
    colors = _series_cols(4, spec)
    xi, yis = _pick_xy(ds, spec)
    groups = spec.extra.get("panel_groups") or [[yi] for yi in yis[:4]]
    n = len(groups)
    gp = _build_newpanel_on_canvas(canvas, 1, n)
    W_MM, H_MM = float(spec.width_mm), float(spec.height_mm)
    set_mm_page(op, gp, W_MM, H_MM)
    lt_graph(op, gp, "page.nodark=1;")

    left_mm = 26.0
    right_mm = 12.0
    fw_mm = W_MM - left_mm - right_mm
    top_m = 11.0
    bot_m = 17.0
    vgap_mm = 11.0
    fh_mm = max(18.0, (H_MM - top_m - bot_m - vgap_mm * (n - 1)) / n)
    p_yls = spec.extra.get("panel_ylabels") or []

    for k in range(n):
        nlt = k + 1
        lt_graph(op, gp, f"layer{nlt}.link=0;")
        is_bottom = (k == n - 1)
        style_2d_layer(gp, nlt, pt=max(float(spec.extra.get("font_min_pt", 5.0)), spec.font_pt - 0.5),
                       show_x=True, box=True, x_ticks=(5 if is_bottom else 0), x_showlabel=(1 if is_bottom else 0))
        if not is_bottom:
            lt_graph(op, gp, f"layer{nlt}.x.showlabel=0; layer{nlt}.x2.showlabel=0; layer{nlt}.x.ticks=0; layer{nlt}.x.minorTicks=0; layer{nlt}.x2.ticks=0;")
        lay = gp[k]
        geom_mm(lay, left_mm, top_m + k * (fh_mm + vgap_mm), fw_mm, fh_mm, W_MM, H_MM)
        ys_k = groups[k] if isinstance(groups[k], (list, tuple)) else [groups[k]]
        ys_idx = []
        for yv in ys_k:
            idx = resolve_col_index(ds, yv) if not isinstance(yv, int) else yv
            if idx is not None and idx != xi:
                ys_idx.append(idx)
        if not ys_idx:
            ys_idx = [yis[min(k, len(yis) - 1)]]
        for j2, yi in enumerate(ys_idx):
            xv, yv = _valid_xy(ds, xi, yi)
            xc = add_col_designated(canvas, xv, f"SX_{k}_{j2}", axis="X")
            yc = add_col_designated(canvas, yv, f"SY_{k}_{j2}", axis="Y")
            lay.activate()
            p = lay.add_plot(canvas.wks, yc, xc, type="l")
            p.color = colors[j2 % len(colors)] if len(ys_idx) > 1 else colors[k % len(colors)]
        lay.rescale()
        if not is_bottom:
            lt_graph(op, gp, f"layer{nlt}.x.showlabel=0; layer{nlt}.x.ticks=0; layer{nlt}.x.minorTicks=0;")
        lt_graph(op, gp, f"layer{nlt}.sauto=0; layer{nlt}.fixed=1;")
        geom_mm(lay, left_mm, top_m + k * (fh_mm + vgap_mm), fw_mm, fh_mm, W_MM, H_MM)
        del_all_text(lay)
        yb = str(p_yls[k]) if k < len(p_yls) else (ds.columns[ys_idx[0]] if len(ys_idx) == 1 else (spec.ylabel or "Signal"))
        add_titles_mm(lay, (spec.xlabel or ds.columns[xi]) if is_bottom else "", yb, fw_mm, fh_mm, arial,
                      pt=spec.font_pt, y_off_mm=13.5, x_off_mm=10.0)
        add_panel_tag(lay, chr(ord("a") + k), fw_mm, fh_mm, arial, size_pt=8.0)

    lt_graph(op, gp, "page.nodark=1;")
    return {"kind": "STACKED_PANEL", "n_layers": len(gp)}

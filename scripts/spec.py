"""Shared specs, journal resolution, and figure-kind registry for originzero."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from typing import Any

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(SKILL_DIR, "assets")

with open(os.path.join(ASSETS_DIR, "journal_specs.json"), encoding="utf-8") as _f:
    JOURNAL_DB = json.load(_f)
with open(os.path.join(ASSETS_DIR, "palette.json"), encoding="utf-8") as _f:
    PALETTE = json.load(_f)


def resolve_journal(name: str | None) -> tuple[str, dict]:
    """Resolve a journal name or alias to (canonical_name, spec_dict)."""
    if not name:
        return JOURNAL_DB["default"], JOURNAL_DB["journals"][JOURNAL_DB["default"]]
    key = str(name).strip().lower()
    # Exact canonical match first (prevents 'Cell' matching inside a long alias before exact key)
    for canonical, spec in JOURNAL_DB["journals"].items():
        if key == canonical.lower():
            return canonical, spec
    for canonical, spec in JOURNAL_DB["journals"].items():
        if key == spec.get("family", "").lower() or key in [a.lower() for a in spec.get("aliases", [])]:
            return canonical, spec
    return "Custom", dict(JOURNAL_DB["fallback_spec"])


# Figure kind registry: kind -> defaults.
# Scientific conventions follow literature exemplars (see references/literature-playbook.md):
# - CV / GCD overlay by default (NOT vertical Y-offset stacks).
# - XRD / FTIR / Raman stack with baseline-at-zero offsets and curve-side labels.
# - Stress-strain retains raw noise & fracture drop by default (smoothing is opt-in).
FIGURE_KINDS: dict[str, dict] = {
    # spectroscopy
    "XRD_STACK": {"label": "XRD 堆叠图", "family": "spectroscopy", "reverse_x": False, "stack": True, "stack_normalize": True, "stack_y_numbers": False, "curve_labels": True, "peak_guides": True, "vertical_refs": True},
    "XPS_NARROW": {"label": "XPS 窄谱（反向轴+Shirley+全局分峰）", "family": "spectroscopy", "reverse_x": True, "peak_fit": True, "baseline": "Shirley"},
    "XPS_SURVEY": {"label": "XPS 全谱", "family": "spectroscopy", "reverse_x": True, "peak_labels": True},
    "FTIR": {"label": "FTIR 红外谱", "family": "spectroscopy", "reverse_x": True, "stack": True, "stack_normalize": True, "stack_y_numbers": False, "curve_labels": True, "peak_guides": True},
    "RAMAN": {"label": "Raman 谱", "family": "spectroscopy", "reverse_x": False, "stack": True, "stack_normalize": True, "stack_y_numbers": False, "curve_labels": True, "peak_guides": True},
    "UVVIS": {"label": "UV-Vis 吸收谱", "family": "spectroscopy", "reverse_x": False, "stack": False},
    "TAUC": {"label": "Tauc plot 带隙（吸收边线性段拟合）", "family": "spectroscopy", "reverse_x": False, "fit": "linear", "extrapolate": True},
    "PL": {"label": "PL 荧光发射谱", "family": "spectroscopy", "reverse_x": False, "stack": False},
    "TRPL": {"label": "TRPL 时间分辨荧光衰减（log Y + 双指数拟合）", "family": "spectroscopy", "log_y": True, "fit": "exp_decay"},

    # thermal / structure
    "TGA_DTG": {"label": "TGA-DTG 双 Y", "family": "thermal", "dual_y": True},
    "DSC": {"label": "DSC 差示扫描量热", "family": "thermal", "heatflow_arrow": True},
    "BET": {"label": "N2 吸脱附等温线（可选 + BJH 孔径分布双联图）", "family": "thermal", "dual_panel": False},
    "BET_BJH": {"label": "N2 吸脱附等温线 + BJH 孔径分布（双面板并排或插图）", "family": "thermal", "default_height_mm": 80, "default_width_mm": 170},
    "PSD": {"label": "粒径分布直方图 + 高斯拟合", "family": "thermal", "fit": "gaussian", "histogram": True},
    "MH": {"label": "M-H 磁滞回线", "family": "thermal", "inset_zoom": False},
    "ARRHENIUS": {"label": "Arrhenius 图", "family": "thermal", "fit": "linear"},
    "DIELECTRIC": {"label": "介电常数/损耗 vs 频率", "family": "thermal", "log_x": True, "dual_y": True},
    "PHASE": {"label": "相图/等高线", "family": "thermal", "contour": True},
    "BAND_DOS": {"label": "能带结构 + DOS 态密度双联图", "family": "thermal", "dual_panel": False, "default_height_mm": 82, "default_width_mm": 170},

    # electrochemistry
    "CV": {"label": "CV 循环伏安", "family": "electrochem", "stack": False, "direction_arrow": False},
    "GCD": {"label": "GCD 恒流充放电", "family": "electrochem", "stack": False},
    "EIS_NYQUIST": {"label": "EIS Nyquist 图（正 -Z''）", "family": "electrochem", "scatter": True, "linesymbol": True, "fit": "eis", "inset_circuit": False},
    "BODE": {"label": "Bode 图", "family": "electrochem", "log_x": True, "dual_y": True, "default_height_mm": 72},
    "CYCLING": {"label": "循环稳定性 / 倍率性能", "family": "electrochem", "dual_y": False, "errorbar": True, "default_height_mm": 72},

    # mechanics / optoelectronics
    "STRESS_STRAIN": {"label": "应力-应变曲线（保留原始断裂形态）", "family": "mechanics", "annotate_peak_marker": False},
    "IV": {"label": "I-V 曲线", "family": "mechanics"},
    "FET": {"label": "晶体管转移/输出曲线", "family": "mechanics", "dual_panel": False},
    "PHOTOCURRENT": {"label": "光电响应 i-t", "family": "mechanics"},
    "FATIGUE": {"label": "疲劳/循环曲线", "family": "mechanics"},

    # general stats / composite
    "SCATTER_FIT": {"label": "散点 + 线性拟合（+误差棒可选）", "family": "stats", "fit": "linear", "scatter": True},
    "BAR": {"label": "均值柱状图（SD 误差棒 + 重复点叠加）", "family": "stats", "errorbar": True},
    "BOX": {"label": "箱线图（+原始散点叠加）", "family": "stats"},
    "VIOLIN": {"label": "小提琴图（+原始散点叠加）", "family": "stats"},
    "DUAL_Y": {"label": "双 Y 轴图", "family": "stats", "dual_y": True, "default_height_mm": 72},
    "MULTI_Y": {"label": "多 Y 轴图（>2 根 Y 轴向外偏置）", "family": "stats", "multi_y": True, "default_height_mm": 85, "default_width_mm": 130},
    "MULTI_PANEL": {"label": "多面板组合图 (a/b/c/d，多列自动拆分或 panels 组合)", "family": "stats", "panels": True, "default_height_mm": 130, "default_width_mm": 180},
    "STACKED_PANEL": {"label": "Stacked Panel 上下叠层面板（共享 X、独立 Y）", "family": "stats", "stacked_panel": True, "default_height_mm": 120},
    "INSET": {"label": "局部放大插图（支持多曲线联动放大）", "family": "stats", "inset_zoom": True, "default_height_mm": 72},
    "CONTOUR": {"label": "等高线图（填充 + 等高线 + colorbar）", "family": "stats", "contour": True, "default_height_mm": 85},
    "HEATMAP": {"label": "热图 / colormap（像素色块 + colorbar）", "family": "stats", "heatmap": True, "default_height_mm": 85},
    "IMAGE": {"label": "Image Plot 图像/像素矩阵图", "family": "stats", "image_plot": True, "default_height_mm": 85},
    "SURFACE_3D": {"label": "3D 曲面图", "family": "stats", "surface3d": True, "default_height_mm": 95},
    "WIREFRAME_3D": {"label": "3D Wireframe 线框曲面图", "family": "stats", "wireframe3d": True, "default_height_mm": 95},
    "SCATTER_3D": {"label": "3D Scatter 三维散点图", "family": "stats", "scatter3d": True, "default_height_mm": 95},
    "BAR_3D": {"label": "3D Bar 三维柱状图（小类别矩阵或自动粗化网格）", "family": "stats", "bar3d": True, "default_height_mm": 95},
    "POLAR": {"label": "Polar 极坐标图", "family": "stats", "polar": True, "default_height_mm": 104, "default_width_mm": 106},
    "TERNARY": {"label": "Ternary 三元相图", "family": "stats", "ternary": True, "default_height_mm": 108, "default_width_mm": 112},
    "SMITH": {"label": "Smith 圆图（默认输入 Zl=R+jX，也支持 Gamma 或 Mag/Angle）", "family": "stats", "smith": True, "default_height_mm": 105},
    "NONLINEAR_FIT": {"label": "非线性/线性拟合图（gauss/lorentz/exp/logistic/poly2/poly3/linear）", "family": "stats", "fit": "gauss", "scatter": True, "default_height_mm": 68},
    "ENVELOPE": {"label": "包络图（多重复 mean±SD / SEM / min–max 带）", "family": "stats", "envelope": True, "default_height_mm": 68},
    "RANK": {"label": "Rank 秩次排序图", "family": "stats", "rank": True, "default_height_mm": 65},
    "LINE": {"label": "通用折线图", "family": "generic"},
    "SCATTER": {"label": "通用散点图", "family": "generic", "scatter": True},
}


@dataclass
class FigureSpec:
    """Normalized, engine-independent figure specification."""
    kind: str = "LINE"
    journal: str = "Nature"
    column: str = "single"          # single | 1.5 | double
    width_mm: float | None = None
    height_mm: float = 60.0
    font_pt: float = 7.0
    font_family: str = "Arial"
    dpi: int = 450                  # effective dpi for raster TIFF/PNG
    vector: bool = True
    title: str = ""                 # journal figures normally have NO in-figure title
    xlabel: str = ""
    ylabel: str = ""
    y2label: str = ""
    panel_label: str = ""
    legend: bool | None = None      # None = auto by figure type / series count
    reverse_x: bool = False
    log_x: bool = False
    log_y: bool = False
    stack: bool = False
    fit: str | None = None          # linear | exp_decay | gaussian | eis | none
    errorbar: bool = False
    baseline: str | None = None     # Shirley | Linear
    colors: list[str] = field(default_factory=lambda: list(PALETTE["series"]["muted_nature"]))
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "FigureSpec":
        known = {f.name for f in cls.__dataclass_fields__.values()} - {"extra"}
        extra = dict(d.get("extra", {}) or {})
        for k, v in d.items():
            if k not in known and k != "extra":
                extra[k] = v
        return cls(**{k: v for k, v in d.items() if k in known}, extra=extra)


def make_spec(kind: str, journal: str | None = None, column: str = "single",
              overrides: dict | None = None) -> FigureSpec:
    """Build a FigureSpec satisfying journal hard gates, then apply kind defaults and overrides."""
    jname, jspec = resolve_journal(journal)
    if kind not in FIGURE_KINDS:
        raise ValueError(f"Unknown figure kind '{kind}'. Valid: {', '.join(sorted(FIGURE_KINDS))}")
    kopts = FIGURE_KINDS[kind]
    ov = overrides or {}

    col = str(ov.get("column", column)).lower()
    width = float(ov.get("width_mm", 0) or 0)
    if width <= 0:
        if col in ("1.5", "1.5col", "one_five", "1.5栏"):
            w = jspec.get("one_five_col_mm")
            width = (w[0] if isinstance(w, list) else w) or jspec.get("single_col_mm", 89)
        elif col in ("double", "2", "2col", "full", "双栏", "通栏"):
            w = jspec.get("double_col_mm")
            width = (w[1] if isinstance(w, list) else w) or 183
        else:
            width = kopts.get("default_width_mm", jspec.get("single_col_mm", 89))

    fmin, fmax = jspec.get("font_pt", [6, 8])
    # Choose a clean readable size in the journal window (not the old oversized values)
    font = min(max(float(ov.get("font_pt", 7.0)), float(fmin)), float(fmax))

    dpi_cfg = jspec.get("dpi", {})
    # Default raster export targets the higher of recommended photo and line-art usable settings,
    # but never claims line=1200 when a color raster 600 dpi is standard. Use color/composite recommended.
    dpi = dpi_cfg.get("photo_rec", dpi_cfg.get("composite", dpi_cfg.get("halftone", dpi_cfg.get("color_min", 450))))
    if ov.get("raster_class"):
        limit = dpi_cfg.get(ov["raster_class"])
        if isinstance(limit, (int, float)):
            dpi = max(dpi, limit)
    if not isinstance(dpi, (int, float)) or dpi < 300:
        dpi = 600 if jname == "ACS" else 450

    spec = FigureSpec(
        kind=kind, journal=jname, column="double" if width > 130 else ("1.5" if width > 105 else "single"),
        width_mm=float(width), height_mm=float(ov.get("height_mm", kopts.get("default_height_mm", 60.0))),
        font_pt=float(font), font_family=jspec.get("font_family", ["Arial"])[0],
        dpi=int(ov.get("dpi", round(float(dpi)))), vector=True,
        reverse_x=bool(kopts.get("reverse_x", False)),
        log_x=bool(kopts.get("log_x", False)),
        log_y=bool(kopts.get("log_y", False)),
        stack=bool(kopts.get("stack", False)),
        fit=kopts.get("fit"),
        baseline=kopts.get("baseline"),
        errorbar=bool(kopts.get("errorbar", False)),
    )
    # Panel label config from journal official spec (e.g. Nature 8 pt bold lowercase, Science 10 pt uppercase)
    pl_cfg = jspec.get("panel_label", {"size_pt": 8, "case": "lower", "bold": True})
    spec.extra["panel_label_cfg"] = pl_cfg
    spec.extra["font_min_pt"] = float(jspec.get("font_min_pt", jspec.get("font_size_min_pt", fmin)))
    spec.extra["axis_lw"] = float(min(0.85, (jspec.get("line_weight_pt") or [0.5, 1.0])[1]))
    spec.extra["data_lw"] = float(ov.get("data_lw", jspec.get("data_line_lw", 1.1)))

    _mapped = {"label", "family", "reverse_x", "log_x", "log_y", "stack",
               "fit", "baseline", "errorbar"}
    for k, v in kopts.items():
        if k not in _mapped:
            spec.extra[k] = v
    for k, v in ov.items():
        if hasattr(spec, k) and k != "column":
            setattr(spec, k, v)
        else:
            spec.extra[k] = v
    spec.column = "double" if spec.width_mm > 130 else ("1.5" if spec.width_mm > 105 else "single")
    return spec

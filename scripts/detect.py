"""Auto-sniff data files and route to the right scientific figure kind."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from spec import FIGURE_KINDS, make_spec  # noqa: E402


@dataclass
class Dataset:
    path: str
    columns: list[str]
    series: list[np.ndarray] = field(default_factory=list)
    note: str = ""
    raw_names: list[str] = field(default_factory=list)          # original header names before numeric filtering
    col_orig_idx: list[int] = field(default_factory=list)       # for each series j, its original column index
    first_cat_labels: list[str] | None = None                    # row labels of first non-numeric column (for BAR long format)

    @property
    def nrows(self) -> int:
        return max((len(s) for s in self.series), default=0)

    def to_jsonable(self) -> dict:
        return {
            "path": self.path, "columns": self.columns,
            "series": [np.asarray(s, dtype=float).tolist() for s in self.series],
            "note": self.note, "raw_names": self.raw_names,
            "col_orig_idx": self.col_orig_idx, "first_cat_labels": self.first_cat_labels,
        }

    @classmethod
    def from_jsonable(cls, d: dict) -> "Dataset":
        return cls(path=d["path"], columns=list(d["columns"]),
                   series=[np.asarray(s, dtype=float) for s in d["series"]],
                   note=d.get("note", ""), raw_names=d.get("raw_names", []),
                   col_orig_idx=d.get("col_orig_idx", []),
                   first_cat_labels=d.get("first_cat_labels"))


def _decode_text(raw: bytes) -> tuple[str, str]:
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("gbk", errors="replace"), "gbk-replace"


def load_dataset(path: str, sheet: str | int = 0) -> Dataset:
    """Load CSV / TSV / TXT / DAT / XLSX with preamble skipping, GBK/UTF-8 fallback and quoting support."""
    import csv
    ext = os.path.splitext(path)[1].lower()
    raw_names: list[str] = []
    raw_rows: list[list[str]] = []
    first_cat_labels = None

    if ext in (".xlsx", ".xls"):
        import pandas as pd
        df = pd.read_excel(path, sheet_name=sheet)
        raw_names = [str(c).strip() for c in df.columns]
        for row in df.values.tolist():
            raw_rows.append(["" if (v is None or (isinstance(v, float) and np.isnan(v))) else str(v).strip() for v in row])
    else:
        raw = open(path, "rb").read()
        text, _enc = _decode_text(raw)
        lines = [ln.rstrip("\r\n") for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith(("#", "//"))]
        if not lines:
            raise ValueError(f"Empty data file: {path}")

        def split_line(ln: str, delim: str | None) -> list[str]:
            if delim is not None:
                return [c.strip().strip('"').strip("'") for c in ln.split(delim)]
            return [c.strip().strip('"').strip("'") for c in re.split(r"\s+", ln.strip()) if c.strip()]

        # Pick header line: prefer a line with alphabetic/CJK header tokens and consistent column count with body
        delim = None
        sample = "\n".join(lines[:20])
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",\t;")
            delim = dialect.delimiter
        except Exception:
            if "," in lines[0]:
                delim = ","
            elif "\t" in lines[0]:
                delim = "\t"
            elif ";" in lines[0]:
                delim = ";"

        header_idx = 0
        # If first line looks numeric and a later early line has alphabetic header with matching col count, find it
        for idx, ln in enumerate(lines[:50]):
            parts = split_line(ln, delim)
            non_numeric = sum(1 for p in parts if p and not _is_number(p))
            if non_numeric >= max(1, len(parts) // 2) and len(parts) >= 2:
                header_idx = idx
                break
        first = lines[header_idx]
        parts0 = split_line(first, delim)
        raw_names = [c.strip() or f"Col{i+1}" for i, c in enumerate(parts0)]
        if not any(not _is_number(c) for c in raw_names):
            # No header row
            raw_names = [f"Col{i+1}" for i in range(max(len(r) for r in (split_line(l, delim) for l in lines)))]
            header_idx = -1
        ncols_raw = len(raw_names)
        for ln in lines[header_idx + 1:]:
            parts = split_line(ln, delim)
            if len(parts) < ncols_raw:
                parts += [""] * (ncols_raw - len(parts))
            raw_rows.append(parts[:ncols_raw])

    ncols = len(raw_names)
    # Identify a leading non-numeric category column (e.g. sample group labels for BAR)
    if ncols >= 2 and raw_rows:
        numeric_frac = []
        for j in range(min(ncols, 4)):
            vals = [r[j] for r in raw_rows if j < len(r) and r[j] != ""]
            ok = sum(1 for v in vals if _is_number(v))
            numeric_frac.append(ok / max(1, len(vals)))
        if numeric_frac[0] < 0.5 and numeric_frac[1] > 0.5:
            first_cat_labels = [r[0] for r in raw_rows]

    cols: list[str] = []
    series: list[np.ndarray] = []
    col_orig_idx: list[int] = []
    for j in range(ncols):
        vals = []
        for r in raw_rows:
            try:
                vals.append(float(r[j]))
            except (ValueError, IndexError):
                vals.append(np.nan)
        arr = np.array(vals, dtype=float)
        # Keep a column if it has meaningful numeric content (at least 1 finite and not 100% empty string col)
        if np.isfinite(arr).sum() > 0 and np.isfinite(arr).mean() >= 0.2:
            cols.append(raw_names[j])
            series.append(arr)
            col_orig_idx.append(j)
    if not series:
        raise ValueError(f"No numeric columns found in {path}")
    return Dataset(path=path, columns=cols, series=series, note="auto-loaded",
                   raw_names=raw_names, col_orig_idx=col_orig_idx,
                   first_cat_labels=first_cat_labels)


def _is_number(s: str) -> bool:
    try:
        float(str(s).strip())
        return True
    except Exception:
        return False


def eis_columns(ds, xi, yis, extra):
    if extra.get("freq_col") is not None:
        fi = resolve_col_index(ds, extra["freq_col"])
        if fi is None:
            raise ValueError("Unknown EIS frequency column")
    else:
        fi = next((i for i, name in enumerate(ds.columns)
                   if re.search(r"freq|hz|f[(]|频率", name, re.I)), None)
    if xi == fi:
        raise ValueError("Nyquist X must be real impedance. Set x_col and y_cols.")
    curves = [i for i in yis if i != fi]
    if not curves:
        raise ValueError("Missing imaginary impedance column")
    return curves, fi


def resolve_col_index(ds: Dataset, key: int | str | None) -> int | None:
    """Resolve a user column spec (original header name, header substring, or index) to ds.series index.

    For integer `key`, interpret it as the ORIGINAL CSV column index if it maps cleanly in col_orig_idx,
    otherwise as index in ds.series.
    """
    if key is None:
        return None
    if isinstance(key, str) and key.strip().isdigit():
        key = int(key.strip())
    if isinstance(key, int):
        if key in ds.col_orig_idx:
            return ds.col_orig_idx.index(key)
        if 0 <= key < len(ds.series):
            return key
        return None
    s = str(key).strip().lower()
    for i, c in enumerate(ds.columns):
        if c.lower() == s:
            return i
    for i, c in enumerate(ds.columns):
        if s in c.lower():
            return i
    return None


# Ordered keyword rules: (kind, regex over filename + headers, confidence)
KEYWORD_RULES: list[tuple[str, str, float]] = [
    ("XPS_NARROW", r"xps.*(narrow|high[\s_-]?res|core|窄谱|\b[0-9]p[1-6]\b|\b[1-4]s\b|\b[3-4]d\b)|binding[\s_-]?energy.*narrow|\b(c|o|n|si|fe|zr|cu|co|ni|ti)\s*[1-4]\s*[spd]\b", 0.95),
    ("XPS_SURVEY", r"xps.*(survey|full|wide|全谱)|survey\s*scan", 0.95),
    ("TAUC", r"tauc|band[\s_-]?gap|带隙|\(αhν\)|\(ahv\)|alpha.?hv", 0.95),
    ("TRPL", r"trpl|time[\s_-]?resolved|lifetime|荧光衰减|衰减曲线", 0.94),
    ("XRD_STACK", r"\bxrd\b|2[\s_-]?theta|2θ|x[\s_-]?ray[\s_-]?diffraction", 0.94),
    ("FTIR", r"ftir|wavenumber|波数|红外光谱", 0.93),
    ("RAMAN", r"raman|拉曼", 0.93),
    ("UVVIS", r"uv[\s_-]?vis|absorbance|吸收光谱|吸收谱|drs", 0.90),
    ("PL", r"photoluminescence|\bpl\b|荧光发射", 0.88),
    ("TGA_DTG", r"tga|dtg|热重|thermogravimetric", 0.95),
    ("DSC", r"\bdsc\b|差示扫描|heat[\s_-]?flow|热流", 0.94),
    ("BET", r"\bbet\b|adsorption[\s_-]?isotherm|吸脱附|bjh|pore[\s_-]?size|孔径分布|relative\s*pressure", 0.93),
    ("PSD", r"particle[\s_-]?size|粒径|\bdls\b|size[\s_-]?distribution", 0.90),
    ("MH", r"m[\s_-]?h|magnetization|hysteresis|磁滞|矫顽力|coercivity", 0.92),
    ("ARRHENIUS", r"arrhenius|活化能|activation[\s_-]?energy|ln\(?k\)?", 0.94),
    ("DIELECTRIC", r"dielectric|permittivity|介电|tan[\s_-]?δ|loss[\s_-]?tangent", 0.92),
    ("BAND_DOS", r"\bdos\b|density[\s_-]?of[\s_-]?states|态密度|band[\s_-]?structure|能带", 0.92),
    ("PHASE", r"phase[\s_-]?diagram|contour|等高线|相图", 0.90),
    ("EIS_NYQUIST", r"nyquist|\beis\b|electrochemical[\s_-]?impedance|阻抗|zreal|z['′][\s_-]?ohm|-z", 0.95),
    ("BODE", r"\bbode\b|phase[\s_-]?angle.*freq", 0.93),
    ("CV", r"cyclic[\s_-]?voltammetry|\bcv\b|循环伏安|potential.*current", 0.94),
    ("GCD", r"galvanostatic|\bgcd\b|充放电曲线|charge[\s_-]?discharge|capacity.*potential|potential.*capacity", 0.93),
    ("CYCLING", r"cycling|stability|倍率|rate[\s_-]?capability|coulombic|循环稳定", 0.90),
    ("STRESS_STRAIN", r"stress[\s_-]?strain|tensile|compression|应力[\s_-]?应变|拉伸曲线|应变.*应力|应力.*应变", 0.94),
    ("FET", r"transfer[\s_-]?curve|output[\s_-]?curve|\bfet\b|晶体管", 0.92),
    ("PHOTOCURRENT", r"photocurrent|photo[\s_-]?response|光电流|i[\s_-]?t[\s_-]?curve", 0.92),
    ("FATIGUE", r"fatigue|疲劳|s[\s_-]?n[\s_-]?curve", 0.90),
    ("IV", r"\bi[\s_-]?v\b|current[\s_-]?voltage|电流[\s_-]?电压", 0.88),
    ("VIOLIN", r"violin|小提琴", 0.95),
    ("BOX", r"box[\s_-]?plot|箱线图|boxplot", 0.95),
    ("BAR", r"bar[\s_-]?chart|柱状图|grouped[\s_-]?bar", 0.92),
    ("HEATMAP", r"heatmap|colormap|热图", 0.90),
    ("SURFACE_3D", r"3d[\s_-]?surface|曲面图|surface[\s_-]?plot", 0.90),
    ("SCATTER_FIT", r"\bfit\b|拟合|regression|线性拟合", 0.82),
    ("MULTI_PANEL", r"multi[\s_-]?panel|多面板|组合图", 0.80),
    ("INSET", r"\binset\b|局部放大|放大图", 0.80),
]


def numeric_heuristics(ds: Dataset) -> tuple[str | None, float, str]:
    x = ds.series[0]
    x = x[np.isfinite(x)]
    if len(x) < 3:
        return None, 0.0, ""
    xmin, xmax = float(x.min()), float(x.max())
    monotonic_dec = bool(np.all(np.diff(x) <= 1e-9))
    header = " ".join(ds.columns).lower()

    if len(ds.series) >= 3 and any(re.search(r"z\s*['′′\"]|zimag|z''", c, re.I) for c in ds.columns):
        return "EIS_NYQUIST", 0.75, "含阻抗实部/虚部列"
    if len(ds.series) == 2 and xmin >= 0 and float(np.nanmax(ds.series[1])) <= 0 and "z" in header:
        return "EIS_NYQUIST", 0.65, "两列阻抗数据且 Y 为负值（原始 Z''）"

    if monotonic_dec and xmax > 2500:
        return "FTIR", 0.74, f"X 轴单调递减且最大 {xmax:.0f}（波数特征）"
    if monotonic_dec and 50 <= xmin and xmax <= 1250:
        return "XPS_NARROW", 0.70, f"X 轴单调递减且范围 {xmin:.0f}–{xmax:.0f}（结合能窄谱特征）"
    if 3 <= xmin <= 20 and 60 <= xmax <= 95 and ("theta" in header or "2θ" in header):
        return "XRD_STACK", 0.75, "X 轴 2θ 小角到高角衍射特征"

    if 0.001 <= xmin and xmax <= 0.01 and ("1/t" in header or "1000/t" in header):
        return "ARRHENIUS", 0.75, "X 轴 1/T 量级"

    if len(ds.series) >= 3:
        y1 = ds.series[1][np.isfinite(ds.series[1])]
        y2 = ds.series[2][np.isfinite(ds.series[2])]
        if len(y1) and len(y2) and y1.max() != 0 and y2.max() != 0:
            ratio = max(abs(y1.max()) / abs(y2.max()), abs(y2.max()) / abs(y1.max()))
            if ratio > 25:
                return "DUAL_Y", 0.62, f"两 Y 列量级差 {ratio:.0f}×（疑似双 Y 轴）"

    if len(ds.series) == 2 and xmin >= 0 and xmax > 0:
        y = ds.series[1][np.isfinite(ds.series[1])]
        if len(y) > 20 and y[0] > 0 and y[-1] < y[0] * 0.15:
            neg_or_pos = np.diff(y)
            if np.mean(neg_or_pos < 0) > 0.9:
                return "TRPL", 0.62, "Y 快速指数衰减趋势（疑似寿命曲线）"

    return None, 0.0, ""


def route(ds: Dataset, hint: str | None = None) -> dict:
    """Return routing decision: kind, confidence, reasons, candidates."""
    text = (os.path.basename(ds.path) + " " + " ".join(ds.columns) + " " + ds.note).lower()
    candidates: list[dict] = []
    if hint:
        h = hint.strip().upper()
        if h in FIGURE_KINDS:
            return {"kind": h, "confidence": 1.0, "reasons": ["用户显式指定"], "candidates": [{"kind": h, "confidence": 1.0, "reason": "用户显式指定"}]}

    for kind, pattern, conf in KEYWORD_RULES:
        if re.search(pattern, text, re.I):
            candidates.append({"kind": kind, "confidence": conf, "reason": f"关键词命中 ({kind})"})

    hk, hc, hr = numeric_heuristics(ds)
    if hk:
        candidates.append({"kind": hk, "confidence": hc, "reason": f"数值特征: {hr}"})

    if ds.first_cat_labels is not None and len(ds.series) >= 1:
        candidates.append({"kind": "BAR", "confidence": 0.78, "reason": f"首列为分类标签（{len(set(ds.first_cat_labels))} 组）+ 数值列（适合均值柱/箱线/小提琴）"})

    if not candidates:
        ycols = len(ds.series) - 1
        kind = "LINE" if ds.nrows > 30 and ycols <= 3 else "SCATTER"
        candidates.append({"kind": kind, "confidence": 0.35, "reason": "无明确特征，按通用图型兜底"})

    candidates.sort(key=lambda c: c["confidence"], reverse=True)
    # De-duplicate by kind keeping max confidence
    uniq = {}
    for c in candidates:
        if c["kind"] not in uniq:
            uniq[c["kind"]] = c
    cands = sorted(uniq.values(), key=lambda c: c["confidence"], reverse=True)
    best = cands[0]
    return {"kind": best["kind"], "confidence": best["confidence"],
            "reasons": [c["reason"] for c in cands[:3]], "candidates": cands[:5]}


def load_curves(path: str, x_hint: str = "", y_hint: str = "",
                group_col: int | None = 0, max_points: int = 4000,
                smooth: bool = False, smooth_method: str = "savgol",
                smooth_sigma: float = 1.2, base_resample: int = 1200,
                smooth_window_frac: float = 0.004) -> tuple[list[dict], dict]:
    """Load grouped multi-curve instrument exports (e.g. tensile tester CSV).

    Scientific fidelity defaults:
    - smooth=False by default: raw (x, y) points are preserved untouched (real SCI curves
      retain physical noise and fracture drop).
    - When smooth=True: uniform PHYSICAL X step resampling + Savitzky-Golay (zero phase shift,
      polyorder 3, window = smooth_window_frac of span by default) on the body BEFORE the abrupt
      fracture drop. The fracture drop segment itself is appended untouched (no ringing bump).
    - peak / break metadata ALWAYS come from RAW data so sigma_M and elongation match the report.
    - X column priority: explicit x_hint > 应变/strain > 伸长/elongation > 位移/displacement.
    """
    import pandas as pd
    raw = open(path, "rb").read()
    text, enc = _decode_text(raw)
    import io
    df = pd.read_csv(io.StringIO(text))
    df.columns = [str(c).strip() for c in df.columns]
    cols = list(df.columns)

    def pick(patterns, exclude=()):
        for pat in patterns:
            if not pat:
                continue
            # exact header match first, then regex
            for i, c in enumerate(cols):
                if i not in exclude and c.lower() == pat.lower():
                    return i
            for i, c in enumerate(cols):
                if i not in exclude and re.search(pat, c, re.I):
                    return i
        return None

    gi = group_col if (group_col is not None and group_col < len(cols)) else 0
    exclude = {gi}
    xi = pick([x_hint] if x_hint else [r"应变|strain", r"elongation|extension", r"位移|displacement"], exclude)
    yi = pick([y_hint] if y_hint else [r"应力|stress", r"负荷|载荷|force|load"], exclude)
    if xi is None or yi is None:
        raise ValueError(f"Cannot locate strain/stress (or x_hint/y_hint) columns in {cols}")
    gcol = cols[gi]

    if pd.to_numeric(df[gcol], errors="coerce").notna().all() and df[gcol].nunique() > 0.8 * len(df):
        groups = [("1", df)]
    elif df[gcol].nunique() <= 60 and len(df) > df[gcol].nunique() * 3:
        groups = list(df.groupby(gcol, sort=True))
    else:
        groups = [("1", df)]

    raw_curves = []
    spans = []
    for label, sub in groups:
        x = pd.to_numeric(sub.iloc[:, xi], errors="coerce").to_numpy(dtype=float)
        y = pd.to_numeric(sub.iloc[:, yi], errors="coerce").to_numpy(dtype=float)
        m = np.isfinite(x) & np.isfinite(y)
        x, y = x[m], y[m]
        if len(x) < 5:
            continue
        raw_curves.append((str(label), x, y))
        spans.append(float(abs(np.percentile(x, 99) - np.percentile(x, 1))))

    meta_base = {"encoding": enc, "columns": cols, "group_col": gcol,
                 "x_col": cols[xi], "y_col": cols[yi], "n_curves": len(raw_curves)}
    if not raw_curves:
        return [], {**meta_base, "n_curves": 0, "smooth": False}

    base_span = float(np.median(spans)) or 1.0
    target_step = base_span / max(base_resample, 100)

    curves = []
    for label, x, y in raw_curves:
        ip = int(np.argmax(y))
        peak = [float(x[ip]), float(y[ip])]
        # Break point: last point after peak, or point of max downward slope in terminal drop
        tail_x, tail_y = x[ip:], y[ip:]
        if len(tail_x) > 3 and tail_x[-1] < tail_x[0]:
            o = np.argsort(tail_x); tail_x, tail_y = tail_x[o], tail_y[o]
        brk = [float(tail_x[-1]), float(tail_y[-1])] if len(tail_x) else [float(x[-1]), float(y[-1])]

        px, py = x, y
        n_raw = len(x)
        applied_method = "none"
        if smooth and len(x) >= 15:
            from scipy.signal import savgol_filter
            # Locate start of terminal fracture drop (sharp fall below 50% of peak near the end)
            cut = len(x)
            peak_y = peak[1]
            if peak_y > 0:
                for k in range(len(x) - 1, ip, -1):
                    if y[k] < peak_y * 0.5:
                        cut = k + 1
                        break
            body_x, body_y = x[:cut], y[:cut]
            span = float(abs(body_x[-1] - body_x[0]))
            if span > 0 and body_x[-1] > body_x[0]:
                n_grid = max(80, min(4000, int(round(span / target_step)) + 1))
                xg = np.linspace(body_x[0], body_x[-1], n_grid)
                yg = np.interp(xg, body_x, body_y)
                if smooth_method == "gaussian":
                    from scipy.ndimage import gaussian_filter1d
                    ys = gaussian_filter1d(yg, sigma=smooth_sigma, mode="nearest")
                    applied_method = f"gaussian(sigma={smooth_sigma} grid pts)"
                else:
                    wlen = max(7, int(round(n_grid * smooth_window_frac)))
                    if wlen % 2 == 0:
                        wlen += 1
                    wlen = min(wlen, n_grid if n_grid % 2 else n_grid - 1)
                    ys = savgol_filter(yg, wlen, polyorder=3, mode="interp") if wlen >= 7 else yg
                    applied_method = f"savitzky-golay(window≈{wlen*span/n_grid:.4g} x-unit, poly=3)"
                if cut < len(x):
                    px = np.concatenate([xg, x[cut:]])
                    py = np.concatenate([ys, y[cut:]])
                else:
                    px, py = xg, ys
            else:
                applied_method = "none(non-increasing X)"
        else:
            # Raw fidelity: optionally subsample ONLY if points are extreme (> max_points*4) using peak-preserving stride
            if n_raw > max_points * 4:
                stride = int(np.ceil(n_raw / max_points))
                keep = np.arange(0, n_raw, stride)
                keep = np.unique(np.concatenate((keep, [ip, n_raw - 1])))
                px, py = x[keep], y[keep]
                applied_method = f"decimated(1/{stride}, raw values kept)"

        # Anomaly note (e.g. curve peaks very early then rises/slips again — do not hide it)
        note = ""
        peak_frac_of_end = abs(peak[0] - x[0]) / max(abs(brk[0] - x[0]), 1e-12)
        if peak_frac_of_end < 0.6 and y[-1] > peak[1] * 0.85:
            note = f"曲线在 {peak_frac_of_end*100:.0f}% 应变处出现主峰值后未断裂回落，可能存在打滑/二次硬化或夹持异常，请核对原始试验记录。"

        curves.append({"label": label, "x": px, "y": py,
                       "x_raw": x, "y_raw": y,
                       "peak": peak, "break": brk, "n_raw": n_raw,
                       "smooth_method": applied_method, "note": note})
    return curves, {**meta_base, "smooth": bool(smooth), "smooth_method": smooth_method if smooth else "none"}


def main() -> None:
    ap = argparse.ArgumentParser(description="Sniff data and route to Origin figure kind")
    ap.add_argument("datafile")
    ap.add_argument("--journal", default="Nature")
    ap.add_argument("--kind", default=None)
    ap.add_argument("--column", default="single", choices=["single", "1.5", "double"])
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    ds = load_dataset(args.datafile)
    r = route(ds, args.kind)
    spec = make_spec(r["kind"], args.journal, args.column)
    result = {"file": ds.path, "columns": ds.columns, "nrows": ds.nrows, "routing": r, "spec": spec.to_dict()}
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"FILE   : {ds.path}\nCOLS   : {ds.columns} ({ds.nrows} rows)")
        print(f"KIND   : {r['kind']} ({FIGURE_KINDS[r['kind']]['label']})  conf={r['confidence']:.2f}")
        for reason in r["reasons"]:
            print(f"  - {reason}")


if __name__ == "__main__":
    main()

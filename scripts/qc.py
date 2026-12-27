"""Publication-grade QC for exported figures.

Hard gates beyond simple file existence:
- PDF physical MediaBox width AND height within tight tolerance; embedded font check;
  vector path presence; AND any text span extending outside the page MediaBox -> FAIL
  (catches clipped tick numbers / cut-off axis titles automatically).
- Raster TIFF/PNG true dpi computed from real pixel dimensions vs physical mm;
  declared metadata dpi vs real dpi (catches Origin 300-dpi tag on higher-dpi pixels).
- Pixel content validity: composited-on-white check rejects pure-white blank images,
  black-canvas exports, and 'black canvas with tiny white square' failure modes.
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from spec import FigureSpec, resolve_journal  # noqa: E402

def inter_ratio(inter: float, area: float) -> float:
    return inter / area if area > 0 else 0.0


MM_PER_INCH = 25.4
SIZE_TOL_RATIO = 0.015   # ±1.5% (Origin PDF default margin adds ~0.25 mm on 89 mm = 0.28%)
SIZE_TOL_ABS_MM = 0.6    # or ±0.6 mm whichever is larger


def _pdf_box_mm(path: str) -> tuple[float, float] | None:
    try:
        import pymupdf as fitz  # PyMuPDF if available
        doc = fitz.open(path)
        r = doc[0].rect
        return r.width * MM_PER_INCH / 72.0, r.height * MM_PER_INCH / 72.0
    except Exception:
        try:
            raw = open(path, "rb").read()
            import re
            m = re.search(rb"/MediaBox\s*\[\s*[\d.\-]+\s+[\d.\-]+\s+([\d.]+)\s+([\d.]+)\s*\]", raw)
            if m:
                return float(m.group(1)) * MM_PER_INCH / 72.0, float(m.group(2)) * MM_PER_INCH / 72.0
        except Exception:
            pass
        return None


def _check_pdf(pdf: str, spec: FigureSpec, add, is_origin: bool = False) -> None:
    tol_mm = max(SIZE_TOL_ABS_MM, spec.width_mm * SIZE_TOL_RATIO)
    tol_h_mm = max(SIZE_TOL_ABS_MM, spec.height_mm * SIZE_TOL_RATIO)
    try:
        import pymupdf as fitz
        doc = fitz.open(pdf)
        pg = doc[0]
        if is_origin and not spec.extra.get("preserve_overlines"):
            from origin_text import overline_spans
            count = sum(1 for _ in overline_spans(pg.read_contents()))
            add("pdf_overlines", count == 0, f"残留 Origin 上划线 {count}")
        W_pt, H_pt = pg.rect.width, pg.rect.height
        w_mm, h_mm = W_pt * MM_PER_INCH / 72.0, H_pt * MM_PER_INCH / 72.0
        w_match = (abs(w_mm - spec.width_mm) <= tol_mm) or (abs(h_mm - spec.width_mm) <= tol_mm and abs(w_mm - spec.height_mm) <= tol_h_mm)
        # Prefer normal orientation check (width_mm width); if rotated matches accept too
        ok_w = abs(w_mm - spec.width_mm) <= tol_mm
        ok_h = abs(h_mm - spec.height_mm) <= tol_h_mm
        add("pdf_width_mm", ok_w, f"PDF 宽 {w_mm:.2f} mm vs 目标 {spec.width_mm:g} mm（容差 ±{tol_mm:.2f} mm）")
        add("pdf_height_mm", ok_h, f"PDF 高 {h_mm:.2f} mm vs 目标 {spec.height_mm:g} mm（容差 ±{tol_h_mm:.2f} mm）")

        # Fonts embedded & no SimSun fallback on English labels
        fonts = [f[3] for f in pg.get_fonts()]
        missing = [(f[3], f[2]) for f in pg.get_fonts() if f[2] == "Type3" or not doc.extract_font(f[0])[-1]]
        add("pdf_font_embedded", bool(fonts) and not missing, f"Type3 或缺少可提取字体 {missing}，资源数 {len(fonts)}")
        add("pdf_text", bool(pg.get_text().strip()), "检查可提取文字")
        fclean = set(fonts)
        has_sans = any(any(k in fn for k in ("Arial", "Helvetica", "LiberationSans", "DejaVuSans")) for fn in fonts)
        add("pdf_sans_font", has_sans, f"字体名称: {sorted(fclean)[:8]}", level="WARN")

        # Text span clipping check against page MediaBox (allow 0.5 pt rounding)
        out_spans = []
        n_spans = 0
        min_tick_size = None
        for b in pg.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                for s in l.get("spans", []):
                    txt = s.get("text", "").strip()
                    if not txt:
                        continue
                    n_spans += 1
                    x0, y0, x1, y1 = s["bbox"]
                    # MuPDF bbox for rotated text is upright bbox of chars; allow 1 pt tolerance.
                    # Origin PDF fonts have inflated vertical font metrics (ascent/descent ~2.3x size), so for
                    # Origin only test horizontal overflow here and rely on PNG border-pixel margin gate.
                    if is_origin:
                        if x0 < -2.0 or x1 > W_pt + 2.0:
                            out_spans.append((txt[:18], [round(v, 1) for v in s["bbox"]]))
                    else:
                        if x0 < -1.2 or y0 < -1.2 or x1 > W_pt + 1.2 or y1 > H_pt + 1.2:
                            out_spans.append((txt[:18], [round(v, 1) for v in s["bbox"]]))
                    # Tick-label-like spans (digits, dot, minus, comma, spaces)
                    if txt.replace(" ", "").replace(".", "").replace("-", "").isdigit() and txt.replace(" ", "").strip():
                        sz = float(s.get("size", 0))
                        if sz > 0:
                            min_tick_size = sz if min_tick_size is None else min(min_tick_size, sz)
        add("pdf_no_clipped_text", len(out_spans) == 0,
            "所有文字均在页面内" if not out_spans else f"{len(out_spans)} 段文字超出页面边界被裁切: {out_spans[:4]}")

        # Line-level text bbox overlap gate (group spans on same line so character-split spans never false-positive)
        lines_bb = []
        for b in pg.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                ss = [s for s in l.get("spans", []) if s.get("text", "").strip()]
                if not ss:
                    continue
                x0 = min(s["bbox"][0] for s in ss); y0 = min(s["bbox"][1] for s in ss)
                x1 = max(s["bbox"][2] for s in ss); y1 = max(s["bbox"][3] for s in ss)
                txt = "".join(s["text"] for s in ss).strip()
                lines_bb.append((txt[:20], (x0, y0, x1, y1)))
        overlaps = []
        for i in range(len(lines_bb)):
            for j in range(i + 1, len(lines_bb)):
                a, bb = lines_bb[i][1], lines_bb[j][1]
                ix = max(0.0, min(a[2], bb[2]) - max(a[0], bb[0]))
                iy = max(0.0, min(a[3], bb[3]) - max(a[1], bb[1]))
                area = min((a[2]-a[0])*(a[3]-a[1]), (bb[2]-bb[0])*(bb[3]-bb[1]))
                if area > 0 and iy > 1.8 and inter_ratio(ix*iy, area) > 0.28:
                    overlaps.append((lines_bb[i][0], lines_bb[j][0], round(inter_ratio(ix*iy, area), 2)))
        if not is_origin:
            add("pdf_no_text_overlap", len(overlaps) == 0,
                "文字行无显著重叠" if not overlaps else f"文字重叠 {len(overlaps)} 处: {overlaps[:4]}")

        fmin = float(spec.extra.get("font_min_pt", 5.0))
        if min_tick_size is not None and n_spans > 0:
            add("pdf_tick_font_pt", min_tick_size >= fmin - 0.6,
                f"最小刻度字号约 {min_tick_size:.2f} pt（期刊下限 {fmin:g} pt）", level="WARN")

        # Vector line art / drawing presence (for data plots)
        if spec.kind not in ("SURFACE_3D",):
            n_draw = len(pg.get_drawings())
            add("pdf_vector_content", n_draw > 0, f"矢量绘图对象 {n_draw} 个", level="WARN")
    except Exception as e:
        add("pdf_inspection", False, f"PDF 检查未完成 {e}")
        box = _pdf_box_mm(pdf)
        if box:
            ok = abs(box[0] - spec.width_mm) <= tol_mm
            add("pdf_size_fallback", ok, f"PDF MediaBox {box[0]:.2f}×{box[1]:.2f} mm（PyMuPDF 不可用，仅查 MediaBox）")
        else:
            add("pdf_readable", False, f"PDF 解析失败: {e}")


def check(paths: dict[str, str], spec: FigureSpec) -> dict[str, Any]:
    _, jspec = resolve_journal(spec.journal)
    jmin = jspec.get("dpi", {}).get("photo_min", jspec.get("dpi", {}).get("halftone", 300))
    category = spec.extra.get("raster_class")
    if category:
        limits = jspec.get("dpi", {})
        if category not in ("color_min", "gray_min", "line", "composite", "photo_min", "halftone"):
            raise ValueError("Unknown raster_class")
        jmin = limits.get(category)
    if not isinstance(jmin, (int, float)):
        jmin = 300

    checks: list[dict] = []

    def add(name: str, ok: bool, msg: str, level: str = "FAIL"):
        checks.append({"check": name, "status": "PASS" if ok else level, "detail": msg})

    if not any(paths.get(k) for k in ("pdf", "png", "tiff", "opju")):
        add("input_files", False, "无可检查的图件")
    if category and not isinstance(limits.get(category), (float, int)):
        add("raster_class", False, "该预设未定义此类数值下限，核对矢量要求", "WARN")
    if spec.journal == "Custom":
        add("journal_profile", False, "通用配置，需核对目标期刊", "WARN")
    if jspec.get("max_height_mm"):
        add("height_limit", spec.height_mm <= jspec["max_height_mm"], f"预设上限 {jspec['max_height_mm']} mm")
    for key in ("pdf", "tiff", "png"):
        p = paths.get(key)
        if not p:
            if paths.get("engine"):
                add(f"{key}_file", False, "缺少渲染产物")
            continue
        exists = os.path.isfile(p) and os.path.getsize(p) > 500
        add(f"{key}_file", exists, f"{os.path.basename(p)}: {os.path.getsize(p) if os.path.isfile(p) else 0} bytes")

    # Editable Origin project check if engine is origin / opju path supplied
    opju = paths.get("opju")
    if paths.get("engine") == "origin" or opju:
        ok_op = bool(opju and os.path.isfile(opju) and os.path.getsize(opju) > 1000)
        add("opju_project", ok_op, f"Origin 工程 {os.path.basename(opju) if opju else '缺失'}")

    if paths.get("pdf") and os.path.isfile(paths["pdf"]):
        _check_pdf(paths["pdf"], spec, add, is_origin=(paths.get("engine") == "origin"))

    # Raster checks
    from PIL import Image
    for key in ("tiff", "png"):
        p = paths.get(key)
        if not p or not os.path.isfile(p):
            continue
        try:
            im = Image.open(p)
            w_px, h_px = im.size
            if paths.get("engine"):
                expected = [round(mm / MM_PER_INCH * spec.dpi) for mm in (spec.width_mm, spec.height_mm)]
                add(f"{key}_target_pixels", all(abs(a-b) <= 2 for a,b in zip(im.size, expected)),
                    f"实际 {im.size}，目标 {expected} px")
            real_dpi_x = w_px / (spec.width_mm / MM_PER_INCH)
            real_dpi_y = h_px / (spec.height_mm / MM_PER_INCH)
            # Check real resolution meets journal minimum
            ok_min = min(real_dpi_x, real_dpi_y) >= jmin - 1
            add(f"{key}_real_dpi", ok_min,
                f"真实 {real_dpi_x:.0f}×{real_dpi_y:.0f} dpi ({w_px}×{h_px} px @ {spec.width_mm:g}×{spec.height_mm:g} mm)，期刊下限 {jmin:g} dpi")

            declared = im.info.get("dpi", (None, None))
            if declared and all(declared):
                ok = all(abs(tag / real - 1) <= 0.03 for tag, real in zip(declared, (real_dpi_x, real_dpi_y)))
                add(f"{key}_dpi_honest", ok, f"标记 {declared} vs 实际 {real_dpi_x:.1f}×{real_dpi_y:.1f}")
            else:
                add(f"{key}_dpi_honest", False, "缺少 DPI 元数据")

            # Pixel content validity (composite alpha onto white first — never confuse transparent with black)
            rgba = im.convert("RGBA")
            bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            comp = Image.alpha_composite(bg, rgba).convert("RGB")
            # Downsample to max 600 px width for fast statistics
            small = comp.copy()
            small.thumbnail((600, 600))
            arr = np.asarray(small, dtype=float)
            gray = arr.mean(axis=2)
            white_frac = float((np.all(arr > 245, axis=2)).mean())
            dark_frac = float((gray < 45).mean())
            std_val = float(gray.std())
            nonwhite = gray < 235
            content_frac = float(nonwhite.mean())
            yy, xx = np.where(nonwhite)
            if len(xx):
                bw_frac = float((xx.max() - xx.min()) / max(nonwhite.shape[1], 1))
                bh_frac = float((yy.max() - yy.min()) / max(nonwhite.shape[0], 1))
            else:
                bw_frac = bh_frac = 0.0
            add(f"{key}_not_blank_or_black",
                white_frac >= 0.35 and dark_frac <= 0.40 and std_val > 2.5 and content_frac >= 0.004 and bw_frac >= 0.25 and bh_frac >= 0.20,
                f"白底占比 {white_frac:.2f}，深黑像素占比 {dark_frac:.3f}，内容像素 {content_frac:.3f}，内容跨度 {bw_frac:.2f}×{bh_frac:.2f}（拦截空白图/黑底小方块/截断导出）")

            # Full-resolution border margin check: content bounding box must not touch image edges
            # (catches labels/legends pushed off page and clipped by canvas edge)
            full_gray = np.asarray(comp, dtype=float).mean(axis=2)
            ys, xs = np.where(full_gray < 235)
            if len(xs):
                edge_margin_px = int(min(xs.min(), full_gray.shape[1] - 1 - xs.max(), ys.min(), full_gray.shape[0] - 1 - ys.max()))
                add(f"{key}_content_inside_canvas", edge_margin_px >= 3,
                    f"非白内容距最近画布边缘 {edge_margin_px} px（≥3 px 防裁切）")
        except Exception as e:
            add(f"{key}_read", False, str(e))

    status = "FAIL" if any(c["status"] == "FAIL" for c in checks) else (
        "WARN" if any(c["status"] == "WARN" for c in checks) else "PASS")
    return {"status": status, "kind": spec.kind, "journal": spec.journal,
            "width_mm": spec.width_mm, "height_mm": spec.height_mm, "checks": checks}


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="QC exported figures")
    ap.add_argument("files", nargs="+", help="image/pdf paths")
    ap.add_argument("--journal", default="Nature")
    ap.add_argument("--kind", default="LINE")
    ap.add_argument("--width-mm", type=float, default=None)
    ap.add_argument("--height-mm", type=float, default=None)
    ap.add_argument("--dpi", type=int, default=450)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    from spec import make_spec
    overrides = {"dpi": args.dpi}
    if args.width_mm:
        overrides["width_mm"] = args.width_mm
    if args.height_mm:
        overrides["height_mm"] = args.height_mm
    spec = make_spec(args.kind, args.journal, overrides=overrides)
    paths: dict[str, str] = {}
    for f in args.files:
        ext = os.path.splitext(f)[1].lower().lstrip(".")
        if ext in ("pdf", "tif", "tiff", "png", "eps", "opju"):
            paths["tiff" if ext in ("tif", "tiff") else ("opju" if ext == "opju" else ext)] = f
    if "opju" in paths:
        paths["engine"] = "origin" if len(paths) > 1 else ""
    rep = check(paths, spec)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        print(f"QC: {rep['status']}  [{spec.kind} / {spec.journal} / {spec.width_mm:g} mm]")
        for c in rep["checks"]:
            print(f"  {c['status']:4s}  {c['check']:24s} {c['detail']}")


    return 2 if rep["status"] == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())

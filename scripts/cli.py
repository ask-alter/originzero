"""Unified CLI for originzero — works in any agent environment.

Commands:
    detect        sniff data file and route to figure kind
    plan          output full FigureSpec JSON (consistent with render)
    render        render one figure or --split-curves (+ automatic QC)
    batch         render a manifest of many figures (+ batch QC report)
    list-kinds    list supported figure kinds
    list-journals list supported journals

Engine semantics (honest and explicit):
    auto   : prefer native Origin (.opju + PDF + TIFF/PNG) for natively supported kinds when
             originpro is installed; every Origin output must pass qc.py. On failure/timeout/
             unsupported kind, automatically fall back to matplotlib and record fallback_reason.
    origin : native Origin only (isolated worker); failures are reported as FAIL (no silent swap).
    mpl    : matplotlib engine only (cross-platform, exact mm/Arial pt).
    both   : render both engines into <out>/origin/ and <out>/mpl/ for direct comparison.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from detect import Dataset, load_dataset, load_curves, route  # noqa: E402
from spec import FIGURE_KINDS, JOURNAL_DB, FigureSpec, make_spec  # noqa: E402
from qc import check as qc_check  # noqa: E402
from engine_origin import ORIGIN_SUPPORTED_KINDS, render_batch_isolated  # noqa: E402


def _originpro_installed() -> bool:
    try:
        return importlib.util.find_spec("originpro") is not None
    except Exception:
        return False


def _load_and_route(datafile, kind=None, journal="Nature", column="single", overrides=None, extra_files=None):
    """Load dataset, detect grouped multi-curve instrument exports, and build spec."""
    ov = dict(overrides or {})
    ds = load_dataset(datafile)
    r = route(ds, kind)
    meta_curves = None

    if "curves" not in ov and spec_allows_curves(kind or r["kind"]):
        try:
            curves, meta = load_curves(
                datafile,
                x_hint=str(ov.get("x_hint", "")), y_hint=str(ov.get("y_hint", "")),
                smooth=bool(ov.get("smooth", False)),
                smooth_method=str(ov.get("smooth_method", "savgol")),
            )
            meta_curves = meta
            if meta["n_curves"] >= 2 and (
                re.search(r"曲线|试样|sample|group|编号|specimen", str(meta["group_col"]), re.I)
                or ov.get("force_grouped")
            ):
                # Grouped tensile/mechanical exports: route to STRESS_STRAIN unless user hinted otherwise
                if not kind and r["kind"] in ("LINE", "SCATTER", "STRESS_STRAIN", "DUAL_Y"):
                    r = {"kind": "STRESS_STRAIN", "confidence": 0.95,
                         "reasons": [f"分组曲线数据：{meta['group_col']} 分组，{meta['n_curves']} 条曲线，X={meta['x_col']}，Y={meta['y_col']}"],
                         "candidates": [{"kind": "STRESS_STRAIN", "confidence": 0.95, "reason": "分组曲线"}]}
                if r["kind"] == "STRESS_STRAIN" or ov.get("force_grouped"):
                    ov["curves"] = curves
                    if "x_scale_percent" not in ov:
                        import numpy as _np
                        med_max_x = float(_np.median([float(_np.max(c["x"])) for c in curves]))
                        # Hydrogels can stretch to 5–15 mm/mm (500–1500%), whereas already-% data spans ~100–1000%
                        ov["x_scale_percent"] = (med_max_x < 20.0)
                    if not spec_has_xlabel(ov):
                        ov["xlabel"] = "Strain (%)" if ov.get("x_scale_percent") or meta["x_col"] else "Strain"
                        if meta and "strain" not in str(meta.get("x_col", "")).lower() and "应变" not in str(meta.get("x_col", "")):
                            ov["xlabel"] = meta.get("x_col", "X")
        except Exception as e:
            if ov.get("force_grouped"):
                raise
            meta_curves = {"load_curves_note": str(e)}

    # Secondary dataset / multi-panel support (paths relative to main data file)
    base_dir = os.path.dirname(os.path.abspath(datafile))
    file2 = ov.pop("file2", None)
    if file2:
        p2 = file2 if os.path.isabs(file2) else os.path.join(base_dir, file2)
        ov["ds2"] = load_dataset(p2)
        if kind is None and not ov.get("kind"):
            ov["dual_panel"] = True
    if "panels" in ov:
        panel_specs = []
        for pi, p in enumerate(ov.pop("panels")):
            pf = p["file"]
            if not os.path.isabs(pf):
                pf = os.path.join(base_dir, pf)
            pds = load_dataset(pf)
            pr = route(pds, p.get("kind"))
            ps = make_spec(pr["kind"], p.get("journal", journal), p.get("column", "single"), p.get("overrides", {}))
            ps.panel_label = p.get("panel_label", chr(ord("a") + pi))
            # Merge panel-level legend style cleanly
            panel_specs.append({"ds": pds, "spec": ps})
        ov["panel_specs"] = panel_specs
        r = {"kind": "MULTI_PANEL", "confidence": 1.0, "reasons": ["显式 panels 组合图"], "candidates": []}

    spec = make_spec(r["kind"], journal, column, ov)
    return ds, r, spec, meta_curves


def spec_allows_curves(kind: str) -> bool:
    return kind in ("STRESS_STRAIN", "LINE", "SCATTER", "FATIGUE", "CYCLING")


def spec_has_xlabel(ov: dict) -> bool:
    return bool(ov.get("xlabel"))


def _render_mpl(ds, spec, out_dir, stem):
    from engine_mpl import render as render_mpl
    paths = render_mpl(ds, spec, out_dir, stem)
    qc = qc_check(paths, spec)
    return paths, qc, "mpl", None


def _render_jobs_origin(jobs_spec: list[tuple], timeout_s: float | None = None):
    """jobs_spec: list of (ds, spec, out_dir, stem) -> list of worker result dicts aligned to input."""
    worker_jobs = [{"ds": ds, "spec": spec, "out_dir": od, "stem": st} for (ds, spec, od, st) in jobs_spec]
    timeout = timeout_s or min(900.0, max(150.0, 35.0 + 25.0 * len(jobs_spec)))
    return render_batch_isolated(worker_jobs, timeout_s=timeout)


def cmd_detect(args):
    ov = json.loads(args.overrides) if args.overrides else {}
    ds, r, spec, meta_c = _load_and_route(args.datafile, args.kind, args.journal, args.column, ov)
    out = {"file": ds.path, "columns": ds.columns, "nrows": ds.nrows,
           "n_curves": len(spec.extra.get("curves", [])), "routing": r,
           "curves_meta": {k: v for k, v in (meta_c or {}).items() if k not in ("columns",)},
           "spec": {"kind": spec.kind, "journal": spec.journal, "width_mm": spec.width_mm,
                    "height_mm": spec.height_mm, "font_pt": spec.font_pt, "dpi": spec.dpi}}
    print(json.dumps(out, ensure_ascii=False, indent=2))


def cmd_plan(args):
    ov = json.loads(args.overrides) if args.overrides else {}
    ds, r, spec, _ = _load_and_route(args.datafile, args.kind, args.journal, args.column, ov)
    print(json.dumps({"routing": r, "spec": spec.to_dict()}, ensure_ascii=False, indent=2, default=str))


def _summarize_qc_fail(qc: dict) -> str:
    bad = [f"{c['check']}: {c['detail']}" for c in qc.get("checks", []) if c["status"] == "FAIL"]
    return "; ".join(bad[:3]) or qc.get("status", "FAIL")


def _do_render_set(items: list[tuple], engine: str, out_root: str, split_curves: bool = False):
    """Render a set of (label_tag, ds, spec, stem) according to engine policy; returns records list."""
    os.makedirs(out_root, exist_ok=True)
    records = []

    def run_mpl_list(sub_items):
        for tag, ds, spec, stem in sub_items:
            try:
                p, q, eng, _ = _render_mpl(ds, spec, out_root, stem)
                records.append({"stem": stem, "label": tag, "engine_used": eng,
                                "files": p, "fit_quality": p.get("fit_quality"),
                                "qc_status": q["status"], "qc": q, "fallback_reason": None})
            except Exception as e:
                records.append({"stem": stem, "label": tag, "engine_used": "mpl",
                                "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc(limit=3),
                                "qc_status": "FAIL"})

    if engine == "mpl":
        run_mpl_list(items)
        return records

    can_try_origin = _originpro_installed()
    # Filter jobs suitable for native Origin (multipanel/3d/heatmap etc route directly to mpl in auto)
    orig_jobs, orig_indices = [], []
    direct_mpl = []
    # Preserve deterministic ordering via map index (initialized before loop so strict rejects record cleanly)
    results_by_idx = {}
    for idx, it in enumerate(items):
        tag, ds, spec, stem = it
        if not can_try_origin or spec.kind not in ORIGIN_SUPPORTED_KINDS:
            reason = "未安装 originpro" if not can_try_origin else f"图型 {spec.kind} 原生 Origin 未覆盖（自动走 mpl 保证规范）"
            if engine == "origin":
                results_by_idx[idx] = {"stem": stem, "label": tag, "engine_used": None, "files": {}, "qc_status": "FAIL",
                                       "error": f"--engine origin 严格模式：{reason}。可改用 --engine mpl 或 --engine auto。"}
            else:
                direct_mpl.append((idx, it, reason))
        else:
            orig_jobs.append((ds, spec, out_root, stem))
            orig_indices.append(idx)
    for (idx, it, reason) in direct_mpl:
        results_by_idx[idx] = None

    worker_res = []
    if orig_jobs:
        worker_res = _render_jobs_origin(orig_jobs)

    fallback_mpl = []
    for k, idx in enumerate(orig_indices):
        tag, ds, spec, stem = items[idx]
        wr = worker_res[k] if k < len(worker_res) else {"ok": False, "error": "Origin 工作进程未返回该任务结果"}
        if wr.get("ok") and wr.get("qc", {}).get("status") != "FAIL":
            results_by_idx[idx] = {
                "stem": stem, "label": tag, "engine_used": "origin",
                "files": wr["paths"], "fit_quality": wr.get("fit_quality"),
                "qc_status": wr["qc"]["status"], "qc": wr["qc"],
                "lt_warnings": wr.get("lt_warnings", []), "fallback_reason": None,
            }
        else:
            reason = wr.get("error") or f"Origin 原生图未通过 QC: {_summarize_qc_fail(wr.get('qc', {}))}"
            if engine == "origin":
                results_by_idx[idx] = {
                    "stem": stem, "label": tag, "engine_used": "origin", "files": wr.get("paths", {}),
                    "qc_status": "FAIL", "error": reason, "qc": wr.get("qc"), "fallback_reason": None,
                }
            else:
                fallback_mpl.append((idx, it, reason))

    for (idx, it, reason) in direct_mpl:
        tag, ds, spec, stem = it
        try:
            p, q, eng, _ = _render_mpl(ds, spec, out_root, stem)
            results_by_idx[idx] = {"stem": stem, "label": tag, "engine_used": eng, "files": p,
                                   "fit_quality": p.get("fit_quality"), "qc_status": q["status"], "qc": q,
                                   "fallback_reason": reason}
        except Exception as e:
            results_by_idx[idx] = {"stem": stem, "label": tag, "engine_used": "mpl", "error": str(e),
                                   "qc_status": "FAIL", "fallback_reason": reason}

    for (idx, it, reason) in fallback_mpl:
        tag, ds, spec, stem = it
        try:
            p, q, eng, _ = _render_mpl(ds, spec, out_root, stem)
            results_by_idx[idx] = {"stem": stem, "label": tag, "engine_used": eng, "files": p,
                                   "fit_quality": p.get("fit_quality"), "qc_status": q["status"], "qc": q,
                                   "fallback_reason": reason}
        except Exception as e:
            results_by_idx[idx] = {"stem": stem, "label": tag, "engine_used": "mpl", "error": str(e),
                                   "qc_status": "FAIL", "fallback_reason": reason}

    return [results_by_idx[i] for i in range(len(items))]


def cmd_render(args):
    ov = json.loads(args.overrides) if args.overrides else {}
    ds, r, spec, meta_c = _load_and_route(args.datafile, args.kind, args.journal, args.column, ov)
    stem = args.stem or os.path.splitext(os.path.basename(args.datafile))[0]
    engine = args.engine

    if engine == "both":
        out_origin = os.path.join(args.out, "origin")
        out_mpl = os.path.join(args.out, "mpl")
        rec_o = _do_render_set([(stem, ds, spec, stem)], "origin", out_origin)
        rec_m = _do_render_set([(stem, ds, spec, stem)], "mpl", out_mpl)
        res = {"mode": "both", "kind": spec.kind, "origin_result": rec_o[0], "mpl_result": rec_m[0]}
        _dump_render(args, res, spec)
        ok = rec_o[0].get("qc_status") != "FAIL" and rec_m[0].get("qc_status") != "FAIL"
        return 0 if ok else 2

    curves = spec.extra.get("curves")
    if args.split_curves and curves:
        items = []
        for c in curves:
            one_spec = FigureSpec.from_dict(spec.to_dict())
            one_spec.extra = dict(spec.extra)
            one_spec.extra["curves"] = [c]
            one_spec.legend = False
            one_spec.title = ""  # literature: no 'Specimen X' in-figure title
            if ov.get("show_split_label"):
                one_spec.extra["corner_text"] = str(ov.get("split_label_template", "S{label}")).format(label=c["label"])
            one_stem = f"{stem}_S{c['label']}"
            items.append((str(c["label"]), ds, one_spec, one_stem))

        # Add corner_text support in native Origin via curves branch if requested
        recs = _do_render_set(items, engine, args.out)
        # Merge back curve metadata in original curve order
        rec_map = {r["label"]: r for r in recs}
        results = []
        for idx, c in enumerate(curves):
            tag = str(c["label"])
            rec = rec_map.get(tag, {"label": tag, "qc_status": "FAIL"})
            rec["peak"] = c["peak"]
            rec["break"] = c["break"]
            rec["n_raw_points"] = c.get("n_raw")
            rec["smooth_method"] = c.get("smooth_method")
            if c.get("note"):
                rec["data_note"] = c["note"]
            results.append(rec)
            eps_peak = c["peak"][0] * (100.0 if spec.extra.get("x_scale_percent") else 1.0)
            eps_brk = c["break"][0] * (100.0 if spec.extra.get("x_scale_percent") else 1.0)
            unit_y = " MPa" if "MPa" in (spec.ylabel or "") else ""
            print(f"[{idx+1}/{len(curves)}] {rec['stem']:24s} engine={str(rec.get('engine_used')):6s} QC={rec['qc_status']:4s} "
                  f"σM={c['peak'][1]:.3f}{unit_y}  ε_peak={eps_peak:.1f}%  ε_break={eps_brk:.1f}%")
        n_eng_origin = sum(1 for r in results if r.get("engine_used") == "origin")
        n_eng_mpl = sum(1 for r in results if r.get("engine_used") == "mpl")
        rpt = os.path.join(args.out, "split_report.json")
        with open(rpt, "w", encoding="utf-8") as f:
            json.dump({"journal": spec.journal, "width_mm": spec.width_mm, "height_mm": spec.height_mm,
                       "dpi": spec.dpi, "engine_requested": engine, "n_origin": n_eng_origin, "n_mpl": n_eng_mpl,
                       "smoothing": meta_c.get("smooth_method") if meta_c else "none",
                       "n_figures": len(results), "results": results}, f, ensure_ascii=False, indent=2, default=str)
        print(f"\nSPLIT DONE: {len(results)} figures (origin={n_eng_origin}, mpl={n_eng_mpl}) | {rpt}")
        return 0 if all(r.get("qc_status") != "FAIL" for r in results) else 2

    recs = _do_render_set([(stem, ds, spec, stem)], engine, args.out)
    rec = recs[0]
    result = {"stem": stem, "kind": spec.kind, "journal": spec.journal, "routing": r,
              "engine_requested": engine, "engine_used": rec.get("engine_used"),
              "fallback_reason": rec.get("fallback_reason"), "files": rec.get("files", {}),
              "fit_quality": rec.get("fit_quality"), "qc_status": rec.get("qc_status"),
              "qc": rec.get("qc"), "error": rec.get("error")}
    _dump_render(args, result, spec)
    return 0 if result["qc_status"] != "FAIL" else 2


def _dump_render(args, result: dict, spec: FigureSpec):
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    else:
        if result.get("mode") == "both":
            for k in ("origin_result", "mpl_result"):
                sub = result[k]
                print(f"[{k}] engine={sub.get('engine_used')} QC={sub.get('qc_status')}")
                for kk, vv in (sub.get("files") or {}).items():
                    if kk != "failed_lt":
                        print(f"    {kk}: {vv}")
            return
        print(f"[{result['kind']}] {result['journal']} {spec.width_mm:g}×{spec.height_mm:g} mm {spec.dpi} dpi")
        print(f"  engine_used : {result.get('engine_used')} (requested {result.get('engine_requested')})")
        if result.get("fallback_reason"):
            print(f"  fallback    : {result['fallback_reason']}")
        if result.get("error"):
            print(f"  ERROR       : {result['error']}")
        for k, v in (result.get("files") or {}).items():
            if isinstance(v, str) and v:
                print(f"  {k:5s}       : {v}")
        print(f"  QC          : {result.get('qc_status')}")
        for c in (result.get("qc") or {}).get("checks", []):
            if c["status"] != "PASS":
                print(f"    {c['status']} {c['check']}: {c['detail']}")


def cmd_batch(args):
    with open(args.manifest, encoding="utf-8") as f:
        manifest = json.load(f)
    if isinstance(manifest, list):
        manifest = {"items": manifest}
    items = manifest.get("items", [])
    if not items:
        print("批次为空")
        return 2
    seen = set()
    for item in items:
        stem = item.get("stem") or os.path.splitext(os.path.basename(item["file"]))[0]
        key = os.path.normcase(os.path.abspath(stem)).rstrip(" .")
        if key in seen:
            print(f"重复输出名 {stem}，请指定不同 stem")
            return 2
        seen.add(key)
    journal = manifest.get("journal", "Nature")
    engine = manifest.get("engine", args.engine)
    out_root = args.out or manifest.get("out", "./figures_out")
    os.makedirs(out_root, exist_ok=True)

    results = []
    if engine == "both":
        # Render both side-by-side into origin/ and mpl/ subdirs
        all_items = []
        for idx, item in enumerate(items):
            path = item["file"]
            if not os.path.isabs(path):
                path = os.path.join(os.path.dirname(os.path.abspath(args.manifest)), path)
            try:
                ds, r, spec, _ = _load_and_route(path, item.get("kind"), item.get("journal", journal),
                                                item.get("column", "single"), item.get("overrides", {}))
                stem = item.get("stem") or os.path.splitext(os.path.basename(path))[0]
                all_items.append((stem, ds, spec, stem))
            except Exception as e:
                results.append({"stem": item.get("stem", f"item_{idx}"), "error": str(e), "qc_status": "FAIL"})
        for sub_eng in ("origin", "mpl"):
            sub_out = os.path.join(out_root, sub_eng)
            recs = _do_render_set(all_items, sub_eng, sub_out)
            for rec in recs:
                rec["batch_subdir"] = sub_eng
                results.append(rec)
    else:
        all_items = []
        meta_info = {}
        for idx, item in enumerate(items):
            path = item["file"]
            if not os.path.isabs(path):
                path = os.path.join(os.path.dirname(os.path.abspath(args.manifest)), path)
            stem = item.get("stem") or os.path.splitext(os.path.basename(path))[0]
            sub = os.path.join(out_root, stem)
            try:
                ds, r, spec, mc = _load_and_route(path, item.get("kind"), item.get("journal", journal),
                                                  item.get("column", "single"), item.get("overrides", {}))
                all_items.append((stem, ds, spec, stem))
                meta_info[stem] = (sub, r, spec)
            except Exception as e:
                results.append({"stem": stem, "source": path, "error": f"加载/路由失败: {e}", "qc_status": "FAIL"})

        # Render each item into its own subfolder (standard batch layout) while batching Origin calls in ONE session
        # Group jobs by their target out_dir and run grouped Origin worker calls per unique out_dir? That would spawn N workers.
        # Instead run ONE Origin session for ALL items with their individual subfolders:
        recs = _do_render_set_grouped_outdirs(all_items, meta_info, engine, out_root)
        for rec in recs:
            print(f"  [{rec['stem']}] kind={meta_info.get(rec['stem'], (0,{},None))[2].kind if rec['stem'] in meta_info else '?'} engine={rec.get('engine_used')} QC={rec.get('qc_status')}")
            results.append(rec)

    passed = sum(1 for r in results if r.get("qc_status") == "PASS")
    warn = sum(1 for r in results if r.get("qc_status") == "WARN")
    failed = sum(1 for r in results if r.get("qc_status") == "FAIL")
    report = {"manifest": args.manifest, "journal": journal, "engine": engine,
              "total": len(results), "passed": passed, "warn": warn, "failed": failed,
              "results": results}
    rpt = os.path.join(out_root, "batch_report.json")
    with open(rpt, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, default=str)
    print(f"\nSUMMARY: PASS={passed} WARN={warn} FAIL={failed} | {rpt}")
    return 0 if failed == 0 else 2


def _do_render_set_grouped_outdirs(all_items, meta_info, engine, out_root):
    """Same engine policy as _do_render_set but respects per-item subfolders from batch layout."""
    if engine == "mpl":
        return _render_each_mpl(all_items, meta_info)

    can_origin = _originpro_installed()
    orig_jobs, orig_keys = [], []
    out = [None] * len(all_items)
    for i, (tag, ds, spec, stem) in enumerate(all_items):
        sub = meta_info[stem][0]
        if can_origin and spec.kind in ORIGIN_SUPPORTED_KINDS:
            orig_jobs.append((ds, spec, sub, stem))
            orig_keys.append(i)
        else:
            reason = "未安装 originpro" if not can_origin else f"图型 {spec.kind} 由 mpl 渲染"
            if engine == "origin":
                out[i] = {"stem": stem, "label": tag, "engine_used": None, "qc_status": "FAIL", "error": reason}
            else:
                out[i] = _render_one_mpl_at(sub, ds, spec, stem, tag, reason)

    if orig_jobs:
        wres = _render_jobs_origin(orig_jobs)
        for k, idx in enumerate(orig_keys):
            tag, ds, spec, stem = all_items[idx]
            sub = meta_info[stem][0]
            wr = wres[k] if k < len(wres) else {"ok": False, "error": "无返回结果"}
            if wr.get("ok") and wr.get("qc", {}).get("status") != "FAIL":
                out[idx] = {"stem": stem, "label": tag, "engine_used": "origin", "files": wr["paths"],
                            "fit_quality": wr.get("fit_quality"), "qc_status": wr["qc"]["status"],
                            "qc": wr["qc"], "fallback_reason": None}
            elif engine == "origin":
                out[idx] = {"stem": stem, "label": tag, "engine_used": "origin", "files": wr.get("paths", {}),
                            "qc_status": "FAIL", "error": wr.get("error", "Origin 渲染或 QC 失败"), "qc": wr.get("qc")}
            else:
                reason = wr.get("error") or f"Origin QC 未通过: {_summarize_qc_fail(wr.get('qc', {}))}"
                out[idx] = _render_one_mpl_at(sub, ds, spec, stem, tag, reason)
    return out


def _render_each_mpl(all_items, meta_info):
    return [_render_one_mpl_at(meta_info[stem][0], ds, spec, stem, tag, None) for (tag, ds, spec, stem) in all_items]


def _render_one_mpl_at(out_dir, ds, spec, stem, tag, reason):
    try:
        p, q, eng, _ = _render_mpl(ds, spec, out_dir, stem)
        return {"stem": stem, "label": tag, "engine_used": "mpl", "files": p, "fit_quality": p.get("fit_quality"),
                "qc_status": q["status"], "qc": q, "fallback_reason": reason}
    except Exception as e:
        return {"stem": stem, "label": tag, "engine_used": "mpl", "error": str(e), "qc_status": "FAIL", "fallback_reason": reason}


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description="originzero: auto publication-grade figure pipeline")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--journal", default="Nature")
        p.add_argument("--kind", default=None)
        p.add_argument("--column", default="single", choices=["single", "1.5", "double"])
        p.add_argument("--overrides", default=None, help='JSON string, e.g. \'{"xlabel":"2θ (deg)"}\'')

    p = sub.add_parser("detect"); p.add_argument("datafile"); common(p); p.set_defaults(func=cmd_detect)
    p = sub.add_parser("plan"); p.add_argument("datafile"); common(p); p.set_defaults(func=cmd_plan)
    p = sub.add_parser("render")
    p.add_argument("datafile"); common(p)
    p.add_argument("--engine", default="auto", choices=["auto", "origin", "mpl", "both"])
    p.add_argument("--out", default="./figures_out")
    p.add_argument("--stem", default=None)
    p.add_argument("--split-curves", action="store_true", help="render each grouped curve as a separate figure")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_render)
    p = sub.add_parser("batch")
    p.add_argument("manifest")
    p.add_argument("--engine", default="auto", choices=["auto", "origin", "mpl", "both"])
    p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_batch)
    sub.add_parser("list-kinds").set_defaults(func=lambda a: print(json.dumps(
        {k: v["label"] for k, v in FIGURE_KINDS.items()}, ensure_ascii=False, indent=2)))
    sub.add_parser("list-journals").set_defaults(func=lambda a: print(json.dumps(
        list(JOURNAL_DB["journals"].keys()), ensure_ascii=False, indent=2)))

    args = ap.parse_args()
    sys.exit(args.func(args) or 0)


if __name__ == "__main__":
    main()

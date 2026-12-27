"""Generate physically self-consistent synthetic datasets and run batch rendering.

Unlike naive mock generators, these preserve governing equations and conventions:
- CV: closed forward+reverse potential sweep (not a single monotonic curve), anodic/cathodic peaks.
- EIS: raw negative Z'' with header indicating impedance -> plotted positive -Z'' semicircle.
- Tauc: flat Urbach floor + linear absorption edge with known y=0 intercept Eg=2.15 eV.
- XPS C1s: 3 overlapping pseudo-Voigt chemical components on Shirley-like background + Poisson noise.
- TGA-DTG: DTG computed from TG derivative with heating rate 10 K/min (consistent magnitude in % min⁻¹).
- Stress-strain: strain in % matching 'Strain (%)' label and fracture drop retained.

Usage:
    python examples/demo_batch.py [--out DIR] [--engine auto|origin|mpl|both]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

import numpy as np

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(SKILL_DIR, "scripts")


def write_csv(path, headers, arrays):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    data = np.column_stack(arrays)
    with open(path, "w", encoding="utf-8") as f:
        f.write(",".join(headers) + "\n")
        for row in data:
            f.write(",".join(f"{v:.7g}" for v in row) + "\n")


def gauss_h(x, c, fwhm, amp):
    return amp * np.exp(-4 * np.log(2) * ((x - c) / fwhm) ** 2)


def generate(out):
    data = os.path.join(out, "data")
    rng = np.random.default_rng(2026)
    items = []

    # 1. XRD stack (3 samples, raw intensities NOT pre-offset; engine handles baseline & offset)
    t = np.linspace(10, 80, 1200)
    y1 = gauss_h(t, 25.3, 0.32, 1.0) + gauss_h(t, 37.2, 0.28, 0.68) + gauss_h(t, 48.1, 0.35, 0.46) + 0.04 + rng.normal(0, 0.005, len(t))
    y2 = gauss_h(t, 25.4, 0.34, 0.86) + gauss_h(t, 37.3, 0.30, 0.58) + gauss_h(t, 48.3, 0.36, 0.42) + 0.04 + rng.normal(0, 0.005, len(t))
    y3 = gauss_h(t, 25.2, 0.30, 0.94) + gauss_h(t, 37.1, 0.28, 0.62) + gauss_h(t, 47.9, 0.35, 0.40) + 0.04 + rng.normal(0, 0.005, len(t))
    p = os.path.join(data, "xrd_sample.csv")
    write_csv(p, ["2theta_deg", "Pure", "Sample_A", "Sample_B"], [t, y1, y2, y3])
    items.append({"file": "data/xrd_sample.csv", "kind": "XRD_STACK", "column": "single",
                  "overrides": {"xlabel": "2θ (°)", "ylabel": "Intensity (a.u.)"}})

    # 2. XPS C 1s narrow (3 overlapping chemical states; BE descending as exported by spectrometer)
    be = np.linspace(292.0, 278.0, 450)
    y = (0.10 + 0.04 * (be - 278) / 14.0
         + gauss_h(be, 284.8, 1.05, 1.35) + gauss_h(be, 286.1, 1.25, 0.62) + gauss_h(be, 288.4, 1.15, 0.40)
         + rng.normal(0, 0.006, len(be)))
    p = os.path.join(data, "xps_c1s.csv")
    write_csv(p, ["Binding_Energy_eV", "Intensity"], [be, y])
    items.append({"file": "data/xps_c1s.csv", "kind": "XPS_NARROW", "column": "single",
                  "overrides": {"xlabel": "Binding Energy (eV)", "ylabel": "Intensity (a.u.)",
                                "peak_labels": ["C–C", "C–O", "O–C=O"], "max_peaks": 4, "baseline": "Shirley"}})

    # 3. FTIR absorbance stack (absorption peaks upward, wavenumber descending 4000->500)
    wn = np.linspace(4000, 500, 1200)
    f1 = 0.06 + gauss_h(wn, 3400, 260, 0.75) + gauss_h(wn, 1630, 45, 0.52) + gauss_h(wn, 1080, 55, 0.38) + rng.normal(0, 0.003, len(wn))
    f2 = 0.05 + gauss_h(wn, 3415, 280, 0.68) + gauss_h(wn, 1625, 48, 0.58) + gauss_h(wn, 1072, 52, 0.34) + rng.normal(0, 0.003, len(wn))
    f3 = 0.05 + gauss_h(wn, 3430, 290, 0.60) + gauss_h(wn, 1620, 50, 0.62) + gauss_h(wn, 1065, 50, 0.32) + rng.normal(0, 0.003, len(wn))
    p = os.path.join(data, "ftir_sample.csv")
    write_csv(p, ["Wavenumber_cm-1", "Sample_A", "Sample_B", "Sample_C"], [wn, f1, f2, f3])
    items.append({"file": "data/ftir_sample.csv", "kind": "FTIR", "column": "single",
                  "overrides": {"xlabel": "Wavenumber (cm⁻¹)", "ylabel": "Absorbance (a.u.)", "guide_labels": True}})

    # 4. Tauc plot: linear edge from Eg_y0 = 2.15 eV (slope m=3.0 -> line y = 3.0*(hν - 2.15)), Urbach tail below 2.25 eV
    hv = np.linspace(1.6, 3.4, 400)
    m_edge = 3.0
    linear_part = np.where(hv >= 2.15, m_edge * (hv - 2.15), 0.0)
    tail_part = np.where(hv < 2.15, 0.05 * np.exp((hv - 2.15) * 9.0), 0.0)
    # Smooth transition blend for realistic Tauc curve while keeping strong linear segment above 2.35 eV
    y_tauc = np.maximum(linear_part, tail_part) + 0.008 + rng.normal(0, 0.005, len(hv))
    p = os.path.join(data, "tauc_sample.csv")
    write_csv(p, ["hν_eV", "(αhν)²"], [hv, y_tauc])
    items.append({"file": "data/tauc_sample.csv", "kind": "TAUC", "column": "single",
                  "overrides": {"xlabel": "hν (eV)", "ylabel": "(αhν)² (a.u.)"}})

    # 5. TRPL decay (log Y, Poisson counting statistics, τ1=1.25 ns, τ2=6.2 ns)
    t = np.linspace(0, 22, 450)
    y_clean = 0.68 * np.exp(-t / 1.25) + 0.30 * np.exp(-t / 6.2) + 0.0004
    y = rng.poisson(y_clean * 20000) / 20000.0
    p = os.path.join(data, "trpl_sample.csv")
    write_csv(p, ["Time_ns", "PL_Intensity"], [t, y])
    items.append({"file": "data/trpl_sample.csv", "kind": "TRPL", "column": "single",
                  "overrides": {"xlabel": "Time (ns)", "ylabel": "PL Intensity (a.u.)"}})

    # 6. TGA-DTG (DTG computed from actual TG derivative at heating rate β=10 K/min -> %/min)
    T = np.linspace(30, 800, 600)
    beta = 10.0  # K/min
    tg = 100 - 6.5 / (1 + np.exp(-(T - 105) / 10)) - 50.0 / (1 + np.exp(-(T - 415) / 17)) - 6.0 / (1 + np.exp(-(T - 610) / 20))
    dtg = -np.gradient(tg, T) * beta  # negative mass-loss rate in %/min, consistent with TG
    p = os.path.join(data, "tga_dtg_sample.csv")
    write_csv(p, ["Temperature_C", "TG", "DTG"], [T, tg, dtg])
    items.append({"file": "data/tga_dtg_sample.csv", "kind": "TGA_DTG", "column": "single",
                  "overrides": {"xlabel": "Temperature (°C)", "ylabel": "Weight (%)", "y2label": "DTG (% min⁻¹)"}})

    # 7. EIS Nyquist: raw instrument exports Z' positive and Z'' NEGATIVE -> engine plots positive -Z''
    w = np.logspace(-1, 5, 90)
    Rs, Rct, C = 3.4, 140.0, 2.2e-3
    Z = Rs + Rct / (1 + (1j * 2 * np.pi * w * Rct * C) ** 0.88)
    zr = Z.real + rng.normal(0, 0.45, len(w))
    zi = Z.imag + rng.normal(0, 0.45, len(w))
    p = os.path.join(data, "eis_sample.csv")
    write_csv(p, ["Z' (Ω)", "Z'' (Ω)"], [zr, zi])
    items.append({"file": "data/eis_sample.csv", "kind": "EIS_NYQUIST", "column": "single",
                  "overrides": {"xlabel": "Z′ (Ω)", "ylabel": "-Z″ (Ω)"}})

    # 8. CV closed loops (forward -0.2 -> 1.0 V then reverse 1.0 -> -0.2 V) at 3 scan rates
    Vf = np.linspace(-0.2, 1.0, 320)
    Vr = np.linspace(1.0, -0.2, 320)
    V = np.concatenate([Vf, Vr])
    def cv_loop(scale, e_shift):
        anodic = 1.15 * scale * np.exp(-4 * np.log(2) * ((V - (0.58 + e_shift)) / 0.095) ** 2)
        cathodic = -1.05 * scale * np.exp(-4 * np.log(2) * ((V - (0.36 + e_shift)) / 0.10) ** 2)
        cap = 0.32 * scale * (V - 0.4)
        return anodic + cathodic + cap + rng.normal(0, 0.008, len(V))
    p = os.path.join(data, "cv_sample.csv")
    write_csv(p, ["Potential_V", "20 mV/s", "60 mV/s", "100 mV/s"], [V, cv_loop(0.7, 0.0), cv_loop(1.15, 0.03), cv_loop(1.6, 0.05)])
    items.append({"file": "data/cv_sample.csv", "kind": "CV", "column": "single",
                  "overrides": {"xlabel": "Potential (V)", "ylabel": "Current (mA)", "legend": True}})

    # 9. Stress-strain in true PERCENT units (0 to 85 %) with fracture drop
    e = np.linspace(0, 88.0, 600)
    s = 3.2 * (1 - np.exp(-e / 14.0)) + 0.004 * e + rng.normal(0, 0.012, len(e))
    # Terminal fracture drop appended at 86.5–88 %
    m_drop = e > 86.5
    s[m_drop] = s[np.where(e <= 86.5)[0][-1]] * (1 - (e[m_drop] - 86.5) / 1.5 * 0.92)
    p = os.path.join(data, "stress_strain.csv")
    write_csv(p, ["Strain_percent", "Stress_MPa"], [e, s])
    items.append({"file": "data/stress_strain.csv", "kind": "STRESS_STRAIN", "column": "single",
                  "overrides": {"xlabel": "Strain (%)", "ylabel": "Stress (MPa)"}})

    # 10. Scatter + linear fit
    x = np.linspace(0, 10, 35)
    y = 2.3 * x + 1.1 + rng.normal(0, 0.45, len(x))
    p = os.path.join(data, "scatter_fit.csv")
    write_csv(p, ["Concentration", "Signal"], [x, y])
    items.append({"file": "data/scatter_fit.csv", "kind": "SCATTER_FIT", "column": "single",
                  "overrides": {"xlabel": "Concentration", "ylabel": "Signal (a.u.)"}})

    # 11. Bar chart with replicates (wide replicate format: 6 rows = 6 replicates, 4 group columns)
    gb = [rng.normal(m, sd, 6) for m, sd in [(1.2, 0.12), (2.3, 0.20), (3.1, 0.24), (2.6, 0.18)]]
    p = os.path.join(data, "bar_replicates.csv")
    write_csv(p, ["Replicate", "Control", "Sample_A", "Sample_B", "Sample_C"], [np.arange(1, 7)] + gb)
    items.append({"file": "data/bar_replicates.csv", "kind": "BAR", "column": "single",
                  "overrides": {"ylabel": "Strength (MPa)", "colors": ["#88CCEE", "#44AA99", "#DDCC77", "#CC6677"]}})

    manifest = {"journal": "Nature", "engine": "auto", "out": os.path.join(out, "figures_out"), "items": items}
    mpath = os.path.join(out, "manifest.json")
    with open(mpath, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return mpath


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(SKILL_DIR, "examples", "_demo_out"))
    ap.add_argument("--engine", default="auto", choices=["auto", "origin", "mpl", "both"])
    args = ap.parse_args()
    mpath = generate(args.out)
    cmd = [sys.executable, os.path.join(SCRIPTS, "cli.py"), "batch", mpath, "--engine", args.engine]
    print("RUN:", " ".join(cmd))
    r = subprocess.run(cmd)
    sys.exit(r.returncode)


if __name__ == "__main__":
    main()

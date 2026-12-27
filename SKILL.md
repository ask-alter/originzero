---
name: originzero
description: 从实验数据批量绘制科研图，按期刊预设输出 PDF、TIFF 和 PNG，支持 Windows Origin 可编辑 OPJU 工程与 Matplotlib。用于 Origin 作图、力学、电化学、谱学、统计图、拟合及投稿图件检查。
metadata:
  author: "ask"
  version: "3.1"
  license: "MIT"
---

# originzero — 文献驱动的自动 Origin 科研出图

按实验数据、目标期刊和最终排版尺寸绘图。逐项报告引擎、拟合信息、机器检查和目视复核范围。
默认交付：原生 Origin 工程 `.opju` + 矢量 PDF + 高像素 TIFF/PNG；无 Origin 或图型复杂时自动走精确的 matplotlib 引擎。

## 1. 引擎与 `--engine` 真实语义

| `--engine` | 行为 | 产出 |
|---|---|---|
| `auto`（默认） | **优先原生 Origin**（在装有 `originpro` 的机器上，对原生注册支持的图型），每个原生图必须通过 QC；失败/超时/未覆盖图型自动改用 matplotlib，并在结果 JSON 的 `fallback_reason` 如实写明原因 | 原生 `.opju`+PDF+TIFF+PNG 或 mpl PDF+TIFF+PNG |
| `origin` | **严格只用原生 Origin**（隔离子进程内运行）；失败或 QC FAIL 直接报 FAIL，不偷偷换成 mpl | `.opju` + PDF + TIFF + PNG |
| `mpl` | 只用跨平台 matplotlib 引擎（精确物理 mm 页宽、Arial pt 字号、TrueType 42 嵌入） | PDF + TIFF + PNG |
| `both` | 两个引擎分别出图到 `<out>/origin/` 与 `<out>/mpl/` 供对照 | 两套产物 |

- **原生支持范围（`ORIGIN_SUPPORTED_KINDS` 共 25 类，具体文件须通过 QC）**：`LINE, SCATTER, STRESS_STRAIN, IV, FATIGUE, PHOTOCURRENT, CYCLING, CV, GCD, XPS_SURVEY, UVVIS, PL, XRD_STACK, FTIR, RAMAN, XPS_NARROW, TRPL, TAUC, EIS_NYQUIST, TGA_DTG, DUAL_Y, ARRHENIUS, SCATTER_FIT, DSC, STACKED_PANEL`。
- **其余 28 类在 `auto` 下由matplotlib 引擎绘制并如实标 `engine_used='mpl'`**（源码 `FIGURE_KINDS` 共 **53** 类）：`BODE`（干净 `10^n` log 频率 + 模值/相位双 Y）、`INSET`（多曲线局部放大）、`MULTI_PANEL`（含跨文件 `panels` 拼 a–d）、`MULTI_Y`（多右轴动态间距）、`CONTOUR/HEATMAP/IMAGE/PHASE`、`SURFACE_3D/WIREFRAME_3D/SCATTER_3D/BAR_3D`、`POLAR/TERNARY/SMITH`、`NONLINEAR_FIT`（`fit_model: gauss/lorentz/exp/biexp/logistic/poly2/poly3/linear`）/`ENVELOPE`/`RANK`、`BET/BET_BJH`（BJH 用 `dV/dlog10(D)`）、`PSD`、`MH`（局部放大磁滞回线）、`DIELECTRIC`、`BAND_DOS`（能带+DOS）、`BAR/BOX/VIOLIN` 等。严格 `--engine origin` 遇到未原生覆盖图型会返回清晰报错和 `exit=2`，不静默换引擎（也不崩溃）。完整对照见 `references/figure-routing.md`。
- **原生 QC 的特殊注意**：Origin PDF 文字包围盒虚高（约 2.3×），`qc.py` 对原生 PDF 跳过文字重叠检查，因此**原生图 `QC PASS` 后仍必须全尺寸目视 PNG**（尤其检查 log X 刻度与图例位置）。原生图必须走已列入 `ORIGIN_SUPPORTED_KINDS` 的实测图型。
- 原生 COM 使用隔离工作进程，正常结束调用 op.exit()。超时仅终止工作进程树，检查是否存在独立残留会话。不要按进程名或启动时间批量终止 Origin。避免交互式 X-Function 对话框。
- XPS、Tauc、TRPL 使用共享计算。先核对原始点与拟合曲线，再确认模型、单位与适用区间。结果用于初步分析，化学归属和机理需结合实验判断。

### v3.1 使用要点

- Origin 2024 的 COM 导出可能附带文字上划线。默认只对本次导出的 PDF 清理匹配的装饰线，并以该 PDF 生成两种位图。检查 files.overlines_removed。需要均值符号等有意上划线时设置 `preserve_overlines: true`。工程重开或另行手动导出仍可能出现横线。
- PDF 字体检查要求能提取字体文件，Type 3 触发失败。auto 失败回退时以报告中 files 为交付依据，目录中可能另有原生尝试的工程。需要独立比较时用 both。
- 期刊别名对应系列预设。按稿件阶段复核目标刊的最终宽度、字号、线宽和图片类型。栅格按需在 overrides 中指定 `raster_class` 为 line、gray_min、color_min、composite、photo_min 或 halftone。默认仅检查基础分辨率与目标像素。未定义的类型下限需人工核对。
- Nyquist 指定实部 x_col、虚部 y_cols、频率 freq_col，核对 negate_y。默认关闭等效电路插图和模型拟合。单谱在确认模型后可用 mpl 的 `fit_randles: true`，示意电路用 `inset_circuit: true`。检查等比例、频率顺序及插图遮挡。
- XPS 的 peak_centers 与 peak_labels 逐对输入，自动峰仅供筛查。Tauc 输入为已做相应指数变换的数据。TRPL 核对时间零点、背景和仪器响应。按样本独立性确认统计误差含义。

## 2. 快速开始

```bash
PY=<python with numpy, scipy, matplotlib, pillow, pandas; PyMuPDF; 可选 originpro>
CLI=<本技能目录>/scripts/cli.py

# 1) 识别数据与推荐图型（置信度 <0.6 时先向用户确认图型）
$PY $CLI detect data.csv --journal Nature

# 2) 单张出图（auto 默认优先原生 Origin，失败自动降级并说明）
$PY $CLI render data.csv --kind STRESS_STRAIN --journal Nature --column double --out ./fig_out

# 3) 严格原生 Origin 出一张并保留 .opju（Windows + Origin 2024）
$PY $CLI render xps.csv --kind XPS_NARROW --engine origin --out ./fig_out \
  --overrides '{"xlabel":"Binding Energy (eV)","ylabel":"Intensity (a.u.)","peak_centers":[284.8,286.1,288.4],"peak_labels":["C–C","C–O","O–C=O"]}'

# 4) 批量 manifest（示例见 templates/figure_spec.example.json）
$PY $CLI batch manifest.json --engine auto --out ./figures_out

# 5) 拉伸机分组 CSV（首列试样编号，多列物理量）逐样品拆分 ACS 单栏图
$PY $CLI render tensile.csv --kind STRESS_STRAIN --journal ACS --column single --split-curves \
  --out ./acs_split --overrides '{"height_mm":62,"xlabel":"Strain (%)","ylabel":"Stress (MPa)","x_scale_percent":true,"smooth":true}'
```

Windows PowerShell 5.1 直接手敲带 JSON 的 `--overrides` 可能剥掉引号；在 agent 中用 Python `subprocess.run([sys.executable, cli, ...])` 列表参数传参最稳。

## 3. 每次出图的标准工作流（不可跳步）

1. **读数据与检查物理量纲**：
   - 编码 UTF-8-sig / GBK 自动回退；表头前仪器元数据行自动跳过；支持非相邻选列 `x_col` / `y_cols`。
   - **检查应变列量级**：`1.csv` 的 `应变` 是 0–9.906 小数应变（×100 后为 0–990.6%）；有的仪器直接导出 0–880 百分数。分组曲线 `x_scale_percent` 未传时按中位最大应变 `<20` 自动乘 100，必要时显式指定 true/false。
   - 分组曲线默认 `smooth=false`（保留全部原始点与真实噪声）。用户要求平滑时用 `smooth=true`：统一物理步长 + 低阶 Savitzky-Golay（polyorder 3，窗口约 0.4% 跨度），隔离末端断裂骤降段不参与滤波，σM 与断裂应变永远取自原始数据。
2. **图型与期刊规格**：`detect` 路由图型；未指定期刊默认 Nature（单栏 89 / 双栏 183 mm）。按 `references/figure-routing.md` 和 `references/literature-playbook.md` 设置物理参数。
3. **渲染**：按上表选 `--engine`；批量 manifest 中可用 `overrides.file2` 指定第二张数据（如 BET + BJH 双联图）或 `overrides.panels` 列表拼多面板（mpl 双栏）。
4. **看 QC 报告**：`qc.py` 自动核对 PDF 宽高 mm、可提取字体与越界文字、真实 dpi 与元数据 dpi 一致性、`.opju` 存在性、以及**像素内容有效性**（拦截黑底小方块/空白图）与**画布外边界非白像素余量**（拦截标签/图例被挤出画布）。注意 `PASS` 只代表机器门槛通过。
5. **必须目视复核（每次交付必做）**：用图像查看工具读取导出的 PNG（不要为省成本反复看超大拼版，1–2 张代表图即可），检查：
   - 图例是否压曲线、标签是否拥挤/重叠、字号在印刷尺寸下是否够大；
   - 物理形态对不对（CV 闭合回线、EIS 在第一象限 `-Z''`、XPS 反向且包络过点、FTIR 4000 在左、Tauc 拟合段在吸收边直线段而非平噪底）；
   - 有问题调 `overrides` 重出，而不是直接交付声称“已达标”。

## 4. 文献提炼的硬性审美与科学规则（速记）

- **图内不写英文标题**（不要 `Specimen 2` / `Title`）：标题放论文 Caption，图内用期刊规范 panel 标签（Nature **8 pt 粗体小写 `a, b, c`**；Science 10 pt 大写）或曲线旁标签。
- **四面框 + 刻度朝内**：四边均有主次刻度线，仅左/下显示数字；坐标框线宽 ~0.8 pt，数据线 1.0–1.2 pt，参考竖虚线 0.6 pt 浅灰。
- **XPS**：原始空心圆点（显示抽稀、全点参与拟合）+ 黑色总包络 + 基线点线 + 粉彩分峰；峰标签两行短格式放上方自动防碰撞；优先用 `peak_centers` + `peak_labels` 传入化学先验，分峰化学归属必须请用户核对。
- **FTIR/XRD/Raman 堆叠**：首条基线偏移为 0（不留底部空白）；归一化偏移、隐藏偏移后 Y 数字、样品名标在曲线旁而非大图例框；FTIR 若给透过率自动转吸光度朝上；共同峰位用浅灰竖虚线对齐。
- **CV / GCD 默认叠加不纵向堆叠**；EIS 自动把负原始 `Z''` 转正的 `-Z''`；TGA-DTG 左右轴颜色与曲线绑定；柱状图默认 mean±SD + 个体散点叠加且基线从 0。
- **色盲友好**：不单独用红绿对区分信息，多曲线（>6）自动换 Paul Tol 10 色 + 必要时线型区分；连续热图禁 jet 用 `viridis`。
- **文献范例参考**：拿不准构图时可查看 `references/literature/exemplars/`（8 张 Nature Communications 原图，DOI/许可证/图注见 `references/literature/corpus_manifest.json`；仅供本地学习构图，严禁当作自己的数据发表，转发/改作须遵守各 CC 许可证）。

## 5. 参考文件索引（按需读取）

- `references/literature-playbook.md` — **本次下载真实文献提炼的视觉规范手册**（7 篇 Nature Communications + 本地 AFM 原图逐类分析 → 代码参数）
- `references/literature/corpus_manifest.json` + `exemplars/` — 精选文献原图范例与出处/许可证
- `references/journal-specs.md` / `assets/journal_specs.json` — 期刊预设尺寸/字号/dpi/panel 标签规范（已修正旧版 ACS 字号与灰度 dpi、Nature panel 标签错误）
- `references/figure-routing.md` — 图型识别信号、默认参数与 `overrides` 速查
- `references/origin-recipes.md` — **实测验证的** Origin LabTalk ↔ originpro API 配方（含旧版所有错误写法黑名单，改 Origin 代码前必读）
- `references/style-and-qc.md` — 科学诚信红线与 QC/目视清单
- `assets/palette.json` — 色盲友好配色；`examples/demo_batch.py` — 物理自洽模拟数据一键验收脚本（含已知 Eg/寿命/峰位真值）

## 6. 依赖与已知边界

- Python：`numpy`, `scipy`, `matplotlib`, `pillow`（分组曲线/读 xlsx 需 `pandas`；PDF 检查及原生导出需要 `pymupdf`）。原生引擎额外需 Windows + Origin 2024 + `originpro`。
- 工程保存为 `.opju`（Origin 2024 原生格式；旧 `.opj` 在该 `originpro` 版本下 `op.save` 报错）。
- Origin 默认导出边距使 PDF 页面比设定值大约 0.25 mm（如 89→89.25 mm，偏差 0.28%），在 QC ±1.5% 容差内；matplotlib 页面 MediaBox 严格等于设定 mm。
- 投稿前查阅具体期刊当前作者指南和编辑来信。

# 图型自动决策矩阵（数据 / 实验 → 图型 → 两引擎统一参数）

> 路由优先级：**用户显式 `kind` > 实验关键词（文件名+表头+单位） > 列名与数值形态 > 通用兜底**。
> 置信度 < 0.6 时 agent 必须把候选图型与理由告诉用户确认（尤其不要把未知数据盲目塞进拟合模板）。
> 路由代码：`scripts/detect.py`；物理拟合共用：`scripts/models.py`。

## 一、谱学（Spectroscopy）

| 图型 kind | 识别信号 | 默认规范与可用 overrides | 原生 Origin 支持 |
|---|---|---|---|
| `XRD_STACK` | `xrd`, `2theta`, `2θ` | 基线归零+峰值归一化垂直堆叠（首条偏移=0），隐藏偏移后 Y 数字，样品名标在曲线旁（`label_x_frac`），浅灰竖虚线标共同峰（`peak_guides`，`guide_labels: true` 标 2θ 值）。不叠加 `stack` 双重偏移！ | 支持 |
| `XPS_NARROW` | `binding energy`, 窄谱、`C 1s`/`Zr 3d` 等 | 反向轴（高 BE 在左）、迭代 Shirley 基线 + 全谱伪 Voigt 全局拟合 + 残差补峰；原始空心圆点 + 黑包络 + 点线基线 + 粉彩分峰 + 上方化学态/BE 短标签。优先传 `peak_centers` + `peak_labels`、`max_peaks`。 | 支持（彩色组分线+包络+散点） |
| `XPS_SURVEY` | `xps survey` 宽谱 | 反向轴，标主要元素峰位置，标签防重叠 | 支持（通用线+峰值标注参数） |
| `FTIR` | `ftir`, `wavenumber`, `波数` | 反向轴 4000→500；若给透过率自动 `A=-log10(T)` 转吸光度朝上（`auto_ftir_absorbance`）；堆叠与曲线旁标签同 XRD | 支持 |
| `RAMAN` | `raman`, `拉曼` | 默认堆叠、反向轴 False、曲线旁标签与共同峰参考线 | 支持 |
| `UVVIS` / `PL` | `uv-vis`, `absorbance`, `photoluminescence` | 默认**叠加**不堆叠（保持强度可比），legend 自动开启 | 支持 |
| `TAUC` | `tauc`, `(αhν)²`, `bandgap` | 自动在吸收边陡增段（排除 Urbach 底部与饱和平台）选高线性度区间线性拟合并外推至 `y=0` 求 `Eg`，画外推虚线，标注 `Eg` 与区间 `R²` | 支持 |
| `TRPL` | `trpl`, `lifetime`, `荧光衰减` | **log10 纵轴**（正数区）、原始空心圆点 + 实线双指数拟合（Poisson 加权最小二乘），标注 `τ1, τ2, τavg`（单位取 xlabel 括号内如 ns） | 支持 |

## 二、热学、结构与物性

| 图型 kind | 识别信号 | 默认规范 | 原生 Origin |
|---|---|---|---|
| `TGA_DTG` | `tga`, `dtg`, `热重` | 双 Y：TG 左轴蓝、DTG 右轴橙（轴标签/刻度与曲线同色绑定）；`DTG = -dTG/dt` 物理一致 | 支持（双 Y 彩色轴标题方案） |
| `DSC` | `dsc`, `差示` | 多曲线叠加，`Endo ↑` 或 `Exo ↑` 方向标注（`endo_up`） | 支持 |
| `BET` / `BET_BJH` | `bet`, `adsorption`, `吸脱附`, `bjh` | 3 列 `[P/P0, ads, des]` 自动识别吸附/脱附两支画空心点线等温线；`BET_BJH` 支持并排双联（`column: "double"`）或 `bjh_mode: "inset"` 右下插图；BJH 纵坐标用孔容微分 `dV/dlog10(D)` 防长小数重叠 | mpl（auto 自动路由） |
| `PSD` | `粒径`, `particle size`, `dls` | 直方图（密度）+ 高斯拟合，标均值 μ | mpl（自动路由） |
| `DIELECTRIC` | `dielectric`, `permittivity` | log 频率横轴 + 介电常数/介电损耗双 Y | mpl（auto 自动路由） |
| `BODE` | `bode`, `阻抗模值`, `频率` | log 频率横轴（干净 `10^n` 对数刻度）+ 左轴 `|Z|` 模值 / 右轴 `Phase (°)` 相位彩色双 Y | mpl（原生 log X 刻度标签在本机混排，已诚实路由 mpl） |

## 三、电化学（Electrochemistry）

| 图型 kind | 识别信号 | 默认规范 | 原生 Origin |
|---|---|---|---|
| `CV` | `cv`, `循环伏安`, `potential+current` | **叠加闭合回线**（不堆叠！），跨 0 电流画浅灰虚线零线；图例自动把 `50mV_s` 规范为 `50 mV s⁻¹` | 支持 |
| `GCD` | `gcd`, `充放电`, `capacity` | 叠加恒流充放电曲线（时间/比容量 vs 电压） | 支持 |
| `EIS_NYQUIST` | `nyquist`, `eis`, `阻抗`, `Z''` | 自动把负的原始 `Z''` 取反画**正的 `-Z''`**（半圆在第一象限）；空心圆点 + 细连线；默认无图例框，可开 `inset_circuit`（matplotlib 画矢量 Randles 电路图） | 支持 |
| `CYCLING` | `cycling`, `倍率`, `循环稳定` | 左轴比容量（蓝）/右轴库伦效率（橙）双 Y（`dual_y: true`），支持误差棒（`errorbar: true`，自动识别 SD 列并抽稀渲染，原生用 `axis='E'` 误差列） | 支持（含双 Y 误差棒，已全尺寸验证） |

## 四、力学与通用统计/几何/组合

| 图型 kind | 识别信号 | 默认规范 | 原生 Origin |
|---|---|---|---|
| `STRESS_STRAIN` | `stress/strain`, `拉伸`, `应变/应力` | 保留原始噪声与断裂陡降（`smooth: false` 默认）；分组 CSV（首列试样编号）自动 `load_curves` 拆分多曲线；默认无峰值孤立圆点、无图内标题 | 支持（含分组曲线合并/拆分、原生无框图例与 `.opju`） |
| `LINE` / `SCATTER` / `SCATTER_FIT` | 通用兜底 / `拟合` | 多系列自动开图例（原生多曲线默认放图框上方外侧无框区，不压峰）；`SCATTER_FIT` 散点空心符号 + 线性拟合 + `R²`（传 `fit_model` 可走非线性拟合） | 支持 |
| `BAR` | `柱状图`, 首列分类标签+数值 | mean±SD（或 `error_mode:"SEM"`）+ 个体散点叠加，颜色清新，基线从 0 | mpl（auto 自动路由） |
| `BOX` / `VIOLIN` | `箱线`, `小提琴` | 叠加个体散点，箱线中位线强调色 | mpl |
| `INSET` / 局部放大 | `inset`, `inset_zoom: true` | 支持多曲线放大（`inset_xrange:[lo,hi]`、`inset_loc`），自动按可见区间数据设插图 Y 范围，带放大连接线 | mpl（auto 自动路由，已验证干净） |
| `DUAL_Y` | 两列量级差很大 / 显式 | 左右轴颜色绑定曲线色（左右刻度与标题同色），原生左层 `yl` + 右层 `yr` 定制几何边距 | 支持（彩色轴标题） |
| `MULTI_Y` | 3 个及以上不同量级 Y 列 / `multi-y` | 左轴首列 + 右侧多条 outward 右脊 Y 轴；右脊外移距离按实测刻度/轴标题 bbox 动态累加（留 ≥8 pt 间隙），彩色轴标签互不重叠 | mpl（auto 自动路由，已全尺寸验证） |
| `MULTI_PANEL` / `STACKED_PANEL` | `panels` 列表 / `stacked panel` | `MULTI_PANEL`：用 overrides `panels: [{"file":..., "kind":..., "overrides":{...}}, ...]` 拼 `(a)(b)(c)` 多面板（也支持同表多 Y 列自动拆分），建议 `column: "double"`。`STACKED_PANEL`：上下共享 X 的长图分面（只最底层显示 X 刻度数字） | `MULTI_PANEL`→mpl；`STACKED_PANEL`→支持原生（`layer.link=0`）也支持 mpl |
| `HEATMAP` / `CONTOUR` / `IMAGE` / `PHASE` | `热图`, `等高线`, `相图` | XYZ 三列长表自动网格化（`models.grid_xyz`），用 `viridis`/`RdBu_r` 感知均匀色图（禁 jet），带色条与内刻度 | mpl |
| `SURFACE_3D` / `WIREFRAME_3D` / `SCATTER_3D` / `BAR_3D` | `3d`, `曲面`, `三维柱` | matplotlib 3D 绘图，Viridis 色图 + 独立色条（色条与 Z 标题不重叠），3D 柱自动粗化网格 ≤8×8 保证立体可读 | mpl（auto 自动路由） |
| `POLAR` / `TERNARY` / `SMITH` | `极坐标`, `三元`, `smith` | `POLAR` 极坐标曲线/散点；`TERNARY` 三元相图自绘三边刻度与顶点标签；`SMITH` 圆图阻抗 `R+jX` 或 Γ 输入，等阻/等抗圆网格 | mpl（auto 自动路由，已验证） |
| `NONLINEAR_FIT` / `ENVELOPE` / `RANK` | 非线性拟合 / 包络 / 排序 | `NONLINEAR_FIT` 用 `fit_model`：`gauss`/`lorentz`/`exp`/`biexp`/`logistic`/`poly2`/`poly3`/`linear`（`models.fit_nonlinear`，报 R² 与拟合参数）；`ENVELOPE` 多曲线上下包络带；`RANK` 排序/哑铃/名次变化 | mpl（auto 自动路由） |
| `MH` | `磁滞`, `m-h`, `磁化强度` | 磁化强度 M vs 磁场 H 回线 + 自动原点附近局部放大插图（放右下角空白区） | mpl（auto 自动路由） |
| `BAND_DOS` | `能带`, `band structure`, `dos` | 左半画沿高对称 k 路径的多条能带（`band_y_cols` + `k_labels` 标 Γ/X/M 竖线），右半画对应能量区间态密度 `DOS`（`dos_x_col`, `dos_y_cols`） | mpl（auto 自动路由） |

## 五、参数 overrides 速查（传给 `--overrides` JSON 或 manifest `overrides`）

- 选列：`x_col`（列名或原始列序号）、`y_cols`（列表）；分组曲线列名提示：`x_hint`、`y_hint`。
- 平滑：`smooth`（默认 `false`）、`smooth_method`（`"savgol"` 默认 或 `"gaussian"`）、`smooth_window_frac`（默认 0.004 即 0.4% 跨度窗口）。
- 应力应变百分化：`x_scale_percent`（分组曲线在 `cli.py` 中自动按应变中位最大值判断：`<20` 判为小数应变并 ×100 转为 %，`>=20` 判为已是百分数保持原值；显式传 `true`/`false` 可覆盖）。
- 轴范围与格式：`xlim: [a,b]`、`ylim: [a,b]`、`log_x`、`log_y`、`reverse_x`、`xlabel`、`ylabel`、`y2label`、`font_pt`、`height_mm`、`width_mm`、`dpi`、`colors`（色值数组）。
- 图例与标注：`legend`（`true`/`false`/`null` 自动）、`legend_loc`、`legend_above`、`legend_labels`、`panel_label`、`corner_text`（单图左上角小字，如样品编号）、`annotate_peak_marker`（默认 false）。

> ⚠️ **已知单位边界（接手者务必遵守）**：用户真实文件 `水凝胶(1)/1.csv` 的 `应变` 列数值是 **0–9.906（小数应变）**，所以乘 100 后横轴才是 0–990.6 %（且 `DOCX` 报告里断裂伸长率 990.60% 对应应变 9.906）。若换用另一台直接导出百分数 0–990 的拉伸机 CSV，必须设 `x_scale_percent: false`。

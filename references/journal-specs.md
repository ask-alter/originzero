# 期刊图形规范库（2026-12-27 复核修正版）

> 机器可读版本见 `assets/journal_specs.json`。旧版两处官方规则错误已修正：ACS 最终字号官方下限是 **4.5 pt**（不是 8–10 pt），灰度分辨率官方是 **600 dpi**（彩色 300、线稿 1200）；Nature 面板标签是 **8 pt 加粗小写 `a, b, c`**（不是 10 pt 大写），线宽 **0.25–1 pt**。投稿前请以目标期刊最新 Author Guidelines 为准。

## 一、核心尺寸、字号、面板标签与分辨率速查

| 期刊 | 单栏宽 | 1.5 栏宽 | 双栏宽 | 正文字号区间 | 字体 | Panel 标签 | 分辨率要点 |
|---|---|---|---|---|---|---|---|
| Nature | 89 mm | 120–136 mm | 183 mm | 5–7 pt | Arial / Helvetica | **8 pt 加粗小写 `a, b, c`** | 矢量 PDF/EPS/AI（TrueType 42 嵌入，不转曲）；照片 ≥300（推荐 450），组合 600 dpi |
| Science | 57 mm (5.7 cm) | 121 mm | 121 / 184 mm | ≈7 pt，≥5 pt | Helvetica 优先 / Arial | **10 pt 加粗大写 `A, B, C`** | ≥300 dpi；线宽 ≥0.5 pt |
| Cell Press | 85 mm | 114 mm | 174 mm | 6–8 pt | Arial | 大写粗体字母 | 彩色/灰度 ≥300（黑白照片 ≥500），线稿 ≥1000 dpi |
| ACS | 82.55 mm (3.25 in；官方上限 240 pt ≈ 84.67 mm) | — | 177.8 mm (7 in；300–504 pt) | **≥4.5 pt**（常用 5–7 pt） | Arial / Helvetica | 加粗字母 | **线稿 1200 dpi、灰度 600 dpi、彩色 300 dpi、组合 600 dpi**；线宽 ≥0.5 pt |
| Elsevier | 90 mm | 140 mm | 190 mm | ≥4.5 pt（常用 6–8 pt） | Arial / Helvetica | 粗体小写 `a, b` | 半调 300，组合 500，线稿 1000 dpi |
| RSC | ≈83 mm | — | ≈170 mm | 6–8 pt | Arial / Helvetica | 粗体小写 | 线稿 600，半调 300，组合 600 dpi |
| Wiley | ≈90 mm | ≈140 mm | ≈180 mm | 5–8 pt（统一） | Arial / Helvetica | 粗体小写 | 半调 300，组合 500，线稿 600–1200 dpi |

官方来源记录：
- **ACS**：JACS / ACS Author Guidelines “Appendix 2: Preparing Graphics”（已直接抓取核实）：单栏最大 240 pt、双栏 300–504 pt、最大深度 660 pt（含图注）；最终字号 ≥4.5 pt；线宽 ≥0.5 pt；线稿 1200 dpi / 灰度 600 / 彩色 300；要求色盲可访问性（不单独依赖颜色表达信息，建议符号/文字/线型辅助）。
- **Nature**：Nature Research Figure Guide / Preparing figures（本机网络访问 nature.com 返回 503，经两份核对官方来源的整理页交叉核实）：89/183 mm、5–7 pt Arial/Helvetica、8 pt 加粗小写 panel 标签、线宽 0.25–1 pt、PDF 文字不转曲（matplotlib `pdf.fonttype=42` 正好满足）。
- **Science / Cell Press**：同见 `assets/journal_specs.json` `_meta.sources`。

## 二、默认选择规则（用户未指定期刊时）

- 默认按 **Nature** 规格：单栏 89 mm、双栏 183 mm、字号 6–7 pt、Arial、矢量 PDF 优先、位图 TIFF 450 dpi。
- 多面板组合图默认双栏宽（Nature 183 mm / ACS 177.8 mm）；单幅谱图或单试样拉伸用单栏。
- **不要在图内加英文标题**（如 “Specimen 2”）。期刊惯例是标题写在 Caption 里，图内用 `(a)(b)` 或图例/曲线旁标签区分。需要标注单个样品编号时优先用 `corner_text` 小字或不加。

## 三、Origin 页面与字体真实设置（2024 实测）

- 页面单位：`page.unit=3` 才是 **mm**（1=inch，2=cm——旧版写 `page.unit=2` 把 89 mm 设成了 89 cm！）。
- `page.width` / `page.height` 单位是 **dots**：`page.width = width_mm / 25.4 * page.resx`（本机 `page.resx = 600`）。
- 深色模式强制关闭：`page.nodark=1;`。
- 字号防图层缩放：设置图层几何前先设 `layer.fixed=1;`（否则手动改 layer 宽高后字号被乘缩放系数）。
- 刻度标签字体与字号：`layer.x.label.font=font(arial); layer.x.label.pt=7;`（左/下）；对 `layer.y` 同理。顶/右不要显示数字标签。
- 坐标轴标题不要用 `label -f Arial;`（`label -f` 是新建标签的选项，不带文本会出错或塞空标签）；统一用 COM 文本对象设置（见 `origin-recipes.md`）。

## 四、导出规则（硬性）

1. **首选矢量** PDF / EPS；matplotlib 导出设 `pdf.fonttype=42`、`ps.fonttype=42` 嵌入 TrueType 而不转曲。
2. Origin 矢量 PDF 用 `gp.save_fig(pdf, type='pdf')` **不传 width**（传像素 width 会把 PDF 物理页面放大！）。默认导出边距使 89 mm 页实测约 89.25 mm（偏差 0.28%，QC 容差 ±1.5% / ±0.6 mm）。
3. Origin 位图 TIFF/PNG 用 `gp.save_fig(path, type='tif'/'png', width=px)`，其中 `px = round(width_mm/25.4*dpi)`，导出后用 PIL 按 `真实像素 / 物理尺寸(in)` 写入 dpi 元数据（Origin 默认写 300 dpi 元数据，不写修正会虚报/误报 dpi）。
4. 工程保存用 **`op.save('xxx.opju')`**（Origin 2024 原生工程；本机 `op.save('*.opj')` 内部报错）。
5. 严禁只改 dpi 数字虚标分辨率；`qc.py` 会同时核对像素反算 dpi 与元数据声明 dpi。

## 五、线宽与配色

- 坐标框线宽：Nature 官方 0.25–1 pt，本技能默认 `0.8 pt`；数据线默认 `1.0–1.2 pt`；拟合虚线 `1.2–1.3 pt`；参考竖线 `0.6 pt` 浅灰。
- 刻度线：主刻度长 ~2.6 pt、次刻度 ~1.4 pt，刻度朝内，四边框，左右/上下四边均有内刻度但仅左/下显示数字。
- 配色：默认 Okabe-Ito / 低饱和配色；曲线数 >6 时切换 Paul Tol 10 色避免近似蓝紫难辨；热图默认 `viridis`，禁 jet。

# 文献驱动视觉规范手册（真实文献原图学习笔记，非凭空规则）

> 编写时间：2026-12-27。方法：通过 Europe PMC API 检索 `OPEN_ACCESS:Y AND JOURNAL:"Nat Commun"` 近年的材料/水凝胶/表征/电化学论文，下载其 JATS XML 全文与 **31 张 PMC 官方 CDN 高清原图**，结合用户本地已有的 Advanced Functional Materials 论文全文 PDF（Dang et al., *Injectable Self-Healing Biomass-Based Hydrogel Bioadhesive Integrating Skin Bioelectronics and Regenerative Wound Healing*, Adv. Funct. Mater., DOI: `10.1002/adfm.202530332`，含 FTIR/XPS/TGA/DSC、拉伸、粘附、传感多面板原图）逐图视觉精读，再对照官方 Author Guidelines 落地为可执行参数。
>
> 精选的 8 张未修改原图范例与完整 DOI/许可证/图注映射存放在 **`references/literature/`**（见 `corpus_manifest.json`）。当某类图拿不准排版风格时，agent 可用图像查看工具读取对应范例 PNG 对照构图（注意：范例仅作风格参考，严禁当作自己的数据使用，转发或改作须遵守各自 CC 许可证，含 CC BY-NC-ND 4.0 的图不得改作后再分发）。

## 一、学习语料清单（7 篇 Nature Communications 开放获取论文 + 1 篇本地 AFM）

1. *Composites of covalently linked lignin and cellulose from one-step...* (ESLFP), **Nat Commun** (2026), DOI: `10.1038/s41467-026-77206-8`, PMC13522584（**CC BY 4.0**）。Fig. 6 为拉伸应力-应变 + 拉伸强度/模量误差棒柱图 + 湿态力学；Fig. 3 为配方力学对比。
2. *A versatile and simple rectangular-topology strategy enables...* (RN hydrogel), **Nat Commun** (2026), DOI: `10.1038/s41467-026-76723-w`, PMC13612819（CC BY-NC-ND 4.0）。Fig. 3 为 FTIR 谱 + 压缩/拉伸应力-应变 + 模型参数同框（`exemplar_02`）；Fig. 4 为力学、溶胀、疲劳与文献基准散点对比（`exemplar_03`）。
3. *Controlled crosslink cleavage and phase separation enable...* (PVANB hydrogel), **Nat Commun** (2026), DOI: `10.1038/s41467-026-78658-8`, PMC13752301（CC BY-NC-ND 4.0）。Fig. 3 为不同网络重构状态的拉伸曲线、强度/模量统计与界面性能（`exemplar_04`）。
4. *Photoreversible defect complexation dynamically modulates...* (UiO-67 MOF 光调控), **Nat Commun** (2026), DOI: `10.1038/s41467-026-78352-9`, PMC13754871（**CC BY 4.0**）。Fig. 2 为 FTIR 确认谱、吸附等温线等（`exemplar_07`）；Fig. 4 为 Zr 3d 多状态 XPS 分峰（`exemplar_05`）；Fig. 5 为 C 1s 多条件 XPS（`exemplar_06`）。
5. *Strong hydrogels through precisely oriented crystallization*, **Nat Commun** (2026), DOI: `10.1038/s41467-026-79005-7`, PMC13873915（**CC BY 4.0**）。Fig. 2 为 FTIR 峰位漂移表征；Fig. 3 为高强水凝胶拉伸应力-应变可调性 + 强度/断裂伸长率柱状误差棒图（`exemplar_08`）。
6. 其余检索下载学习但仅纳入本地大语料库（未打包）的论文：PMC13620139（DOI 前缀 10.1038/，含电势-容量曲线与对应原位 FTIR 联图 `Fig. 5`）、PMC13627723（含 Raman/XPS 光谱与电化学表征）。XML 与图注均在本地语料库目录。

## 二、从原图中提炼的具体视觉范式 → 代码参数映射

### 2.1 全局排版与多面板（所有范例一致）
- **图内绝对没有 “Sample A / Specimen 2” 式标题**：解释放图注，子图左上角放 panel 字母。本技能 `title` 默认空，`--split-curves` 不再写 `Specimen X`；`panel_label` 按期刊自动大小写与字号（Nature `8 pt` 粗体小写 `a`）。
- **紧凑栅格 + 强对齐**：NC 多面板图子图紧密排列、边框严格对齐，子图之间不过度留白，panel 字母统一在左上角。本技能 matplotlib 边距用渲染器实测外伸宽度做闭环自动拟合（`pad_mm≈2 mm`），多列间距 `wspace` 按左右标签外伸自适应；不用 `bbox_inches='tight'` 保证物理宽度精确。
- **四边框 + 内刻度是材料/化学类顶刊主流**：在 AFM 与 NC 拉伸/光谱面板中，四边框闭合、刻度朝内最常见；左右只留数字、上下右不挂数字标签。本技能两引擎统一采用此配置。
- **字号比例**：在最终印刷宽度下刻度 5–7 pt（Nature）或满足 ≥4.5 pt（ACS），panel 标签略大一号加粗，图内注释与刻度同级或略小 0.5 pt；不要让标注喧宾夺主（XPS 峰标签 6 pt 左右在 89 mm 宽图上清晰不拥挤）。

### 2.2 拉伸/压缩应力-应变与力学统计（PMC13522584 Fig.6、PMC13612819 Fig.3–4、PMC13752301 Fig.3、PMC13873915 Fig.3、AFM Fig.2）
- **横轴多用 `Strain (%)`**（高强水凝胶可达 800–1000% 或更大；某些脆性/塑料到几个 %），纵轴 `Stress (MPa)` 或 `Tensile stress (MPa)`，起点 `(0,0)`。
- **保留真实曲线质感与末端断裂陡降**：已发表曲线能看到原始噪声（不画成过度光滑的抛物线），断裂处竖直跌落是物理特征。→ 代码默认 `smooth=False` 保留全部原始采样点，不用固定点数抽样丢细节；需要平滑时用统一物理 X 步长 + 低阶 SG，且隔离断裂骤降段，σM 和断裂伸长率永远从原始数据算。
- **多条配方曲线叠加对比用图例或清晰色标**；同系循环拉伸（第 1 次、第 10 次、第 50 次）可用**同色深浅渐变**（如 `cycle_colormap` 自定义传 `colors`）；不同配方曲线用蓝/橙/青绿等对比色，低强度几条曲线挤在一起时可加**局部放大插图**或拆多面板。
- **强度/模量/伸长率柱图**：柱子颜色与对应力学曲线颜色一致，配黑色 T 型误差棒；现代材料图常叠加个体数据散点。→ 本技能 `BAR` 默认 `mean ± SD` + 黑散点叠加，柱颜色支持显式传入与曲线一致，Y 轴从 0 开始。

### 2.3 FTIR / 光谱谱图（PMC13754871 Fig.2、PMC13873915 Fig.2、AFM Fig.1b、RN Fig.3）
- **X 轴反向**：高波数在左（4000）低波数在右（500/400/650）。本技能 FTIR 强制反向且幂等不会二次翻转。
- **纵轴 `Absorbance` / `Transmittance` / `Intensity (arb. units)` 标清一种物理量**，不能列名叫 Transmittance 图内却写 Absorbance。代码提供 `auto_ftir_absorbance` 自动把透过率物理转换为 Absorbance 并标明。
- **堆叠方式**：多条谱归一化后垂直均匀错位（baseline offset），**样品名直接标在谱线左端/右端旁边的空白处**，不使用大而笨的图例框；堆叠的 Y 数值刻度常隐藏或只作相对参考。→ 代码 `stack_normalize=True`、首条基线偏移为 0、`stack_y_numbers=False`、曲线旁白色底衬小标签（`label_x_frac` 控制横向位置）、图例自动关闭。
- **峰位辅助线**：用**贯穿谱区的浅灰竖虚线**标共同吸收峰（如 O–H ~3380–3430、C=O/C–N ~1630、C–O–C ~1060–1080），辅以峰位数字或官能团缩写（如 `C=O`、`C–O`），峰位移动（红移/蓝移）一眼可读。→ 代码自动从各曲线平均归一化谱找 5 个以内共同显著峰画浅灰虚线，`guide_labels=True` 时把波数值直接对准各自虚线横向位置、只按竖向层错位避免重叠。

### 2.4 XPS 窄谱分峰（PMC13754871 Fig.4 Zr 3d、Fig.5 C 1s、AFM Fig.1c–g）
- **原始数据 vs 拟合包络**：原始数据是密集的黑灰细点/点线，总包络（Envelope）用深色实线穿过分点轮廓；分峰子组分用**柔和粉彩（pastel）填充色块**，透明度约 0.5–0.6，重叠区域自然叠深；基线平滑贴底（Shirley）。
- **多状态展示**：不同光照/处理状态的窄谱常做成 **a–d 小多面板**（各自有自己的轴标题和组别名小标注）或纵向堆叠，不在单图里堆 10 条 XPS 峰。
- **峰位与化学态标注**：用峰位数值（如 `188.04`、`284.8 eV`）或“化学态名 + 数值”放在对应子峰上方；标签较多时可用顶部小图例列出组分名。→ 本技能 `_draw_xps_narrow`（mpl）与 `_xps_native_clean`（Origin）统一画：开放式原始圆点（约 70 点抽稀显示，全点参与拟合）+ 黑色总包络实线 + 点线基线 + 半透明彩色子峰 + 上方两行短标签（化学态名/结合能）自动水平防碰撞展开；全局联合拟合 R² 直接由数据算出并显示在左上角（可 `show_fit_stats: false` 关闭）。
- **实用建议**：真实 XPS 重叠肩峰多，自动寻峰可能把两个近邻峰合成宽单峰。只要用户提供 `peak_centers: [284.8, 286.2, 288.6]` 和 `peak_labels: ["C–C", "C–O", "O–C=O"]`，拟合最稳、最符合 XPS 化学先验。分峰数量和每个组分的物理归属必须由用户核对，禁止把算法自动分出的峰数当成确定的化学态结论。

### 2.5 原位光谱与结构-性能对照（PMC13620139 Fig.5、PMC13754871 Fig.2）
- 原位 FTIR 常与电位-容量曲线上下/左右配对（如 `a` 充放电曲线、`b` 对应电压节点的原位红外），同电位位置用虚线连接或相同色标时间轴。可用本技能 `panels`（`MULTI_PANEL`）在双栏宽下拼成多面板组合，保持各面板字号一致。

## 三、期刊官方规范核查记录与边界
- **ACS 官方 PDF 指南（已直接抓取原文核实）**：线稿 1200 dpi / 灰度 600 dpi / 彩色 300 dpi；单栏最大 240 pt（3.33 in，常用 3.25 in = 82.55 mm），双栏 300–504 pt；最终字号不小于 4.5 pt，Arial/Helvetica，线宽 ≥0.5 pt；强调不能只靠颜色区分信息（色盲友好：颜色 + 符号/文字/线型）。
- **Nature**：官网直连在当前网络 503，经两份整理官方指南的来源交叉核对：89 / 120–136 / 183 mm、5–7 pt Arial/Helvetica、8 pt 粗体小写 `a, b, c`、线宽 0.25–1 pt、文字 TrueType 42 嵌入不转曲、主图矢量 PDF/EPS/AI。
- **如实说明**：原图中的字号绝对 pt 是视觉估计（文献原图本身画幅宽度不一），所以精确 pt、mm、dpi 一律以官方指南与 `journal_specs.json` 为准；文献原图用于学习**图型组织、标注方式、曲线/符号/填充搭配与信息层级**。

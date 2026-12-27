# originzero

技能作者 **ask** · v3.1 · [MIT](LICENSE)

**用自然语言或命令行，把实验数据批量绘制成科研图。** 支持 Origin 2024 和 Matplotlib 两种绘图引擎，可导出 PDF、TIFF、PNG。原生 Origin 路径还会生成可编辑的 `.opju` 工程。

项目面向材料、化学、电化学和高分子研究。你可以把它作为 AI 智能体的 Skill 使用，也可以直接运行 Python 脚本。

> 例如，把三组水凝胶的拉伸数据画在同一张图上，按 Nature 单栏宽度排版。横轴用应变（%），纵轴用应力（MPa），保留原始数据点。请交付可编辑的 Origin 工程和矢量 PDF，并告诉我哪些检查需要人工复核。

## 能画哪些图？

v3.1 注册了 **53 类图型**，其中 **25 类**有原生 Origin 绘制路径。可用 `python scripts/cli.py list-kinds` 查看当前版本的完整清单。

| 研究场景 | 代表图型 |
| --- | --- |
| 力学与功能材料 | 应力–应变、疲劳、光电流、I–V |
| 电化学与电池 | CV、GCD、Nyquist、Bode、循环容量与效率双轴图 |
| 光谱与结构表征 | XRD 堆叠、XPS 全谱与窄谱、FTIR、Raman、UV–Vis、PL |
| 光学与热分析 | Tauc、TRPL、TGA/DTG、DSC、Arrhenius |
| 孔结构与物性 | BET、BJH、粒径分布、磁滞回线、介电频谱、能带与态密度 |
| 统计与拟合 | 柱形图、箱线图、小提琴图、散点拟合、非线性拟合 |
| 组合与空间绘图 | 局部放大、多面板、热图、等高线、三维曲面、极坐标、三元图、Smith 图 |

## 让智能体安装

> 请从 GitHub 仓库 https://github.com/ask-alter/originzero 安装 originzero 技能，使用 main 分支根目录，按下方说明安装绘图依赖，并运行 `python scripts/cli.py list-kinds` 验证安装。

手动安装可[下载 ZIP](https://github.com/ask-alter/originzero/archive/refs/heads/main.zip)，解压后把 originzero-main 改名为 originzero，放入智能体的 skills 目录，确保入口为 `skills/originzero/SKILL.md`。

## 快速开始

在包含 `SKILL.md` 和 `scripts/` 的项目根目录执行以下命令。示例使用 Python 3.11。

### 1. 安装依赖

```bash
python -m pip install numpy scipy pandas matplotlib pillow pymupdf
```

读取 `.xlsx` 文件时另装 `openpyxl`。使用原生引擎时，需要在 Windows 上安装可正常启动的 Origin 和对应的 Python 接口。

```bash
python -m pip install originpro
```

如果使用支持本地 Skill 的智能体，将整个 `originzero` 目录放入该工具的技能目录，保留 `SKILL.md`、脚本和资源文件的相对位置。在智能体实际调用的 Python 环境中安装依赖。

### 2. 绘制第一张图

将以下模拟数据保存为项目根目录下的 `swelling.csv`。第一列是时间，后两列是两个样品的溶胀率。

```csv
Time (h),Sample A,Sample B
0,0,0
1,42,30
2,68,51
4,89,73
6,97,84
8,100,90
```

使用 Matplotlib 绘制单栏图，这一步只需要 Python 环境。对这组只有六行的数据，`detect` 会建议散点图。示例用 `--kind LINE` 明确指定折线图，以展示随时间变化的趋势。

```bash
python scripts/cli.py render swelling.csv --kind LINE --journal Nature --column single --engine mpl --out figures
```

在 `figures/` 中查看 `swelling.pdf`、`swelling.tif` 和 `swelling.png`。要指定纵轴单位、复用配色或批量处理，可使用下面的 JSON 配置。

### 3. 指定坐标轴与批量绘图

将以下内容保存为 `manifest.json`。示例复用同一份数据，分别生成单栏和双栏图。

```json
{
  "journal": "Nature",
  "items": [
    {
      "file": "swelling.csv",
      "kind": "LINE",
      "stem": "swelling_single",
      "column": "single",
      "overrides": {
        "xlabel": "Time (h)",
        "ylabel": "Swelling ratio (%)",
        "colors": ["#0072B2", "#D55E00"]
      }
    },
    {
      "file": "swelling.csv",
      "kind": "LINE",
      "stem": "swelling_double",
      "column": "double",
      "overrides": {
        "xlabel": "Time (h)",
        "ylabel": "Swelling ratio (%)",
        "height_mm": 90
      }
    }
  ]
}
```

```bash
python scripts/cli.py batch manifest.json --engine mpl --out batch_out
```

每项任务的 `file` 相对于清单所在目录解析。`stem` 是输出名，同一批次需保持唯一。运行结束后查看 `batch_out/batch_report.json`，其中记录每张图的实际引擎、输出路径、质量检查和回退原因。

## 如何选择绘图引擎？

| `--engine` | 适用场景 | 行为 |
| --- | --- | --- |
| `auto` | 希望自动选择可用路径 | 优先尝试已注册的原生图型。原生不可用、超时或 QC 失败时回退到 Matplotlib |
| `origin` | 必须交付可编辑的 Origin 工程 | 严格使用原生引擎，失败时报告原因 |
| `mpl` | 跨平台绘图、在服务器批量导出 | 使用 Matplotlib，生成 PDF、TIFF 和 PNG |
| `both` | 对比两套渲染结果 | 分别输出到 `origin/` 和 `mpl/` 子目录 |

需要可编辑工程时，运行以下命令，并检查输出中的 `qc_status` 和 `files`。

```bash
python scripts/cli.py render swelling.csv --kind LINE --engine origin --out editable --json
```

自动模式请以报告中的 `engine_used` 和 `files` 为准。原生尝试失败后，目录中可能留有该次尝试生成的工程。批处理清单如果设置了顶层 `engine`，该值优先于命令行参数。

## 期刊预设与质量检查

内置 Nature、Science、Cell Press、ACS、Elsevier、RSC、Wiley 七组预设。支持 `single`、`1.5`、`double` 三种栏宽选项，也可以按目标期刊要求指定物理尺寸和分辨率。

```bash
python scripts/cli.py list-journals
python scripts/cli.py detect swelling.csv
python scripts/cli.py plan swelling.csv --kind LINE --journal Nature --column single
```

自动检查覆盖 PDF 页面尺寸、字体资源、部分文字越界、位图像素和 DPI、空白图以及原生工程文件是否存在等项目。报告使用 `PASS`、`WARN` 和 `FAIL` 标记结果。

**投稿前请按最终排版尺寸复核图件。** 尤其要检查图例是否遮挡数据、单位与误差棒定义是否正确、拟合模型是否适用，以及目标期刊对线稿、组合图和照片的具体要求。原生 PDF 的文字重叠检查有限，建议逐张打开 PNG 查看。

## v3.1 的主要修复

- **XPS** 修正降序和乱序结合能数据的拟合曲线错位，保持峰位与化学状态标签对应。
- **拟合失败处理** XPS 和 TRPL 优化失败时明确报错，防止把初始猜值当作拟合参数。
- **EIS** 区分频率列和阻抗列，修正多组虚部符号及缺失值对齐。确认模型后可在 Matplotlib 中启用 `fit_randles`。
- **Origin 文字上划线** 清理导出 PDF 中符合特征的异常装饰线，再由同一 PDF 生成 TIFF 和 PNG。需要保留有意设置的上划线时，在 `overrides` 中设置 `"preserve_overlines": true`。从 Origin 工程手动重新导出时仍可能出现横线。
- **批处理与 QC** 拦截重复输出名、空结果和缺失文件，并检查两个方向的 DPI 及 PDF 字体资源。

## 测试范围与已知限制

v3.1 在 Windows、Origin 2024（10.1.178）环境下使用 56 个合成用例测试，覆盖 53 个注册图型，采用 Nature 预设。

| 测试路径 | 机器检查结果 |
| --- | --- |
| Matplotlib | 56/56 通过 |
| 原生 Origin | 25/25 生成工程，16/25 通过严格 QC |
| Auto | 56/56 通过，其中 16 张使用 Origin，40 张使用 Matplotlib |

9 个原生用例的 PDF 包含 Type 3 字形，触发了可编辑字体检查。上述结果来自指定环境和样例，人工目视复核覆盖部分代表图件。真实仪器数据的列结构、单位和拟合假设仍需确认。

## 项目导航

- [Skill 使用说明](SKILL.md)
- [图型选择与数据格式](references/figure-routing.md)
- [期刊参数配置](assets/journal_specs.json)
- [配色配置](assets/palette.json)
- [绘图风格与质量检查](references/style-and-qc.md)
- [模拟数据与批处理示例](examples/demo_batch.py)

## 反馈问题

提交 Issue 时，请附上最小可复现数据、运行命令或 JSON 清单、Python 与 Origin 版本，以及出错图件或 QC 记录。涉及未发表实验结果时，可用能复现问题的模拟数据代替。


## 许可与出处

项目原创代码和文档采用 [MIT 许可证](LICENSE)，Copyright (c) 2026 ask。

[文献示例图](references/literature/exemplars)的版权归原权利人所有。每张图片沿用对应论文的 CC BY 4.0 或 CC BY-NC-ND 4.0 许可，详见[来源、图号、DOI 及许可清单](references/literature/corpus_manifest.json)。

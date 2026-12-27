# Origin 原生自动化配方：originpro API ↔ LabTalk（2024 实测验证版）

> 本文件替代旧版所有未经验证的写法。以下每一条都经过本机 Origin 2024（10.1.178）实测或官方文档核对。
> **旧版严重错误清单（禁止再犯）**：
> - ❌ 文本/图例改完后执行 `doc -u;`：`doc -u` 会重建已删模板标签并恢复图例默认黑框。只用 `page.nodark=1;`。
> - ❌ `legendupdate mode:=0;`：`mode:=0` 显示的是 Comment 字段且会带框。正确是 `legendupdate update:=reconstruct mode:=lname;` 再设 `legend.background=0;`。
> - ❌ 任何 X-Function 加 `-d`（如 `legendupdate -d;`）：`-d` 弹交互对话框，COM 无界面直接卡死。
> - ❌ COM `LT_execute` 里写 `ogl:=<new template:=...>`：角度括号新建语法在 COM 下静默失败；改用 `op.new_graph` 预建或 `newpanel` + `ogl:=[name]k!`。
> - ❌ 右 Y 叠层设 `layer.color=1`（纯黑底盖住左曲线）：透明底是 `layer.color=0`。
> - ❌ `page.unit=2; page.width=89;`：2 是 **cm**，且 `page.width` 单位是 **dots**。正确是 `page.unit=3` + `page.width = mm/25.4*page.resx`。
> - ❌ `gl.add_plot(wks, xcol, ycol)`：`originpro` 参数顺序是 **`add_plot(wks, coly, colx)`（先 Y 后 X）**。写反会导致 X/Y 颠倒。
> - ❌ `layer.x.ticksDir`、`layer.x.showAxis`、`layer.x.majorTickDir`：属性名不存在。正确见下表。
> - ❌ `label -f Arial;`：`label` 是“创建文本标签”命令，`-f` 不带 message 用法错误。字体必须设在具体标签或轴 label 对象上。
> - ❌ `layer.x.reverse=1`：2D 图反向轴用 `layer.sauto=0` 后令 `layer.x.from > layer.x.to`（例如 4000 → 500）。
> - ❌ `gp.save_fig(pdf, type='pdf', width=px)`：传像素 width 会放大 PDF 物理页面尺寸（89 mm 被放大成 135 mm）。PDF 不传 width。
> - ❌ `op.save('x.opj')`：本机 Origin 2024 的 `originpro` `op.save` 对 `.opj` 抛内部错误，对 **`.opju`** 正常返回 True。
> - ❌ 直接用 `op.lt_exec(...)` 后不激活图窗：建完 workbook 后激活窗口是表格，`op.lt_exec` 作用在错误窗口上。必须先 `gp.activate()` + `op.lt_exec(f"win -a {gname}")` 再执行，且**逐条或小批执行并检查返回值**（多语句链中一条失败后续会被中止）。

## 一、会话与生命周期（防卡死、防孤儿进程）

- **一切 Origin COM 调用必须在隔离子进程里运行**（本技能 `engine_origin.py --worker`），并设置超时。
- 仅按 worker 的进程树处理超时。其他会话可能由用户或并发任务创建。
- 正常结束调用 op.exit()，异常时检查独立 COM 残留。
- 批量任务在**同一个 Origin 会话**里循环建图，每出完一张保存 `.opju` 后调用 `gp.obj.Destroy()` 与 `wb.obj.Destroy()` 销毁本图页和工作簿——既快，又保证每个 `.opju` 只包含当前这一张图。
- `op.set_show(False)` 隐藏窗口运行；`page.nodark=1` 强制浅色模式白底（实测四角像素 RGB 255,255,255）。

## 二、已验证的页面与坐标轴属性表

| 目标 | 正确 LabTalk（激活目标图窗后执行） | 备注 |
|---|---|---|
| 页面单位 mm | `page.unit=3;` | 1=inch, 2=cm, 3=mm |
| 页面宽高（mm） | `page.width=2102.36; page.height=1771.65;` | dots = mm/25.4*resx（resx 通常 600） |
| 禁止深色反色 | `page.nodark=1;` | 背景纯白 |
| 图层位置/尺寸（页面 %） | `layer.unit=1; layer.left=20; layer.width=74; layer.top=8; layer.height=76;` | `layer.top` 从页面顶部往下量；改尺寸前先设 `layer.fixed=1` 防字号缩放 |
| 禁止自动重标定 | `layer.sauto=0;` | 防止添加标签或改变 limits 时坐标被重置 |
| 刻度朝内 | `layer.tickstyle=2;` 及 `layer.x.ticks=5;`（`1`=major in + `4`=minor in） | 旧版 `ticksDir` 无效 |
| 次刻度数量 | `layer.x.minorTicks=4;`（对 `x, y, x2, y2` 分别设） | 4 个次刻度 = 5 等分；对数轴或 0–10 刻度按跨度合理设置 inc |
| 四面框线但仅左/下显示数字 | `layer.x.showAxes=1; layer.y.showAxes=1; layer.x.opposite=1; layer.y.opposite=1;` | 四面都有内刻度线，数字只在左/下 |
| 轴框线宽 pt | `layer.x.thickness=0.8;`（`y`, `x2`, `y2` 同理） | 单位 pt |
| 刻度标签字体字号 | `layer.x.label.font=font(arial); layer.x.label.pt=7;`（`y` 同理） | `label.pt` 单位 pt；`font(arial)` 返回字体表索引 |
| 隐藏某轴刻度数字 | `layer.y.showlabel=0;` | 堆叠谱隐藏无物理意义的偏移后 Y 数值，保留刻度线 |
| 反向 X 轴 | `layer.sauto=0;` 后 `layer.x.from=4000; layer.x.to=500; layer.x.inc=500;` | 高波数/高结合能在左 |
| 对数 Y 轴 | `layer.y.type=2;`（`1`=linear, `2`=log10） | 先设 `type=2` 再设正值 `from/to` |
| 自定义刻度步长 | `layer.x.inc=500; layer.y.inc=1;` | |
| 右侧第二 Y 轴图层 | `gl2 = gp.add_layer(2);` | 返回的 `GLayer` 设为透明背景 `color=0`、匹配主层 `left/top/width/height`、`x.showAxes=0`（不重复画底轴刻度）、`fixed=1`；标题对象名是 `yr` |

## 三、绘图与数据写入（originpro 官方 API）

```python
import originpro as op
op.set_show(False)
wb = op.new_book()
wks = op.new_sheet('w', 'data')
wks.from_list(0, x_list, lname='X')           # 返回列索引
yc = wks.from_list(1, y_list, lname='Sample A')  # Y 列索引（由 add_col 自增管理最稳）

gp = op.new_graph(lname='Fig1')
gname = gp.obj.Name
gp.activate()
gl = gp[0]
gl.add_plot(wks, coly=yc, colx=0, type='l')   # 位置参数顺序是 (wks, coly, colx)！type: 'l','s','y','c'
gl.rescale()
```

- 绘出的 `Plot` 对象 `p`：`p.color = '#0072B2'`；散点符号 `p.symbol_kind`（1 方块 / 2 圆等）、`p.symbol_size`（约 4–5 为清晰空心圆尺度，需按实测微调）、空心 `p.symbol_interior = 2`。
- 线宽与线型（用**该层 COM 对象**设置，`nplot` 从 1 开始）：
  `gl.obj.SetNumProp('plot1.line.width', 1.2)`（**单位 pt**，实测 PDF 线宽就是 1.2 pt）；
  `gl.obj.SetNumProp('plot1.line.style', 2)`（1 实线，2 虚线，3 点线）。
- 双 Y 图层绘图前先 `target_gl.activate()` 再 `target_gl.add_plot(...)`。
- 竖直参考线：优先用 `gl.add_line(x1, y1, x2, y2)`（自动 `attach=2` 数据坐标），返回 `Line` 对象可设 `.color`、`.width`、`.type`。

## 四、文本标注与图例（Unicode 安全、无乱码、纯 ArialMT）

### 4.1 文本对象（轴标题、曲线名、参数框、panel 标签）
Origin 文本**不要通过 LabTalk 字符串传希腊字母/特殊上标**（`LT_execute` 字符串编码会破坏字符），也不要改内置 `xb/yl` 的默认锚点。已验证稳定做法：

1. `o = gl.obj.GraphObjects.Add(2)`（默认坐标 attach 为图层数据坐标，**不要手动 `SetNumProp('x1')` 或 `PutDX/PutDY`**——手动设宽会关闭自动宽度适配导致折行）。
2. 先设初始 `x`,`y`，再 `o.Text = origin_escape_str`（COM `.Text` 属性直接走 Unicode，支持 Origin 转义码）。
3. 必须显式设置 `o.SetNumProp('font', int(op.lt_float('font(arial)')))`、`o.SetNumProp('fsize', pt)`、**`o.SetNumProp('rotate', 0)`（`Add(2)` 默认 rotate 可能非 0！）**、`o.SetNumProp('bold', ...)`。
4. **最后再次 `o.SetNumProp('x', xc)` 和 `o.SetNumProp('y', yc)`**（中心坐标，数据单位）。计算数据坐标时用 `x.from`（屏幕左值，反向轴时 from=4000 即左侧）与 `x.to` 做线性分数插值，就能对正反向轴统一处理。
5. 多行：在 Python 字符串里用**真实 LF 换行符 `\n`**（不是字面 `\\n`；字面 `\\n` 会被画成字母 `n`）。短标签（如化学态名 + 换行 + 数值）两行居中效果最好。
6. Origin 文本转义（直接放在 `.Text` 字符串里）：
   - 上标 `\+(-1)` → `cm\+(-1)` 渲染 `cm⁻¹`；下标 `\-(1)` 或 `\-(\g(t))`；希腊字母 `\g(q)`=θ、`\g(a)`=α、`\g(t)`=τ、`\g(g)`=γ 用希腊映射字母。
   - 颜色：`o.SetNumProp('color', int(op.lt_float('color(r,g,b)')))`。
7. **完成文本标签后严禁调用 `doc -u;` 或导出前 `doc -u;`**（本轮实测重大修正）：`doc -u` 会把模板默认标签 `XB/xt/yl/yr` 重新创建出来、把已删图例默认框样式刷回来，导致重名对象、X 轴标题与刻度重叠、图例重新带黑框！刷新浅色背景用 `page.nodark=1;` 即可。
   - GraphObjects 迭代：`for ob in lay.obj.GraphObjects:`；**文本对象 `GetNumProp('type')` 实测是 `0.0`（不是旧文档说的 2.0）**，内部元数据对象是 `type=3/7` 不可删。删除文本标签用 `del_all_text` 按 `type in (0, 2)` 过滤销毁。
   - 模板标签对象名大小写敏感（3D 模板 `XB` 大写、line 模板 `xb` 小写）：查找标签必须大小写不敏感遍历（`origin_adv.find_obj`）。
   - **log 坐标轴的 mm→数据坐标换算必须用对数空间插值**：`x_pos = exp(log(x_from) + frac*(log(x_to)-log(x_from)))`。线性插值在 log 轴上算出负坐标，会把标题丢出画布外（`origin_adv.mm_to_data` 已实现）。

### 4.2 原生图例边框与排版
旧写法 `legendupdate mode:=0;` **错在两点**：`mode:=0` 对应显示 Comment 字段（不是 Long Name，导致图例文字变成 `u v P`）；`mode:=0`/`reconstruct` 默认会恢复带边框的图例样式。

实测干净配方（已在 10 曲线真实水凝胶合并图、4 曲线多线图全尺寸目视确认**无外框线、无上下横线、文字正确为曲线 Long Name**）：

```python
# 1) 确保曲线列 lname 就是期望显示的样品名（用 canvas.add_col/add_plot 时直接写入 lname）
# 2) 重建链接图例并指定 mode:=lname（mode:=lname 才表示 Long Name；mode:=0 是 Comment！）
lt_graph(op, gp, "legendupdate update:=reconstruct mode:=lname;")
# 3) 设字体字号（Arial，6.5–7 pt）
# 4) 去图例背景/边框的控制属性是 legend.background=0（legend.border / legend.frame 返回 NaN 无效！）
#    必须在 legendupdate 之后设，因为 reconstruct 会重置背景样式：
lt_graph(op, gp, "legend.font=font(arial); legend.fsize=7; legend.background=0;")
leg.obj.SetNumProp("background", 0)
# 5) 设置位置后只做浅色模式声明，绝不调 doc -u：
lt_graph(op, gp, "page.nodark=1;")
```

- **图例定位防压曲线**：多曲线图优先把图例放在**图框正上方外侧**（`engine_origin.set_builtin_legend(..., above=True)`，同时 `set_page_and_layout(..., legend_above=True)` 预留约 20 mm 顶边距）。放框内时用 `loc_frac` 指定确知的空白角并夹紧半宽半高，最终必须全尺寸目视确认不压峰。
- **不要给 `leg.obj.Text` 手动赋值替换字符串**（会破坏 `\l(n)` 句柄链接与替换属性）。
- **PDF 矢量验证**：用 PyMuPDF `page.get_drawings()` 检查图例区域除曲线色标短横线外，没有额外贯穿图例的长横线（`>60 pt` 的长横线应只剩图框上下边线那 2 条）。
- **严禁运行 `legendupdate -d;`**：`-d` 弹出交互式 X-Function 对话框，无界面 COM 会直接卡死等待用户点击。

## 五、导出与工程

使用 engine_origin.py 中的 export_all。expGraph 开启嵌入并按工程物理尺寸导出。origin_text.py 检查文字变换及紧随的装饰线，保留原始文字，清理后由同一 PDF 渲染 TIFF 与 PNG。原生 OPJU 另存，随后销毁本图页和数据簿。图例边框设置和上划线检查分别执行。

## 六、双 Y 误差棒、多面板图层与 COM 建图（v3 新增实测结论）

1. **COM `LT_execute` 下 `ogl:=<new template:=...>` 静默失败**：返回 True 却不建新图。正确做法：`op.new_graph(template=...)` 预建图页后取图名，或 `newpanel col:=1 row:=N` 后用 `ogl:=[gname]层号!` / `lay.add_plot(...)` 灌数据。原生 `STACKED_PANEL` 用 `newpanel col:=1 row:=N`。
2. **原生误差棒必须让误差列带 `axis='E'` 设计**：`wks.from_list(col_idx, sd_vals, lname=..., axis='E')`，再用 `plotxy iy:={wref}!({xcol},{ycol},{errcol}) plot:=200 ogl:=[{gname}]{layer}! legend:=0;` 画该层曲线（普通曲线用 `lay.add_plot`）。稀疏 SD 抽稀时未选点写 `np.nan`（不要写 0）。误差线宽用 plot 属性设置（约 0.6–0.8 pt）。
3. **误差棒图层顺序**：先 `plotxy`/`add_plot` 画完全部曲线 → `rescale()` → `set_xlim/set_ylim` 设定固定范围 → 之后**不再调 `rescale()`**（否则 limits 被重算）。
4. **右 Y 轴图层关键属性**：`layer2.color=0`（**透明底；`color=1` 是纯黑底会盖住左层曲线！**）、`layer2.y.showAxes=2`、`layer2.y.opposite=1`、`layer2.x.showAxes=0`。标题对象名用 `find_obj` 大小写不敏感找（右层常是 `yr` 或 `Y2`）。左右 Y 轴标签与刻度颜色用各自曲线色设置。
5. **Stacked Panel 只底层显示 X 刻度**：`newpanel` 建的层间默认有链接，会同步 `showlabel` 与范围。必须对每个子层先执行 `layerN.link=0;` 断开链接，再设底层外其他层 `layerN.x.showlabel=0;` 与各自独立 Y 范围。
6. **选列防误差列污染**：`_pick_xy`（原生）与 `_pick_x_y_indices`（mpl）默认排除 `models.is_error_col_name` 命中的 SD/Error 列；否则像 `Efficiency SD`（~0.3 数值）会被当成效率主轴画成平线。
7. **原生 log X 刻度陷阱与已知边界**：本机 Origin 完整样式流水线中 Bode 原生 log X 刻度标签会出现混排重叠（且因 Origin PDF 字体 bbox 虚高约 2.3×，`qc.py` 对 Origin 跳过文字重叠检查，造成假 PASS），因此 **`BODE` 不列入 `ORIGIN_SUPPORTED_KINDS`，`auto` 走已验证干净的 mpl Bode（`10^n` 刻度）**；同理 `INSET`、`MULTI_PANEL`、`MULTI_Y` 在 `auto` 走 mpl 并如实标 `engine_used='mpl'`。

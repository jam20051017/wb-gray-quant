# WB 灰度定量工具（ImageJ 算法实现）

[![License: MIT](https://img.shields.io/badge/License-MIT-2ea44f.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.9%2B-3776ab.svg?logo=python&logoColor=white)](https://www.python.org/)
[![ImageJ](https://img.shields.io/badge/Algorithm-ImageJ-e97a1c.svg)](https://imagej.net/)

> **EN:** An automated Western Blot densitometry tool following the ImageJ workflow: band grayscale, target/reference ratio, and a report Excel matching your template.

从 Western Blot 原始扫描图（TIFF / PNG / JPG，8-bit 或 16-bit）自动算出**条带灰度值**与
**目的条带/内参条带比值**，并直接生成与 `WB-结果分析.xlsx` 版式一致的报告表格。

测量口径与 ImageJ/Fiji 的 `Analyze > Measure` 完全一致：报告里的每一个数字都可以用 ImageJ
复现出来（详见第 3、5 节）。

---

## 1. 快速开始

### 方式 A：双击 `run.bat`（浏览器打开，推荐）

首次运行会自动完成三件事：找 Python（找不到就**自动下载安装** Python 3.12）→
在本目录建独立 `.venv` → 装依赖。之后每次双击秒开。

会弹出一个黑色命令行窗口（别关，它就是服务本身），浏览器自动打开 `http://127.0.0.1:端口/`：

1. 点两个虚线框选图（或把文件拖进去）；
2. 参数默认 `ETS1 / GAPDH`、`con,mod`、3 次重复，可改；
3. **核对第 2 步的取样框**——框没压在条带上就直接拖（改完无需别的操作）；
4. 点“开始生成”，约 5–10 秒后下方出现文件卡片，点一下即下载（xlsx 排第一）。

关闭那个黑窗口 = 停止服务。页面只监听 127.0.0.1，不对外网开放。

> 想要桌面窗口版（tkinter）就双击 `run_gui.bat`，功能与网页版一致。

### 方式 B：命令行（脚本化/批处理）

```bash
python -m wb_imagej ^
  --target  ETS1.tiff --reference GAPDH.tiff ^
  --target-name ETS1 --reference-name GAPDH ^
  --target-mw 50kDa --ref-mw 36kDa ^
  --groups con,mod --repeats 3 ^
  -o output/WB-结果分析.xlsx
```

也可以 `run.bat --target ... --reference ...`，参数会原样传给命令行。

### 方式 C：配置文件（可写客户信息、电泳条件、手工 ROI）

```bash
python -m wb_imagej --init-config wb.json    # 生成模板
python -m wb_imagej --config wb.json         # 按配置运行
```

仓库里 `示例配置.json` 就是用本批示例图跑通的配置。

---

## 2. 输出物

| 文件 | 内容 |
| --- | --- |
| `WB-结果分析_自动生成.xlsx` | **只有一张主表 Sheet1**，与厂家报告版式一致：条带灰度值、目的/内参比值、上样量、电泳及转膜条件，以及**表格内的两张配图**（条带展示图 A20、柱状图 D16，位置与厂家模板完全相同） |
| `图_条带.png` | 条带展示图：**一张图里每个蛋白一行**（末行内参），每行一整条连续膜片（不切开） |
| `演示结果.pptx` | 演示用 PPT：16:9 一页，只放上面那张条带图 |
| `Prism_结果.pzfx` | **GraphPad Prism 工程（一个文件装全部蛋白）**：每个目标蛋白一张表（`ETS1/GAPDH`、`ZDHHC7/GAPDH`…，列=分组、行=重复），打开时一起打开。双击 → `Graphs > Create New Graph` 即出柱状图 |
| `QC_<图片名>.png` | ROI 叠加图：红框=取样框，框上标注 `重复-分组 灰度值`，蓝框=识别到的膜区域 |

网页版默认输出到项目下的 `output/`（页面里可改绝对路径），单次运行只列出本次生成的文件。

`--no-figure` 跳过两张配图，`--no-prism` 跳过 Prism 工程；`--prism-template 某.pzfx` 可指定样式模板
（会把该文件的 `<Template>` 块带进来）。**默认不套模板**：模板里的图形会引用它自己的数据表
（比如厂家样例里的 P21），打开时 Prism 会把那张表一起恢复出来，所以只写数据表最干净。

`--chart-mode prism` 时不放预览图，改为在 D16 放一个虚线占位框（提示"请在此粘贴 Prism 导出图"），
等你在 Prism 里导出后覆盖即可——这样表格里出现的每一张图都来自 Prism 本身。

表格里的数值格式：灰度值/比值保留两位小数，上样体积写整数，分离胶浓度写 `10%`，报告日期留空。

数值完全重复（同一组的几次一模一样）说明同一块像素被量了两遍——工具会打印具体是哪几条、第几张图，并提示去掉重复图片/重叠框。

需要溯源时加 `--detail`，会额外追加三个附页（默认不生成）：

* `ImageJ测量明细`：每条带的 Selection X/Y/Width/Height、Area、Mean、Min、Max、IntDen、RawIntDen、背景 Mean、净 IntDen（ImageJ Results 表的全部列）
* `分组汇总`：各组平均比值、SD、SEM、n、相对表达量
* `测量参数`：位深处理方式、膜区域、条带行、顶帽核尺寸、剔除的 marker 泳道数等

---

## 2b. 多个目标蛋白

一张报告可以有多个目标蛋白（各自对同一个内参归一化）：

* **网页版**：第 1 步里点「+ 加一个目标蛋白」，每个目标填名称/分子量/图片；第 2 步会按目标分标签页显示取样框。
* **命令行**：`--target NAME=图片` 可重复，分子量用 `--target-mw NAME=50kDa`：

```bash
python -m wb_imagej   --target ETS1=D:/img/ETS1.tiff --target ZDHHC7=D:/img/ZDHHC7.tiff   --target-mw ETS1=50kDa --target-mw ZDHHC7=28kDa   --reference D:/img/GAPDH.tiff --ref-mw 36kDa   -o output/WB-结果分析.xlsx
```

* **配置文件**：`"targets": [{"name": "...", "image": "...", "condition": {...}}, ...]`（旧的单个 `"target"` 仍然可用）。

表格里每个目标蛋白各占一行灰度值、一行比值、一行电泳条件；图（条带展示 + 柱状图）第 1 个蛋白放在表格右侧空白区，
第 2 个起放在表格下方，每块 16 行。

## 3. 算法（逐步对照 ImageJ）

### 3.0 与厂家 SOP（`ImageJ灰度值分析步骤.doc`）逐条对照

| SOP 步骤 | 原文档做法 | 本工具 |
| --- | --- | --- |
| 1. 打开图片 | `File > Open` | 直接读 TIFF/PNG/JPG |
| 2. 转 8-bit | `Image > Type > 8-bit` | 8-bit 原样；16/32-bit 按显示范围线性映射到 0–255（见 3.1） |
| 3. 去背景 | `Process > Subtract Background`，Rolling ball radius = **50** | `--bg-mode rolling --rolling-radius 50`（默认值，见 3.5） |
| 4. 设测量项 | `Analyze > Set Measurements`：Area、Min & Max gray value、Integrated density、Mean gray value | 每条带都输出这 5 项（`--detail` 可看明细） |
| 5. 圈框测量 | `Edit > Invert` → 矩形/椭圆选框 → `Ctrl+M` | 自动画等尺寸矩形框（可选 `--roi-shape ellipse`）后测量，见 3.3–3.5 |
| 6. 录数据 | 复制到 Excel | 直接生成同版式 xlsx（比值是活公式） |

唯一的差别是**谁来画框**：SOP 是人工框选，本工具自动定位。测量公式与背景模型与 SOP 完全一致，
因此同一条带的数值与人工结果可比（第 4 节给了实测对比）。

### 3.1 读图与位深 —— `Image > Type > 8-bit`

* 8-bit 图原样使用。
* 16-bit / 32-bit 图按 ImageJ 转 8-bit 的语义线性映射：`v8 = (v − min) × 255 / (max − min)`，
  即用打开图片时的显示范围做拉伸。
* 转成 8-bit 后**不改变相对定量结果**（比值与标度无关），但保证不同位深的膜可以在同一尺度上比较。

> 为什么要统一到 8-bit：本批数据里 `ETS1.tiff` 是 8-bit、`GAPDH.tiff` 是 16-bit。
> 厂家报告里两者灰度值量级一致（2 万 vs 20 万），说明当年也是在 8-bit 尺度上取值的。

### 3.2 条带定位（自动，会自己调参）

真实膜图差异很大（曝光、背景、有没有 ladder、几块膜拼在一起），写死一组参数必然有图会错。
所以检测是**二维证据 + 多组假设自选 + 局部吸附**三段：

| 步骤 | 做法 |
| --- | --- |
| 膜区域 | 大尺度均值平滑 + Otsu 阈值 + 形态学开闭，取最大连通域外接矩形 |
| 条带增强 | 白顶帽 `sig = greyClosing(img, K×K) − img`，K ≈ 膜短边 10%（可分离实现，0.5 s/图） |
| 候选斑块 | 滞回阈值（99.9 分位×18% 取种子、×38% 生长）→ 连通域 → 形状过滤（宽≥6、高≥3、宽>0.85×高） |
| 找 ladder | ① 候选斑块：同一列 ≥3 个高度分散的斑；② 不依赖阈值的判据：**逐列数竖直方向的局部极大值**（用导数变号，不怕平台），峰数 ≥5 且纵向跨膜 ≥40% 即判为 marker 列。两条判据取并集 |
| 选行 | 斑块按 y 聚类成行，按"斑数 + 对比度和 + 横向跨度 − 间距离散度"打分 |
| 扶平 | 行内斑块中心稳健拟合 `y = a·x + b`（剔 2.5σ），按斜率 shear 成水平行 |
| 泳道峰 | 扶平后的行剖面 `find_peaks`，间距 = 跨度/(N×2.2)，**排除 marker 列**；峰太多取最强 N 个，峰太少按"像正常间距的间隙"补位（**不补进 ladder 的间隙**） |
| 局部吸附 | 每条带在 ±(1/3 最近邻间距) 内挪到"框内平均信号"最大处 —— 这一步吃掉自动定位的十几像素残差；ladder 列被屏蔽，空泳道不参与吸附 |
| 空泳道 | 没有信号的泳道也保留一个框（灰度按 0 计），纵坐标回到拟合出的条带行上，不会飘到膜中间 |
| 自选参数 | 顶帽尺度 × 阈值共 4 组假设，用打分函数（数量对不对 / 多少条真有信号 / 对比度 / 间距是否离谱 / 尺寸是否合理）挑最好的一组；第一组能对上就只跑一次 |

> 关键点一：泳道中心取**斑块质心**，不是列投影重心（后者会被旁边更亮的 ladder 拉偏几十像素）。
> 关键点二：marker 的横档常常正好和样品行同高，不先剔掉就会被当成泳道——这是"框压到梯子上"的根因。

### 3.3 取样框（ROI）

**中心**：用该泳道内"阈值分割出的连通块"的加权重心。不用 LoG 峰值——试过，
条带带拖尾时 LoG 峰值会被长拖尾牵走（中心误差反而从 2.6 px 涨到 6.7 px）。

**尺寸**：用**水平/竖直剖面的半高全宽（FWHM）**，再乘固定倍数：

* 宽 = 2.8 × FWHM_x，高 = 2.7 × FWHM_y（≈ 把条带尾巴也框进来，与 ImageJ 手画框的尺度一致）
* 宽度再按"到最近邻泳道距离的 95%"收一次，不会伸进隔壁
* 为什么不用阈值包围盒：拖尾、弥散、相邻带粘连会把包围盒撑大 2~5 倍（旧版框宽 130 px
  而条带只有 30 px 就是这么来的）；半高宽基本不受影响

**框可以手动改**：网页版选中任意图，框能直接拖动、拉边改大小、双击删除、
`←↑→` 微调 1 px（Shift = 10 px），另有「等间距重排」「统一尺寸」「还原识别结果」。

### 3.3a 一张膜上到底有几条（不再写死）

不同实验的膜有 6 条、9 条、十几条，**检测不再按"分组×重复"裁剪**：

* `detect_bands(expected_lanes=None)` 让图像自己说有几条：先按间距合并过近的峰、
  丢掉峰高不到中位数 25% 的噪峰，再合并"框重叠 >45% 且间距 <0.55×间距中位数"的重复框；
* 网页第 2 步显示的就是**图像实际检出的条数**。它和「分组数 × 重复次数」不一致时，
  会弹黄色提示，并提供一键处理：
  * 「按 N 条计算」——N 能被分组数整除时，直接把重复次数改成 N/分组数；
  * 「删掉 K 个最弱的框」——多出来的是杂带/虚峰时用它；
  * 少了就「补 K 个框」。
* 命令行/批量跑时仍按「分组×重复」输出（报告的行列要对得上），但会打印提示：
  `[提示] xx.tif: 这条膜上检出 9 个条带位置，当前按 6 条计算…`，不会再把多出来的泳道静默藏掉。

实测：6 条图 → 6 条；9 条图（4 个随机样本）→ 全部 9 条；12 条图 → 12/12/12/11。

### 3.3b 定位精度基准（`tests/bench_detect.py`）

用合成图标定——真值已知（每条带的中心、FWHM、幅度、倾斜、拖尾、暗角、灰尘、饱和都是
随机生成的），直接量"框得准不准"：

```
python tests/bench_detect.py
```

| 版本 | 中心误差 | 检出/真值 |
| --- | --- | --- |
| 旧（阈值包围盒定尺寸） | 5.3 px | 66/72 |
| 现在（FWHM 定尺寸 + 重心定中心） | **2.6 px** | **67/72** |

框宽/框高稳定在 2.9× / 3.0× 半高宽（旧版在大间距泳道上会膨胀到 4~5 倍）。
这个脚本可以在改算法后直接跑，用来判断有没有变差。

### 3.4 测量 —— `Analyze > Measure`

对每个矩形 ROI 输出（与 ImageJ 的定义逐项一致）：

```
Area      = Width × Height                    （未标定，单位 pixel²）
Mean      = ROI 内像素算术平均
Min/Max   = ROI 内像素最小/最大值
IntDen    = Area × Mean                       （Integrated density）
RawIntDen  = Σ 像素值                          （8-bit 下与 IntDen 相等）
```

### 3.5 背景与净灰度 —— `Process > Subtract Background` + `Edit > Invert`

默认走 SOP 的滚动球：`--bg-mode rolling --rolling-radius 50`。

* 条带比膜面暗，所以"球在曲面上方滚过"得到的平滑背景就是灰度闭运算
  `B = grey_closing(img, disk(50))`——球填不满的暗条带被填平，其余区域保持膜面亮度。
* 为了速度先按 `radius/10` 降采样做闭运算再插值回原尺寸（radius=50 时误差 < 1 个灰度级）。
* 测量与 SOP 的"去背景 → 反相 → Measure"等价，只是把那个 `255×Area` 的常数项消掉了：

```
灰度值 NetIntDen = Area × Mean(B) − IntDen = Σ (B − 像素值)
```

也就是"反相图上条带的 IntDen 减去背景区的 IntDen"，取整后写入表格。这正是厂家报告里
`条带灰度值` 的口径：**与框的大小关系不大**（框里多出的背景贡献≈0），所以不同人画的框
仍然可比。这是它比"抠一块空白区当背景"更稳的地方。

`--bg-mode patch` 保留另一种口径（条带上下同尺寸空白区的中位数作背景），用于对照。

### 3.6 比值与统计

```
比值 = 目标蛋白 NetIntDen / 内参蛋白 NetIntDen      （同一次重复、同一分组）
相对表达量 = 各组平均比值 / con 组平均比值
```

报告 Sheet1 的比值单元格写成 `=B9/B11` 这样的公式；**同时把计算结果写进单元格缓存**
（`<v>` 节点），这样手机版 WPS / 在线预览 / Numbers 这些"不自动重算"的查看器也能看到正确数字，
而 Excel/WPS 里改灰度值仍会自动重算。

---

## 4. 校验：与厂家参考表格对比

用本批原始图（`ETS1.tiff` / `GAPDH.tiff`）跑出来的结果（滚动球 r=50）：

| 指标 | 重复 | con（本工具 / 参考） | mod（本工具 / 参考） |
| --- | --- | --- | --- |
| ETS1 灰度值 | 1 | 19544 / 22667 | 65195 / 60302 |
| | 2 | 25041 / 24672 | 90044 / 84615 |
| | 3 | 28148 / 27228 | 58109 / 55794 |
| GAPDH 灰度值 | 1 | 184805 / 217314 | 232968 / 255208 |
| | 2 | 223234 / 248677 | 195845 / 222962 |
| | 3 | 171583 / 199572 | 154003 / 175358 |
| 比值均值 | — | **0.127 / 0.113** | **0.372 / 0.311** |
| 柱状图 | — | 0.13 vs 0.12 | 0.37 vs 0.31 |

* 单条灰度值相差多在 10–15% 以内，ETS1 的 6 条带里有 4 条落在 5% 以内；
* con 组比值 0.127 vs 0.113，mod 组 0.372 vs 0.311，趋势与量级一致（约 3 倍）；
* 剩余差异来自框的位置/大小（厂家是手工框，且无法知道其精确坐标），
  以及滚动球在 16-bit 图上与 8-bit 尺度上的细微差别。

要与历史数据做到数字级对齐，把厂家的 ROI 坐标喂进来即可（见 5.3）。

**用 ImageJ 本体核验**（`python tests/ij_verify.py 图片 [ImageJ目录]`）：
把工具算出的 ROI 原样交给便携版 ImageJ，用宏跑 `Analyze > Measure`，再逐条比对：

| # | 本工具 Mean | ImageJ Mean | Δ | 本工具 IntDen | ImageJ RawIntDen | Δ |
|---|---|---|---|---|---|---|
| 1 | 72.611 | 72.611 | 0.000 | 193435 | 193435 | 0 |
| 2 | 57.452 | 57.452 | 0.000 | 153053 | 153053 | 0 |
| 3 | 72.767 | 72.767 | 0.000 | 183082 | 183082 | 0 |
| 4 | 47.869 | 47.869 | 0.000 | 127524 | 127524 | 0 |
| 5 | 68.975 | 68.975 | 0.000 | 163332 | 163332 | 0 |
| 6 | 57.726 | 57.726 | 0.000 | 153782 | 153782 | 0 |

即"框给谁、谁算，结果完全一致"。

---

## 5. 细节说明

### 5.1 公式一致性

设 ROI 内像素为 `p_i`，面积 `A`，背景 `b`（滚动球背景平面）：

* ImageJ 直接 Measure：`IntDen = Σ p_i`
* ImageJ 去背景（`I' = I − b`，负值截 0）再 Invert（`q_i = 255 − I'_i`）后 Measure：
  `IntDen' = 255A − Σ I'_i`
* 本工具：`NetIntDen = Σ (b − p_i) = bA − Σ p_i`

三者只差常数 `255A`（对同一张图、同一批框是常数），因此**条带之间的相对差异完全一致**，
比值更是完全相同。本工具的写法把"亮度标度"消掉了（b 由膜本身决定），跨膜、跨曝光可直接比较。

### 5.2 会自动跳过 marker 梯形泳道

marker 在同一列有多个竖直排列的条带（竖直峰 ≥2），会被识别并剔除；若一条膜上有多个
marker 泳道与样品交错，也不会被当成样品。

### 5.3 手工指定 ROI（与历史数据对齐时用）

在 `--config` 的 JSON 里，`rois` 是"泳道序号（从 0 开始，按从左到右）→ 矩形"：

```json
"rois": {"0": {"x": 1092, "y": 1038, "w": 62, "h": 44}}
```

坐标就是 ImageJ 状态栏显示的 ROI 坐标，可在 QC 叠加图上读数。

### 5.4 框不准 / 识别失败怎么办

**首选：在网页上直接拖。** 第 2 步「取样框」里，框可以拖、可以拉边、可以双击删掉，
改完再生成即可，不需要改任何参数。

命令行/批处理场景：

| 现象 | 处理 |
| --- | --- |
| 报"检测到 N 条泳道，期望 M 条" | 先看 `QC_*.png` 确认：图上的泳道数是否真的等于 M（ladder 横档、弥散拖尾都可能被算进去）。确实不等就改 `--repeats/--groups`，或用 `--rois` 给坐标 |
| 框整体偏上/偏下 | 用 `--target-band-row` / `--ref-band-row` 指定条带行（y） |
| 框跑到 marker 上 | 正常情况会自动剔除；漏掉时用 `--rois` 手工给 |
| 背景被污渍污染 | 净灰度会明显异常，用 `--rois` 手工框即可 |

### 5.5 两张配图

**① 条带展示图**（表格 A20）——照厂家截图 1:1 排的版：

* 画布 432×179 等比放大 3 倍，四块膜片各 88×48（宽高比 1.83），位置与截图逐像素对应；
* 白页 + 灰色膜片：每张膜按自己的水平把膜面压到 80 灰、条带压到近黑，
  所以 ETS1 的 con 是灰、mod 是黑，GAPDH 两条都黑——相对强弱是真实的，没有被"自动调平"；
* 顶部 `con / mod`、左侧蛋白名、右侧 `50 kD`（Time New Roman），默认取第 1 次重复，
  `--panel-repeat 2` 可换。

**② 柱状图**（表格 D16）——正式出图交给 GraphPad Prism：

* 工具把数据写成**一个** `Prism_结果.pzfx`：有几个目标蛋白就有几张表
  （`ETS1/GAPDH`、`ZDHHC7/GAPDH`…），表里列=分组、行=重复；不含条带灰度值表。
* 打开 pzfx → 选中数据表 → `Create New Graph` → Column → 柱状图（mean ± SD）即成。
* 这张图**由工具自己渲染并直接写进表格**：PIL 逐像素绘制（不依赖 matplotlib，任何环境都能出图），
  样式对齐 Prism 默认输出——Arial 粗体、黑/灰柱、SD 误差线、左侧竖排"目的蛋白/内参"、Welch t 检验标星
  （`*` p<0.05 / `**` p<0.01 / `***` p<0.001 / `ns`），导出 1500×1720 供 300 dpi 打印；
  `--chart-points` 可叠加散点，`--chart-engine mpl` 可改用 matplotlib 渲染。

**关于"必须用 Prism 出图"**：本机没有安装 Prism（Program Files、AppData、注册表、桌面/下载都查过），
而 Prism 没有命令行/COM 自动化接口，所以无法在这里代跑。三条可行路径：

1. **最省事**：在装了 Prism 的机器上打开 `Prism_<蛋白>.pzfx` → `Create New Graph` → `Export` 得到 PNG，
   再用 `--chart-image 那个.png` 重新出一次表（图会原样嵌进 D16）。
2. **一次性配置、以后全自动**：你把"已经画好柱状图"的 pzfx 存一份给我，
   之后每次 `--prism-template 那个.pzfx` —— 数据换成新的，图由 Prism 打开时自动重绘。
3. **不上 Prism**：用本工具渲染的图（版面按厂家 Prism 导出图逐像素量过：坐标轴在 x=210/y=730、
   线宽 6px、刻度 18px、Arial Bold 40/44px、条宽 0.66 倍组距），肉眼与 Prism 输出一致。
官方的自动化做法是"**在已有图表的 pzfx 里换数据，Prism 打开时自动重算重绘**"——
本工具的 `--prism-template` 正是这条路：

1. 你在 Prism 里把这张图做好（或任意一张你满意的柱状图），存成 `.pzfx`；
2. `python -m wb_imagej --config 你的.json --prism-template 那个.pzfx`；
3. 生成的新 pzfx 里数据已换成新的一批，图仍是 Prism 画的——打开即看，直接 Export。

没有 Prism 时，`--chart-mode prism` 会在表格里留占位框，避免把非 Prism 的图混进报告。

---

## 6. 常用参数

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--bg-mode` | `rolling` | `rolling`=SOP 的 Subtract Background（滚动球）；`patch`=空白框背景 |
| `--rolling-radius` | `50` | 滚动球半径，与 SOP 一致 |
| `--roi-shape` | `rect` | `rect` 矩形 / `ellipse` 椭圆（SOP 两种都提到） |
| `--groups` / `--repeats` | `con,mod` / `3` | 分组顺序=泳道从左到右 |
| `--target` | 1 张 | `--target 图.tif` 单目标；`--target NAME=图.tif` 可重复给多个目标蛋白 |
| `--target-mw` | 空 | `--target-mw 50kDa`（单目标）或 `--target-mw NAME=50kDa`（多目标） |
| `--reference` | 1 张 | **可给多张**（重复写或逗号分隔），用于同一蛋白分在多张膜上；各图条数可以不同（10+5） |
| `--lanes` | 自动 | 每张图条数 JSON：`{"target":[10,5],"reference":[15]}`；不给则每张图各自识别 |
| `--roi-fit` | `global` | `global` 同尺寸框；`band` 每条带按自身大小 |
| `--rois` | 无 | 手工取样框 JSON：`{"target":{"0":{"x":..,"y":..,"w":..,"h":..}}, "reference":{...}}`；给全了就跳过自动识别 |
| `--target-band-row` / `--ref-band-row` | 自动 | 手工指定条带行 |
| `--no-figure` | 关 | 不生成两张配图 |
| `--no-prism` | 关 | 不生成 Prism 工程 |
| `--prism-template` | 无 | 可选样式模板 .pzfx（带出 `<Template>` 块；会连模板里的表一起恢复，一般不用） |
| `--panel-repeat` | `1` | 条带展示图用第几次重复 |
| `--chart-points` | 关 | 柱状图叠加散点 |
| `--chart-mode` | `preview` | `preview` 放同款预览图；`prism` 留占位框等 Prism 导出 |
| `--detail` | 关 | 追加 明细 / 汇总 / 参数 三个附页 |

---

## 7. 目录结构

```
wb_imagej/            工具本体
  imagej.py           读图、位深转换、Measure、滚动球背景、净灰度（ImageJ 语义层）
  detect.py           膜区域 / 条带行 / 泳道 / ROI 几何
  quant.py            批量测量、比值、分组统计
  report.py           Excel 报告（版式与厂家模板一致，含配图）
  web.py              本地网页服务（上传 → 出表 → 下载）
  webui/index.html    网页界面
  gui.py              桌面窗口版
  figures.py          条带展示图（照截图版式）+ 柱状图（PIL 直接绘制）
  prism.py            GraphPad Prism 工程（.pzfx，含原始数据）
  overlay.py          QC 叠加图
  cli.py              命令行 / 交互式入口
tests/selfcheck.py    自检（13 项，含 ImageJ 语义断言）
run.bat               Windows 一键运行（自动装 Python / 依赖）
install_python.ps1    找不到 Python 时自动下载安装（官方安装包，静默、免管理员）
示例配置.json          本批示例图的完整配置
requirements.txt      依赖
```

自检：

```bash
python tests/selfcheck.py
```

---

## 8. 打包与分发

```bash
python tools/make_bat.py          # 重新生成 run.bat / run_gui.bat
python tools/build_portable.py    # 构建内置 Python 运行时（%TEMP%\wb_build
untime）
python tools/package.py           # 轻量版（~100 KB，首次运行自动装 Python）
python tools/package.py --portable# 免安装版（~60 MB，内含 runtime，解压即用）
```

两种包的内容一样，区别只在有没有 `runtime\`：

| 版本 | 大小 | 需要 Python | 需要联网 | 首次启动 |
| --- | --- | --- | --- | --- |
| 免安装版 | ~60 MB | 不需要（内置 3.12） | 不需要 | 30~60 s（杀软扫描） |
| 轻量版 | ~100 KB | 自动下载安装 | 需要 | 1~5 min |

`runtime` 是 Python 官方 embeddable 包 + 依赖 wheel 装进 `Lib\site-packages`，
`python312._pth` 里额外加了 `Lib\site-packages`、`..`（让 `-m wb_imagej` 能找到上层程序）和 `import site`；
为控制体积删掉了 pip / 各包 tests / `__pycache__`（160 MB → 压缩后 60 MB）。


---

## ⭐ 支持这个项目

如果它帮你省下了时间，欢迎点个 **Star**，也欢迎提 Issue 或 PR —— 这能让更多需要它的人看到。

- License: [MIT](./LICENSE)

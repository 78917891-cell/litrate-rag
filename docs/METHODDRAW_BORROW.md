# 借鉴 MethodDraw：用公式做机制示意图 + 规则化寻找创新点

> 来源：`https://github.com/whiteMo0623/MethodDraw.git`（面向科研绘图的 Agent Skill，v2.0.0，基于 IstraDraw 上游）
> 借鉴日期：2026-12-25
> 原则：只借鉴可离线落地的规则与检查动作，不照搬 Skill 包形态、不引入 AI 自由生成；只写结果与提示，不碰主检索链路与答案生成。

MethodDraw 把论文方法画成可编辑 PowerPoint，核心是两套方法：**从公式读出操作数/作用轴/条件/结果，用可跟踪的示例数值把计算画出来**（`visual-math.md`），以及**从「与常规做法改变了什么」出发沿真实依赖找主线、用删减测试判定主路径**（`art-direction.md`）。这两套方法都是确定性的规则判断，与 Literag「增强信号不改主链路、离线可跑、JSON + 版本号」的惯例一致，因此改造成两个纯规则 pipeline。

## 两项能力对照

| 能力 | 来源 | Literag 落地 | 本地化改造要点 |
| --- | --- | --- | --- |
| 用公式做机制示意图 | `references/visual-math.md`、`scripts/mechanisms.py`（20 个 recipe）、`references/design-plan.md` | `backend/app/pipelines/formula_figure.py`（`formula-figure-lex-v1`）+ CLI `formula-figure` + `POST /api/v1/workflow/formula-figure` + `/workflow` 页面「公式做图（机制示意）」卡片 | 用 Python `ast` + 白名单安全解析（拒绝属性访问、下标、条件表达式、`__` 前缀名、非数值常量）；支持隐式乘法与 Unicode 数学符号规范化；8 类机制配方替代 20 个 recipe；每个示例数值确定性复算，输出独立可编辑 SVG + 图注 + 示意边界 |
| 规则化寻找创新点 | `references/art-direction.md`、`experiment-prompt.txt`、`tranad/method.md` | `backend/app/pipelines/innovation_finder.py`（`innovation-scan-lex-v1`）+ CLI `innovation-scan` + `POST /api/v1/workflow/innovation-scan` + `/workflow` 页面「寻找创新点（线索扫描）」卡片 | 用线索词表（新颖/对照/机制/公式/常规细节）给句子打特征分，按消融数值加权并给出相对改善百分比；输出主线、候选（primary/support/context）、方法图草稿、可移入图注的常规细节、成品图复核问题与诚实边界；一律标注 `derived_by_rule=True` 与"需人工核对" |

## 公式做图：八类机制

解析层先做 Unicode 规范化（`× · ⋅ ⊙ → *`、`− — → -`、`÷ → /`、全角括号/逗号/等号、`^ → **`），再补全隐式乘法（希腊字母后、`)` 后、数字后、非函数名标识符后接 `(`；数字规则排除科学计数法 `1e-3`），最后用 `ast` 校验白名单节点与函数（`max min abs sqrt exp log sigmoid`）。

机制识别按公式结构匹配，也可用 `--mechanism` 显式指定：

| 机制 | 默认公式 | 示例要点 |
| --- | --- | --- |
| `residual_gate` 残差门控 | `f = r + a * (d - r)` | 校验门控在 `[0,1]`；数值核对 `a=0` 回到基线、`a=1` 等于候选 |
| `weighted_update` 加权更新 | `y = w * x + (1 - w) * c` | 权重范围校验与两项贡献拆解 |
| `triplet_margin` 三元组间隔损失 | `L = max(0, d_pos + margin - d_neg)` | 校验 `margin ≥ 0`；区分间隔满足/被违反 |
| `masked_attention` 因果掩码注意力 | `softmax(Q * K**T / sqrt(d)) * V` | 掩码位置权重为 0；每行权重和为 1 |
| `topk_routing` Top-k 路由与重归一 | `topk(scores, k) / sum(topk(scores, k))` | 校验概率和为 1，未入选项置 0 |
| `distance_selection` 最近邻选择 | `i* = argmin_i \|\|q - c_i\|\|_2` | 逐点距离与最小项 |
| `local_filter` 局部相关滤波 | `y[r,c] = sum_{a,b} k[a,b] * x[r+a,c+b]` | 校验核非负且和为 1；逐位置乘加 |
| `generic_expression` 表达式树求值 | `f = (a + b) * c` | 任意安全表达式按树求值 |

输出示例（CLI 实测）：

```text
公式图解：residual_gate；示意结果=0.69；SVG sha256=f5d02a8efd27；图元 41 个
```

图注如实声明边界：*机制示意图：示例数值由公式与给定输入确定性计算，不代表论文实测结果，也不构成性能声明。* SVG 根元素带 `data-mechanism` / `data-version`，`<desc>` 含 `schematic=true` 与边界；每个图元独立 `id`，可单独选中编辑。

## 寻找创新点：规则化动作

对应 MethodDraw 的「读图问题 → 沿真实依赖核对 → 删减测试 → 从公式反推图形 → 版面草图 → 成品图复核」，本模块只做可机械化的部分：

- **线索扫描**：按 `#` 分节、按中英文句末标点切句并去列表前缀；命中新颖词（提出/首次/新…）、对照词（不同于/与传统…不同/instead of…）、机制词（残差/门控/反馈/对抗…10 类）、公式信号、常规细节词（优化器/学习率/批量大小…）。
- **消融匹配**：接受 `{component, metric, baseline, variant, higher_is_better}` 列表，计算 `delta`、`relative_percent` 与 `improved`；按组件词与句子匹配，未匹配的消融显式列出、不参与加权。
- **公式联动**：公式文件容错解析，识别出的机制（如残差门控、三元组间隔损失）作为 `support` 级候选；纯公式候选固定带一条注意：需在正文中找到对应的动机与效果证据，不能仅凭公式断言贡献。
- **方法图草稿**：规则推断的节点（`N1…`）与边，全部标注 `derived_by_rule=True`，按文本顺序连接并提示需对照原文核实依赖方向。
- **可省略项 / 复核问题 / 注意**：常规训练细节建议移入图注；给出核心机制、主线（删减测试）、边界三类复核问题；无消融支撑的效果断言、未绑定 `[E*]` 锚点的候选都写入 `cautions`。

实测输出（`output/methoddraw_demo/`，5 句方法文本 + 2 条公式 + 3 条消融）：

```text
创新点线索扫描：候选 4 条 / 句子 5；公式 2；消融 3；注意 2 条
INN1 [primary 6.8] 与常规单遍重建不同，本文提出误差反馈与双目标对抗训练，提升异常检测 F1 [E2]。
INN2 [support 1.4] 公式表明的机制：残差门控（基线直通 + 门控修正）
```

## CLI 用法（全部离线，不建 container）

```bash
cd backend

# 1. 公式做图：自动识别机制，输出独立 SVG + 图注 + JSON
python -m app.cli formula-figure \
  --formula "f = r + a * (d - r)" \
  --values "r=0.3; d=0.9; a=0.65" \
  --title "残差门控：门控只缩放修正量" \
  --out ../output/methoddraw_demo/cli_residual.svg \
  --caption-out ../output/methoddraw_demo/cli_residual.md \
  --json-out ../output/methoddraw_demo/cli_residual.json

# 2. 创新点线索扫描：方法文本 + 公式 + 消融 + 证据块 → JSON + Markdown
python -m app.cli innovation-scan \
  --input ../output/methoddraw_demo/method.md \
  --formulas ../output/methoddraw_demo/formulas.txt \
  --ablations ../output/methoddraw_demo/ablations.json \
  --evidence ../output/methoddraw_demo/evidence.txt \
  --title "两遍重建异常检测" \
  --out ../output/methoddraw_demo/innovation.json \
  --report-md ../output/methoddraw_demo/innovation.md
```

HTTP 入口与前端：

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| POST | `/api/v1/workflow/formula-figure` | 公式/机制 → 示例计算 + 可编辑 SVG + 图注（分享 `export_formula_figure`） |
| POST | `/api/v1/workflow/innovation-scan` | 方法文本/公式/消融/证据 → 候选、方法图草稿、注意与 Markdown 报告 |

参数非法（公式解析失败、数值越界等）返回 422（`ValidationFailedError`，`details.error` 给出原因）；`innovation-scan` 无任何候选时 CLI 退出码 1，参数/文本缺失退出码 2。前端 `/workflow` 页面新增两张卡片，SVG 内联预览并显示图注与 sha256。

## 测试与验证

- 新增 46 个单测：`backend/tests/test_methoddraw_borrow.py`
  - `TestFormulaParsing` 4 项：白名单拒绝（属性/下标/条件/下划线/非数值/非白名单函数）、隐式乘法与 Unicode 规范化、幂运算复数拒绝；
  - `TestFormulaMechanisms` 15 项：八类机制自动识别、示例数值复算（手算核对）、门控/权重/核/概率范围校验、行索引与 `margin` 校验；
  - `TestFormulaFigureOutput` 3 项：SVG 结构完整可编辑可解析、示意图边界与版本标记、图注与指纹；
  - `TestInnovationScan` 15 项：候选排序与分级、对照/新颖线索、公式候选注意、消融差值与百分比、未匹配消融、常规细节、方法图与反馈边、无消融的效果断言提示、空输入、渲染 Markdown；
  - `TestMethodDrawCLI` 4 项：两个子命令的成功与失败退出码、文件落盘；
  - `TestMethodDrawAPI` 4 项：两个端点的 200 与 422。
- 八类机制 SVG 已用无头浏览器截图逐一目视检查，修正了标量显示、单元格宽度与标题重叠共 4 处排版问题。
- 全量 pytest：**836 passed / 2 skipped**（基线 790 + 本轮 46），零回归。
- 前端 `npx tsc --noEmit` 零错误；`verify.py` 5/5；`check_numbers.py` PASS / WARN 0 / BLOCKED 0。
- 实测产物保存在 `output/methoddraw_demo/`（8 类机制 SVG + 图注 + `preview/*.png` + `innovation.json` / `innovation.md`），按惯例不入库。

## 未借鉴 / 刻意不做

- **不照搬 Skill 包与 PPTX 产物**：MethodDraw 的目标是生成可编辑 PowerPoint；Literag 交付 SVG（已有文档链路与前端可直接渲染），不引入 python-pptx。
- **不追求 20 个 recipe**：只落地 8 类在论文方法图中最常见、且能用少量示例值讲清的机制，避免配方表膨胀却缺少验证。
- **不判断新颖性与贡献大小**：`innovation-scan` 只是线索扫描，分数来自表述特征与消融数值，不替代文献检索与同行评审；有分数不等于成立。
- **不自动改写方法段落**：只输出候选、图注建议与复核问题，正文由作者自己写。
- **不把公式候选当贡献声明**：纯公式候选固定为 `support` 级并附注意，必须回到正文找动机与效果证据。

# 参照 PaperSpine 落地的四项科研流程能力与聊天交付

> 来源：`https://github.com/WUBING2023/PaperSpine.git`（v6.0.0-beta.2 / V5 脚本与 V6 五段 Skill，MIT）
> 落地日期：2026-12-24
> 第一批证据能力见 `docs/PAPERSPINE_BORROW.md`；本文记录第二批围绕「审阅文献、进行分析、绘制科学数据、通过聊天提交可编辑论文」的能力。
> 原则：只取可离线落地的机制，改写成 Literag 的纯函数管线、CLI 与本地 API；不引入 Skill 包形态、不代投稿、不增第三方依赖。

## 1. 调研对照

PaperSpine V6 的入口是「Start with a research question, data, or a draft. Get an editable paper with evidence you can check.」，五个阶段 Skill 与核心机制如下：

| PaperSpine 阶段 / 机制 | 关键做法 | Literag 本地化实现 |
| --- | --- | --- |
| `$paper-spine-study` + `evidence-grounded-review.md` + `results-validation.md` + `scientific-evidence-ledger.md` | 审阅实际材料，每条发现带精准定位与证据边界；Results 每个单元映射「主张 → 证据 → 确认条件 → 允许解释 → 禁止解释」；S/C/N/M/O/R 六类台账区分 `planned` 与终态核验 | `backend/app/pipelines/research_analysis.py`：`review_literature`、`validate_results_table`、`validate_evidence_ledger`；复用 `claim_check` / `conflict` / `support_bank.source_identity` |
| `results-validation.md` 的分析规范 + `research.md` 的材料忠实原则 | 只使用真实输入；表格需看列类型、单位、缺失与来源；不凭空补造数值，不把描述性差异当因果结论 | `analyze_table`：CSV / TSV / JSON 解析，确定性描述统计（n、缺失、均值、中位数、样本标准差、极值）与分组均值对比、自动识别 Baseline 组 |
| `$paper-spine-figures` + `figure-story.md` + `visual-readiness-gate.md` + `figure_story_check.py` | 图是一等证据：先定科学问题、主面板、每面板职责与证据锚点、主张边界，再交付可编辑矢量源与图注；检查正文引用与资产哈希 | `backend/app/pipelines/scientific_figures.py`：`build_figure_story` / `validate_figure_story` / `render_scientific_svg` / `render_figure_caption`；纯 Python 生成独立可编辑 SVG（bar / line / scatter，含误差棒、单位、n、数据指纹） |
| `$paper-spine-deliver` + `interactive-intake.md` + `manuscript_export.py` + `execution_receipt.py` | 聊天里只追问缺失的必要决策，从同一语义源导出可编辑稿件、图表与参考文献；哈希快照收据；编译成功不等于科学/视觉就绪 | `backend/app/pipelines/manuscript_delivery.py`：`parse_chat_intake`、`assemble_manuscript`、`build_receipt` + `markdown_to_docx`；新增 `/api/v1/workflow` 与前端 `/workflow` 页面 |

### 与第一批能力的关系

第一批三项（支持库、导出守卫、参考文献清单）回答「证据是否可核查」；本批四项回答「从证据到可编辑论文如何走通」。交付前统一复用 `manuscript_guard.run_guards` 与 `support_bank.verify_support_bank`，存在 error 级问题时阻断打包，不产出误导性的「已交付」状态。

## 2. CLI 用法与实测输出

样例输入与输出位于 `output/paperspine_workflow/`（工作区产物，不入库）。以下命令在 `backend/` 目录执行：

```bash
D=../output/paperspine_workflow

# 1. 审阅文献：证据锚点 + 唯一来源去重 + 跨来源分歧
python -m app.cli literature-review --question "数据集 X 上的 mAP 对比结果是什么？" \
  --evidence $D/evidence.txt --out $D/literature_review.json --report-md $D/literature_review.md
# 实测：9 条发现 / 3 个唯一来源；支撑 9、部分 0、未支撑 0；分歧 1 项

# 2. 进行分析：描述统计与分组对比（不做推断检验）
python -m app.cli data-analysis $D/data.csv --group-by group --value-column score \
  --out $D/analysis.json --report-md $D/analysis.md
# 实测：3 行 / 3 列；数值列 2 个；分组对比 2 条

# 3. Results-as-Validation 映射校验
python -m app.cli results-validation $D/results_validation.md --out $D/results_validation.json
# 实测：PASS；1 行 / 已映射 1 行；错误 0 / 警告 0

# 4. 科学证据台账校验（planning / final）
python -m app.cli evidence-ledger $D/evidence_ledger.json --phase final \
  --out $D/ledger_check.json --report-md $D/ledger_check.md
# 实测：PASS（final）；有效链接 12 / 终态记录 4；问题 0 项

# 5. 绘制科学数据：可编辑 SVG + 图表故事契约 + 图注
python -m app.cli plot-data --analysis $D/analysis.json --x group --y score --kind bar \
  --question "改进管线是否提升 mAP？" --claim "改进组均值高于基线" \
  --conclusion "描述性提升 7.1 mAP" --boundary "仅限数据集 X 与匹配预算" \
  --results-unit 4.1 --label fig:main \
  --out $D/figure1.svg --story-out $D/figure_story.json --caption-out $D/caption.md
# 实测：bar / n=3 / 故事契约 PASS；SVG sha256=129477d112dc

# 6. 聊天提交决策解析（只追问缺失项）
python -m app.cli chat-intake "标题：《离线科研工作流》, 场景：report, 语言：中文" --out $D/intake.json
# 实测：完整；缺失 []

# 7. 组装可编辑稿件包
python -m app.cli deliver-manuscript --intake $D/intake.json --sections $D/sections.json \
  --evidence $D/evidence_blocks.json --figure-story $D/figure_story.json \
  --figure-svg $D/figure1.svg --figure-caption $D/caption.md \
  --literature-review $D/literature_review.json --results-validation $D/results_validation.json \
  --out-dir $D/delivery
# 实测：PASS；10 个文件；ZIP sha256=456b8558a09b
```

交付包内包含 `manuscript.md`（语义主源）、`manuscript.docx`（零依赖 OOXML 可编辑副本）、`figures/*.svg`（矢量科学图）、`captions.md`、各项 JSON 证据附件、`README.md`（重建说明）与 `receipt.json`（逐文件 SHA-256 快照）。

## 3. API 与前端

| 端点 | 作用 |
| --- | --- |
| `GET /api/v1/workflow/presets` | 四个阶段提示词（审阅文献 / 进行分析 / 绘制科学数据 / 提交可编辑论文） |
| `POST /api/v1/workflow/intake` | 聊天消息增量解析提交决策，返回 `missing_fields` 与精准追问 |
| `POST /api/v1/workflow/deliver` | 校验并生成稿件包，返回逐文件哈希与 ZIP 路径 |
| `POST /api/v1/workflow/deliver/zip` | 直接下载可编辑稿件包 ZIP，并带 `X-Literag-Zip-Sha256` 响应头 |

前端新增 `/workflow` 页面（顶栏「科研工作流」）：阶段提示词卡片、聊天式决策收集、Markdown 正文与 `[E*]` 证据编辑、一键下载 ZIP。守卫或 intake 失败时返回规范化的 `error.details`（422），不静默降级成假成功。

## 4. 边界声明

- 分析与绘图都是**确定性描述性规则**：不做显著性检验、置信区间或因果归因；缺测值被排除并计数，绝不补造数值。
- 图表故事要求显式声明 `source_data`、主面板与主张边界；仅放图片或图注不算正文集成，缺少交叉引用会阻断交付。
- `receipt.json` 是文件级哈希快照，明确标记 `scientific_readiness_inferred=false` 与 `visual_readiness_inferred=false`；打包成功不代表科学结论或视觉排版已获人工批准。
- 不引入 Skill 包 manifest / 五段 Agent 编排，不联网检索或投稿，不增加 `backend/requirements.txt` 之外的依赖。

## 5. 测试与验收

- 新增 `backend/tests/test_paperspine_workflow.py`：**29 项测试**（文献审阅 5、数据分析 6、结果映射与台账 5、科学图与故事 4、聊天提交与交付 5、API 3）。
- 全量 pytest：**790 passed / 2 skipped**（原 761 + 本轮 29），零回归。
- `verify.py` 5/5；`check_numbers.py` PASS 6 / WARN 0 / BLOCKED 0；前端 `tsc --noEmit` 零错误。

# 借鉴 nature-skills 的四项研究辅助机制

> 来源：`https://github.com/Yuan1z0825/nature-skills`（学术写作与科研绘图技能包）
> 借鉴日期：2026-12-20
> 原则：只借鉴可独立落地的机制，不照搬技能包形态；全部离线可用、stub 可跑、不改写答案。

nature-skills 是面向 Nature 论文表达与科研绘图的 Skill 集合，与 Literag（学术文献多模态 RAG）
场景相邻但形态不同。本次从其中挑出四项**质量判断机制**，改造成 Literag 的纯规则 pipeline，
不引入 AI 自由生成（避免 AI 味），不碰主检索链路。

## 四项机制对照

| 机制 | 来源 | Literag 落地 | 本地化改造要点 |
| --- | --- | --- | --- |
| 证据边界审查 | `nature-paper-xray/references/evidence-boundary.md` | `backend/app/pipelines/evidence_boundary.py` | 六个维度（数字一致性/baseline 对齐/选择压力/泄漏/成本范围/语气保真）全部改为可离线判定的文本信号；严重度四级原样保留 |
| 六维评分 | `nature-literature-pipeline/references/scoring-system.md` | `backend/app/pipelines/paper_scoring.py` | 权重 35/20/15/10/10/10 原样；主题分 <10 一票否决；总分一律本地重算，不信外部传入 |
| 参考文献核验 | `nature-ref-verifier/SKILL.md` | `backend/app/pipelines/ref_verifier.py` | DOI 格式/卷年冲突/页码漂移/作者异常/形近数字全部离线规则；Crossref 降为可选 `--online`，断网自动回退 |
| 深读协议 | `nature-paper-xray/references/deep-reading-protocol.md` | `backend/app/pipelines/deep_reading.py` | load-bearing/contributing/decoration/not-established 四分；只看提到该组件的句子，避免一处消融误判所有组件；不生成自由文本，只输出检查项 |

## 与现有模块的关系（不重叠）

- `claim_check.py` 回答"哪句话没出处"；`evidence_boundary.py` 回答"证据到底支不支持结论、有没有过度宣称"。
- `citation_check.py` 校验引文是否命中原文；`ref_verifier.py` 校验参考文献元数据（DOI/作者/页码）对不对。
- `faithfulness.py` 做整体忠实度；`deep_reading.py` 做论文深读的结构化检查清单。
- `failure_clinic.py` 归因 Bad Case；`paper_scoring.py` 在入库前/粗筛阶段给文献排序。

四者都是**只写报告、不改写答案**，符合项目"增强信号不改主链路"的惯例。

## CLI 用法（全部离线，不建 container）

```bash
cd backend
# 1. 证据边界：结论 vs 证据
python -m app.cli evidence-boundary --claims "It does improve." --evidence evidence.txt --out ../data/eb.json

# 2. 六维评分：30→5 粗筛
python -m app.cli score-papers papers.json --out ../data/scores.json

# 3. 参考文献核验：默认离线；--online 查 Crossref（断网自动降级）
python -m app.cli verify-refs refs.json --online --out ../data/refs.json

# 4. 深读协议：重建清单/承重判断/公式检查
python -m app.cli deep-read body.txt --component "cross-attention,backbone" --out ../data/deep.json
```

输入 JSON 格式见各命令 `--help`；四个命令均无副作用，不写索引、不联网（除显式 `--online`）。

## 测试与验证

- 新增 39 个单测：`test_evidence_boundary.py` 10 项、`test_paper_scoring.py` 7 项、
  `test_ref_verifier.py` 10 项、`test_deep_reading.py` 12 项。
- 四个命令均做了真实文件端到端跑通，非仅单测。
- 全量 pytest：`713 passed / 2 skipped`（原 674 + 新增 39），零回归。
- 数字收据 `check_numbers.py`：`PASS 4 / BLOCKED 2`（剩余两项为 Qdrant 服务未启动的历史环境问题，与本次改动无关）。

## 未借鉴 / 刻意不做

- **不照搬 Skill 包形态**：nature-skills 的 SKILL.md / manifest / 中英 README 镜像体系是给 Agent 用的，
  Literag 是 RAG 应用，不需要。
- **不做自由文本生成**：深读报告只给检查项与槽位名，不代写"论文实际主张"等段落——那会产生 AI 味。
- **不做实时联网依赖**：Crossref 核验设为可选，竞赛现场演示不靠网络。
- **不做评审打分**：来源明确说 acceptance / novelty 判断属于 `nature-reviewer`，本次未借鉴该技能。

---

# 第二批：Nature 论文写法（写作规范与一致性检查）

> 追加日期：2026-12-20。同一来源仓库，聚焦 `nature-writing` 与 `nature-shared`。
> 第一轮解决"文献怎么筛、怎么读、怎么核"；本轮解决"答案与文档怎么写才像 Nature 论文"。

## 四项落地对照

| 方向 | 来源 | Literag 落地 | 本地化改造要点 |
| --- | --- | --- | --- |
| 默认答案按 Nature 写法 | `nature-writing/static_core/stance.md`、`nature-abstract.md`、`output-format.md` | `backend/app/pipelines/prompts.py`（`PROMPT_VERSION = "v1.4"`） | 四段输出骨架不动，新增第 7–11 条：主张校准 / 证据链五环 / 数值一致 / 术语一致 / 边界声明；证据 `may/suggest` 不得写成 `does/shows`，无依据禁用 first ever、unprecedented、首次、必然、所有场景 |
| Nature 风格研读预设 | 同上（摘要式论证顺序） | `prompts.py` 第 6 个预设 `nature_reading` | 固定五节：研究缺口 Gap → 做法 Design → 发现 Discovery → 证据边界 Boundary → 意义 Payoff；缺失环节写"证据中未提及" |
| 写作规范检查器 | `nature-writing`、`nature-shared`、`check_consistency.py` | `backend/app/pipelines/nature_writing.py` + `cli writing-review` | 四查：overclaim 词表、hedge 对齐（复用 `evidence_boundary.check_modality`，不重复造词表）、证据链五环、同一数值不同小数位；只报 warning，不自动改写 |
| 项目文档一致性扫描 | `nature-shared/core/consistency-sweep.md` + `scripts/check_consistency.py` | `backend/app/pipelines/doc_consistency.py` + `backend/scripts/check_doc_consistency.py` + `cli consistency-sweep` | 三类：术语变体（默认 self-reference 与 standard-deviation，支持 `--term-group NAME=写法1\|写法2`）、数值精度、等值长度单位；跳过 Markdown 围栏代码块与 LaTeX 注释；只报"待核对" |

## CLI 用法（全部离线）

```bash
cd backend
# 写作规范检查：主张校准 / hedge 对齐 / 证据链 / 数值精度
python -m app.cli writing-review ../output/answer.md --evidence ../output/evidence.txt --out ../data/writing.json

# 项目文档一致性扫描：默认扫 README.md 与 docs/*.md
python scripts/check_doc_consistency.py --json
python -m app.cli consistency-sweep ../README.md ../docs/NATURE_SKILLS_BORROW.md \
  --term-group 'Qdrant=Qdrant|qdrant' --fail-on-findings
```

## 首次扫描结果（如实记录）

首次在 12 个文档（README + `docs/*.md`）上跑出 **14 项待核对**：
2 项术语变体是 README 自己介绍默认术语组时把英文写法逐一点名（典型的"文档描述规则本身触发规则"误报）；
12 项数值精度抽看上下文主要是"同值不同口径"或跨文档格式化差异，不是需要统一改掉的数据错误：

- `206`（计数）与 `206.0s`（视频时间戳）；
- `0.80`（逐题数值保真率）与 `0.800`（分题型 Recall@6）；
- `29` 与 `+29.0%`（同一提升幅度的不同写法）；
- `0.5 / 0.50`、`0.85 / 0.850`、`6.1 / 6.10` 等在不同表格/日志里的格式化差异。

按 nature-skills 的原意：扫描器只做机械计数并把上下文摆出来，是否统一由人判断，**不自动改写文档**。
另外 `check_consistency.py` 的数值精度对整数同样敏感（`1` 与 `1.0` 会报），在项目文档里噪声较大，
因此只在输出中标注"待核对"，并保留 `--fail-on-findings` 作为可选的本地质量门开关。

## 测试与验证（第二批）

- 新增 31 个单测：`test_nature_writing.py` 13 项、`test_doc_consistency.py` 16 项、
  `test_prompt_versions.py` +1（v1.4 规则与档案）、`test_preset.py` +1（第 6 个预设五环）。
- 全量 pytest：**744 passed / 2 skipped**（第一批 713 + 本轮 31），零回归。
- `verify.py` 5/5；`check_numbers.py` PASS 6 / WARN 0 / BLOCKED 0。

> 逐步命令与实际输出见上手教程 `docs/教程_Nature论文写法.md`（§2–§6 覆盖 Prompt v1.4、预设、写作检查、文档扫描与全量验收）。

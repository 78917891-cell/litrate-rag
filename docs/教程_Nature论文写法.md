# Literag「Nature 论文写法」功能教程

> 适用版本：Prompt **v1.4**（2026-12-20 落地，提交 `200cb9d`）
> 覆盖功能：默认回答按 Nature 写法、第 6 个研读预设 `nature_reading`、写作规范检查器 `writing-review`、项目文档一致性扫描 `consistency-sweep`
> 读者：第一次上手的使用者、准备答辩演示的同学、想继续改规则/加预设的维护者

这份教程只讲一件事：**怎么用 Literag 写出、检查并保持“像 Nature 论文”的答案与文档**。
全部命令离线可跑，不需要 GPU；没有配置 `LLM_API_KEY` 也能运行检查器与扫描器（问答会诚实降级为证据摘录模式，见 §3.3）。

---

## 0. 先看全貌

| 能力 | 代码位置 | 使用入口 | 作用 |
| --- | --- | --- | --- |
| Prompt v1.4 | `backend/app/pipelines/prompts.py` | 所有 `/api/v1/chat/query`、`/api/v1/chat/stream` 默认生效 | 生成约束：主张校准 / 证据链五环 / 数值一致 / 术语一致 / 边界声明 |
| `nature_reading` 预设 | `prompts.py` 的 `PRESETS` | 问答请求里带 `"preset": "nature_reading"`，或前端选「Nature 式论证研读」 | 把答案组织成 缺口→做法→发现→证据边界→意义 |
| 写作规范检查器 | `backend/app/pipelines/nature_writing.py` | `python -m app.cli writing-review ...` | 检查一段答案/文档是否符合 Nature 写法，只告警不改写 |
| 文档一致性扫描 | `backend/app/pipelines/doc_consistency.py`、`backend/scripts/check_doc_consistency.py` | `python backend/scripts/check_doc_consistency.py` 或 `python -m app.cli consistency-sweep ...` | 扫描术语变体、同一数值不同小数位、等值长度混用单位 |

四个能力共享同一条设计原则：**只提示、不改写；所有判定都是可解释的本地规则，不靠模型自由发挥。**

---

## 1. 准备环境

以下命令默认在**仓库根目录**执行（Windows 示例路径为 `C:/Users/ASUS/Desktop/RAG`，请按实际位置调整）。

### 1.1 激活虚拟环境

```bash
cd C:/Users/ASUS/Desktop/RAG

# Windows Git Bash
source .venv/Scripts/activate
# Windows PowerShell
# .venv\Scripts\Activate.ps1
# macOS / Linux
# source .venv/bin/activate

python --version        # 期望 Python 3.13.x
```

激活后 `python` 就是项目 `.venv` 里的解释器。也可以不激活，直接在命令里写
`.venv/Scripts/python.exe`（Windows）或 `.venv/bin/python`（macOS/Linux）。

### 1.2 配置模型（可选）

- 只跑检查器 `writing-review`、扫描器 `consistency-sweep`：**不需要**任何 Key。
- 想在问答里看到 v1.4 的完整答案结构：在 `backend/.env` 中配置 `LLM_API_KEY`（没有该文件时从 `backend/.env.example` 复制一份）。

### 1.3 启动后端（可选，跑接口示例时用）

```bash
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

看到 `Application startup complete` 即成功，接口文档在 `http://127.0.0.1:8000/docs`。
前端另开终端：

```bash
cd frontend
npm run dev             # http://localhost:3000
```

> 如果 8000 端口被占用，先停掉占用进程；前端端口固定在 3000（见 `package.json`）。

---

## 2. 默认回答如何遵守 Nature 写法（Prompt v1.4）

### 2.1 确认当前版本

```bash
curl -s http://127.0.0.1:8000/api/v1/prompts/current
# 期望：{"version":"v1.4"}

curl -s http://127.0.0.1:8000/api/v1/prompts/versions | python -m json.tool
```

版本接口返回 `v1.0`–`v1.4` 五条档案，**有且只有一条 `status = "current"`**（即 v1.4），
其余为 `archived`；每条都带「上一版暴露的问题（`problem`）→ 本版改动（`changes`）」。
测试 `test_prompt_versions.py` 锁定了“代码常量 = 接口当前版本”。

### 2.2 v1.4 在原有 6 条规则之上新增的 5 条

| 规则 | 要求 | 常见反例（会被判为过度宣称） | 建议写法 |
| --- | --- | --- | --- |
| 7 主张校准 | 结论强度不得超过证据 | 证据 `may improve`，结论写 `does improve` / “显著提升”；无依据写“首次/首创/unprecedented/革命性/必然/完全解决/所有场景” | “在本文设置下可能提升”；只有证据原文明确说首次才写首次，并注明是原文表述 |
| 8 证据链五环 | 贡献叙述按 缺口→做法→发现→证据边界→意义 组织 | 只列“我们提出 X，效果很好”，没交代解决什么缺口、局限在哪 | 缺哪环就明说“证据中未提及”，不编造 |
| 9 数值一致 | 同一指标全文同一小数位；同一物理量不混用单位 | 一处 `0.775`、另一处 `0.7750`；一处 `35 mm`、另一处 `3.5 cm` | 统一写成 `0.775`（或全文统一 `0.7750`） |
| 10 术语一致 | 同一概念同一种写法，首次出现给英文原文 | “注意力机制”与“注意力模块”混用指同一个东西 | 全文统一一个说法 |
| 11 边界声明 | 写清适用数据、设置与条件 | “所有场景都能用” | “在长文档问答设置下、仅限英文语料” |

原有 6 条（只用证据、`[E*]` 引用、区分原文与推断、图表/公式要求、中文回答保留英文术语、证据不足要说明）与四段输出骨架（结论 / 细节展开 / 推断（非原文）/ 证据不足说明）保持不变。

### 2.3 直接查看系统提示全文

```bash
cd backend
python -c "from app.pipelines.prompts import PROMPT_VERSION, SYSTEM_ANSWER; print(PROMPT_VERSION); print(SYSTEM_ANSWER)"
cd ..
```

答辩时可以把这段输出和 `docs/PROMPT_LOG.md` §6.27 对照，说明每条规则对应哪类 bad case。

---

## 3. 用 `nature_reading` 预设做五环研读

### 3.1 查看全部预设

```bash
curl -s http://127.0.0.1:8000/api/v1/chat/presets | python -m json.tool
```

共 6 个：`full_reading`、`ablation`、`related_work`、`pros_cons`、`bilingual`、`nature_reading`（最后一个是本轮新增）。
前端 `/chat` 页的预设按钮直接来自这个接口，不需要改前端。

### 3.2 查看预设要求的结构

```bash
cd backend
python -c "from app.pipelines.prompts import get_preset; p = get_preset('nature_reading'); print(p.label); print(p.answer_addendum)"
cd ..
```

`nature_reading` 要求模型按五节回答：

```text
## 一、研究缺口（Gap）
## 二、做法（Design）
## 三、发现（Discovery）
## 四、证据边界（Boundary，含适用条件与局限）
## 五、意义（Payoff）
```

并要求：主张强度与证据一致（证据 `may/suggest` 不得写成 `does/shows`）、无依据不用“首次/首创/革命性/必然”、
同一数值小数位全文统一、每节带 `[E*]` 引用、缺失环节明写“证据中未提及”。

### 3.3 发一次请求

```bash
# 取一篇已入库论文的 paper_id
PID=$(curl -s http://127.0.0.1:8000/api/v1/papers | python -c "import sys,json; print(json.load(sys.stdin)[0]['paper_id'])")

curl -s -X POST http://127.0.0.1:8000/api/v1/chat/query \
  -H 'Content-Type: application/json' \
  -d "{\"question\": \"请按 Nature 五环研读这篇论文\", \"paper_ids\": [\"$PID\"], \"preset\": \"nature_reading\"}" \
  | python -m json.tool
```

前端等价操作：打开 `/chat` → 选择论文 → 点「Nature 式论证研读」→ 提问。

> **降级说明**：没有配置 `LLM_API_KEY` 时，接口返回 `"degraded": true`，
> `answer` 是证据原文摘录（明确标注“非大模型生成”），不会出现五节结构——这是刻意的诚实降级，不是 bug。
> 想看 v1.4 + 五环的完整生成效果，配置 Key 后重启 uvicorn 再问一次即可。
> 无论是否降级，下面的写作检查器都可以独立运行。

---

## 4. 写作规范检查器 `writing-review`

### 4.1 造一组反例文本

```bash
mkdir -p output/tutorial_nature_demo

cat > output/tutorial_nature_demo/answer.md <<'EOF'
本研究首次提出该方法，必然适用于所有场景。The method does improve accuracy in long-document QA.
实验显示 Recall@6 达到 0.7750；而 Table 2 中同一指标写为 0.775。
EOF

cat > output/tutorial_nature_demo/evidence.txt <<'EOF'
The method may improve accuracy in long-document QA. Recall@6 reaches 0.7750 in Table 2.
EOF
```

### 4.2 运行检查

```bash
cd backend
python -m app.cli writing-review ../output/tutorial_nature_demo/answer.md \
  --evidence ../output/tutorial_nature_demo/evidence.txt \
  --require-chain --out ../output/tutorial_nature_demo/writing_report.json
cd ..
```

实际输出（7 项发现）：

```text
写作规范检查：7 项发现；证据链 gap=missing / design=present / discovery=present / boundary=present / payoff=missing
  [warning] overclaim_lexicon: 出现强断言词「首次」：核对证据原文是否真的支持；无依据则改为校准表述
  [warning] overclaim_lexicon: 出现强断言词「必然」：核对证据原文是否真的支持；无依据则改为校准表述
  [warning] overclaim_lexicon: 出现强断言词「所有场景」：核对证据原文是否真的支持；无依据则改为校准表述
  [warning] numeric_precision_variant: 数值 0.7750 出现多种精度：['0.775', '0.7750']；统一为同一精度
  [warning] hedge_misaligned: 证据用「may」，结论升级为「does」；原文只给可能性/部分场景
  [warning] evidence_chain_missing: 证据链缺少「gap」环节（Nature 摘要式写法要求缺口→做法→发现→证据/边界→意义）
  [warning] evidence_chain_missing: 证据链缺少「payoff」环节（Nature 摘要式写法要求缺口→做法→发现→证据/边界→意义）
已写出 ..\output\tutorial_nature_demo\writing_report.json
```

### 4.3 结果代码说明

| code | 触发条件 | 处理建议 |
| --- | --- | --- |
| `overclaim_lexicon` | 命中 first ever / unprecedented / revolutionary / 首次 / 首创 / 必然 / 绝对 / 所有场景 等强断言词 | 回到证据原文核对；无依据就删掉或改成校准表述，原文确实这么说则注明“原文表述” |
| `hedge_misaligned` | 证据用 `may/suggest` 等限定，结论却用 `does/shows` 等强断言（复用 `evidence_boundary.check_modality`） | 结论降回 `may / 可能 / 在本文设置下` |
| `numeric_precision_variant` | 同一数值在文本中出现不同小数位（如 0.775 与 0.7750） | 统一小数位；若本就是两个不同指标，忽略即可 |
| `evidence_chain_missing` | 仅当传入 `--require-chain`：五环中某一环缺失 | 补上该节；确实没有证据就写“证据中未提及” |

输出 JSON（`writing_report.json`）包含 `version`（`nature-writing-lex-v1`）、`findings[]`、`chain_status`（五环 `present/missing`）。
`chain_status` 的五个键固定为 `gap / design / discovery / boundary / payoff`。

> `writing-review` 的退出码恒为 0——它只出报告、不做门禁，也**绝不自动改写**原文；
> 是否采纳由人判断。想做成自动检查，读取 JSON 的 `findings` 长度即可（见 §7.4）。

### 4.4 按建议改写后再跑一次

```bash
cat > output/tutorial_nature_demo/answer_fixed.md <<'EOF'
缺口：现有方法在长文档问答上的效果尚未明确。本研究提出一种方法，证据原文表述为 may improve accuracy。
发现：实验显示 Recall@6 达到 0.7750。边界：该结论仅适用于长文档问答设置。
意义：这一结果有助于后续检索方法研究。
EOF

cd backend
python -m app.cli writing-review ../output/tutorial_nature_demo/answer_fixed.md \
  --evidence ../output/tutorial_nature_demo/evidence.txt --require-chain
cd ..
```

实际输出为 `0 项发现；证据链 gap=present / design=present / discovery=present / boundary=present / payoff=present`。
改写要点只有四条：删掉无依据强断言、把 `does` 降回 `may`、统一成 0.7750、补齐缺口与意义两节。

---

## 5. 项目文档一致性扫描

### 5.1 扫描整个项目文档

```bash
# 仓库根目录
python backend/scripts/check_doc_consistency.py
```

默认扫描 `README.md` 与 `docs/*.md`，当前实测输出（13 个文件 / 16 项待核对 = 2 项术语变体 + 14 项数值精度）：

```text
文档一致性扫描：13 个文件，16 项待核对（警告，需人工看上下文）
[term_variants_present] 术语组「self-reference」出现多种写法：this study=4, this work=4, this paper=2, this article=2；...
...
```

> 首次扫描（未加入本教程前）是 12 个文件 / 14 项待核对；加入本教程后文件数 +1，教程正文中的
> 示例与说明让数值精度从 12 项变为 14 项。文档内容变化后扫描数会随之变化，以实际输出为准。

扫描结果里有两类著名的“误报”，正好说明为什么它只报警告：

1. **README 自己介绍默认术语组**（列出 `this study / this work / ...`）→ 触发 `term_variants_present`；
2. **整数与带小数写法混用**（`1` 与 `1.0`、`206` 与视频时间戳 `206.0s`、`0.80` 与 `0.800` 是不同指标）→ 触发 `numeric_precision_variant`。

### 5.2 用两个样例文件看三类命中的完整输出

```bash
cat > output/tutorial_nature_demo/doc_a.md <<'EOF'
The cover is 35 mm thick. This study uses GraphNet and reports standard deviation.
EOF

cat > output/tutorial_nature_demo/doc_b.md <<'EOF'
The cover is 3.5 cm thick. This work uses Graph Net and reports SD.
EOF

cd backend
python -m app.cli consistency-sweep ../output/tutorial_nature_demo/doc_a.md ../output/tutorial_nature_demo/doc_b.md \
  --term-group 'method=GraphNet|Graph Net' --fail-on-findings
echo "exit=$?"
cd ..
```

实际输出（4 项待核对，退出码 1）：

```text
文档一致性扫描：2 个文件，4 项待核对（警告不代表必须改写）
  [term_variants_present] 术语组「self-reference」出现多种写法：this study=1, this work=1；核对是否指同一概念并统一
    ../output/tutorial_nature_demo/doc_a.md:1: This study
    ../output/tutorial_nature_demo/doc_b.md:1: This work
  [term_variants_present] 术语组「standard-deviation」出现多种写法：standard deviation=1, SD=1；...
  [term_variants_present] 术语组「method」出现多种写法：GraphNet=1, Graph Net=1；...
  [equivalent_length_unit_variant] 等值长度 0.035 m 出现多种单位：cm=1, mm=1；核对并在全篇统一单位
    ../output/tutorial_nature_demo/doc_b.md:1: 3.5 cm
    ../output/tutorial_nature_demo/doc_a.md:1: 35 mm
exit=1
```

### 5.3 三类检查与参数

| code | 含义 | 说明 |
| --- | --- | --- |
| `term_variants_present` | 同一术语组出现两种及以上写法 | 默认两组：`self-reference`（this study / this work / this paper / this article）、`standard-deviation`（standard deviation / SD / Std）；大小写不敏感，代码围栏内跳过 |
| `numeric_precision_variant` | 数值相等但小数位不同 | 例：29 与 29.0、0.775 与 0.7750；版本号 `1.2.3` 不会误报 |
| `equivalent_length_unit_variant` | 换算后相等的长度用了不同单位 | 例：35 mm 与 3.5 cm（都等于 0.035 m）；`mM`（毫摩尔）不会被当成 `mm` |

两者都支持的参数：

| 参数 | 作用 |
| --- | --- |
| `--term-group 'NAME=写法1\|写法2'` | 追加项目专用术语组，可重复 |
| `--no-default-term-groups` | 关闭内置的两组默认术语 |
| `--json` | 输出完整 JSON（`version / files / findings`） |
| `--out FILE` | 把 JSON 结果写到文件（脚本与 CLI 均支持） |
| `--fail-on-findings` | 有任一项待核对时退出码为 1（默认 0）；适合当本地质量门 |

脚本位置：`backend/scripts/check_doc_consistency.py`；等价 CLI：
`cd backend && python -m app.cli consistency-sweep ../README.md ../docs/xxx.md`。

---

## 6. 跑一遍完整验收

```bash
# 以下均在仓库根目录、已激活 venv 的前提下

python backend/scripts/verify.py
# 期望末尾：通过 5/5 项
# 依次为：后端 pytest / 前端 tsc / CLI info / eval-diff 自比 / 检索质量门禁（held_out）

python backend/scripts/check_numbers.py
# 期望：PASS 6 / WARN 0 / BLOCKED 0（重跑 pytest 与 Qdrant 点数，核对文档里的关键数字）

python backend/scripts/check_submission.py
# 期望：PASS 15 / WARN 0 / BLOCKED 2
# 两项 BLOCKED 是平台侧事项：公开视频链接未填 + 工作区有未跟踪的 output/ 目录；不代造假通过

cd backend && python -m pytest tests -q -p no:cacheprovider
# 期望：790 passed, 2 skipped
```

本轮 Nature 写法相关测试分布：`test_nature_writing.py` 13 项、`test_doc_consistency.py` 16 项、
`test_prompt_versions.py` 与 `test_preset.py` 各 +1；其余为原有回归。全部测试不联网、不依赖 GPU。

---

## 7. 常见问题排查

### 7.1 `verify.py` 第 5 项失败 / `check_qdrant.py` 报未启用

检索质量门禁需要 Qdrant。确认 `backend/.env` 的 `QDRANT_MODE=server`（或 local）且 Qdrant 正在运行：

```bash
# Windows 原生二进制需在含 config 的目录启动（示例：C:/Users/ASUS/qdrant-server）
cd C:/Users/ASUS/qdrant-server && ./qdrant.exe

# 另开终端检查
python backend/scripts/check_qdrant.py --json   # 期望 "points": 33
```

Qdrant 未启动时后端会降级为内存模式，问答仍可演示，但 `verify.py` 的 held_out 门禁会失败（这是诚实失败）。
`docs/SUBMISSION_READINESS.md` 会用当前快照记录这类状态，属正常。

### 7.2 没有 `LLM_API_KEY` 时，为什么看不到五环答案？

降级模式下回答是证据摘录，不会调用模型，因此不执行 `SYSTEM_ANSWER` 的 v1.4 规则。
检查器、扫描器、单测都不依赖 Key，可正常验收。要看模型生成的五环答案，在 `backend/.env` 配置
`LLM_API_KEY` 后重启 uvicorn。

### 7.3 `writing-review` 为什么不返回非零退出码？

它被刻意设计成“只报告、不裁决、不改写”。需要机器门禁时，读它的 JSON 自行判断，例如：

```bash
python -c "import json,sys; d=json.load(open('output/tutorial_nature_demo/writing_report.json', encoding='utf-8')); sys.exit(1 if d['findings'] else 0)"
```

### 7.4 扫描器报了我确定没问题的项怎么办？

忽略即可。它只做机械计数：同一数值可能是两个不同指标（`0.80` 与 `0.800`），
`this study/this work` 可能只是文档在介绍术语组本身。拿不准时按提示的行号打开原文看上下文。

### 7.5 命令里的引号在 Windows 报错

`curl -d "{...}"` 里的嵌套引号在 Git Bash 下按教程写法可用；在 PowerShell / cmd 中请改用对应的转义，
或直接使用前端页面 / Python `requests` 调用，避免 shell 引号差异。
运行 CLI 示例时建议用 Git Bash。

---

## 8. 维护者：如何继续修改与扩展

### 8.1 文件地图

| 文件 | 职责 |
| --- | --- |
| `backend/app/pipelines/prompts.py` | `PROMPT_VERSION`、`SYSTEM_ANSWER`、`PRESETS`（含 `nature_reading`） |
| `backend/app/api/routes/prompts.py` | `CHANGELOG` 演进档案，接口输出时按代码常量重算 `current` |
| `backend/app/pipelines/nature_writing.py` | 写作四查：`check_overclaim` / `check_hedge_alignment` / `check_evidence_chain` / `check_numeric_precision`，主入口 `review_writing` |
| `backend/app/pipelines/doc_consistency.py` | 文档三扫：`check_term_groups` / `check_numeric_precision` / `check_length_units`，主入口 `run_consistency_checks` |
| `backend/app/cli_research.py`、`backend/app/cli.py` | 注册 `writing-review`、`consistency-sweep` 子命令 |
| `backend/scripts/check_doc_consistency.py` | 项目文档扫描脚本入口（默认 README + `docs/*.md`） |
| `backend/tests/test_nature_writing.py`、`test_doc_consistency.py`、`test_preset.py`、`test_prompt_versions.py` | 对应单测 |
| `docs/NATURE_SKILLS_BORROW.md` | 借鉴来源、落地对照、首次扫描结果 |
| `docs/PROMPT_LOG.md` §6.27 | 本轮 v1.4 的 bad case 与修法记录 |

### 8.2 改 Prompt 必须同步的四件事

1. 改 `prompts.py` 的 `SYSTEM_ANSWER` 并递增 `PROMPT_VERSION`；
2. 在 `app/api/routes/prompts.py` 的 `CHANGELOG` 追加该版本档案（`problem` + `changes`），旧版 `status` 置 `archived`；
3. 同步文档中的“当前版本”口径（`README.md`、`docs/申报文档.md`），并在 `docs/PROMPT_LOG.md` 追加一轮记录；
4. 更新 `tests/test_prompt_versions.py` 里的版本断言并跑全量测试；若测试总数变化，同步 `README.md`、`docs/申报文档.md`、`docs/NUMBER_RECEIPTS.json` 后跑 `check_numbers.py`（收据不过就会 BLOCKED）。

### 8.3 加/改研读预设

在 `PRESETS` 增加 `PresetDef(id, label, hint, prompt, answer_addendum)` 即可，前端自动读取 `/chat/presets`。
注意 `tests/test_preset.py` 断言预设数量与 id 集合，新增预设要同步该测试。

### 8.4 扩展写作检查或文档扫描

- 新的写作检查：写一个返回 `list[WritingFinding]` 的纯函数，在 `review_writing` 里调用，补对应单测；严重度目前统一用 `warning`。
- 新的文档术语组：临时用 `--term-group`；若要默认生效，加到 `doc_consistency.DEFAULT_TERM_GROUPS` 并同步单测。

---

## 9. 演示产物与清理

本教程生成的示例文件保留在 `output/tutorial_nature_demo/`（`output/` 未被 Git 跟踪，不会进入提交）：

- `answer.md` / `evidence.txt`：反例与证据
- `answer_fixed.md`：按建议改写后的通过样例
- `writing_report.json`：写作检查 JSON 报告
- `doc_a.md` / `doc_b.md`：文档一致性扫描样例

不需要时删除该目录即可；不要在未确认路径的情况下批量删除其他文件。

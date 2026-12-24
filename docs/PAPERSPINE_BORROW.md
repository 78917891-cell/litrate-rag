# 参照 PaperSpine 落地的三项科研证据能力

> 来源：`https://github.com/WUBING2023/PaperSpine.git`（v6.0.0-beta.2 / V5 脚本，MIT）
> 落地日期：2026-12-24
> 原则：只取可离线落地的科研证据机制，改写成 Literag 的纯函数管线与 CLI；不引入 Skill 包形态、不代写论文。

PaperSpine 是面向科研 Agent 的 AI for Science Skill 包，五段工作流是 study → followwriting → figures → review → deliver，V5 附带 `citation_support_bank`、`reference_inventory`、`latex_guard` 等校验脚本。Literag 定位为**个人学术论文研读辅助工具**，因此把其中与「证据可核查」直接相关的三项机制改造成离线、可单测、可复现的命令行能力。

## 三项落地对照

| 来源机制 | Literag 落地 | 本地改造与改进 |
| --- | --- | --- |
| `citation_support_bank.md` + `citation_bank_check.py`（主张句 → 引用来源的行表、来源身份去重与结构校验） | `backend/app/pipelines/support_bank.py` + `cli support-bank` | 原脚本校验人工填写的 Markdown 表；这里改为**从答案与证据自动生成行表**，复用 `claim_check` 判定支撑档位，复用 `citation_check` 的逐字口径校验 snippet。来源身份按 DOI / arXiv / PMID / BibTeX / URL / 归一化标题稳定派生，兼容中文标题；`--verify` 区分 error（结构 / 悬空引用）与 warning（未支撑 / 引用错配 / 来源复用） |
| `latex_guard.py` / `word_guard.py`（导出稿件结构守卫） | `backend/app/pipelines/manuscript_guard.py` + `cli manuscript-guard` | 收敛到 Literag 的导出笔记场景：新增 `[E*]` 引用悬空检查（对照证据编号清单）、正文 `$` / `$$` 定界符配对、序列化 LaTeX 命令、环境括号、冲突标记、占位符、BibTeX cite key、未转义 `&`；并复用 `nature_writing` 的过度宣称与数值精度检查。不替代 LaTeX 编译，error 返回退出码 1、warning 只提示 |
| `reference_inventory.py` + `source_index.md`（本地参考文献清单索引） | `backend/app/pipelines/reference_inventory.py` + `cli reference-inventory` | 解析 BibTeX / JSON，按稳定来源身份去重并分配 `REF001` 编号；复用 `ref_verifier.verify_offline` 做 DOI、年份、页码、作者离线核验，输出字段完整度与去重记录。这样同一篇论文换 citation key 不会抬高唯一来源数，直接支撑支持库去重口径 |

## CLI 用法与实测输出

```bash
cd backend
# 1. 生成主张—证据支持库并自检
python -m app.cli support-bank \
  --answer ../output/paperspine_demo/answer.txt \
  --evidence ../output/paperspine_demo/evidence.txt \
  --sources ../output/paperspine_demo/sources.json \
  --out ../output/paperspine_demo/bank.json \
  --report-md ../output/paperspine_demo/support_bank.md
# 支持库生成：4 条主张 / 1 个唯一来源；支撑 2、部分 1、未支撑 1；自检错误 0 / 警告 3

python -m app.cli support-bank --verify ../output/paperspine_demo/bank.json

# 2. 导出稿件结构守卫
python -m app.cli manuscript-guard ../output/paperspine_demo/draft.md \
  --evidence ../output/paperspine_demo/evidence.txt \
  --bib ../output/paperspine_demo/refs.bib \
  --report-md ../output/paperspine_demo/guard.md
# 导出守卫：2 项发现（错误 1 / 警告 1）
#   [error] math_delimiter: $$ 显示公式定界符未成对闭合
#   [warning] placeholder (第 2 行): 残留占位符 TODO
# 退出码 1（存在 error）

# 3. 参考文献清单索引
python -m app.cli reference-inventory ../output/paperspine_demo/refs.bib \
  --report-md ../output/paperspine_demo/source_index.md
# 参考文献清单：输入 3 条 / 去重 2 条 / 重复 1 条 / 字段不全 1 条
```

`support-bank` 实测的 3 条警告分别是 `citation_mismatch`（第 3 句标了 `[E1]`，但内容最佳匹配是 `[E2]`）、`unsupported_claim`（第 4 句过度宣称且无证据支撑）、`repeated_source_use`（3 条主张复用同一 DOI，唯一来源数仍为 1）。示例输入与输出均在 `output/paperspine_demo/`（工作区产物，不入库）。

## 与现有模块的分工

| 模块 | 回答的问题 |
| --- | --- |
| `citation_check` | 每条 Citation 的 snippet 是否逐字出现在证据原文中 |
| `claim_check` | 具体哪一句没出处、锚点是否错配 |
| `support_bank` | 把逐句核查结果固化成「主张—来源」支持库，并防止重复引用抬高唯一来源数 |
| `manuscript_guard` | 导出稿件本身有没有渲染 / 结构硬伤 |
| `reference_inventory` | 本地参考文献清单是否去重、字段是否完整、元数据是否自洽 |
| `verify-refs` | 单条参考文献元数据的离线 / 可选 Crossref 核验 |

六者都是**只写报告、不改写答案或原文**，失败或 stub 时回退原行为，不碰主检索链路。

## 未引入的范围

- 不引入 Skill 包的 `SKILL.md` / manifest / 五段 Agent 编排形态。
- 本批不做论文代写、Followwriting、科研绘图与可编辑稿件交付——超出「个人研读辅助」定位；后续第二批已按离线纯函数口径补齐审阅文献、分析、科学绘图与聊天交付可编辑稿件，见 `docs/PAPERSPINE_WORKFLOW.md`。
- 不引入联网依赖（Crossref 核验仍只是 `verify-refs` 的可选 `--online`）。
- 不引入额外第三方依赖，三项能力全部沿用 `backend/requirements.txt` 中的标准库与现有模块。

## 测试与验收

- 新增 `backend/tests/test_paperspine_features.py`：**17 项测试**（支持库 5、导出守卫 6、参考文献清单 3、CLI 契约与端到端 3）。
- 全量 pytest：**761 passed / 2 skipped**（原 744 + 本轮 17），零回归。
- `verify.py` 5/5；`check_numbers.py` PASS 6 / WARN 0 / BLOCKED 0。
- 文档一致性扫描与 README 功能清单 75–77 同步更新。

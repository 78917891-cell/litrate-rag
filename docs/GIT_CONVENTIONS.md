# Git 仓库规范与 Release 说明

> Literag 仓库的版本管理约定：提交信息、分支策略、标签（Release）与本次比赛的提交计划。
> 目标：**让评审翻 `git log` 就能看懂项目的演进脉络**，而不是看到一堆 "fix" / "update" / "最终版"。

---

## 1. Commit Message 规范

采用 [Conventional Commits](https://www.conventionalcommits.org/) 的中文适配版：

```
<type>(<scope>): <一句话描述>

[可选的正文：为什么这么改、改了什么、影响面]

[可选的脚注：Refs #issue / BREAKING CHANGE: ...]
```

### 1.1 允许的 type

| type | 用途 | 示例 |
| --- | --- | --- |
| `feat` | 新功能 | `feat(retrieval): 查询意图路由 + 自适应 topK` |
| `fix` | 缺陷修复 | `fix(feedback): 同秒插入排序不稳定，改用 rowid 决胜` |
| `refactor` | 重构（不改变外部行为） | `refactor(generation): 证据预算改为两级裁剪策略` |
| `perf` | 性能优化 | `perf(parser): 首页文本复用，避免重复 get_text` |
| `test` | 测试增补 | `test(meta): 元数据抽取 15 例单测` |
| `docs` | 文档 | `docs(readme): 参赛材料清单与测试数更新` |
| `chore` | 构建 / 配置 / 杂项 | `chore: 初始化仓库与 .gitignore` |
| `style` | 纯格式（不影响语义） | `style(frontend): 统一筛选条间距` |

### 1.2 允许的 scope（按目录）

`backend` / `frontend` / `retrieval` / `ingestion` / `generation` / `parser` /
`chat` / `papers` / `compare` / `export` / `devlog` / `feedback` / `eval` /
`infra`（配置与工程化）/ `readme` / `ppt`。scope 可省略（如 `chore: ...`）。

### 1.3 硬性规则

1. **首行 ≤ 50 字符**（中文字符按 1 字计），一句话说清「做了什么」。
2. **首行用动词开头**（新增 / 修复 / 支持 / 重构……），禁止 `修改文件`、`更新代码` 这类无信息描述。
3. **禁止 `wip` / `tmp` / `最终版` / `final` 进主干历史**——半成品用分支或 `git stash`。
4. 涉及「为什么」的非平凡改动，正文必写原因（本次比赛尤其欢迎真实踩坑记录，评审点之一）。
5. 一个 commit 只做一件事；UI + 后端 + 文档能拆就拆。

### 1.4 示例

```
fix(retrieval): 稠密召回静默失效，qdrant 新版移除 search()

qdrant-client 1.19.1 起 `search()` 被移除并落到 query_points()，
旧写法不报错但返回空 → dense 召回实际为空，评测 Recall 被低估。
本次改为优先 query_points()，旧版回退 search()，并补回归测试。

Refs: docs/EVAL_REPORT.md#6.5
```

---

## 2. 分支策略

单人冲刺 + 比赛评审场景，采用**极简主干模型**：

| 分支 | 说明 |
| --- | --- |
| `main` | 唯一长期分支，始终保持「可演示」状态：随时 `pip install && npm run dev` 能跑通全链路 |
| `feat/<主题>` | 单个功能开发（超过半天的活才开），完成后 squash 合并回 `main` |
| `fix/<主题>` | 缺陷修复分支 |

规则：

- `main` 上的每次提交都必须通过 `pytest`（后端）与 `tsc --noEmit`（前端）——**提交即验证**。
- 不引入 `develop` / `release` 分支：本项目只有一个「可演示版本」，没有多版本维护需求。
- 合并用 `git merge --no-ff`（保留分支痕迹）或 squash 后删除特性分支，二选一，全仓统一。

---

## 3. Release / 标签说明

比赛交付物以 **tag 锚定版本**，tag 即评审入口：

| 标签 | 含义 | 示例 |
| --- | --- | --- |
| `v0.1.0` | MVP：上传 → 解析 → 问答 → 引用溯源全链路可跑 | 首个可演示版本 |
| `v0.2.0` | 横向对比 + 研读预设 + 导出（BibTeX/docx） | 功能扩展 |
| `v0.3.0` | 检索链路增强 + 评测体系（Recall@6 1.000） | 质量冲刺 |
| `v1.0.0` | 参赛最终版：答辩 PPT / Git 规范 / README 材料齐全 | **比赛提交点** |

语义化版本（SemVer）：`MAJOR.MINOR.PATCH`

- `MAJOR`：架构级重构或不兼容变更（比赛期间预计不变）
- `MINOR`：新功能（向后兼容）
- `PATCH`：缺陷修复、文档与测试补丁

### 3.1 打标签的流程

```bash
# 1. 确认主干干净且测试全绿
git status && git pull --ff-only
cd backend && python -m pytest tests/ -q && cd ../frontend && npx tsc --noEmit

# 2. 打附注标签（带说明信息，供 git show 追溯）
git tag -a v1.0.0 -m "v1.0.0 参赛最终版：8 页答辩 PPT、评测 Recall@6 1.000、255 项单测"

# 3. 推送标签（如配置了远端）
git push origin v1.0.0
```

### 3.2 本次仓库的标签现状

| 标签 | 对应内容 |
| --- | --- |
| `v1.0.0` | 参赛主体版：8 页答辩 PPT、评测 Recall@6 1.000、192 项单测 |
| `v1.1.0` | 能力增补版：交叉引用锚点联动召回、检索置信门控、研读项目持久化、Bad Case 分类复盘、Prompt 版本管理、术语词典、增量入库、Docker 化；255 项单测，评测 Recall@6 保持 1.000 |
| `v1.2.0` | 工程质量版：上下文增强精排、多查询视角 RRF 融合、Embedding 身份绑定、Precision/MRR/Hit 指标、eval-diff 对比工具、一键验收脚本；338 项单测 + 1 项环境 skip，工作区干净 |

**建议评审以 `v1.2.0` 为入口**——该 tag 对应的提交包含全部能力与最新工程补强；
`v1.0.0` / `v1.1.0` 保留用于对照「增补前后的演进」。

### 3.3 v1.2.0 发布说明（2026-12-10）

- **检索质量**：CrossEncoder 候选加入论文标题、章节路径、父块首句；复杂题生成最多 2 个查询视角并按名次 RRF 融合，简单题与 Passthrough 降级不受影响。
- **索引安全**：向量集合绑定 `provider:model:dim` 身份；同维度换模型自动重建，旧索引无身份元数据时只补写不误删；元数据点不参与检索与文档计数。
- **评测可信度**：补齐 Precision@k / MRR@k / Hit@k 与 Answer Relevancy；新增 `eval_diff.py`，无需重跑模型即可对比两份评测报告，支持 CI 退步退出码。
- **可复现性**：新增一键验收脚本，串起 pytest、tsc、CLI info、eval-diff 自比；README 与 STEP_CHECKLIST 同步到 338 项测试的真实口径。
- **诚实边界**：当前验收机缺 `qdrant-client` / `pymupdf`，端到端 `evaluate.py` 未重跑，评测报告分数沿用历史可运行环境结果，未补造新数字。
- **发布动作**：本地打附注标签，未推送远端；仓库公开性与赛事视频链接由作者在平台侧执行。

---

## 4. 初始提交计划（一次性规范化入库）

由于本项目在比赛周期内以工作区形式开发（未实时提交），首次入库时按「演进叙事」拆为
4 个语义化提交，使 `git log` 自底向上复现真实开发顺序：

| # | 提交 | 内容 |
| --- | --- | --- |
| 1 | `chore: 初始化仓库骨架与工程配置` | `.gitignore` / `LICENSE` / `scripts/` / `README.md` |
| 2 | `feat(backend): FastAPI 三层架构、离线入库与在线检索生成管线` | `backend/` 全部源码（含 255 项单元测试与评测脚本） |
| 3 | `feat(frontend): Next.js 研读界面（论文库/预览/对话/对比/日志）` | `frontend/` 全部源码 |
| 4 | `docs: 参赛文档（答辩 PPT / Git 规范 / Prompt 日志 / 评测报告）` | `docs/` / `答辩PPT/` / `README.md` 更新 |
| 5 | `feat: 11 项能力增补——锚点联动召回/置信门控/研读项目/Bad Case复盘/Prompt版本管理` | `v1.1.0`：后端 6 个新路由/服务/仓储 + 8 个新测试文件、前端 3 个新页面、Docker 化、申报文档与 PPT 更新 |

> 说明：这是「补登记」而非篡改历史——每个提交的范围与真实开发模块一一对应，
> 提交信息里的技术决策均可在 `docs/PROMPT_LOG.md` 与 `docs/EVAL_REPORT.md` 中找到原始记录。
> 第 2~4 周迭代出的功能增强（意图路由 / 反馈闭环 / 轨迹可视化 / 冲突检测 / 元数据过滤 /
> 预算调度）与主体代码同文件演进，不再单独切分，避免交互式分块引入错误。

---

## 5. 入库内容边界（版权与安全）

以下内容**永不入库**（由 `.gitignore` 强制保证）：

| 排除项 | 原因 |
| --- | --- |
| `*.pdf` | 论文原文版权归原作者/出版方，仓库只含代码与文档（见 README §11.2） |
| `data/` | 运行时产物（解析缓存 / SQLite / Qdrant / 切图 / 日志），体积大且含论文内容 |
| `.env` / `.env.local` | API 密钥只存在于本地（见 README §11.3） |
| `node_modules/` / `__pycache__/` / `.venv/` | 依赖可由 lock/requirements 复现 |

验证方式：

```bash
git ls-files | grep -E '\.(pdf|env)$'   # 应无输出
git ls-files data/ | head               # 应无输出
```

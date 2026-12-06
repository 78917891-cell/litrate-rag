# AI 对话历史导出的 Prompt 历史快照 —— Literag 学术文献多模态 RAG 研读助手

> 一句话说明：本快照汇总 Literag 项目 **5 条核心功能迭代链**中「投向 AI 的 Prompt 原文」「用户指令原话」「事后修复记录」，并按**证据性质分级**逐链标注，使评委可以逐字核对——**但本快照不伪造逐轮 user/assistant 对话转录**。
>
> 赛事要求原文（引自任务书）：
> > 「AI 对话历史导出的 Prompt 历史快照：使用AI工具需要导出和AI的对话历史，如果AI工具不支持导出，可以截图或者录屏。须包含至少3个核心功能迭代时与AI交互的完整Prompt链（包含你的Prompt提问、AI的修改建议、以及你如何引导AI修复Bug的过程）。」

---

## 1. 证据性质分级与声明

### 1.1 本快照的证据性质（最重要）

**本项目保存的是「开发日志 + Prompt 版本档案 + 工作记忆」，而不是逐轮转录的 AI 对话记录（user / assistant 交替原文）。** 所使用的 AI 工具未导出逐轮对话，工作区也没有留下对话原文文件。因此本快照采用三级证据分级，逐链标注每一段引文的实际性质，**逐字引文用 `>` 引用块或 ``` 代码块保留原文标点与措辞，事后总结不还原「用户当时怎么问、AI 当时怎么答」**。

| 等级 | 名称 | 定义 | 本项目的具体载体 | 可否当「对话」读 |
| --- | --- | --- | --- | --- |
| **L1** | 逐字 Prompt 原文 | 项目以引用块 / 代码块保存的、确实投向 AI 的 Prompt 文本 | `PROMPT_LOG.md` §0~§5 的 Prompt 引用块；§4 的 v1.0 / v1.1 代码块；`backend/app/pipelines/prompts.py` 的 `SYSTEM_ANSWER` / `SYSTEM_REWRITE` / `SYSTEM_VLM_FIGURE` 等 | 只是「提问者一侧的原文」，**不含 AI 回答** |
| **L2** | 逐字用户指令原话 | 工作日志中用引号记录的、用户发出的指令原句 | 2026-11-10.md「界面可以优化一下」「按这个改」「就按预览的改」；2026-11-11.md「优化」；2026-10-23.md「整理主要程序文件并归为一个文件夹」 | 只是「用户一侧的原文」，**不含 AI 回答** |
| **L3** | 事后总结 | 故障修复后回填的现象 / 根因 / 修法表格与叙事 | `PROMPT_LOG.md` §6.x、`backend/app/api/routes/prompts.py` 的 `CHANGELOG`、各 memory 工作日志、`GIT_CONVENTIONS.md`、`EVAL_REPORT.md`、`STEP_CHECKLIST.md` | **只能逐字引用其总结文字**，不能据此还原当时的一问一答 |

### 1.2 不伪造声明（请评委首先阅读）

> **本快照不伪造逐轮对话；Bug 引导修复过程以 L3 事后总结 + Git commit + 回归测试 + 工作日志四处交叉印证，可核对性优于无上下文的对话截图。**

具体声明：

1. 本快照中**没有**任何一段文字被标称为「用户：…… / AI：……」的逐轮对话。所有 `>` 引用块与 ``` 代码块均为上述 L1 / L2 / L3 三类**已经存在于文件中**的原文，逐字保留。
2. 赛事要求中的「**AI 的修改建议**」一环，在本项目中对应的是**可核对的工程产物**：`PROMPT_LOG.md` 的「产出决策 / 迭代记录」「修法」表格、代码中的 `SYSTEM_ANSWER` 与 `CHANGELOG`、`git log` 的提交信息、回归测试文件的 docstring。本快照以「实现 / 产出（据 XXX，L3 事后总结）」呈现它们，**不宣称这是 AI 在某轮对话中的逐字发言**。
3. 赛事要求中的「**你如何引导 AI 修复 Bug 的过程**」一环，因无逐轮对话转录，本快照以**四路独立证据交叉印证**：① L3 事后归因表格（现象 / 根因 / 修法）；② Git commit 信息（`git log` 实测）；③ 回归测试（文件名 + 用例数 + docstring）；④ 工作日志（日期 + 逐字记录）。四路证据彼此指向同一件事，比「一张没有上下文的对话截图」更能被独立复核。
4. 凡材料中没有保存逐字原文处，一律写明「**记录中未保存逐字原文**」，绝不补全或猜测。
5. 本快照如实披露自身材料的局限，详见 **第 7 节「局限声明」**（包括：`PROMPT_LOG.md` §0 自标「原文摘要」、§6.10/6.11/6.12 为删除事故后凭上下文重写的恢复文本、工作区有未提交改动与脚本缺失、部分数字为不同时点快照等）。**主动披露这些，本身就是不伪造的证据。**

### 1.3 可核对性论证

- 一级证据（L1 Prompt）可直接与仓库代码逐字比对：`pipelines/prompts.py` 的 `SYSTEM_ANSWER` 与 `PROMPT_LOG.md` §4 的 v1.2 / v1.3 描述互相印证。
- 二级证据（L2 指令）有明确日期与工作日志文件路径，可 `Read` 核对。
- 三级证据（L3 总结）有 Git 提交哈希与 tag 锚定（`141d991` / `aa1cb71`），有回归测试文件与其 docstring，有 `EVAL_REPORT.md` 的真实跑分表——**每一条「修好了」都有测试或指标兜底，而不是一句对话里的「已修复」**。

---

## 2. 迭代链总览表

| # | 主题 | 时间（工作日志日期） | 证据等级构成 | 核心问题 | 结果 |
| --- | --- | --- | --- | --- | --- |
| 1 | 检索链路 | 2026-10-19 | L1（§3 Prompt）+ L3（§6.5 / 工作日志 / MEMORY / GIT 规范） | qdrant-client 1.19.1 移除 `search()`，`AttributeError` 被 `except` 吞掉，稠密召回静默为 0，被 BM25 单路掩盖 | `query_points()` + 旧版兼容；dense_recall 0→10 hits；Recall@6 最终 0.775→1.000 |
| 2 | 数据 / 并发 | 2026-10-20 | L1（§1 架构 Prompt，近似）+ L3（§6.5 第1行 / §6.11 / 工作日志 133-145 行） | SQLite `threading.Lock` 不可重入致事务死锁；重复上传在异步解析窗口内生成两篇论文并双跑 ingest | 无锁 `execute` + `status != failed` 复用；`test_upload_dedup.py` 11 例；测试 285→296 |
| 3 | 前端 / 渲染 | 2026-10-21 | L2/L3（用户点名核验）+ L3（§6.10 / §6.12）+ L1（§5 Prompt） | 手写 Markdown 渲染器不支持表格；后端裸 LaTeX 无 `$…$` 定界符，KaTeX 一条都没渲染 | 补 `table`/`h1` 块 + 公式定界符契约；冒烟 36/36→37/37；测试 296→301 |
| 4 | Prompt 本体 | 2026-10-20 ~ 10-21 | **L1 逐字最完整**（§4 v1.0/v1.1 代码块 + `SYSTEM_ANSWER` 全文 + `CHANGELOG` 四版） | 防幻觉 Prompt 从「拼证据」演进到「6 条硬约束 + 四段骨架 + 公式定界符」 | `PROMPT_VERSION="v1.3"`（工作区）；测试强制版本一致 |
| 5 | 界面改版 | 2026-11-10 ~ 11-11 | **L2 逐字最完整**（唯一「指令→执行→确认→再执行」链） | 传智杯评语「界面可以优化一下」驱动的蓝白卡片风改版与精修 | tsc 0 错误、Tailwind 编译通过、8 页面全 200 |

### 2.1 赛事三要素速查表（要求「≥3 条完整 Prompt 链」，本快照给出 5 条）

> 第二列严格按赛事原文「AI 的修改建议」设置。因无逐轮对话转录，本列呈现的是**可核对的工程产物**
> （产出决策 / 修法表格 / 代码 / CHANGELOG / commit / 测试 docstring），而非宣称其为 AI 在某轮对话中的逐字发言；边界见 §1.2 与 §10.1。

| 迭代链 | ① 你的 Prompt 提问 | ② AI 的修改建议（以工程产物替代，L3） | ③ 你如何引导 AI 修复 Bug |
| --- | --- | --- | --- |
| 链 1 检索链路 | §3.2 L1 逐字 Prompt 原文 | §3.3 产出决策：七个检索阶段 + `[E*]` 引用标记落地 | §3.5 四路交叉印证（归因表 / `git fix(retrieval)` / 回归测试 / 评测数字） |
| 链 2 数据 / 并发 | §4.2 L1 近似 Prompt（架构决策轮） | §4.3 / §4.4 子问题 A、B 的现象—根因—修法表格 | §4.5 四路交叉印证（含 `status != failed` 三态设计考量） |
| 链 3 前端 / 渲染 | §5.2 L1 逐字 Prompt + §5.3 L2 用户点名核验原话 | §5.4 / §5.5 表格渲染三步、公式定界符三处同时修 | §5.6 四路交叉印证（36/36→37/37、测试 296→301） |
| 链 4 Prompt 本体 | §6.2 v1.0 / v1.1 逐字代码块 + §6.3 v1.3 `SYSTEM_ANSWER` 全文 | §6.4 CHANGELOG 四版 `summary` / `changes` 逐字档案 | §6.5 版本一致性的引导修复 + 测试锁定 |
| 链 5 界面改版 | §7.2 L2 逐字用户指令原话（「界面可以优化一下」等） | §7.2 L3 执行记录与改版产出（蓝白卡片风 / 8 页面 200） | §7.2 「指令 → 执行 → 确认 → 再执行」循环，tsc 0 错误验收 |

---

## 3. 链 1【检索链路】qdrant-client 1.19.1 移除 `search()` 导致稠密召回静默失效

### 3.1 时间与来源

- 时间：2026-10-19（工作日志已完成任务，必做项①）
- 来源绝对路径与章节：
  - `C:/Users/ASUS/Desktop/RAG/docs/PROMPT_LOG.md` §3「检索链路（第 6~8 轮）」、§6.5「踩坑记录」表格第 6 行
  - `C:/Users/ASUS/WorkBuddy/2026-10-19-20-34-25/.workbuddy/memory/2026-10-19.md`「必做项 ①」第 11 行
  - `C:/Users/ASUS/WorkBuddy/2026-10-19-20-34-25/.workbuddy/memory/MEMORY.md`「架构约定」第 22 行
  - `C:/Users/ASUS/Desktop/RAG/docs/GIT_CONVENTIONS.md` §1.4「示例」
  - `git -C "C:/Users/ASUS/Desktop/RAG" log --oneline --decorate --all`（提交 `e7d22b4`）

### 3.2 L1 逐字 Prompt 原文

来源：`docs/PROMPT_LOG.md` §3（第 65-66 行）

> 查询改写（多轮指代消解）→ 稠密 + BM25 双路召回 → RRF 融合 → BGE-Reranker 精排 Top6 →
> 组装证据 → 图证据送 VLM → 生成，必须标注页码/图号，区分原文结论与推断，禁止编造。

### 3.3 L1 产出决策（据 `docs/PROMPT_LOG.md` §3「迭代记录」，L3 叙事）

来源：`docs/PROMPT_LOG.md` §3（第 69-73 行）

> - 中文检索一开始命中很差：BM25 用空格分词，中文整段被当成一个 token。
>   → 自研 `tokenize()`：中文 unigram + bigram（"注意力" / "注意力机制"），英文词 + 数字保留。
> - Reranker 缺失时机不能撂挑子：加 `PassthroughReranker`，按 RRF 分数直通，保证链路不断。
> - 证据组装时，命中子块文本太短导致答非所问：向上扩展父块上下文（`MAX_PARENT_CONTEXT`）。
> - 引用标记用 `[E1]`，避免与正文里的数字冲突；前端把 `[E1]` 渲染成可跳转到 PDF 对应页的标签。

### 3.4 Bug 现象 / 根因 / 修法（L3 事后总结，逐字）

来源：`docs/PROMPT_LOG.md` §6.5 表格第 6 行（第 147 行）

```
| **稠密召回一直是 0 hits，但没人发现**——BM25 单路照样能演示，把 bug 掩盖了 | qdrant-client 1.15+ 移除了旧的 `search()` 方法（本项目装的是 1.19.1），`QdrantStore.search` 每次调用都抛 `AttributeError`，被 `except` 吞掉返回空列表 | 改用 `query_points()`，并同时兼容旧版 `search()`；教训：**降级逻辑不能静默吞异常**，至少要在阶段耗时里能看出"这一路是空的"——现在 dense_recall 的 hits 数直接显示在链路耗时条上 |
```

来源：2026-10-19.md 第 11 行（工作日志，L3）

> - `repositories/vector_repo.py`：**修复重要 bug** —— qdrant-client 1.19.1 已移除 `search()`，`QdrantStore.search` 一直抛 AttributeError 被静默吞掉导致稠密召回恒为 0（BM25 单路掩盖了它）。改为 `_query()` 兼容 `query_points()`（新）/ `search()`（旧）。

来源：`MEMORY.md` 第 22 行（长期记忆，L3）

> - 降级异常不许静默吞：至少让阶段耗时条能看出某一路是空的

来源：`GIT_CONVENTIONS.md` §1.4（commit message 范例，L3）

```
fix(retrieval): 稠密召回静默失效，qdrant 新版移除 search()

qdrant-client 1.19.1 起 `search()` 被移除并落到 query_points()，
旧写法不报错但返回空 → dense 召回实际为空，评测 Recall 被低估。
本次改为优先 query_points()，旧版回退 search()，并补回归测试。

Refs: docs/EVAL_REPORT.md#6.5
```

> 注：以上 `Refs: docs/EVAL_REPORT.md#6.5` 按原文逐字保留；qdrant 踩坑的**实际**记录在 `docs/PROMPT_LOG.md` §6.5（`EVAL_REPORT.md` §6 是「评测驱动的改进记录」，不含该 bug）——这是文档内部一处引用笔误，此处如实保留，不代为修正。

### 3.5 引导 AI 修复 Bug 的过程（四路交叉印证）

**本链无逐轮对话转录。** 驱动修复的过程由以下四路证据交叉印证：

1. **L3 归因**：§6.5 第 6 行明确「现象（0 hits 被掩盖）→ 根因（移除 `search()` + `except` 吞异常）→ 修法（`query_points()` + 兼容旧版 + hits 数上链路耗时条）」；教训「降级逻辑不能静默吞异常」。
2. **Git commit**：`e7d22b4 feat(backend): FastAPI 三层架构、离线入库与在线检索生成管线`（后端主体提交，`git log` 实测）；`GIT_CONVENTIONS.md` §1.4 给出该修复的标准 commit message 范例（见 3.4）。
3. **回归 / 验证**：2026-10-19.md 第 18 行逐字记录修复后的链路阶段 `dense_recall(10 hits)`，与修复前的「恒为 0」直接对照：
   > - 对话链路 stages：query_rewrite → dense_recall(10 hits) → bm25_recall → rrf_fusion → rerank → evidence(6 条/约 696 tokens) → vlm_figure → generate
4. **工作日志**：2026-10-19.md 第 13 行记录文档同步动作：
   > - 文档：README 新增「3.5 演示稳定性设计」表格 + 检索链路图补预算步骤；PROMPT_LOG 新增 6.6 节、踩坑表补 2 条（含 qdrant search 静默失效的教训）、遗留项勾选去重；已跑 `scripts/sync_prompt_log.py` 同步前端。

### 3.6 最终结果

- 稠密召回：`0 hits` → `10 hits`（2026-10-19.md 第 18 行）。
- 评测：`Recall@6` 从 `0.775` 提升并稳定在 `1.000`（`EVAL_REPORT.md` §1）。**诚实提示**：`0.775→1.000` 是「评测驱动三修复 + 检索链路恢复」的综合结果（详见 5.4），qdrant 修复是稠密召回通路恢复的前提，不能单独归因全部增益。
- 降级可见性：`dense_recall` 的 hits 数直接显示在链路耗时条上，异常不再被静默吞掉。

### 3.7 证据等级说明

- **L1**：§3 的 Prompt（3.2）是投向 AI 的检索链路设计原文，但**不含 AI 的回答**。
- **L3**：3.3 的迭代记录、3.4 的归因表格、3.5 的工作日志与 commit 均为事后总结 / 工程产物，逐字引用其文字，**不还原「用户当时怎么问、AI 当时怎么答」**。
- 引导修复过程**无逐轮对话转录**，以四路证据交叉印证（3.5）。

---

## 4. 链 2【数据 / 并发】SQLite `threading.Lock` 死锁 + 重复上传双跑 ingest

### 4.1 时间与来源

- 时间：2026-10-20（工作日志）
- 来源绝对路径与章节：
  - `C:/Users/ASUS/Desktop/RAG/docs/PROMPT_LOG.md` §1「架构决策（第 2 轮）」、§6.5 表格第 1 行、§6.11「重复上传会生成两篇论文（第 27 轮）」
  - `C:/Users/ASUS/WorkBuddy/2026-10-19-20-34-25/.workbuddy/memory/2026-10-20.md` 第 133-145 行（「#17 第 5 步『联调』落地」）
  - `C:/Users/ASUS/Desktop/RAG/backend/tests/test_upload_dedup.py`（回归测试全文）
  - `git -C "C:/Users/ASUS/Desktop/RAG" log --oneline --decorate --all`（提交 `3d0d305`）

### 4.2 L1 近似 Prompt 原文（架构决策轮）

> 诚实标注：此为**架构决策轮**投向 AI 的 Prompt，与下述两个 Bug **非直接因果**；作为「同一时期核心 Prompt 链」的 L1 证据列出，标为**近似**。

来源：`docs/PROMPT_LOG.md` §1（第 32-33 行）

> 按「按功能组织 + 三层架构」给我后端目录结构，要求：控制器不写业务逻辑、服务层不依赖 HTTP 类型、
> 配置全部来自环境变量并启动时校验、类型化错误 + 全局处理、结构化 JSON 日志带 request_id。

来源：`docs/PROMPT_LOG.md` §1「产出决策」（第 36-39 行，L3）

> - 目录：`api/routes` → `services` → `repositories/adapters`。
> - 配置：`pydantic-settings` 集中管理，**缺失 API Key 不崩溃，自动降级并标记**，这是让 MVP 在任何机器上都能演示的关键。
> - 错误：`AppError` 体系（code / http_status / details），客户端只看到 `{"error": {...}}`。
> - 日志：JSON 结构化 + `request_id` 贯穿，日志里不落密钥与隐私。

### 4.3 子问题 A：SQLite `threading.Lock` 死锁（L3 逐字）

来源：`docs/PROMPT_LOG.md` §6.5 表格第 1 行（第 142 行）

```
| 上传第一篇论文后，整个服务对所有请求无响应 | 事务上下文 `__enter__` 里持有了 SQLite 的互斥锁，块内再调 `db.execute()` 又去拿同一把锁 —— `threading.Lock` 不可重入，直接死锁 | 事务对象提供无锁的 `execute/executemany`，锁只在 `__enter__/__exit__` 里取放 |
```

来源：`MEMORY.md` 第 25 行

> 1. SQLite `threading.Lock` 不可重入 → 事务死锁 → 线程本地连接 + 无锁 `_Tx.execute`

### 4.4 子问题 B：重复上传生成两篇论文（L3 逐字）

来源：`docs/PROMPT_LOG.md` §6.11（第 318-342 行）

> 写完 `scripts/smoke_e2e.py` 跑端到端时有一项挂了：连续上传同一份 PDF 两次，
> 第二次返回 `reused=False` 且 `paper_id` 不同——也就是**库里出现了两篇内容相同的论文**。
>
> 原因在 `PaperService.upload()` 的去重条件：
>
> ```python
> if existing is not None and existing.status == "ready":   # ← 只认已完成
>     ...复用
> ```
>
> 状态机实际是 `pending → parsing → embedding → ready / failed`。
> 而上传接口是 202 异步收件、后台跑 ingest 的，所以从「收到请求」到「状态变 ready」
> 中间有完整一段解析时间（真实论文动辄几十秒）。
>
> **于是这段窗口内再上传一次，旧条件不命中，就新建第二条记录，并再调度一次完整 ingest：**
> 同一份 PDF 占两份存储、两份向量、两次显存。

来源：`docs/PROMPT_LOG.md` §6.11（第 335-342 行）

> 触发路径非常日常，不需要恶意操作：
> - 网络慢，用户以为没点上，又点了一次上传；
> - 拖拽时鼠标漏到第二个文件；
> - 前端超时自动重试（同一份表单重发）。
>
> 这个问题在"点一次、慢慢等、看结果"的演示节奏里永远不会暴露——
> 只有把请求连续打出来才会现形。这正是端到端脚本相对单测的价值：
> 它测的是时间维度上的行为，而单测里每个用例都是干净状态、彼此隔离的。

**修复前后代码片段（逐字）**

来源：`docs/PROMPT_LOG.md` §6.11（第 324 行，修复前）

```python
if existing is not None and existing.status == "ready":   # ← 只认已完成
```

来源：`docs/PROMPT_LOG.md` §6.11（第 347-348 行，修复后）

```python
if existing is not None and existing.status != PaperStatus.failed:
    return IngestAccepted(paper_id=existing.paper_id, status=existing.status, reused=True)
```

来源：`docs/PROMPT_LOG.md` §6.11（第 351-359 行，分流逻辑与 L3 设计考量，逐字）

> - **ready** → 复用（原行为保留）
> - **pending / parsing / embedding** → 复用当前 id，如实返回真实状态，让前端继续轮询
>   （不能写死返回 ready，否则前端会立刻去取还没解析完的大纲）
> - **failed** → 放行重传。这个必须留，否则用户遇到一次偶发解析失败，
>   这份 PDF 就永久进不去了，只能去清库——把重试通道堵死是更糟的设计。
>
> 回归测试 `tests/test_upload_dedup.py`（11 例），除了常规路径重点钉住三件事：
> 中间态复用（对 pending/parsing/embedding 三态各跑一遍）、failed 必须能重传、
> **同一批次内放两份相同文件也要去重**（第二份要命中刚创建的记录）。

### 4.5 引导 AI 修复 Bug 的过程（四路交叉印证）

**本链无逐轮对话转录**。驱动来源是「失败断言 + 事后归因」，四路交叉印证：

1. **L3 归因**：§6.5 第 1 行给出死锁的「现象→根因→修法」；§6.11 给出重复上传的「失败断言（`reused=False`、`paper_id` 不同）→ 状态机窗口归因 → 分流修法 → 设计考量」。
2. **Git commit**：`3d0d305 feat: 新增五个流水线入口，支持按文件名分步验证`（`git log` 实测，工作日志 2026-10-20.md 将此与端到端联调归于同一收尾阶段）；`GIT_CONVENTIONS.md` §1.3 规定「涉及『为什么』的非平凡改动，正文必写原因（本次比赛尤其欢迎真实踩坑记录，评审点之一）」。
3. **回归测试**：`backend/tests/test_upload_dedup.py`（pytest 收集 **11 例**）。其模块 docstring（第 1-13 行，逐字）：
   > 回归背景（真实 bug）：
   > 原先的去重条件是 `existing.status == "ready"`，只对已完成的论文生效。
   > 于是论文还在解析（pending/parsing/embedding）时被再次上传，会：
   >   1. 新建第二条记录（库里出现两篇内容相同的论文）；
   >   2. 再调度一次完整 ingest（解析 + 嵌入 + 写向量），双倍消耗。
   >
   > 触发路径很日常：网络慢时用户重复点击上传、拖拽时误落到两个文件、前端超时自动重试。
   > 所以这里不只测 ready，中间态同样必须命中短路。
   >
   > 这里刻意不测 failed：那是有意留给用户的重试通道，失败后必须能重传修回来。

   关键用例逐字（第 108-110 行、第 132-133 行、第 178-189 行）：
   ```python
   @pytest.mark.parametrize("mid_status", ["pending", "parsing", "embedding"])
   def test_in_flight_paper_is_reused(self, paper_repo, settings, mid_status):
       """回归核心：解析中的论文被重复上传，绝不能生成第二篇。"""
   ```
   ```python
   def test_failed_paper_can_be_reuploaded(self, paper_repo, settings):
       """failed 必须允许重传，否则偶发解析失败就永久无法重试。"""
   ```
   ```python
   def test_batch_upload_dedups_within_same_batch(self, paper_repo, settings):
       """同一批里放两份相同文件——去重应该在批次内就生效。"""
   ```
4. **工作日志**：2026-10-20.md 第 133-142 行（逐字）
   > ### #17 第 5 步「联调」落地：端到端冒烟脚本 + 修一个真 bug
   > - **新增 `scripts/smoke_e2e.py`**：对着**运行中的 uvicorn** 跑真实 HTTP（非 TestClient），
   >   10 组 36 项断言：健康检查/降级检测、CORS、multipart 上传、轮询入库、元素抽取、
   >   图片魔数校验、SSE 分帧、引用溯源、compare/prompts/eval/devlogs、删除清理。**36/36 通过**…
   > - **真 bug（6.11）**：`PaperService.upload()` 去重条件原为 `existing.status == "ready"`，
   >   导致论文 pending/parsing/embedding 期间重复上传 → **新建第二篇 + 再跑一遍完整 ingest**。
   >   改为 `existing.status != PaperStatus.failed` 即复用；中间态如实返回当前状态（不能写死 ready，否则前端会去取没解析完的大纲）；
   >   failed 必须放行重传，否则偶发失败就永久进不去
   > - 测试 `tests/test_upload_dedup.py`（11 例）：三态参数化 + failed 可重传 + **同批次内双份也去重**
   > - 测试总数 285 → **296**…

### 4.6 最终结果

- 死锁：事务对象提供无锁 `execute/executemany`，锁只在 `__enter__/__exit__` 取放，服务不再无响应。
- 去重：`status != failed` 复用 + 中间态如实返回 + failed 放行重传；`test_upload_dedup.py` 11 例通过。
- 测试规模：`285 → 296`（2026-10-20.md 第 142 行）。

### 4.7 证据等级说明

- **L1**：§1 架构 Prompt 为逐字原文，但标为**近似**（与 Bug 非直接因果，不含 AI 回答）。
- **L3**：§6.5 第 1 行、§6.11 全文、工作日志 133-145 行、测试 docstring 均为事后总结 / 工程产物，逐字引用其文字。
- 引导修复过程**无逐轮对话转录**，驱动来源是失败断言 + 事后归因，以四路证据交叉印证。

---

## 5. 链 3【前端 / 渲染】手写 Markdown 不支持表格 + LaTeX 定界符缺失

### 5.1 时间与来源

- 时间：2026-10-21（工作日志）；表格 bug 修于 2026-10-20（`#16 前端专项补齐`）
- 来源绝对路径与章节：
  - `C:/Users/ASUS/Desktop/RAG/docs/PROMPT_LOG.md` §5「前端（第 12~16 轮）」、§6.10、§6.12
  - `C:/Users/ASUS/WorkBuddy/2026-10-19-20-34-25/.workbuddy/memory/2026-10-21.md` 全文（第 3-21 行）
  - `C:/Users/ASUS/WorkBuddy/2026-10-19-20-34-25/.workbuddy/memory/2026-10-20.md` 第 114-126 行（`#16 前端专项补齐`）
  - `C:/Users/ASUS/Desktop/RAG/docs/STEP_CHECKLIST.md` §7.1.5（六项差异化亮点逐项验收）
  - `C:/Users/ASUS/Desktop/RAG/docs/EVAL_REPORT.md`（表格密度来源）
  - `C:/Users/ASUS/Desktop/RAG/backend/tests/test_generation_logic.py` 第 108-153 行（`TestDegradedFormulaDelimiters`）

### 5.2 L1 逐字 Prompt 原文

来源：`docs/PROMPT_LOG.md` §5（第 107-109 行）

> Next.js + TS + Tailwind，五个页面：论文库（上传+管理）、PDF 预览（PDF+大纲）、
> 对话主界面（可点击引用跳转 + 内嵌图/表）、论文对比面板、开发日志页。
> 要高交互、要专业，不要简陋聊天框。

### 5.3 L2/L3 用户点名核验（逐字）

> 诚实标注：2026-10-21.md 的标题行「/chat 页面六项差异化亮点核验（用户点名要求）」是工作日志原文（L3 载体），其中「（用户点名要求）」记录了**用户点名核验这一事实**（L2 级意图），但**用户点名时的逐字指令原话未保存**——记录中未保存逐字原文。核验结果属 L3。

来源：2026-10-21.md 第 3-6 行（逐字）

> ## /chat 页面六项差异化亮点核验（用户点名要求）
>
> 逐项核查了 对话输入框+SSE打字机 / LaTeX公式渲染 / Figure-Table展示 / 引用锚点跳转 / 👍👎反馈 / 侧边栏选论文+检索轨迹。
> 结果：**5 项本就可用，第 2 项「LaTeX 公式渲染」是假的——一条都没渲染出来。**

### 5.4 子问题 A：手写 Markdown 渲染器不支持表格（L3 逐字）

来源：`docs/PROMPT_LOG.md` §6.10（第 286-295 行）

> 做评测报告页时，本来打算直接把 `EVAL_REPORT.md` 丢给现有的 `Markdown.tsx` 渲染。
> 但那个渲染器是我自己手写的轻量版（为对话回答服务的），只认标题/列表/引用/代码/公式——
> **没有表格语法**。
>
> 这个缺陷一直存在，只是没人发现：对话回答里很少出现表格，所以从不暴露。
> 而 `EVAL_REPORT.md` 全文 40 行里 38 行是表格——直接渲染的结果会是
> 一堆以 `| 指标 | Naive RAG | ...` 开头的段落文本，指标对比完全读不了。
>
> 有意思的是 `globals.css` 里早就写了 `.answer-md table { @apply rag-table }` 这条样式，
> 说明我当初考虑过表格，但解析器里没实现——样式写了没人用，典型的「半边工程」。

来源：`docs/PROMPT_LOG.md` §6.10（第 297-309 行，修法三步 + 测试基建坑，逐字）

> 修法不是临时给报告页塞 HTML，而是把表格能力补进共用渲染器：
>
> 1. `splitBlocks` 增加 `table` 块类型。判型条件必须是「当前行以 `|` 开头 **且下一行是分隔线**」，
>    只判「含竖线」不够——正文里写 `a | b` 也会误判；分隔线本身只作表头标记，不产出 DOM。
> 2. 新增 `splitRow()`，逐字符扫描而不是 `split("|")`，否则单元格里的转义竖线 `\|` 会被切碎。
> 3. `renderBlock` 增加 `table` 分支，表头进 `<thead>`、其余进 `<tbody>`，外层套横向滚动容器
>    （10 列宽的逐题明细表在窄屏必然溢出）。
>
> 顺手补了两个同类小洞：
> - `# 一级标题` 之前也被当作普通段落（报告标题、文档标题都是 H1），补 `h1` 分支 + 样式。
> - `test_every_whitelisted_doc_is_reachable_or_declared_missing` 是我第一次写错了
>   `parents[3]`（应为 `parents[2]`），测试直接失败——这正好说明测试有效：它发现的是**我的假设错了**，
>   不是代码错了。

来源：`docs/PROMPT_LOG.md` §6.10（第 311-314 行，结论 + 接口契约测试，逐字）

> **结论**：评测报告页的 KPI 卡片不做硬编码，全部从后端返回的 Markdown 里解析第一张表格。
> 好处是重跑评测后页面自动跟随，坏处是解析器一旦退化就静默少卡片——
> 所以后端补了 `test_docs_report.py`（9 例）锁住接口契约，其中一条断言
> `"Recall@6" in content`：报告骨架没了就等于解析失效，必须让测试先炸。

### 5.5 子问题 B：「公式已渲染」是假的（L3 逐字）

来源：`docs/PROMPT_LOG.md` §6.12（第 363-381 行）

> 上一轮我接了 KaTeX，还在清单里写了「LaTeX 公式渲染 ✅」。
> 这一轮对着 `/chat` 页面逐项核验时，把后端真实答案取出来一看——**一条公式都没渲染**。
>
> 后端实际输出是这样的：
>
> ```
> - [E1] 《…》第 2 页｜L = Σ_i λ_i || f(x) - φ(x) ||^2_2 + α Ω(z)
> ```
>
> 问题在两个地方叠加，缺一个都不会暴露：
>
> 1. **没有定界符**。KaTeX 只认 `$…$` / `$$…$$` 包裹的内容，裸文本一律当普通字符串原样输出。
> 2. **是 Unicode 希腊字母**（Σ λ φ α Ω），不是 LaTeX 命令（\Sigma \lambda \phi）。
>    这点反而不是障碍——实测 KaTeX 能直接渲染 Unicode 数学字符，
>    所以真正的病灶只有定界符缺失。
>
> **为什么单测没抓到**：我测的是「KaTeX 组件能不能渲染 `$x^2$`」，
> 而不是「后端吐的东西前端认不认」。前者全绿，后者根本没人测——
> 这是个**契约层**的洞，两边各自正确，拼起来是坏的。

来源：`docs/PROMPT_LOG.md` §6.12（第 383-400 行，修法三处 + 回归三层，逐字）

> 修法分两处，因为两条链路坏在同一个地方：
>
> - **降级模式**：`_compose_degraded_answer` 里给公式证据补 `$$…$$`
>   （优先 `latex` 字段，没有才回退 `text`；正文证据绝不能误加，否则正文里的 `$` 会被吃掉）。
> - **真实 LLM 模式**：`SYSTEM_ANSWER` 第 4 条原本只说「必须给出 LaTeX 原文」，
>   没规定格式——模型自然不会凭空加定界符。补上「独立公式用 `$$…$$`、行内用 `$…$`，
>   不写定界符用户看不懂」。
> - **证据面板**：`EvidenceCard` 里公式此前是 `<code>` 原样文本，与答案正文的渲染形态不一致，
>   同一个公式在两处长得不一样，用户会以为功能只做了一半。改用 `Formula` 组件，
>   并在 `latex` 与 `text` 不同时附一行原文对照。
>
> 顺带把 `PROMPT_VERSION` 升到 v1.3 并登记演进档案（改了提示词却不升版本，
> 就是自己制造「文档写 v1.2、代码已是 v1.3」的现场事故）。
>
> 回归防护加了三层：
> - 单测 `TestDegradedFormulaDelimiters`（5 例）：公式要包、latex 优先、正文不误包、空公式不产空壳；
> - 冒烟脚本新增「公式证据带 `$$` 定界符」断言（**37/37**）；
> - 用后端真实答案串跑了一遍 `splitBlocks` + `INLINE_RE` + KaTeX，确认真的切出公式段并渲染成功。

来源：`docs/PROMPT_LOG.md` §6.12（第 402-407 行，金句 + 环境坑，逐字）

> **教训**：「组件支持 X」不等于「页面上 X 生效」。
> 凡是跨前后端契约的功能，验收必须拿真实数据端到端跑一遍，
> 不能只测自己那一半。
>
> （另注：验证脚本第一次结果无效——bash 双引号里的 `$$` 会被展开成 PID，
> 正则被篡改了。写进 `.cjs` 文件再跑才拿到真实结论。）

来源：2026-10-21.md 第 23-26 行（环境坑，逐字）

> ### 环境坑（新增）
> - **bash 双引号里 `$$` 会被展开成 PID** → 写测试正则时结果被篡改、结论无效。
>   验证脚本一律写进 `.cjs`/`.py` 文件再跑，别用 `node -e "..."`
> - 重启 uvicorn 后 task-notification 报 failed 是预期的（我主动 taskkill 的），忽略即可

### 5.6 引导 AI 修复 Bug 的过程（四路交叉印证）

**本链「核验指令」有 L2 级记录（5.3），修法引导为 L3。** 四路交叉印证：

1. **L2/L3 核验**：5.3 的「用户点名要求」+「第 2 项是假的」是触发修复的直接记录；§7.1.5 的验收表逐项标注「"有组件"不等于"页面上生效"」。
2. **Git / 文档产物**：`docs/STEP_CHECKLIST.md` §7.1.5 第 2 项逐字：
   > | 2 | 回答内嵌 LaTeX 公式 | `components/Formula.tsx`（KaTeX，`trust:false`）经 `Markdown.tsx` 接入 | 见下方「6.12 一个假的已完成任务」 |
3. **回归测试**：`backend/tests/test_generation_logic.py` 第 108 行 `class TestDegradedFormulaDelimiters`，5 个用例函数（第 127 `test_formula_is_wrapped_in_display_delimiters` / 132 `test_latex_field_takes_precedence` / 139 `test_plain_text_evidence_not_wrapped` / 147 `test_element_type_formula_without_latex_falls_back_to_text` / 153 `test_empty_formula_body_not_wrapped` 行）；`test_docs_report.py` 第 92 行 `test_every_whitelisted_doc_is_reachable_or_declared_missing`，其注释逐字：
   > # backend/tests/test_docs_report.py → parents[2] 才是仓库根
4. **工作日志**：2026-10-20.md 第 123-126 行（表格 bug）、2026-10-21.md 第 8-21 行（公式 bug + 测试数），均为逐字 L3 记录。

### 5.7 最终结果

- 表格：`table` 块 + `h1` 块补入共用渲染器；评测报告页 KPI 从真实 Markdown 第一张表解析，不硬编码。
- 公式：`$$…$$` / `$…$` 定界符在降级组装、`SYSTEM_ANSWER` 第 4 条、`EvidenceCard` 三处对齐。
- 回归：`TestDegradedFormulaDelimiters` 5 例；冒烟 **36/36 → 37/37**（新增定界符断言）；`tsc --noEmit` 零错误；8 页面路由全 200；测试 **296 → 301**。
- 金句（逐字）：「『组件支持 X』不等于『页面上 X 生效』」「bash 双引号里的 `$$` 会展开成 PID，验证脚本要落文件再跑」。

### 5.8 证据等级说明

- **L1**：§5 Prompt（5.2）为逐字原文，不含 AI 回答。
- **L2/L3**：5.3 的用户点名核验为「L2 级意图 + L3 载体」，**用户点名时的逐字原话未保存**。
- **L3**：§6.10 / §6.12 全文、工作日志、验收表、测试 docstring 均为事后总结 / 工程产物，逐字引用其文字。
- 修法引导过程**无逐轮对话转录**，以四路证据交叉印证。
- 重要材料局限：`PROMPT_LOG.md` §6.10 / 6.12 在 2026-10-23 的 `docs/` 删除事故后曾「凭上下文重写」恢复（详见第 7 节），因此这两节的文字是**恢复后的逐字总结**，不是当时的原始对话转录。

---

## 6. 链 4【Prompt 本体】防幻觉 Prompt v1.0 → v1.3 演进（L1 逐字最完整）

### 6.1 时间与来源

- 时间：2026-10-20 ~ 10-21（v1.2 → v1.3 升版于 2026-10-21；两 tag 内均为 v1.2）
- 来源绝对路径与章节：
  - `C:/Users/ASUS/Desktop/RAG/docs/PROMPT_LOG.md` §4「防幻觉 Prompt 打磨（第 9~11 轮）」、§6.8 第 4 点
  - `C:/Users/ASUS/Desktop/RAG/backend/app/pipelines/prompts.py` 第 11 行 `PROMPT_VERSION`、第 13-33 行 `SYSTEM_ANSWER`
  - `C:/Users/ASUS/Desktop/RAG/backend/app/api/routes/prompts.py` 第 16-66 行 `CHANGELOG`、第 69-97 行 `list_prompt_versions`
  - `C:/Users/ASUS/Desktop/RAG/backend/tests/test_prompt_versions.py`（5 个测试函数）
  - `C:/Users/ASUS/Desktop/RAG/frontend/app/devlog/prompt-log.ts` 第 1-2 行（自动生成声明）

### 6.2 L1 逐字代码块：v1.0 与 v1.1

来源：`docs/PROMPT_LOG.md` §4（第 79-91 行）

**Prompt v1.0（早期，效果差）**

```
你是论文助手，请根据以下内容回答问题：{evidence}
问题：{question}
```

> **问题**：模型会补充"论文外常识"，输出无法区分哪些是原文、哪些是它自己想的。

**Prompt v1.1**

```
只能使用证据回答，没有就说不知道，并标注来源。
```

> **问题**：来源标注不稳定，经常漏标或编造页码。

### 6.3 L1 逐字全文：当前 `SYSTEM_ANSWER`（v1.3）

来源：`backend/app/pipelines/prompts.py` 第 11 行与第 13-33 行（逐字）

```python
PROMPT_VERSION = "v1.3"

SYSTEM_ANSWER = """你是一名严谨的学术论文研读助手，服务于研究生精读顶会论文的场景。

你必须遵守以下规则：
1. 只能使用【证据】中提供的内容作答。证据里没有的信息，一律回答"证据中未提及"，绝不推测或编造。
2. 引用格式：每个结论后紧跟引用标记，标记只能使用证据编号，例如 [E2]。
3. 严格区分【原文结论】与【你的推断】：原文结论直接陈述并附引用；推断单独放在"推断（非原文）"小节，并说明依据。
4. 涉及图表时，必须说明图/表编号与页码；涉及公式时，必须给出 LaTeX 原文并逐个解释符号含义。
   公式的 LaTeX **必须**用 $$…$$ 包裹（独立成段的公式）或 $…$ 包裹（正文内的行内公式）。
   前端按定界符渲染，不写定界符的公式会显示成原始字符串，用户看不懂。
5. 用中文回答，术语保留英文原文（例如 attention、mAP），结构清晰，分点陈述。
6. 如果证据不足以回答问题，明确说明缺失了什么证据，不要硬凑。

输出格式（Markdown）：
## 结论
（3~6 条要点，每条末尾带引用标记）
## 细节展开
（方法/实验/消融等，带引用标记）
## 推断（非原文）
（仅在证据支撑不足时给出，标明这是推断）
## 证据不足说明
（若证据充分则写"证据充分"）"""
```

> 对照：`docs/PROMPT_LOG.md` §4（第 93-97 行，L3 描述）逐字：
> - 系统提示里明确 6 条硬约束（只用证据 / 必带 `[E*]` / 区分原文与推断 / 图表要图号页码 / 公式给 LaTeX 并解释符号 / 证据不足要明说）。
> - 输出结构固定为四个小节：结论、细节展开、推断（非原文）、证据不足说明。
> - 证据块自带来源头：`[E1] 来源：论文《X》第 N 页 · 章节：… · Figure 3`，让模型不用猜页码。
> - 图证据额外追加 `【VLM 视觉解读】` 段落。

### 6.4 L1 逐字档案：CHANGELOG 四版 `problem` / `summary` / `changes`

来源：`backend/app/api/routes/prompts.py` 第 16-66 行（逐字）

| 版本 | `status`（档案原值） | `summary`（逐字） | `problem`（逐字） |
| --- | --- | --- | --- |
| v1.0 | `archived` | 最朴素的问答提示，只把证据和问题拼在一起。 | 模型大量补充"论文外常识"，输出里分不清哪些是原文、哪些是它自己想的；评测集上引用准确率低，bad case 集中在"看起来对但查无此据"。 |
| v1.1 | `archived` | 加入防幻觉硬约束：只能用证据、没有就说不知道、必须标来源。 | 约束写得太粗，来源标注不稳定：经常漏标 [E*]，甚至编造页码和图号——而页码恰恰是研读场景最需要可核验的字段。 |
| v1.2 | `current` | 结构化证据头 + 固定输出骨架 + 区分"原文/推断"，让引用可被程序校验。 | v1.1 下来源仍是自由文本，无法自动校验；且模型会把推断混进正文陈述，读者无法分辨事实与推测。 |
| v1.3 | `current` | 公式强制 $$…$$ 定界符，让 LaTeX 真正渲染出来。 | v1.2 只要求"给出 LaTeX 原文"，没规定定界符。模型输出的裸 LaTeX （如 L = Σ_i λ_i …）前端 KaTeX 识别不了，原样吐成字符串——页面上写了"公式已渲染"，实际一条都没渲染。降级模式的证据拼装同样漏了这层。 |

`changes` 字段逐字（来源同上，第 32-35、44-50、60-63 行）：

```
v1.1:
  "新增“只能使用证据回答，没有就说不知道”约束"
  "要求回答附带来源标注"

v1.2:
  "系统提示明确 6 条硬约束（只用证据 / 必带 [E*] / 区分原文与推断 / "
  "图表要图号页码 / 公式给 LaTeX 并解释符号 / 证据不足要明说）",
  "输出固定为四小节：结论、细节展开、推断（非原文）、证据不足说明",
  "证据块自带来源头 [E1] 来源：论文《X》第 N 页 · 章节 · Figure 3，模型无需猜页码",
  "图证据额外追加【VLM 视觉解读】段落",

v1.3:
  "系统提示第 4 条明确：独立公式用 $$…$$、行内公式用 $…$，不写定界符用户看不懂",
  "降级答案组装给公式证据自动补 $$…$$（优先 latex 字段，无则回退 text）",
```

`snippet` 字段逐字（来源同上，第 24、36、51、64 行）：

```
v1.0: "你是论文助手，请根据以下内容回答问题：{evidence}\n问题：{question}"
v1.1: "只能使用证据回答，没有就说不知道，并标注来源。"
v1.2: "【证据】（Prompt 版本 {version}）\n[E1] 来源：论文《X》第 N 页 · 章节：… · Figure 3"
v1.3: "涉及公式时，必须给出 LaTeX 原文…必须**用 $$…$$ 包裹（独立成段）或 $…$ 包裹（行内）"
```

### 6.5 版本一致性的引导修复（L3 逐字）

来源：`docs/PROMPT_LOG.md` §6.8 第 4 点（第 226-230 行）

> **4. Prompt 版本从文档搬进接口**
>
> 原本文档里写 v1.2、代码里写 `PROMPT_VERSION = "v1.2"`，靠人肉同步——答辩现场最容易被抓的破绽。
> 现在 `/prompts/versions` 直接读常量，`/system/capabilities` 也改成读常量（原本硬编码 `"v1.2"`），
> 再加一条测试 `test_capabilities_prompt_version_in_sync` 强制一致。**版本一致性由测试保证，不靠自觉。**

来源：`backend/app/api/routes/prompts.py` 第 69-97 行（接口运行时按常量重算 `status`，逐字）

```python
@router.get("/versions", response_model=PromptVersionListOut)
def list_prompt_versions() -> PromptVersionListOut:
    """列出全部 Prompt 版本档案，并标注当前生效版本。

    当前版本以代码常量为准：若有人改了 `PROMPT_VERSION` 却没来得及补档案，
    这里会把缺失版本补一条占位记录，保证接口始终自洽。
    """
    current = prompt_defs.PROMPT_VERSION
    items = [
        PromptVersionOut(
            version=v.version,
            status="current" if v.version == current else "archived",
            summary=v.summary,
            problem=v.problem,
            changes=list(v.changes),
            snippet=v.snippet.replace("{version}", current),
        )
        for v in CHANGELOG
    ]
```

来源：`backend/tests/test_prompt_versions.py`（5 个测试函数，第 14/23/32/38/48 行）

```python
def test_versions_endpoint_returns_current():            # 第 14 行
def test_current_version_is_marked_current_and_unique(): # 第 23 行
def test_current_endpoint_matches_constant():            # 第 32 行
def test_capabilities_prompt_version_in_sync():          # 第 38 行
def test_archived_versions_have_evolution_story():       # 第 48 行
```

其 docstring 逐字（第 3-4 行、第 28-29 行、第 39-41 行、第 49 行）：

> 重点验证"版本号与代码常量严格一致"——这是答辩现场最容易翻车的不一致点：
> 文档写 v1.2、代码其实还是 v1.1，评委一问就露馅。
> …
>     # 代码常量变了但档案没补时，接口要自动补占位而非静默不一致
> …
>     """能力接口里的版本号必须与常量同步（原本是硬编码字符串）。
>
>     该接口依赖 app.state.container，需走 with 上下文触发 lifespan 装配。
>     """
> …
>     """每个归档版本都要能说清"上一版问题 → 本版改动"，否则演进日志没有价值。"""

### 6.6 前端 Prompt 日志的自动生成

来源：`frontend/app/devlog/prompt-log.ts` 第 1-3 行（逐字）

```
// 由 docs/PROMPT_LOG.md 自动生成，请勿手工编辑
// 重新生成：python scripts/sync_prompt_log.py
export const PROMPT_LOG_MARKDOWN = `# Literag 开发日志 · Prompt 演进记录
```

> 诚实提示：`scripts/sync_prompt_log.py` 在**当前工作区已被删除**（`git status` 显示 `D scripts/sync_prompt_log.py`），详见第 7 节「脚本缺失」。`prompt-log.ts` 由 `docs/PROMPT_LOG.md` 经该脚本自动生成的机制，在 2026-10-19.md 第 13 行有逐字记录「已跑 `scripts/sync_prompt_log.py` 同步前端」。

### 6.7 诚实性提示：`status="current"` 的档案冗余（建议向评委说明）

- `backend/app/api/routes/prompts.py` 的 `CHANGELOG` 常量中，**v1.2（第 40 行）与 v1.3（第 55 行）同时标记 `status="current"`**。这是**档案定义的冗余**——两份档案都声称自己是当前版本。
- 但 `list_prompt_versions()`（第 76-87 行）在接口运行时**按 `PROMPT_VERSION` 常量重算 `status`**（`status="current" if v.version == current else "archived"`），因此对外响应里**有且仅有一个 `current`**。
- `test_current_version_is_marked_current_and_unique`（第 23-29 行）断言 `len(currents) == 1` **通过**，说明接口对外自洽。
- **建议向评委说明**：档案常量里的双 `current` 是「补登记历史档案时的定义冗余，不是运行时Bug」；运行时状态由常量唯一决定，且被测试锁死。评委若直接读 `CHANGELOG` 常量会看到两个 `current`，这是本快照主动披露的第一处材料瑕疵。

### 6.8 结果

- 当前工作区 `PROMPT_VERSION = "v1.3"`（`pipelines/prompts.py` 第 11 行）；**两 tag（`v1.0.0` / `v1.1.0`）内均为 `v1.2`**（`git show <tag>:backend/app/pipelines/prompts.py` 实测），说明 v1.3 是两 tag 之后的**工作区未提交改动**。
- `test_prompt_versions.py` 5 个测试函数 + `test_capabilities_prompt_version_in_sync` 强制版本一致。
- 前端 `prompt-log.ts` 由 `docs/PROMPT_LOG.md` 经 `sync_prompt_log.py` 自动生成（脚本当前缺失）。

### 6.9 证据等级说明

- **L1 逐字最完整**：v1.0 / v1.1 代码块、`SYSTEM_ANSWER` 全文、`CHANGELOG` 四版字段、`snippet`、接口代码、测试代码、前端自动生成声明——全部逐字，**但均为「提问者一侧的 Prompt / 代码 / 档案」，不含任何 AI 回答**。
- **L3**：§6.8 第 4 点的版本一致性叙事为事后总结，逐字引用其文字。
- 本链**没有逐轮对话**，演进的「上一版问题 → 本版改动」由 `CHANGELOG` 的 `problem` / `changes` 字段和 `test_archived_versions_have_evolution_story` 的 docstring 固化，可被程序校验，而非依赖对话回忆。

---

## 7. 链 5【L2 逐字用户指令最完整】界面改版（传智杯评语驱动）

### 7.1 时间与来源

- 时间：2026-11-10 ~ 2026-11-11（工作区 `C:/Users/ASUS/WorkBuddy/2026-11-10-21-45-56/`）
- 来源绝对路径与章节：
  - `C:/Users/ASUS/WorkBuddy/2026-11-10-21-45-56/.workbuddy/memory/2026-11-10.md` 全文（第 3-22 行）
  - `C:/Users/ASUS/WorkBuddy/2026-11-10-21-45-56/.workbuddy/memory/2026-11-11.md` 全文（第 3-12 行）
- **载体说明**：本链是全材料中**唯一**能逐字看到「用户指令 → AI 执行 → 用户再确认 → AI 再执行」多轮推进的链。但**载体是工作日志转述，不是 user/assistant 对话转录**；「AI 执行」内容是工作日志对已做改动的记录（L3），不表示 AI 在某轮对话中的逐字发言。

### 7.2 对话式时间线（L2 指令 + L3 执行，逐字）

> 以下时间线的「用户指令」为 L2 逐字原话（取自工作日志引号内）；「AI 执行 / 验证」为 L3 工作日志逐字记录。两者交替仅为呈现推进顺序，**不是对话转录**。

#### 第 1 轮 · 用户指令（L2 逐字）

来源：2026-11-10.md 第 3-5 行

> ## Literag（桌面 RAG 项目）界面改版
>
> - 触发：用户给出传智杯成绩查询截图（UID 1949668，总分 78，评语「界面可以优化一下」），要求「按这个改」，并 @ 了 `C:\Users\ASUS\Desktop\RAG` 与场景「Agent 应用」。按「按评委评语优化界面 + 参考截图蓝白卡片风」理解执行。

#### 第 1 轮 · AI 执行要点（L3 逐字）

来源：2026-11-10.md 第 6-14 行

> - 改造范围（仅 frontend/，后端与业务逻辑未动）：
>   - 设计系统：`tailwind.config.ts`（主色改亮蓝、中性色改蓝灰、圆角/阴影/动效扩展）、`app/globals.css`（渐变背景，卡片/按钮/输入/表格/Markdown 统一）。保留 `ink-*` / `brand-*` 类名不变，避免破坏既有页面。
>   - 全局结构：`app/layout.tsx` + 新增 `components/PageHeader.tsx`（7 个内页统一页头；首页与论文详情页不叠加）、`components/TopNav.tsx`（品牌徽标 + 导航胶囊 + 运行状态点）。
>   - 首页 `app/page.tsx`：蓝色 Hero + 证据溯源示意卡 + 4 项指标卡 + 上传区/筛选条/论文卡重排；示例问题改为可点击链接 `/chat?q=...`。
>   - `app/chat/page.tsx`：支持 `?q=` 预填提问；用户气泡渐变、回答卡加品牌标识与蓝色左边框；输入区/模板/快捷提问/导出下拉统一。
>   - `components/ui.tsx`、`PaperCard.tsx`、`FileUploader.tsx`：卡片层次、图标、主按钮、空态/错误态、版权提示。
> - 验证：`tsc --noEmit` 0 错误；Tailwind CLI 编译 `globals.css` 成功，自定义类与动态渐变类均生成。
> - 依赖：`frontend/node_modules` 原本缺失，已执行 `npm install` 到可用状态（后台任务长时间无输出后手动停止）；若 `npm run dev` 报缺包，重跑 `npm install` 即可。
> - 交付预览：工作区 `Literag界面改版预览.html`（静态视觉预览，非运行截图）。

#### 第 2 轮 · 用户确认（L2 逐字）

来源：2026-11-10.md 第 16 行

> ## 第二轮：用户确认「就按预览的改」

#### 第 2 轮 · AI 执行 / 验证 / 环境坑（L3 逐字）

来源：2026-11-10.md 第 18-22 行

> - 预览与真实逐项对齐：预览补第 4 步「向量入库」、TopNav 状态 chip、论文库分块信息、上传区版权提示；真实项目把预览未覆盖的内页旧卡片统一（feedback / eval / devlog / projects / prompts / compare + papers 详情页标题卡）。
> - 验证：`tsc --noEmit` 0 错误、Tailwind CLI 编译通过；真实启动 `next dev -p 3100` + `uvicorn --app-dir backend app.main:app --port 8000`，8 个页面全部 200，SSR HTML 含新界面标记，后端 `/api/v1/system/capabilities` 200、`/api/v1/papers` 有数据。
> - 环境坑（重要）：上一轮中断的 `npm install` 把 `@next/swc-win32-x64-msvc` 二进制截断（57MB，完整应为 135MB），Next 报 "not a valid Win32 application"。修复：`npm pack @next/swc-win32-x64-msvc@14.2.33 --registry=https://registry.npmmirror.com` 下载完整包，解压覆盖 `.node` 文件（不要只跑 npm install，它不会替换已存在文件）。
> - 环境坑 2：Next 启动清理 `.next` 会触发 WorkBuddy safe-delete 批量保护（阈值 50），解法是把旧 `.next` 改名/移出项目让它新建，不要删除。旧缓存已移到 `/tmp/literag_next_bak_*`。
> - dev server（3100）与后端（8000）均以后台任务保留运行，便于直接预览真实界面。

#### 第 3 轮 · 用户指令（L2 逐字）

来源：2026-11-11.md 第 3-5 行

> ## Literag 界面第二轮精修（用户指令「优化」）
>
> - 用户只说「优化」，按对话主线继续做界面精修，并在交付说明里给出切换到后端检索 / 性能 / 文档的提示。

#### 第 3 轮 · AI 执行 / 验证（L3 逐字）

来源：2026-11-11.md 第 6-12 行

> - 可读性：`EvidenceCard` / `ConflictCard` / `FeedbackBar` / `TracePanel` 里 10–11px 的小字统一提到 12px，脚注提到 11px；表格保持可横向滚动。
> - 加载态：`components/ui.tsx` 新增 `Skeleton` 与 `PaperCardSkeleton`，首页 `loading` 且列表为空时显示两张骨架卡，避免空白跳变。
> - 无障碍：`FileUploader` 上传区补 `role="button"` / `tabIndex` / Enter-Space 键盘触发 / focus ring；`globals.css` 增加 `prefers-reduced-motion` 媒体查询降级动效。
> - 性能：`TopNav` 的 capabilities 20s 轮询在标签页不可见时跳过，避免后台空转发请求。
> - 响应式：`chat` 三栏在 `lg` 以下不再强制 `100vh-140px` 高度，改 `min-h-[420px]`，证据栏仅大屏限高。
> - 验证：`tsc --noEmit` 0 错误、Tailwind CLI 编译通过、8 个页面全部 200；SSR HTML 含 `animate-pulse` 骨架与 `page-hero`，生成 CSS 含 `prefers-reduced-motion`。
> - 前后端服务仍在 8000 / 3100 端口运行（后台任务 0iA2ot / CoEmLk）。

### 7.3 结果

- 三轮：传智杯评语「界面可以优化一下」→「按这个改」→「就按预览的改」→「优化」。
- 验证：`tsc --noEmit` 0 错误、Tailwind 编译通过、8 页面全 200（2026-11-10.md 第 12/19 行、2026-11-11.md 第 11 行）。
- 环境坑（逐字）：`@next/swc-win32-x64-msvc` 二进制被截断（57MB 应为 135MB）→ `npm pack @14.2.33 --registry=https://registry.npmmirror.com` 解压覆盖 `.node`；Next 清理 `.next` 触发 safe-delete 批量保护 → 改名移出而非删除。

### 7.4 证据等级说明

- **L2 逐字最完整**：「界面可以优化一下」「按这个改」「就按预览的改」「优化」均为工作日志引号内的用户指令原话；「传智杯成绩查询截图（UID 1949668，总分 78，评语…）」为截图内容的逐字转述。
- **L3**：每一轮的「AI 执行 / 验证 / 环境坑」都是工作日志对已完成改动的记录，逐字引用其文字，**不表示 AI 的逐字发言**。
- **载体为工作日志转述，非对话转录**：本链呈现为对话式时间线仅为便于核对「用户指令 → AI 执行 → 用户再确认 → AI 再执行」的推进顺序；没有 user/assistant 交替原文。
- Git 关联：`git log` 实测提交 `3d0d305`、`45189a2` 等不含 2026-11-10/11 的界面改动（这些改动在当前工作区为 `M frontend/...` 未提交状态，详见第 8.2 与第 10 节）；故本链的「结果」以工作日志的 `tsc` / 8 页面 200 验证为准，**不虚构对应 commit**。

---

## 8. 可核对证据清单

### 8.1 PROMPT_VERSION 表（v1.0 ~ v1.3 逐字 `summary` / `problem`）

来源：`backend/app/api/routes/prompts.py` 第 16-66 行（`CHANGELOG`）。完整字段见 6.4。

| 版本 | 逐字 `summary` | 逐字 `problem`（摘要） |
| --- | --- | --- |
| v1.0 | 最朴素的问答提示，只把证据和问题拼在一起。 | 模型大量补充"论文外常识"，输出里分不清哪些是原文、哪些是它自己想的；评测集上引用准确率低… |
| v1.1 | 加入防幻觉硬约束：只能用证据、没有就说不知道、必须标来源。 | 约束写得太粗，来源标注不稳定：经常漏标 [E*]，甚至编造页码和图号… |
| v1.2 | 结构化证据头 + 固定输出骨架 + 区分"原文/推断"，让引用可被程序校验。 | v1.1 下来源仍是自由文本，无法自动校验；且模型会把推断混进正文陈述… |
| v1.3 | 公式强制 $$…$$ 定界符，让 LaTeX 真正渲染出来。 | v1.2 只要求"给出 LaTeX 原文"，没规定定界符…页面上写了"公式已渲染"，实际一条都没渲染。 |

- **代码常量位置**：`C:/Users/ASUS/Desktop/RAG/backend/app/pipelines/prompts.py:11` → `PROMPT_VERSION = "v1.3"`（当前工作区）。
- **tag 口径**：`v1.0.0` 与 `v1.1.0` 两 tag 内均为 `PROMPT_VERSION = "v1.2"`（`git show <tag>:backend/app/pipelines/prompts.py` 实测）；v1.3 是 tag 之后的工作区未提交改动。
- **测试强制一致机制**：`backend/tests/test_prompt_versions.py` 5 个函数，含 `test_capabilities_prompt_version_in_sync`（`/system/capabilities` 去硬编码）、`test_current_version_is_marked_current_and_unique`（唯一 current）、`test_archived_versions_have_evolution_story`（每版要有「上一版问题 → 本版改动」）。`/prompts/versions` 运行时按常量重算 `status`（`routes/prompts.py:80`）。

### 8.2 Git 8 提交 + 2 标签（`git log` / `git tag -n` 实测）

命令：`git -C "C:/Users/ASUS/Desktop/RAG" log --oneline --decorate --all`

```
3d0d305 (HEAD -> main) feat: 新增五个流水线入口，支持按文件名分步验证
45189a2 fix(config): DATA_DIR 空值不再退化成工作目录；docs: 九步清单对照表
acd47a4 docs: Git 规范补 v1.1.0 标签说明与第 5 个提交条目
aa1cb71 (tag: v1.1.0) feat: 11 项能力增补——锚点联动召回/置信门控/研读项目/Bad Case复盘/Prompt版本管理
141d991 (tag: v1.0.0) docs: 参赛文档（答辩 PPT / Git 规范 / Prompt 日志 / 评测报告）
1871ac8 feat(frontend): Next.js 研读界面（论文库/预览/对话/对比/日志）
e7d22b4 feat(backend): FastAPI 三层架构、离线入库与在线检索生成管线
f1bbf96 chore: 初始化仓库骨架与工程配置
```

命令：`git -C "C:/Users/ASUS/Desktop/RAG" tag -n`（附注标签内容，逐字）

```
v1.0.0          v1.0.0 参赛最终版：8 页答辩 PPT、检索 Recall@6 1.000、192 项单测
v1.1.0          v1.1.0：11 项能力增补（锚点联动/置信门控/研读项目/Bad Case/Prompt版本/术语词典/增量入库/Docker）255 项单测，评测 Recall@6 1.000
```

- 提交数实测：`git rev-list --count --all` → `8`；标签数实测：`git tag -l | wc -l` → `2`。
- `git show <tag> --no-patch` 显示 tagger 为 `Literag Developer <developer@literag.local>`（`v1.0.0`：`Tue Oct 20 13:41:54 2026 +0800`；`v1.1.0`：`Tue Oct 20 14:58:29 2026 +0800`）。
- `GIT_CONVENTIONS.md` §4「初始提交计划」表逐字说明这 8 提交是「**补登记**而非篡改历史」：
  > 说明：这是「补登记」而非篡改历史——每个提交的范围与真实开发模块一一对应，
  > 提交信息里的技术决策均可在 `docs/PROMPT_LOG.md` 与 `docs/EVAL_REPORT.md` 中找到原始记录。
- `GIT_CONVENTIONS.md` §3.2 建议：「**建议评审以 `v1.1.0` 为入口**——该 tag 对应的提交包含全部能力与最新参赛材料；`v1.0.0` 保留用于对照「增补前后的演进」。」
- **诚实标注**：`GIT_CONVENTIONS.md` §3.1 的打标签流程**示例**写作 `git tag -a v1.0.0 -m "v1.0.0 参赛最终版：8 页答辩 PPT、评测 Recall@6 1.000、255 项单测"`，其中「255 项单测」与实际 `v1.0.0` tag 附注的「192 项单测」不一致——这是**文档示例沿用了 v1.1.0 数字的笔误**，实际 tag 内容以 `git tag -n` 实测为准。

### 8.3 测试数字时间线 83 → 94 → 101 → 108 → 192 → 255 → 262 → 276 → 285 → 296 → 301

| 节点 | 增量来源（工作日志 / 文档逐字口径） | 来源文件 |
| --- | --- | --- |
| **83** | 「83 个 pytest 用例」；「83 个单元测试」 | 2026-10-19.md 第 40 行；`PROMPT_LOG.md` §6.7 第 194 行 |
| **94** | 「测试 83 → 94 全绿；新增 `test_logging_redaction.py`（11 例）」 | 2026-10-20.md 第 10 行 |
| **101** | 「新增 `tests/test_preset.py`（7 例）；全量 101 passed」 | 2026-10-20.md 第 19 行 |
| **108** | 「新增 `tests/test_export.py`（7 例）；全量 **108 passed**」 | 2026-10-20.md 第 28 行 |
| **192** | 「测试数 94→192」；tag `v1.0.0` 附注「192 项单测」 | 2026-10-20.md 第 58 行；`git tag -n` |
| **255** | 「全量测试 255 passed 1 skipped」；tag `v1.1.0` 附注「255 项单测」；`PROMPT_LOG.md` §6.8.6「新增 6 个测试文件：prompt 版本（5）、研读项目（17，含 8 步 E2E）、术语词典（10）、增量入库（8）、对比维度回归（+2）、以及各模块接口层用例」 | 2026-10-20.md 第 76 行；`git tag -n`；`PROMPT_LOG.md` §6.8 第 239-242 行 |
| **262** | 「测试 262 passed 1 skipped」（`DATA_DIR=` 空串 bug，新增 `test_config_data_dir.py` 7 例） | 2026-10-20.md 第 86/97 行；`PROMPT_LOG.md` §6.9 第 282 行 |
| **276** | 「测试 276 passed / 1 skipped」（新增五个流水线入口，`test_cli_entries.py` 14 例） | 2026-10-20.md 第 101/111 行 |
| **285** | 「测试 285 passed / 1 skipped（新增 `test_docs_report.py` 9 例）」 | 2026-10-20.md 第 126 行 |
| **296** | 「测试总数 285 → **296**」（`test_upload_dedup.py` 11 例） | 2026-10-20.md 第 141-142 行 |
| **301** | 「301 passed / 1 skipped（上次 296）」（`TestDegradedFormulaDelimiters` 5 例） | 2026-10-21.md 第 17/21 行；`PROMPT_LOG.md` §6.12 |

- **口径说明（诚实）**：
  - `108 → 192` 的 +84 在工作日志中**未逐文件列出**新增测试（该段以 README「测试数 94→192」一次性汇总），现有材料无法逐项归因到具体测试文件——此处**不臆造归因**。
  - `192 → 255` 的 +63 由 `PROMPT_LOG.md` §6.8.6 列出 6 个测试文件（5+17+10+8+2=42，其余归「各模块接口层用例」），部分归因。
  - `255 → 262 → 276 → 285 → 296 → 301` 每一步增量均可逐文件归因（+7 `test_config_data_dir`、+14 `test_cli_entries`、+9 `test_docs_report`、+11 `test_upload_dedup`、+5 `TestDegradedFormulaDelimiters`）。

### 8.4 评测数字（EVAL_REPORT §1 总表 + §6 三个修复 + 被否决改动）

来源：`C:/Users/ASUS/Desktop/RAG/docs/EVAL_REPORT.md` §1（第 11-17 行，逐字）

```
| 指标 | Naive RAG | 改进版 | 变化 |
| --- | --- | --- | --- |
| Recall@6 | 0.775 | 1.000 | +29.0% |
| nDCG@6 | 0.638 | 0.888 | +39.3% |
| Faithfulness（句子级支撑率） | — | 0.766 | — |
| 引用准确率 | — | 1.000 | — |
| 数值保真率 | — | 0.887 | — |
```

来源：`docs/EVAL_REPORT.md` §6（第 70-76 行，三个修复，逐字）

```
首轮跑分 Recall@6 仅 0.725，逐题归因后发现三个真实缺陷，修复后提升到 1.000：

| # | 评测暴露的问题 | 根因 | 修复 | 修复后 Recall@6 |
| --- | --- | --- | --- | --- |
| 1 | 公式题 M1/M5 全军覆没（0.00） | 公式块是纯符号（λ/φ/Ω），中英文分词都产生不了 token，检索不可达 | 公式符号词典：希腊字母翻成可检索的英文+中文词，并附加公式语境词 | 0.725 → 0.850 |
| 2 | 跨论文题 X1/X3/X5 全军覆没（0.00） | 两篇论文内容相近时，融合排序被单篇霸榜，另一篇的证据进不了候选 | RRF 后按论文轮询交织，保证每篇都有候选席位 | 0.850 → 0.850 |
| 3 | 中文提问命中不了英文证据（G1/G2 在 Naive 下为 0） | 降级向量无法跨语言语义匹配；且图表归属文本含「论文」二字，被任意含「论文」的查询错误 boosted | 中英双语查询扩展词典（标准 IR 技术）+ 归属文本去污染 | 0.850 → 1.000 |
```

> 注：上表第 2 行「修复后 Recall@6」原文为 `0.850 → 0.850`（该修复未改变整体 Recall@6，但修复了跨论文覆盖），此处**按原文逐字保留**，不代为修正。

来源：`docs/PROMPT_LOG.md` §6.9（第 250-269 行，被数据否决的改动，逐字摘录）

> **1. 失败实验：Top-k 父块去重（已否决）**
>
> 现象：加了子块 15% 语义 overlap 之后，忠实度从 0.801 掉到 0.766。
> …
> | 版本 | Recall@6 | Faithfulness |
> | --- | --- | --- |
> | 去重前 | 1.000 | 0.766 |
> | 去重后 | **0.875** | 0.770 |
>
> 忠实度只涨 0.4 点，召回掉 12.5 点——**净亏，全部回滚**（代码与测试一并删除）。
> …
> **结论：k 个证据槽位之间，宁可有重叠也要保证都落在相关区；
> "槽位多样性"不能优先于"槽位相关性"。** 这条只有靠指标说话才能判断出来。

**数据口径差异如实说明（不同时点快照，均为原文，不强行对齐）**

| 指标 | 出现值 A | 出现值 B | 说明 |
| --- | --- | --- | --- |
| Naive Recall@6 | `0.725`（`EVAL_REPORT.md` §6「首轮跑分」；`PROMPT_LOG.md` §6.7/§7） | `0.775`（`EVAL_REPORT.md` §1 总表；2026-10-19.md 第 49 行「naive=0.775」） | 两个都是「Naive / 首轮」口径但值不同；现有材料**未逐项解释差异**，按不同时点快照并列，不臆测原因 |
| 测试总数 | `255`（tag `v1.1.0`） | `301`（2026-10-21.md 最终） | 255 是 tag 时点，301 是后续新增 5 个测试文件后的工作区最终数 |
| 冒烟断言 | `36/36`（`STEP_CHECKLIST.md` §7.2；2026-10-20.md 第 136 行） | `37/37`（`PROMPT_LOG.md` §6.12；2026-10-21.md 第 17 行；`MEMORY.md`） | 37 比 36 多一条「公式证据带 `$$` 定界符」断言，是不同时点快照 |
| Faithfulness | `0.801`（2026-10-19.md 第 49 行） | `0.766`（`EVAL_REPORT.md` §1；2026-10-20.md 第 95 行；`PROMPT_LOG.md` §6.9「去重前」） | 0.801 是早期一轮数值，0.766 是最终报告值，不同时点 |
| 数值保真率 | `0.908`（2026-10-19.md 第 49 行） | `0.887`（`EVAL_REPORT.md` §1；2026-10-20.md 第 95 行） | 同上，不同时点 |
| `test_cli_entries` 用例数 | `13`（`STEP_CHECKLIST.md` §6.5 第 76 行） | `14`（2026-10-20.md 第 101 行；源码参数化展开实测 6+6+1+1=14） | 13 是文档快照笔误，14 是 pytest 实际收集数 |
| `PROMPT_VERSION` | `v1.2`（两 tag 内实测） | `v1.3`（当前工作区 `pipelines/prompts.py:11`） | v1.3 是 tag 之后的工作区未提交改动 |

### 8.5 回归测试文件对应表

> **口径说明（诚实）**：pytest **收集用例数**含 `@pytest.mark.parametrize` 展开，通常大于源码中 `def test_` 函数数。下表同时给出两者，避免把「用例数」误读为「函数数」。

| 回归测试文件 | pytest 用例数（工作日志口径） | 源码 `def test_` 函数数 | 参数化展开说明 | 来源 |
| --- | --- | --- | --- | --- |
| `backend/tests/test_upload_dedup.py` | **11 例** | 9 | `test_in_flight_paper_is_reused` 用 3 态参数（pending/parsing/embedding）：8+3=11 | 2026-10-20.md 第 141 行；`PROMPT_LOG.md` §6.11 |
| `backend/tests/test_docs_report.py` | **9 例** | 6 | `test_path_like_ids_are_rejected` 用 4 个 tricky 参数：5+4=9 | 2026-10-20.md 第 126 行；`PROMPT_LOG.md` §6.10 |
| `TestDegradedFormulaDelimiters`（在 `test_generation_logic.py`） | **5 例** | 5（类内） | 无参数化 | `PROMPT_LOG.md` §6.12；2026-10-21.md 第 17 行；源码第 108-153 行 |
| `backend/tests/test_prompt_versions.py` | **5 例** | 5 | 无参数化 | `PROMPT_LOG.md` §6.8.6；源码第 14/23/32/38/48 行 |
| `backend/tests/test_cli_entries.py` | **14 例** | 4 | `test_entry_module_exists` 6 参数 + `test_entry_module_exposes_api` 6 参数 + 2 个普通：6+6+1+1=14 | 2026-10-20.md 第 101 行；源码第 38/43/50/60 行 |

---

## 9. 评委 30 秒核对索引表

| 想核对什么 | 打开哪个绝对路径 | 定位到哪一行 / 章节 |
| --- | --- | --- |
| 本快照是否伪造对话（先看这条） | `C:/Users/ASUS/Desktop/RAG/docs/PROMPT_HISTORY_SNAPSHOT.md` | 本文 §1.2「不伪造声明」 |
| 链 1 的 L1 检索 Prompt 原文 | `C:/Users/ASUS/Desktop/RAG/docs/PROMPT_LOG.md` | §3（第 65-66 行） |
| 链 1 的 qdrant 静默失效根因 | 同上 + `C:/Users/ASUS/WorkBuddy/2026-10-19-20-34-25/.workbuddy/memory/2026-10-19.md` | `PROMPT_LOG.md` §6.5 第 6 行（第 147 行）；2026-10-19.md 第 11/18 行 |
| 链 2 的重复上传前后代码 | `C:/Users/ASUS/Desktop/RAG/docs/PROMPT_LOG.md` | §6.11 第 324 行（前）/ 第 347-348 行（后） |
| 链 2 的 11 例回归测试 | `C:/Users/ASUS/Desktop/RAG/backend/tests/test_upload_dedup.py` | 第 108-110/132-133/178-189 行 |
| 链 3 的「公式是假的」原文 | `C:/Users/ASUS/Desktop/RAG/docs/PROMPT_LOG.md` + `C:/Users/ASUS/WorkBuddy/2026-10-19-20-34-25/.workbuddy/memory/2026-10-21.md` | `PROMPT_LOG.md` §6.12（第 363-381 行）；2026-10-21.md 第 3-18 行 |
| 链 3 的表格渲染修法三步 | `C:/Users/ASUS/Desktop/RAG/docs/PROMPT_LOG.md` | §6.10 第 297-303 行 |
| 链 4 的 v1.0 / v1.1 逐字 Prompt | `C:/Users/ASUS/Desktop/RAG/docs/PROMPT_LOG.md` | §4 第 79-91 行 |
| 链 4 的当前 `SYSTEM_ANSWER` 全文 | `C:/Users/ASUS/Desktop/RAG/backend/app/pipelines/prompts.py` | 第 11 行 `PROMPT_VERSION`；第 13-33 行 `SYSTEM_ANSWER` |
| 链 4 的四版 CHANGELOG | `C:/Users/ASUS/Desktop/RAG/backend/app/api/routes/prompts.py` | 第 16-66 行（注意 v1.2/v1.3 双 `current` 冗余） |
| 链 4 的版本一致性测试 | `C:/Users/ASUS/Desktop/RAG/backend/tests/test_prompt_versions.py` | 第 14/23/32/38/48 行（5 函数） |
| 链 5 的用户指令逐字原话 | `C:/Users/ASUS/WorkBuddy/2026-11-10-21-45-56/.workbuddy/memory/2026-11-10.md`、2026-11-11.md | 2026-11-10.md 第 5/16 行；2026-11-11.md 第 3 行 |
| Git 8 提交 + 2 标签（实测） | `C:/Users/ASUS/Desktop/RAG`（运行 `git log`、`git tag -n`） | 本文 §8.2 有逐字输出 |
| 评测总表与三个修复 | `C:/Users/ASUS/Desktop/RAG/docs/EVAL_REPORT.md` | §1 第 11-17 行；§6 第 70-76 行 |
| 被数据否决的改动 | `C:/Users/ASUS/Desktop/RAG/docs/PROMPT_LOG.md` | §6.9 第 250-269 行 |
| 测试数字时间线 | `C:/Users/ASUS/WorkBuddy/2026-10-19-20-34-25/.workbuddy/memory/2026-10-19.md`、2026-10-20.md、2026-11-10…/2026-10-21.md | 本文 §8.3 有逐节点来源 |
| 本快照的已知瑕疵 | 本文 §10「局限声明」 | — |

---

## 10. 局限声明

> 本节主动披露本快照与项目材料的局限，**这些披露本身即是不伪造的证据**。评委应以本节为准理解材料边界。

1. **无逐轮对话转录**：项目未导出 AI 工具的逐轮 user/assistant 对话，工作区也没有对话原文文件。本快照的 L1 只是「提问者一侧的 Prompt」，L2 只是「用户一侧的指令」，L3 只是「事后总结」。**任何将本快照当作对话记录阅读的理解都是错误的。**「AI 的修改建议」以可核对的工程产物（产出决策 / 修法 / 代码 / commit / 测试 docstring）替代，「引导 AI 修复 Bug 的过程」以 L3 事后总结 + Git commit + 回归测试 + 工作日志四路交叉印证。
2. **`PROMPT_LOG.md` §0 自标「原文摘要」**：§0 第 11 行逐字写作「**Prompt（原文摘要）**」，即立项首轮 Prompt 是**事后摘要**而非逐字对话原文。本快照引用时保留该标注，不将其升级为逐字原文。
3. **`PROMPT_LOG.md` §6.10 / 6.11 / 6.12 是删除事故后凭上下文重写的恢复文本**：2026-10-23.md 第 67-76 行逐字记录：
   > ## ⚠️ 事故：docs/ 目录曾被整体删除（10-23 23:42 发现）
   > - **现象**：docs/ 整个目录消失（含当时未提交的 作品介绍.md/assets/申报文档.md）
   > - **恢复**：git checkout -- docs/ 找回 5 个已提交文件 + 申报文档.md（6 个全部找回，大小与原一致）
   > - **未能从 git 恢复的增量**（凭上下文重写）：
   >   - PROMPT_LOG 6.10/6.11/6.12（表格渲染/重复上传/公式定界符三节）→ 已补回
   >   - STEP_CHECKLIST 7.1 接口对照 + 7.1.5 六项验收 + 7.2 联调清单 → 已补回
   > - **根因未明**（非我的操作：我只 rmtree 过 `核心源码`，目标不含 docs）
   > - **教训：重要文档要勤 commit**。当前 git 有大量未提交改动（README/backend/frontend/docs 增补）
   
   因此链 2 的 §6.11、链 3 的 §6.10 / §6.12 文字是**恢复后的逐字总结**，不是事故前的原始逐字记录，更不是对话转录。
4. **部分数字为不同时点快照**：`0.725` vs `0.775`、`255` vs `301`、`36/37`、`0.801` vs `0.766`、`0.908` vs `0.887`、`13` vs `14`（`test_cli_entries`）、`v1.2` vs `v1.3` 等，均为不同时点 / 不同口径的原文数值。本快照**逐项并列、如实标注**，不强行对齐、不臆造统一口径（详见 §8.3、§8.4）。
5. **当前工作区有未提交改动**：`git -C "C:/Users/ASUS/Desktop/RAG" status --short` 实测显示大量 `M`（README.md、`backend/app/api/routes/prompts.py`、`backend/app/pipelines/prompts.py`、`backend/app/services/generation.py`、`docs/PROMPT_LOG.md`、`docs/STEP_CHECKLIST.md`、多个 `frontend/` 文件等），多个 `??` 未跟踪文件（`backend/app/api/routes/docs_report.py`、`backend/tests/test_docs_report.py`、`backend/tests/test_upload_dedup.py`、`frontend/app/eval/`、`frontend/components/Formula.tsx`、`frontend/components/PageHeader.tsx` 等），以及多个 `D` 已删除文件（见下条）。**因此当前工作区状态与两 tag 锚定状态不一致**：两 tag 内 `PROMPT_VERSION="v1.2"`，工作区为 `v1.3`；链 5 的 2026-11-10/11 界面改动也均为未提交状态。评委若以 tag 为准，请知悉 tag 之后的增量未入库。
6. **脚本缺失**：`git status` 显示 `D scripts/make_sample_pdf.py`、`D scripts/sync_prompt_log.py`（当前工作区已删除）。而 `frontend/app/devlog/prompt-log.ts` 第 1-2 行逐字声明「由 docs/PROMPT_LOG.md 自动生成，请勿手工编辑 / 重新生成：python scripts/sync_prompt_log.py」——**生成脚本当前缺失**，故「重新生成」这一操作在当前工作区无法直接执行。本快照如实记录该状态，不假设脚本存在。另 `docs/STEP_CHECKLIST.md` 第 8 节仍写「Demo 录屏 ❌ **未做** —— 唯一确实缺失的材料」，而 2026-10-23.md 记录了 `demo_literag.mp4`（21.2MB / 2748 帧 / 114.5s）的产出，两者为不同时点快照；`git status` 显示 `?? demo/` 为未跟踪目录，录屏产物未入库。
7. **`status="current"` 档案冗余**：`backend/app/api/routes/prompts.py` 的 `CHANGELOG` 中 v1.2、v1.3 同时标记 `status="current"`，属档案定义冗余；运行时按常量重算为唯一 current，测试 `test_current_version_is_marked_current_and_unique` 通过（详见 §6.7）。
8. **文档内部引用笔误**：`GIT_CONVENTIONS.md` §1.4 范例的 `Refs: docs/EVAL_REPORT.md#6.5` 指向的文件不含该踩坑（实际在 `PROMPT_LOG.md` §6.5）；§3.1 打标签示例的「255 项单测」与实际 `v1.0.0` tag 的「192 项单测」不一致；`STEP_CHECKLIST.md` 仍写 `PROMPT_VERSION="v1.2"`（第 113 行）与「prompts v1.2」（第 231 行），而工作区已是 v1.3。以上均按原文保留并在此披露，不代为静默修正。
9. **归因不完整处**：测试数 `108 → 192`（+84）在工作日志中未逐文件列出，现有材料无法逐项归因（§8.3）；`EVAL_REPORT.md` §6 三个修复的 Recall@6 段值 `0.725 → 0.850 → 0.850 → 1.000` 按原文保留，其中跨论文修复未改变整体 Recall@6 的原因材料未进一步展开。
10. **本文自身也是「事后整理的快照」**：`PROMPT_HISTORY_SNAPSHOT.md` 由上述 L1 / L2 / L3 材料汇编而成，属于**又一层 L3 事后总结**；它不替代任何原始文件。核对时请以本文 §9「评委 30 秒核对索引表」指向的**原始绝对路径**为准。

---

> 文档生成：基于 `docs/PROMPT_LOG.md`、7 份 memory 工作日志、`backend/app/pipelines/prompts.py`、`backend/app/api/routes/prompts.py`、`docs/GIT_CONVENTIONS.md`、`docs/STEP_CHECKLIST.md`、`docs/EVAL_REPORT.md` 逐字核对，并经 `git log --oneline --decorate --all`、`git tag -n`、`git show <tag>:<path>`、`git status --short` 实测。所有逐字原文均保留原始标点与措辞；未保存逐字原文处已明确标注。

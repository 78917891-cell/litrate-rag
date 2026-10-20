# Literag 开发日志 · Prompt 演进记录

> 项目：Literag —— 学术文献多模态 RAG 研读助手
> 场景：Vibe Coding 挑战赛（原创 + 真实痛点 + 全链路可复现）
> 记录范围：从立项选型到运行时 Prompt 模板的每一次迭代，包含失败的尝试

---

## 0. 立项：把痛点收敛成 MVP（第 1 轮）

**Prompt（原文摘要）**
> 我要做一个面向研究生的学术文献多模态 RAG 研读助手，用于参加 Vibe Coding 挑战赛。
> 约束：轻量 MVP，优先 API 拼装 + 高交互前端，不做重型模型训练，必须原创、解决真实痛点、全链路 Prompt 留痕可复现。
> 请给出技术路线、技术栈、分阶段开发计划与痛点叙事。

**产出决策**
- 放弃 ColPali 重型视觉索引，改用 **文本代理 + VLM 读图**（图 → 结构化图注 → 入文本索引，问答时再送原图给 VLM 校验）。
  → 理由：省显存、省开发风险，且图注本身就是可检索文本，检索阶段不需要视觉索引。
- 技术栈：Next.js + TS + Tailwind（前端） / FastAPI（后端） / MinerU（解析） / BGE-M3（Embedding） /
  Qdrant（向量库） / BGE-Reranker-v2（精排） / Qwen2.5-VL（VLM）。
- MVP 只做 6 件事：上传解析、结构化版面、单篇精读、图表问答、多篇对比、引用溯源；外加**开发日志页**（赛事硬性要求）。

**复盘**
第一版计划里写了很多"可选进阶"，当场砍掉（Agentic 二次检索、图表联合索引），
因为 MVP 的胜负手在于"演示链路完整 + UI 有说服力"，不在于算法复杂度。

---

## 1. 架构决策（第 2 轮）

**Prompt**
> 按「按功能组织 + 三层架构」给我后端目录结构，要求：控制器不写业务逻辑、服务层不依赖 HTTP 类型、
> 配置全部来自环境变量并启动时校验、类型化错误 + 全局处理、结构化 JSON 日志带 request_id。

**产出决策**
- 目录：`api/routes` → `services` → `repositories/adapters`。
- 配置：`pydantic-settings` 集中管理，**缺失 API Key 不崩溃，自动降级并标记**，这是让 MVP 在任何机器上都能演示的关键。
- 错误：`AppError` 体系（code / http_status / details），客户端只看到 `{"error": {...}}`。
- 日志：JSON 结构化 + `request_id` 贯穿，日志里不落密钥与隐私。

---

## 2. Ingestion 管线（第 3~5 轮）

**Prompt**
> 用 MinerU 解析 PDF 得到 章节/正文/图/表/公式，图存 PNG，表存 HTML，公式存 LaTeX；
> 正文按章节语义分块（不要固定字符硬切分），保存父块 ID，命中子块可向上扩展父块；
> 图调 VLM 生成结构化 caption；元数据带 paper_id、章节路径、页码、element_type、图片 URL。

**迭代记录**
| 版本 | 问题 | 修法 |
| --- | --- | --- |
| v0.1 | 固定 500 字符切块，把表格和公式切碎 | 改为「按章节聚父块 + 按句子切子块 + 图/表/公式独立成块」 |
| v0.2 | 图块只存了路径，检索时没有可命中文本 | 图块文本 = 图注 + "出自论文《X》第 N 页"，缺图注时由 VLM 补 |
| v0.3 | MinerU 不同版本输出 `content_list.json` 与 `.md` 不一致 | 做双路解析：优先 JSON，缺失时回退 Markdown 正则 |
| v0.4 | 没有 MinerU 的机器上整条管线跑不起来 | 加 PyMuPDF 降级解析器（`find_tables` + `get_image_info` + 字号启发式标题识别） |

**关键实现**：`app/pipelines/chunking.py` 的 `build_chunks()`，`app/adapters/pdf_parser.py` 的 `build_pdf_parser()`。

---

## 3. 检索链路（第 6~8 轮）

**Prompt**
> 查询改写（多轮指代消解）→ 稠密 + BM25 双路召回 → RRF 融合 → BGE-Reranker 精排 Top6 →
> 组装证据 → 图证据送 VLM → 生成，必须标注页码/图号，区分原文结论与推断，禁止编造。

**迭代记录**
- 中文检索一开始命中很差：BM25 用空格分词，中文整段被当成一个 token。
  → 自研 `tokenize()`：中文 unigram + bigram（"注意力" / "注意力机制"），英文词 + 数字保留。
- Reranker 缺失时机不能撂挑子：加 `PassthroughReranker`，按 RRF 分数直通，保证链路不断。
- 证据组装时，命中子块文本太短导致答非所问：向上扩展父块上下文（`MAX_PARENT_CONTEXT`）。
- 引用标记用 `[E1]`，避免与正文里的数字冲突；前端把 `[E1]` 渲染成可跳转到 PDF 对应页的标签。

---

## 4. 防幻觉 Prompt 打磨（第 9~11 轮）

**Prompt v1.0（早期，效果差）**
```
你是论文助手，请根据以下内容回答问题：{evidence}
问题：{question}
```

**问题**：模型会补充"论文外常识"，输出无法区分哪些是原文、哪些是它自己想的。

**Prompt v1.1**
```
只能使用证据回答，没有就说不知道，并标注来源。
```
**问题**：来源标注不稳定，经常漏标或编造页码。

**Prompt v1.2（当前生效）** —— 见 `backend/app/pipelines/prompts.py`
- 系统提示里明确 6 条硬约束（只用证据 / 必带 `[E*]` / 区分原文与推断 / 图表要图号页码 / 公式给 LaTeX 并解释符号 / 证据不足要明说）。
- 输出结构固定为四个小节：结论、细节展开、推断（非原文）、证据不足说明。
- 证据块自带来源头：`[E1] 来源：论文《X》第 N 页 · 章节：… · Figure 3`，让模型不用猜页码。
- 图证据额外追加 `【VLM 视觉解读】` 段落。

**VLM 读图 Prompt**：强制输出【图表类型】【坐标轴】【数据系列】【关键结论】【与正文的关系】五段，
看不清就直说"图中信息不清晰"，不许编造趋势。

---

## 5. 前端（第 12~16 轮）

**Prompt**
> Next.js + TS + Tailwind，五个页面：论文库（上传+管理）、PDF 预览（PDF+大纲）、
> 对话主界面（可点击引用跳转 + 内嵌图/表）、论文对比面板、开发日志页。
> 要高交互、要专业，不要简陋聊天框。

**迭代记录**
- 引用跳转最初想在 SPA 内跳转并定位页码 → 浏览器 PDF 视图不受控；
  → 改为点击引用直接在新标签打开 `.../file#page=N`，最稳。
- `EventSource` 不支持 POST → 手写 SSE 解析（`lib/sse.ts`），流式输出token。
- 流式中断会导致答案空白 → 加了非流式 `/chat/query` 兜底：流式出错自动重放一次拿完整答案。
- 为了不引入 markdown 依赖链，自研 60 行 `Markdown.tsx`，并把 `[E1]` 特殊渲染为引用标签。
- 顶部导航常驻显示运行时能力（解析/向量/重排/是否降级），评委一眼能看到链路状态。

---

## 6. 降级策略（贯穿全程）

这是本项目能在"没有 GPU / 没有 API Key"的机器上依然完整演示的关键，也是刻意的设计决策：

| 组件 | 首选 | 降级 1 | 降级 2 |
| --- | --- | --- | --- |
| PDF 解析 | MinerU | PyMuPDF | — |
| Embedding | 本地 BGE-M3 (GPU) | DashScope text-embedding-v3 | 哈希向量（仅跑通链路） |
| Reranker | BGE-Reranker-v2 | DashScope gte-rerank | RRF 直通 |
| 向量库 | Qdrant 本地文件 | 内存向量库 | — |
| 生成 | Qwen-plus | — | 证据原文摘录（明确标注非模型生成） |

降级状态会一路带到前端：顶部导航显示"降级模式"，对话里显示醒目提示条，
**绝不把降级输出伪装成模型回答**——这本身就是对"防幻觉"要求的回应。

---

## 6.5 踩坑记录（这些是真实发生过的故障，不是清单）

| 现象 | 根因 | 修法 |
| --- | --- | --- |
| 上传第一篇论文后，整个服务对所有请求无响应 | 事务上下文 `__enter__` 里持有了 SQLite 的互斥锁，块内再调 `db.execute()` 又去拿同一把锁 —— `threading.Lock` 不可重入，直接死锁 | 事务对象提供无锁的 `execute/executemany`，锁只在 `__enter__/__exit__` 里取放 |
| 入库报 `Point id xxx-c2 is not a valid UUID` | Qdrant 的 point id 只接受 UUID 或整数，业务侧的 chunk_id 不能直接当 id | 用 `uuid5` 稳定派生 point id，真实 chunk_id 放进 payload 带回来 |
| 解析出的正文要么整页一条、要么一条都没有 | `get_text("dict")` 的 block 粒度不稳定：有的 PDF 按行返回，有的整页合成一个 block | 先按行重组段落（字号相同 + 行距接近 → 同一段），再按段落分类 |
| 公式行被当成章节标题，进了大纲 | 判定顺序错了：标题判定在公式判定之前，且公式行字号偏大 | 公式判定前置；另外发现嵌入字体下 PyMuPDF 的 bold 标志不可靠（整篇都报 True），改为只用"字号大于正文基准 1.08 倍"作为标题信号，加粗仅在"正文不加粗"时才作为补充信号 |
| 合成样本 PDF 里的希腊字母全变成了乱码 | Helvetica 只有 WinAnsi 编码，写不出希腊字母 | 样本脚本改用 Arial（`fontfile=`），公式改用希腊字母 Σ/λ/φ/α/Ω 而非 Helvetica 不支持的数学算符 |
| **稠密召回一直是 0 hits，但没人发现**——BM25 单路照样能演示，把 bug 掩盖了 | qdrant-client 1.15+ 移除了旧的 `search()` 方法（本项目装的是 1.19.1），`QdrantStore.search` 每次调用都抛 `AttributeError`，被 `except` 吞掉返回空列表 | 改用 `query_points()`，并同时兼容旧版 `search()`；教训：**降级逻辑不能静默吞异常**，至少要在阶段耗时里能看出"这一路是空的"——现在 dense_recall 的 hits 数直接显示在链路耗时条上 |
| 损坏 PDF 的失败原因只显示「论文解析失败」 | `ingest` 的 `except PaperParseError` 分支把原始消息覆盖成了固定字符串 | 透传 `PaperParseError` 的可操作消息（加密/扫描版/损坏各有各的说法） |
| 重试延迟会**超出** `max_delay` 上限 | `delay()` 先 `min(指数退避, max_delay)` 再乘抖动系数，抖动倍数最高 1.25×，于是第 4 次延迟可达 10s（上限 8s） | 改为先算指数退避并乘抖动，**最后再** `min(raw, max_delay)` 封顶；补 `test_exponential_growth` 验证严格递增且恒 ≤ max_delay |
| 日志里可能泄露 API Key | 早期 JSON 日志只靠"不记录"的约定，没有强制脱敏 | `core/logging.py` 加 `JsonFormatter` 脱敏：敏感字段名（api_key/token/secret…）一律打码，并对消息文本做 `sk-…`/`Bearer …` 形态正则打码；新增 `test_logging_redaction.py`（11 例） |

---

## 6.6 演示稳定性加固（第 17~18 轮：现场不翻车）

这一轮不改效果，只改「容错」。原则：**模型 API 的 429/5xx/超时是常态不是异常，降级要显式不要静默**。

1. **统一重试**（`core/retry.py`）：指数退避 + 抖动的 `with_retry`（异步）/ `retry_sync`（同步），
   `is_retryable` 只放行 408/425/429/5xx、网络错误与超时——4xx 里的 400/401 重试没意义，立即失败更快暴露配置问题。
   LLM/VLM（`chat` 与 `stream` 两条路径）、Embedding、Reranker 全部接入，重试行为写结构化日志（`llm_retry` / `embed_retry` / `rerank_retry`）。
2. **证据 token 预算**：`EVIDENCE_TOKEN_BUDGET=3200`。证据块按相关性从尾部截断，
   并在 Prompt 末尾追加「另有 N 条相关证据因上下文长度限制未完整给出……不要推测未给出的内容」——
   截断本身也是防幻觉：模型看不到的证据，就不许它引用。
   编号保持原位不重排，保证 `[E*]` 引用与前端证据列表一一对应。
3. **上传去重 + 解析缓存**：上传即算内容 sha256，库里已有且 ready 直接复用（实测 0.2s vs 完整入库约 1s+）；
   解析结果（含切图）按内容 hash 落盘，删除论文后再次上传同一文件依然秒级恢复。
4. **错误消息可操作化**：加密 / 扫描版 / 损坏 / 超时 / MinerU 启动失败，各有各的中文提示与修复建议，
   全部走 `PaperParseError`（422）原样透传到前端论文卡片。

---

## 6.7 评测模块：从「能演示」到「可度量」（第 19~20 轮）

口号喊了很久的「防幻觉」，没有数字就只能靠嘴说。这一轮把评测真正立起来：

**1. 自建 20 题评测集**（`backend/tests/eval_set.json`）
四类题型各 5 题：普通问答 / 图表问答 / 公式问答 / 跨论文对比。
每题标注期望证据定位器（论文 + 元素类型 + 页码/图号 + 关键词），
指标：Recall@k、nDCG@k、Faithfulness（句子级证据支撑）、引用准确率、数值保真率。
Naive 基线 = 仅稠密向量召回 Top-3（不混合 BM25、不重排、不做任何增强）——
就是「最常见的学生实现」，对比才有说服力。

**2. 评测当场抓到三个真 bug**（这才是建评测的价值，详见 `docs/EVAL_REPORT.md` 第 6 节）

| 抓到的问题 | 根因 | 修复 |
| --- | --- | --- |
| 公式题 M1/M5 召回 0.00 | 公式块是纯符号，中英文分词都产生不了 token，检索不可达 | 公式符号词典：希腊字母 → 英文+中文检索词 |
| 跨论文题 X1/X3/X5 召回 0.00 | 两篇内容相近时融合排序被单篇霸榜 | RRF 后按论文轮询交织 |
| 中文提问命中不了英文证据 | 降级向量无跨语言能力；图表归属文本含「论文」被错误 boosted | 中英双语查询扩展 + 归属文本去污染 |

三个修复把 Recall@6 从 0.725 抬到 1.000。**如果不是用指标逐题归因，
这三个问题在「Demo 能跑」的掩护下一个都不会被发现**——BM25 单路足以让演示看起来正常。

**3. 83 个单元测试**（pytest）：分块 / BM25 / RRF / 均衡 / 证据预算 / 引用解析 /
重试策略 / 查询扩展 / **评测指标函数本身** / 评测题库完整性。
「用评测保证质量」这句话本身也需要被测试。

---

## 7. 当前遗留与下一步

- [x] ~~论文去重（同一 PDF 重复导入）~~ —— 已完成（内容 sha256 + `reused` 标记，前端有提示）
- [x] ~~评测集 + 指标 + Naive 对比~~ —— 已完成（docs/EVAL_REPORT.md，Recall@6 0.775 → 1.000）
- [x] ~~单元测试~~ —— 已完成（83 个用例）
- [ ] 配置 LLM_API_KEY 后重跑评测，补模型生成模式下的 Faithfulness（当前为降级模式数据）
- [ ] Agentic RAG：证据充分性判断 + 证据不足自动二次检索（时间充裕再加）
- [ ] 公式识别在 PyMuPDF 降级路径下是启发式的，真实 LaTeX 需要 MinerU 或 Nougat
- [ ] 图表问答目前最多送 3 张给 VLM，可扩展为按问题动态选图
- [ ] 多轮会话持久化（当前仅前端内存，未落库）

---

## 8. 复现步骤

```bash
# 后端
cd backend && pip install -r requirements.txt
cp .env.example .env          # 填写 LLM_API_KEY（阿里云百炼）
python -m app.cli ingest ~/papers/a.pdf ~/papers/b.pdf
uvicorn app.main:app --port 8000

# 前端
cd frontend && npm install
cp .env.local.example .env.local
npm run dev                   # http://localhost:3000
```

运行时每次模型调用都会写入 `data/devlogs/YYYY-MM-DD.jsonl`，
可在前端「开发日志」页查看，或用 `python -m app.cli export-log docs/PROMPT_LOG_generated.md` 导出。

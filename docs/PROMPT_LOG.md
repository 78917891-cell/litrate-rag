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
「用评测保证质量」这句话本身也需要被测试。（后续扩到 255 个，见 6.8）

---

## 6.8 从「能回答」到「能被信任」：11 项能力增补（第 21~24 轮）

评测把召回率拉到 1.000 之后，问题换了形态：**证据都在了，但用户不敢信**。
这一轮不是加功能，是把"可信、可复盘、可迭代"三件事补成工程对象。

**1. 被 bad case 直接推动的两项**

| bad case（来自点踩备注） | 归因 | 改动 |
| --- | --- | --- |
| 「问 Figure 3，回答只说图里有三条曲线，没讲它们在论证什么」 | 检索只召回了 caption 块与图像块，**正文里讨论这张图的那句话没进候选** | 分块阶段抽 `ref_anchors`；查询侧 `_detect_anchor()` 识别 Fig/Table/Eq 编号；RRF 后按锚点 `+0.25` 抬升，实现引用句 + caption + 原图三件套同批进入精排 |
| 「两篇论文的 AP 明明不一样，对比表说差 0.0%」 | `METRIC_RE` 用 `[^0-9]{0,12}` 连接指标名与数值，**跨逗号**匹配到下一行数字；且数值相同时也输出"高 0.0%" | 收紧为 `[\s:：=≈]{0,4}`（不跨逗号），数值相同改写为"并列（X），数值无差异"；补 2 个回归测试锁死 |

这两条是这一轮唯一动到「算法语义」的改动，其余都是把已经存在的隐含行为显式化。

**2. 让"没被用到的证据"也可见（置信门控）**

精排后按 `最高分 × EVIDENCE_CONFIDENCE_GATE` 划阈值，低于阈值的候选不送 VLM、不进生成。
关键在于**不静默**：被丢弃的条数 `noise_filtered`、阈值 `gate_threshold` 都进 trace，
前端候选行置灰并打 `✕ 门控`，悬停能看到阈值。否则用户只会觉得"答案变短了"，不知道为什么。

**3. 把研读过程变成可持久化的对象**

新增 `study_projects` + `annotations` 两张表。设计上刻意做成**引用而非归属**：
会话只记 `project_id`，删项目不会连带删会话——研读一周的对话史不该因为整理任务清单而消失。
批注支持指向 论文/分块/图/表/元素 五类对象，为后续"点图批注"留好位置。

**4. Prompt 版本从文档搬进接口**

原本文档里写 v1.2、代码里写 `PROMPT_VERSION = "v1.2"`，靠人肉同步——答辩现场最容易被抓的破绽。
现在 `/prompts/versions` 直接读常量，`/system/capabilities` 也改成读常量（原本硬编码 `"v1.2"`），
再加一条测试 `test_capabilities_prompt_version_in_sync` 强制一致。**版本一致性由测试保证，不靠自觉。**

**5. 顺手修的一个测试基建坑**

接口测试用 `TestClient(create_app())`，绕过了 conftest 的临时目录，直接把项目写进了真实 `data/` 库
（跑完发现真实库里多了 12 个测试项目）。修复方式：conftest 在**导入 app 之前**设 `DATA_DIR`
并对 `get_settings` 做 `cache_clear()`，再补 session 级 autouse fixture 断言隔离生效。
教训：`lru_cache` 的配置单例 + 测试环境变量，顺序错了就是静默污染。

**6. 测试规模：83 → 255**

新增 6 个测试文件：prompt 版本（5）、研读项目（17，含 8 步 E2E）、术语词典（10）、
增量入库（8）、对比维度回归（+2）、以及各模块接口层用例。

---

## 6.9 一次被数据否决的改动 + 一个静默配置坑（第 25 轮）

重跑评测时顺手做了两件事，都值得记下来——一个是**失败实验**，一个是**真 bug**。

**1. 失败实验：Top-k 父块去重（已否决）**

现象：加了子块 15% 语义 overlap 之后，忠实度从 0.801 掉到 0.766。
归因：Top-6 里有两对选中的子块同属一个父块（`#1/#3 → 同一父块`、`#2/#4 → 同一父块`），
证据组装做父块上溯时塌缩成同一段文本，k=6 实际只贡献 4 段不同上下文，
句子支撑覆盖率自然被稀释。证据数列正好从固定 6 变成 4，和推测吻合。

改动：写 `_pick_distinct_contexts()`，选 Top-k 时按父块去重、用后续候选向后补齐槽位。

结果（立刻重跑评测验证）：

| 版本 | Recall@6 | Faithfulness |
| --- | --- | --- |
| 去重前 | 1.000 | 0.766 |
| 去重后 | **0.875** | 0.770 |

忠实度只涨 0.4 点，召回掉 12.5 点——**净亏，全部回滚**（代码与测试一并删除）。
补进来的候选虽然带来了不同的上下文，但它们是不含期望证据定位器的低分段。
**结论：k 个证据槽位之间，宁可有重叠也要保证都落在相关区；
"槽位多样性"不能优先于"槽位相关性"。** 这条只有靠指标说话才能判断出来。

**2. 真 bug：`DATA_DIR=` 空值会被解析成当前工作目录**

给机器补了 `.env`（此前只有 `.env.example`）之后，评测报「论文不在库中」。
查下来是：`DATA_DIR=` 空串被 pydantic 解析成 `Path("")`，而 `Path("") == Path(".")`，
`str()` 出来是 `"."` 而不是空串——原先那句"只判空串"的兜底逻辑失效了。

后果很隐蔽：在 `backend/` 下直跑脚本，数据会静默写到 `backend/data/`，
与 uvicorn 启动时用的仓库根 `data/` 分裂成两个库，现象是"论文突然不见了"。
而 `.env.example` 里那行 `DATA_DIR=` 恰恰是教用户这么复制的——迟早会踩。

修法：兜底判定改成 `str(self.DATA_DIR).strip() in ("", ".")`，并补
`tests/test_config_data_dir.py`（7 例，覆盖空串 / `.` / 显式路径 / 派生路径一致性）。

## 6.10 一个「看不见的错误」：Markdown 渲染器不支持表格（第 26 轮）

做评测报告页时，本来打算直接把 `EVAL_REPORT.md` 丢给现有的 `Markdown.tsx` 渲染。
但那个渲染器是我自己手写的轻量版（为对话回答服务的），只认标题/列表/引用/代码/公式——
**没有表格语法**。

这个缺陷一直存在，只是没人发现：对话回答里很少出现表格，所以从不暴露。
而 `EVAL_REPORT.md` 全文 40 行里 38 行是表格——直接渲染的结果会是
一堆以 `| 指标 | Naive RAG | ...` 开头的段落文本，指标对比完全读不了。

有意思的是 `globals.css` 里早就写了 `.answer-md table { @apply rag-table }` 这条样式，
说明我当初考虑过表格，但解析器里没实现——样式写了没人用，典型的「半边工程」。

修法不是临时给报告页塞 HTML，而是把表格能力补进共用渲染器：

1. `splitBlocks` 增加 `table` 块类型。判型条件必须是「当前行以 `|` 开头 **且下一行是分隔线**」，
   只判「含竖线」不够——正文里写 `a | b` 也会误判；分隔线本身只作表头标记，不产出 DOM。
2. 新增 `splitRow()`，逐字符扫描而不是 `split("|")`，否则单元格里的转义竖线 `\|` 会被切碎。
3. `renderBlock` 增加 `table` 分支，表头进 `<thead>`、其余进 `<tbody>`，外层套横向滚动容器
   （10 列宽的逐题明细表在窄屏必然溢出）。

顺手补了两个同类小洞：
- `# 一级标题` 之前也被当作普通段落（报告标题、文档标题都是 H1），补 `h1` 分支 + 样式。
- `test_every_whitelisted_doc_is_reachable_or_declared_missing` 是我第一次写错了
  `parents[3]`（应为 `parents[2]`），测试直接失败——这正好说明测试有效：它发现的是**我的假设错了**，
  不是代码错了。

**结论**：评测报告页的 KPI 卡片不做硬编码，全部从后端返回的 Markdown 里解析第一张表格。
好处是重跑评测后页面自动跟随，坏处是解析器一旦退化就静默少卡片——
所以后端补了 `test_docs_report.py`（9 例）锁住接口契约，其中一条断言
`"Recall@6" in content`：报告骨架没了就等于解析失效，必须让测试先炸。

## 6.11 重复上传会生成两篇论文（第 27 轮 · 端到端联调揪出来的）

写完 `scripts/smoke_e2e.py` 跑端到端时有一项挂了：连续上传同一份 PDF 两次，
第二次返回 `reused=False` 且 `paper_id` 不同——也就是**库里出现了两篇内容相同的论文**。

原因在 `PaperService.upload()` 的去重条件：

```python
if existing is not None and existing.status == "ready":   # ← 只认已完成
    ...复用
```

状态机实际是 `pending → parsing → embedding → ready / failed`。
而上传接口是 202 异步收件、后台跑 ingest 的，所以从「收到请求」到「状态变 ready」
中间有完整一段解析时间（真实论文动辄几十秒）。

**于是这段窗口内再上传一次，旧条件不命中，就新建第二条记录，并再调度一次完整 ingest：**
同一份 PDF 占两份存储、两份向量、两次显存。

触发路径非常日常，不需要恶意操作：
- 网络慢，用户以为没点上，又点了一次上传；
- 拖拽时鼠标漏到第二个文件；
- 前端超时自动重试（同一份表单重发）。

这个问题在"点一次、慢慢等、看结果"的演示节奏里永远不会暴露——
只有把请求连续打出来才会现形。这正是端到端脚本相对单测的价值：
它测的是时间维度上的行为，而单测里每个用例都是干净状态、彼此隔离的。

修法是按用途分流，而不是简单地"有同 hash 就全拦"：

```python
if existing is not None and existing.status != PaperStatus.failed:
    return IngestAccepted(paper_id=existing.paper_id, status=existing.status, reused=True)
```

- **ready** → 复用（原行为保留）
- **pending / parsing / embedding** → 复用当前 id，如实返回真实状态，让前端继续轮询
  （不能写死返回 ready，否则前端会立刻去取还没解析完的大纲）
- **failed** → 放行重传。这个必须留，否则用户遇到一次偶发解析失败，
  这份 PDF 就永久进不去了，只能去清库——把重试通道堵死是更糟的设计。

回归测试 `tests/test_upload_dedup.py`（11 例），除了常规路径重点钉住三件事：
中间态复用（对 pending/parsing/embedding 三态各跑一遍）、failed 必须能重传、
**同一批次内放两份相同文件也要去重**（第二份要命中刚创建的记录）。

## 6.12 「公式已渲染」是假的（第 28 轮 · 一个只有打开页面才会发现的谎）

上一轮我接了 KaTeX，还在清单里写了「LaTeX 公式渲染 ✅」。
这一轮对着 `/chat` 页面逐项核验时，把后端真实答案取出来一看——**一条公式都没渲染**。

后端实际输出是这样的：

```
- [E1] 《…》第 2 页｜L = Σ_i λ_i || f(x) - φ(x) ||^2_2 + α Ω(z)
```

问题在两个地方叠加，缺一个都不会暴露：

1. **没有定界符**。KaTeX 只认 `$…$` / `$$…$$` 包裹的内容，裸文本一律当普通字符串原样输出。
2. **是 Unicode 希腊字母**（Σ λ φ α Ω），不是 LaTeX 命令（\Sigma \lambda \phi）。
   这点反而不是障碍——实测 KaTeX 能直接渲染 Unicode 数学字符，
   所以真正的病灶只有定界符缺失。

**为什么单测没抓到**：我测的是「KaTeX 组件能不能渲染 `$x^2$`」，
而不是「后端吐的东西前端认不认」。前者全绿，后者根本没人测——
这是个**契约层**的洞，两边各自正确，拼起来是坏的。

修法分两处，因为两条链路坏在同一个地方：

- **降级模式**：`_compose_degraded_answer` 里给公式证据补 `$$…$$`
  （优先 `latex` 字段，没有才回退 `text`；正文证据绝不能误加，否则正文里的 `$` 会被吃掉）。
- **真实 LLM 模式**：`SYSTEM_ANSWER` 第 4 条原本只说「必须给出 LaTeX 原文」，
  没规定格式——模型自然不会凭空加定界符。补上「独立公式用 `$$…$$`、行内用 `$…$`，
  不写定界符用户看不懂」。
- **证据面板**：`EvidenceCard` 里公式此前是 `<code>` 原样文本，与答案正文的渲染形态不一致，
  同一个公式在两处长得不一样，用户会以为功能只做了一半。改用 `Formula` 组件，
  并在 `latex` 与 `text` 不同时附一行原文对照。

顺带把 `PROMPT_VERSION` 升到 v1.3 并登记演进档案（改了提示词却不升版本，
就是自己制造「文档写 v1.2、代码已是 v1.3」的现场事故）。

回归防护加了三层：
- 单测 `TestDegradedFormulaDelimiters`（5 例）：公式要包、latex 优先、正文不误包、空公式不产空壳；
- 冒烟脚本新增「公式证据带 `$$` 定界符」断言（**37/37**）；
- 用后端真实答案串跑了一遍 `splitBlocks` + `INLINE_RE` + KaTeX，确认真的切出公式段并渲染成功。

**教训**：「组件支持 X」不等于「页面上 X 生效」。
凡是跨前后端契约的功能，验收必须拿真实数据端到端跑一遍，
不能只测自己那一半。

（另注：验证脚本第一次结果无效——bash 双引号里的 `$$` 会被展开成 PID，
正则被篡改了。写进 `.cjs` 文件再跑才拿到真实结论。）

---

## 6.13 借鉴 DeepTutor 后的工程补强（第 29 轮 · 2026-12-10）

这一轮不是改 Prompt，而是补「让评测结果可信」的基础设施。DeepTutor 值得借鉴的是索引身份、
指标口径和报告对比；GraphRAG / Agent Loop / Skills-MCP 对本项目过重，明确不照搬。

1. **Embedding 身份绑定**：旧实现只校验维度，hash(1024) ↔ bge_m3(1024) 或不同 1024 维模型切换会
   静默查错集合。现在 `Embedder.identity()` 生成 `provider:model:dim`，容器装配时传给向量库；
   Qdrant 用固定 UUID 元数据点存身份，身份/维度不一致时重建。旧索引没有元数据时只补写，不误删数据。
   元数据点不进入检索结果、不计入文档数，查询多取 1 条防止挤掉真实召回。

2. **检索指标补齐**：DeepTutor `kb eval` 用 Precision@k / MRR@k / Hit@k 描述检索质量，
   Literag 原来只有 Recall@k 与 nDCG@k，无法区分「找到了」和「排得靠前」。三项指标已接入
   `evaluate.py` 总体表、逐题字段与控制台输出；期望值在单测中手工核算，不引用被测常量。

3. **eval-diff**：评测的价值在于版本间可比，但当前验收机缺 `qdrant-client` / `pymupdf`，
   端到端跑分跑不起来。新增 `scripts/eval_diff.py` 只解析两份 `evaluate.py` 产出的 Markdown 报告，
   支持 `@k` 归一化、Naive/改进版拆分、逐题变化、题集增删、阈值过滤和 CI 退步退出码。
   这样即使没有模型和向量库，也能对比已有报告，不伪造新分数。

同期还把 GitHub 标杆项目的两个轻量思路落地到检索链路：CrossEncoder 候选拼入论文标题/章节/父块首句；
复杂题按方法/实验/公式/贡献/局限生成最多 2 个查询视角，独立召回后按名次 RRF 融合。
Passthrough reranker 按位置算分，简单问题不触发多查询，降级链路不受影响。

**验证**：一键验收 4/4 通过；完整 pytest 338 passed / 1 skipped；`tsc --noEmit` exit 0；
`eval_diff.py` 用现有报告自比 0 退步。端到端 `evaluate.py` 仍受依赖限制，未重跑、未补造数字。

---

## 6.14 借鉴 RAG_Techniques 后的检索补强（第 30 轮 · 2026-12-11）

**Prompt**
> 学习 `NirDiamant/RAG_Techniques` 的检索技巧后，只挑低成本、纯规则、可在降级模式运行的四项：
> 索引侧章节上下文、相关性+多样性排序、低置信自适应补召回、反馈闭环进入检索。
> 验证通过后按语义提交，不照搬 LLM Adaptive Retrieval / Contextual Compression / GraphRAG 等重方案。

**产出决策**

1. **索引侧章节上下文**：借鉴 Contextual Chunk Headers。子块 `text` 前置《论文标题》+ 章节路径，
   BM25 与 Embedding 在召回阶段就拿到结构信息；父块不受影响，避免证据展示重复。
   新增 `python -m app.cli reindex` 用已入库 elements 重建分块/向量/BM25，不重解析 PDF、不重复调 VLM。
2. **相关性 + 多样性排序**：借鉴 Dartboard Retrieval。RRF 融合后用轻量 MMR（λ=0.72）逐轮挑选，
   冗余项用 BM25 词面 Jaccard 度量。已有 `_diversify_by_paper` 仍保留，两者分别解决「单篇霸榜」和「近似块霸榜」。
3. **低置信自适应补召回**：借鉴 Adaptive / Reliable RAG 的触发思想，但不用 LLM 做 QueryClassifier。
   门控后证据少于 2 条或最高精排分低于 0.20 时，按 2× 深度重召回并复用同一套融合/去冗余/精排；
   只在证据数或最高分确有增益时采用，原因与增益写入 StageInfo / trace。
4. **反馈闭环进入检索**：借鉴 Retrieval with Feedback Loop，但做成弱信号：只看近 30 天差评，
   至少 2 条相似问题共同支持同一个词才启用，词只追加到 BM25 查询、不改 dense query，
   查询已有词不再追加。单条反馈不会永久污染检索；复用词、相似反馈数写入 trace。

**验证**：完整 pytest 352 passed / 1 skipped；新增 12 项契约测试覆盖 MMR、低置信触发、反馈过期/支持数门槛；
分块测试覆盖索引头；`git diff --check` 通过；一键验收见提交说明。

---

## 6.15 锚点扩展、动态选图与 Agentic 证据门禁（第 31 轮 · 2026-12-11）

**Prompt**
> 继续改项目代码：扩展 Sec./App. 引用锚点；按问题动态选图；LLM 审证据不足时改写查询二次检索。
> 验证后本地提交。答案生成 Prompt 仍是 v1.3，新增的证据审查 Prompt 独立版本 `agentic-v1`。

**产出决策**

1. **扩展引用锚点**：分块端 `REF_ANCHOR_RE` 与检索端 `_ANCHOR_Q_RE` 同步支持
   `Sec.4.2 / §5.1 / 第 3 章 / Appendix A / 附录 B`，归一化为 `sec4.2` / `appa`；
   `_boost_anchor` 用 `ref_anchors` 或 `section_path` 编号命中，避免把附录 A 误匹配成章节里的字母 a。
2. **动态选图**：回答阶段用问题 token 与图注/章节/图号的重合度打分，图号命中额外 +1；
   按分数排序取前 N 张（默认 5），无正向命中时退回原文顺序，保证行为可复现。
   VLM 不可用时直接跳过，stage 中记录选中图与分数。
3. **Agentic 证据门禁**：新增 `pipelines/agentic.py`，LLM 按 JSON 输出
   `sufficient / reason / rewrite`；不足时改写查询二次检索，按 `chunk_id` 去重合并新旧证据，
   并把二次检索的 stages 合并进 trace。stub、关闭开关、解析失败或调用异常一律沿用原证据。

**验证**：完整 pytest 368 passed / 1 skipped；新增 18 项测试覆盖章节/附录锚点、选图打分、
Agentic 解析与 stub/真实调用分支；`git diff --check` 通过；一键验收见提交说明。

---

## 6.16 交赛就绪自检与两处「本地有、仓库没有」的坑（第 32 轮 · 2026-12-11）

**Prompt**
> 要能上交竞赛；并确认 Qdrant 是否能用。

**产出决策**

1. 新增 `backend/scripts/check_submission.py`：只读核查 8 类 16 项（工作区干净 / 公开 remote /
   版本 tag / 7 个交付文件 / 本地 1080p 视频与公开视频链接 / `.env` 与 `data/` 误入库 /
   残留长 `sk-` 密钥 / Qdrant 是否真实生效 / 一键验收入口），`--write` 刷新
   `docs/SUBMISSION_READINESS.md`。`remote` 与 `video_link` 是平台侧操作，脚本只报 BLOCKED，不伪造通过。
2. **坑：必交 PDF 被 `.gitignore` 静默吞掉**。`*.pdf` 原意是挡住第三方论文原文（版权），
   却连带忽略了 `docs/技术文档.pdf` 与 `docs/作品介绍文档.pdf`：文件在磁盘上、大小正常，
   但从未入库，评委克隆后根本拿不到。修法是加 `!docs/...` 例外并把文件本体提交。
3. 同步修掉检查脚本的盲区：交付文件此前只判断「磁盘存在 + 非零字节」，未跟踪也 PASS；
   现补 `git ls-files --error-unmatch`。`--write` 的产物自身也从 dirty 计数里排除，
   否则每次刷新报告都会把自己标记为未提交。
4. **Qdrant 实测**：`check_qdrant.py` 报 `local / literag_chunks / dim=1024 / points=33 / green`；
   用项目自身 embedder 发真实查询，`build_container` 装配出的 `vector.name == "qdrant"`，
   top-5 正常返回，确认没有静默降级到内存库。本机无 GPU / API Key / `FlagEmbedding` /
   `sentence-transformers`，embedding 走 `hash::1024` 降级，语义质量有限但链路完整。
5. **退出噪声**：qdrant-client 在解释器拆毁阶段析构，会向 stderr 抛
   `Exception ignored ... import of typing halted`。给 `VectorStore` 加默认空实现 `close()`，
   `QdrantStore.close()` 显式释放文件锁，`Container.close()` 一并调用；实测告警消失。

**验证**：完整 pytest **369 passed / 1 skipped**（§6.15 当时为 368，本轮 +1 关闭连接测试）；
一键验收 4/4 PASS；`check_submission.py` 结果 PASS 15 / WARN 0 / BLOCKED 2
（仅剩作者侧的公开仓库与公开视频链接）；工作区干净。

---

## 6.17 借鉴 awesome-llm-apps：证据分级拒答、引用校验与两类可信度工具（第 33 轮 · 2026-12-12）

**Prompt**
> 用 https://github.com/Shubhamsaboo/awesome-llm-apps.git 优化改进。
> 明确选四项：证据分级与拒答、引用逐字校验、数字收据校验、失败诊断门诊；验证后本地提交。

**为什么只选这四项**：仓库里的 Knowledge Graph RAG、Web fallback、多智能体面板要么与
「学术文献离线研读」场景不匹配，要么引入新外部依赖。选中的四项分别补在**回答前**
（证据该不该留）、**回答后**（引用是否真有出处）、**材料一致性**（数字是否过期）、
**故障闭环**（差评如何归因）四个位置，都不改答案 Prompt v1.3。

**产出决策**

1. **证据分级 + 拒答**（`pipelines/evidence_grading.py`，Prompt `grading-v1`）：
   逐条把 [E*] 分成 relevant / ambiguous / irrelevant，只剔除 irrelevant，
   存疑与未分级证据一律保留；分级后无证据则确定性拒答，**不调用生成模型**。
   stub LLM、解析失败、调用异常全部按「保留原证据」处理。
2. **引用逐字校验**（`pipelines/citation_check.py`）：
   `Citation.snippet` 归一化空白后必须命中对应证据原文，否则丢弃并在 stages 与
   响应字段 `citation_check` 中留痕；非流式与 SSE done 事件都接入。
   当前 snippet 由证据原文截取，正常必过——这是护栏而非日常报错来源。
3. **数字收据**（`backend/scripts/check_numbers.py` + `docs/NUMBER_RECEIPTS.json`）：
   claim 用正则从文档取当前值，receipt 支持 `cmd`（重跑命令验退出码与输出片段）、
   `file`（引用原文必须仍在文件中，文件变化即过期）、`calc`（受限 AST，禁任意代码）。
   这条线直接来自上一轮踩的坑：报告写 301 项单测、实际 392 项，37 项断言脚本根本不存在。
4. **失败诊断门诊**（`pipelines/failure_clinic.py` + `cli diagnose`）：
   P01–P12 模式库按用户错误类型优先、关键词兜底归因，修复建议对准 Literag 现有模块；
   输出 `data/failure_diagnosis.json`，不写入工作区交付文件以免泄露反馈原文。
   `--llm` 精修失败/输出非法一律回退规则结论，不伪造 AI 判断。

**验证**：完整 pytest **392 passed / 1 skipped**（§6.16 当时 369，本轮 +23）；
`check_numbers.py --no-run` 全清单无 BLOCKED；`cli diagnose` 在真实库上跑通并产出 JSON；
答案 Prompt 版本仍是 v1.3，新增 Prompt 仅 `grading-v1` 与 `clinic-v1` 的本地规则说明。

---

## 6.18 借鉴 RAGatouille：轻量 MaxSim、难负例与索引自描述（第 34 轮 · 2026-12-12）

**Prompt**
> 用 https://github.com/AnswerDotAI/RAGatouille.git 借鉴。用户全选三项：轻量 MaxSim
> 近似重排、难负例挖掘、索引配置自描述；验证后本地提交。

**为什么不全搬**：RAGatouille 的本体是 ColBERT 逐 token 上下文向量 + 压缩索引，
官方明确不支持 Windows（仅 WSL2），还要拉 ColBERT 模型和索引依赖。交赛机是 Windows，
而且现有 Qdrant + BM25 链路已够用。这里借的是**机制形状与工程习惯**，不是权重和索引。

**产出决策**

1. **轻量 MaxSim 近似重排**（`pipelines/maxsim.py`，`maxsim-lex-v1`）：
   查询词去重后，对每个词取其与文档词的最大相似度再求均值；词面精确命中记 1，
   ASCII 长词用字符 3-gram 交集/较小集合数近似。分数在精排后与归一化 `rerank_score`
   按权重 0.15 融合，**只改最终排序**：`rerank_score` 原值不变，置信门控口径不受影响。
   实测相关文档 0.85、无关文档 0.00；纯规则、无模型、权重 0 可关。文档和代码都明确
   标注"近似，不是 ColBERT"，避免评委误认为接了真实后期交互模型。
2. **难负例挖掘**（`scripts/mine_hard_negatives.py`）：
   借鉴 `RAGTrainer.prepare_training_data()` 的 hard negative 思路，对 20 题评测集和
   近期差评各跑一次检索，按期望定位器（论文 / 元素类型 / 页码 / 关键词）判定正例，
   取排在正例之前却不合格的块；找不到正例则取头部候选并标注 `no_positive_found`。
   输出 `data/hard_negatives.jsonl`（gitignore），每行附 P01–P12 归因与最小修复建议。
3. **索引配置自描述**（`pipelines/index_manifest.py` + `vector_repo`）：
   在 embedding identity 的同一个 Qdrant 元数据点上加版本化检索配置快照，
   `cli info` 与 `check_qdrant.py` 输出 `ok / drift / missing / version_mismatch`。
   配置漂移只告警**不删数据**；embedding 身份变化才重建集合。实测把
   `MAXSIM_BLEND_WEIGHT` 改成 0.5 后能精确报出漂移字段。

**验证**：完整 pytest **406 passed / 1 skipped**（§6.17 当时 392，本轮 +14）；
`cli info` 显示 `index_config ok`，`check_qdrant.py` 显示 `green / index_config ok`；
真实 `mine_hard_negatives.py --top-k 10` 考察 21 题、挖出 61 条难负例（P09 34 / P12 17 / P07 10）。
答案 Prompt 仍是 v1.3，新增的 `maxsim-lex-v1` 是纯规则打分不是 Prompt。

---

## 6.19 借鉴 rag-cookbooks：HyDE、忠实度自检、句子压缩与答案层反思（第 35 轮 · 2026-12-12）

**来源**：`athina-ai/rag-cookbooks`（15 个 Advanced / Agentic RAG notebook 的教学合集）。
先逐项比对，确认 Naive / Hybrid / RAG Fusion / Parent Document / Rewrite-Retrieve-Read /
Corrective / Adaptive / Contextual Compression 中前几项已在 §6.14–6.18 覆盖，
避免重复借鉴。只取本项目尚未实现的四个机制形状，不搬 LangChain / LangGraph 与
Athina 云端评测（付费且需外网，与"可离线复现"的赛事约束冲突）。

**用户决策**：四项全选；收尾方式为验证后本地提交。

**落地**：
1. **HyDE 假设文档检索**（`pipelines/hyde.py` + `retrieval.py`）：
   LLM 用 `hyde-v1` 写一段英文假设论文片段，以其 embedding 追加一路稠密召回，
   按 RRF 名次并入 dense；stub / 空输出 / LLM 或 embed 异常全部跳过该路。
   轨迹新增 `hyde_enabled` / `hyde_document`，stage `hyde_recall` 记录假设片段前 60 字。
2. **生成后忠实度自检**（`pipelines/faithfulness.py`）：
   `faithfulness-v1` 独立判断 grounded / relevant，答案与证据一起送审，
   结果写 `ChatResponse.faithfulness` 与 stage，**不改写答案**。
   与 §6.17 的 `grading-v1` 分工：后者管"喂给模型的证据"，本模块管"模型吐出的答案"。
3. **上下文句子级压缩**（`pipelines/context_compression.py`）：
   `context-lex-v1` 纯规则：首行 `[E*]` 原样保留，正文按中英文句末标点切句，
   按 query 词面重合 + 图/表/公式锚点打分取前 N 句、按原序拼回。
   表格 / LaTeX / VLM 解读块跳过（避免切断结构）。只缩 prompt 文本，
   **不动 `Evidence.text`**，引用逐字校验口径不变。先于 `_fit_budget` 的 token 截断执行。
4. **答案层轻量反思**（`pipelines/reflexion.py`）：
   `reflexion-v1` 输出 `sufficient` + 结构化 `missing`（≤3 条）。
   非流式 `_generate_final` 判不充分时带缺失要点二次检索并重生成一次，**严格限 1 轮**；
   流式入口在 `done` 帧只判定不重生成，避免用户看到两段答案——这是刻意的产品取舍，
   因为一旦 token 已吐出，就无法"收回"换成第二版。

**失败与降级口径**（四项统一）：stub / 关闭 / 解析失败 / 调用异常一律返回"未判定"
或跳过，绝不让增强信号打断主链路。四项 Prompt 版本独立，答案 Prompt 仍为 **v1.3**。

**一个真 bug（写测试时发现）**：句子切分正则初版 `(?<=[。！？；.!?;])\s+` 要求标点后必须有空白，
中文"句甲。句乙"没有空格就完全不切，压缩形同虚设。
改为 `(?<=[。！？；])\s*|(?<=[.!?;])\s+|\n+`（中文标点后可零空白）后，
25 项新测试里"相关句保留"用例才真正通过。这类 bug 只看"压缩 stage 是否出现"发现不了，
必须断言"目标句确实留在结果里"。

**验证**：完整 pytest **431 passed / 1 skipped**（§6.18 当时 406，本轮 +25）。
新增测试 `tests/test_cookbooks_features.py` 覆盖四项机制 + stub / 失败回退 + 限轮 + 引用原文不变。

---

## 6.20 借鉴 OpenViking：免检索、分级检索、L0 摘要路由与数据新鲜度（第 36 轮 · 2026-12-12）

**来源**：`volcengine/OpenViking`（Agent 上下文数据库，AGPLv3，近万文件）。
它主体是 `viking://` 虚拟文件系统、session 记忆与 VikingBot——与 Literag 的离线学术研读
场景不匹配，且 AGPLv3 与主项目许可证冲突。逐项比对后只取四个机制形状，
用 Literag 现有纯函数/规则风格重写，**不搬代码、不引新依赖、不碰服务架构**。
用户四项全选，收尾方式为验证后本地提交。

**落地**：
1. **免检索意图判断**（`pipelines/no_retrieve.py`，`no-retrieve-v1`）：
   IntentAnalyzer 的「0 个查询」分支——问候/致谢/元问题直接确定性回复，
   跳过 embedding+BM25+精排。保守策略：含任意学术信号（数字/图表/领域词/问号）或
   `history_len>0` 一律照常检索。`_prepare` 早返回 `direct_answer`，answer/stream 两条路径都接。
   **与 §6.17 的拒答严格区分**：拒答是"查了没证据"，免检索是"本就不需要查"。
2. **QUICK / THINKING 分级检索**（`retrieval.py`）：simple → QUICK 跳过 CrossEncoder，
   沿用 RRF 融合序（把 fused_score 写进 rerank_score 保持门控口径）；complex/cross_paper
   → THINKING 按 `RETRIEVAL_QUICK_DEPTH_FACTOR=2` 加深召回再精排。轨迹增 `retrieval_mode`。
3. **L0 摘要前置路由**（`pipelines/l0_routing.py`，`l0-abstract-v1`）：
   "先读摘要再读正文"——cross_paper 且候选 >max_keep 篇时，用论文 abstract 词面得分
   筛出该深挖的几篇（标题权重 0.6 / 摘要 0.4），缩小下游召回的 paper_ids。
   显式 paper_ids、全 0 分、异常一律回退全量；至少保留 min_keep 篇。
4. **数据新鲜度追踪**（`pipelines/freshness.py` + `cli freshness`）：
   借鉴 `pending_child_changes`——对比论文 content_hash / 记录分块数与当前索引状态，
   标 fresh/stale/pending/missing_hash。与 §6.18 的 `index_config` 互补：
   一个管**配置漂移**，一个管**数据陈旧**。只读告警，报告落 `data/freshness.json`（gitignore）。
   实测检出 1 篇论文 `missing_hash`（真实数据信号，非造数）。

**两个真 bug（写测试时发现）**：
- L0 路由初版在中文问句对英文摘要上**全 0 分**形同虚设——把路由调用从原问题挪到
  `expand_query` 扩展后的英文术语之后才修好；另一次是"至少保留 min_keep 篇"没兑现
  （正例不足 2 篇时只留 1 篇），改为按全量分数排序后补齐。
- Freshness 初版把 `vector_points=0`（调用方未提供分论文向量计数）误判为"向量落后 → pending"，
  导致本该 fresh 的论文全变 pending；改为只有 `vector_points>0` 且小于记录分块数才算落后。
  这类 bug 只看"功能有没有跑"发现不了，必须断言具体状态与边界。

**验证**：完整 pytest **457 passed / 1 skipped**（§6.19 当时 431，本轮 +26）；
`cli freshness` 实测 3 篇论文（fresh 2 / pending 1）；一键验收、数字收据、Qdrant 均复检通过。

---

## 6.21 借鉴 awesome-ai-apps：逐句核查、结构化答案、故障模式扩展与护栏评分集（第 37 轮 · 2026-12-12）

**来源**：`Arindam200/awesome-ai-apps`（AI 应用样板集合，含大量 RAG / Agent 小应用）。
它是"一堆可跑的示例"，不是库——没有可直接 `pip install` 的能力。逐项对照后只取四个
**机制形状**，全部用 Literag 的纯规则 + 版本化常量风格重写，零新依赖、零新服务、
零模型调用（stub 环境下同样跑通）。用户四项全选，收尾方式为提交并推送。

**落地**：
1. **Claim 逐句证据核查**（`pipelines/claim_check.py`，`claim-lex-v1`）：
   把答案按中英文句末标点切句，丢弃过短（<8 字符）与纯套话句（`_FILLER_RE`），
   每句对证据块算词面覆盖，取最高分定档（`SUPPORT_THRESHOLD=0.42` /
   `PARTIAL_THRESHOLD=0.18`）。两个额外约束：句内含 `[E3]` 锚点时该块优先参与比较，
   锚点与最佳匹配块不符记 `citation_mismatch` 并把 supported 降为 partial；
   含数字的句子要求该数字确实出现在证据里（`_number_key` 去千分位、全角百分号归一），
   否则同样降档。状态四档 `supported / partial / unsupported / unverifiable`，
   `ok` 语义为"存在 unsupported → False；全部 unverifiable → None；否则 supported==total"。
   **与 §6.19 的 `faithfulness-v1` 分工**：那个判整体 grounded/relevant，这个指出**具体哪句没出处**。
2. **结构化答案与确定性拒答**（`pipelines/typed_answer.py`，`typed-answer-v1`，`extractor="regex"`）：
   先按 `_INTENT_PATTERNS` 判 metric / dataset / method / conclusion / general 五型，
   再只抽取该型声明的字段（`QTYPE_FIELDS`：metric → dataset + metric + value，其余同理）。
   抽取顺序是**答案文本优先、证据块按序兜底**，抽不到进 `missing`，**绝不猜数值**。
   拒答规则：metric 型缺 `value` → `refused=True`；dataset/method/conclusion 型全空 → `refused=True`；
   general 型永不拒答。**与检索层拒答严格区分**——那是"没证据"，这是"有证据但字段抽不出来"。
3. **Bad Case 故障模式 P01–P16**（`pipelines/failure_clinic.py`）：
   新增 P13 有证据却敷衍作答 / P14 数值漂移与单位错配 / P15 引用错配 /
   P16 证据预算裁空导致拒答。四条新关键词**追加在 `_KEYWORD_RULES` 末尾**且刻意避开前十类的词面，
   避免旧案例被抢走归类。前 12 类语义、顺序与 `ERROR_TYPE_TO_PATTERN` 映射一律不动，
   `CLINIC_VERSION` 仍为 `"clinic-v1"`（增量不改口径，存量测试断言不失效）。
4. **护栏离线评分集**（`tests/guardrail_cases.json` + `scripts/eval_guardrails.py`）：
   19 条声明式用例（`id / guard / note / input / expect`），覆盖 retrieval（9）、
   typed（5）、claims（5）三类护栏；点路径取值用 `_dig`（如 `fields.value`）。
   退出码三态：全过 0、有用例失败 1、用例文件缺失或非法 2——把"跑不通"与"没过"分开。
   `--json` 输出可直接接 CI。

**一个真坑（写用例时暴露）**：`claims` 用例最初把"无证据"也期望成 `ok: false`，
实际语义是"无从核查 → 不判幻觉"，应为 `ok: null`。这说明**期望值必须自己按语义推一遍**，
不能照抄被测实现——否则护栏测的是实现而不是契约。

**顺带修掉一个仓库卫生问题（`check_submission.py` 报出来的）**：种子索引原先放
`data/index.jsonl`，靠 `.gitignore` 里 `data/*` + `!data/index.jsonl` 精确放行。
提交就绪检查把「`data/` 下有文件被跟踪」一律判 BLOCKED——规则本身是对的（`data/` 是
运行时生成物目录），错的是位置：`index_jsonl.py export` 的默认输出也是
`data/index.jsonl`，一次 `export` 就会把要分发的种子悄悄改掉。改为
**`seeds/index.jsonl`（随仓库分发）+ `data/`（生成物，整体忽略）**，`export` 默认仍写
`data/`，刷新种子时再手动覆盖过去。同轮同步 README / RUNBOOK 共 10 处路径。

**验证**：完整 pytest **486 passed / 1 skipped**（§6.20 当时 457，本轮 +29）；
`eval_guardrails.py` 实测 **19/19（100.0%）**；一键验收 4/4 PASS；
`check_numbers.py` 与 Qdrant 复检通过。

---

## 6.22 借鉴 paper-qa：RCS、来源标记、命名预设与评测集划分（第 38 轮 · 2026-12-13）

**借鉴来源**：`Future-House/paper-qa`（PaperQA2）。它的主链路是 Search → **Gather Evidence** → Generate，
其中 Gather Evidence 这一段是本项目原先没有的：取 top-k chunk 后逐个生成「结合当前问题的约 100 词摘要」
并打分，再用 LLM 重打分筛掉低相关项，最后只用少数摘要生成答案（RCS = Ranking & Contextual Summarization）。
本轮落地四件事，**刻意不照搬** LiteLLM、agentic ToolSelector、NumpyVectorStore、pickle Docs 与 Docling reader：
那些是它的工程选型，搬过来只会增加依赖，不会让回答变准。

1. **RCS 语境化摘要 + 相关度 cutoff**（`pipelines/contextual_summary.py`，`rcs-lex-v1`，纯规则零模型）：
   逐块挑关键句并打 1–10 分，按 `EVIDENCE_RELEVANCE_CUTOFF` 筛，再按 `ANSWER_MAX_SOURCES` 限最终来源数。
   把 paper-qa 的两个旋钮原样拆开——检索层的 `RERANK_TOP_K` 是**候选数**，`ANSWER_MAX_SOURCES` 是
   **进答案的来源数**，中间靠 cutoff 筛（对应它的 `evidence_k` ≠ `answer_max_sources`）。
   **最关键的一处不适配**：paper-qa 的摘要是 LLM 改写出来的，而本项目的 `citation_check` 要求引用 snippet
   逐字命中证据原文——摘要一旦改过措辞，所有引用会一起判失效。所以这里的关键句**必须是原文句子的子集**
   （抽取式），只用于筛选、排序与审计，绝不替换进 prompt 的证据原文。
   打分写成可手算的线性式 `score = 1 + 9 × clamp(0.75 × 词面覆盖率 + 图号命中奖励, 0, 1)`，
   覆盖率为 0 时正好 1.0 分＝默认 cutoff，即「默认一条都不裁」，与 paper-qa 默认值同口径。
   全被裁掉时**守底留最高分 1 条**并记 `floor_applied`——RCS 自己不该造出 §6.17 里 P16 那种「预算裁空 → 拒答」。
2. **证据来源标记（看图 / 图注）**（`pipelines/source_tagging.py`，`source-tag-v1`）：
   借 paper-qa 多模态摘要里的 `used_images` 标志。本项目的问题更具体：`Citation` 自带 `image_url`，
   界面上一显示缩略图，读者就会默认「结论来自那张图」；但 VLM 没真读图时（未配置 / 读图失败 / 降级），
   结论其实只来自图注文字。所以每条证据与引用都标 `source_kind`
   （`text` / `figure_image` / `figure_caption` / `table` / `formula`）与布尔 `used_images`，
   插图**只有 `vlm_note` 非空**才算 `figure_image`。必须在 `_enrich_figures` 之后算，早于读图会把所有插图
   一律降级成图注。
3. **命名配置预设 `high_quality` / `fast` / `debug`**（`core/profiles.py`，`profile-v1`）：
   借 paper-qa 的 `-s`。三条硬约束写进模块头——① 三档必须覆盖**同一组键**，否则 `.env` 的 `PROFILE`
   与 CLI 的 `-s` 叠加时上一个预设设过的值会残留在下一个预设里（串味），这种 bug 运行时极难发现；
   ② `high_quality` **恒等于今天的默认值**，它是「什么都不改」的参照系，不是「调得更猛」的愿望清单；
   ③ 预设只动参数不动代码路径，关掉某项就在轨迹里如实写「已关闭」，不做「关了但假装跑了」。
   应用点放在 `get_settings()` 而不是只在 CLI：`.env` 写 `PROFILE=fast` 时，网页端与 CLI 拿到同一套参数。
   `profile_report()` 还会核对「名字」与「实际参数」是否一致——直接 `Settings(PROFILE="fast")` 而不走
   `apply_profile` 时，名字写着 fast、参数全是默认值，这种情况会被标成 `mismatched`，不让响应替一个没生效的预设背书。
4. **评测集 dev / held_out 划分**（`tests/eval_splits.json` + `scripts/check_splits.py`）：
   借 LitQA2 的 train / eval / test。20 题按类别分层拆 12 / 8：四类各自按题号取前 3 进 dev、后 2 进 held_out。
   分层是为了避免「held_out 恰好没有公式题」，按题号而不打乱是为了让任何人都能照规则复现这份划分。
   `check_splits.py` 专挡三种手写 JSON 常犯的错——漏归题、一题进两个划分、某类在某个划分里缺席，
   这三种错**在跑评测时都不会报错**，只会让分数悄悄算错。`evaluate.py --split` 分列跑，
   报告里新增 `## 0.` 小节写明本轮跑的是哪个划分（编号用 0，不动 `eval_diff` 依赖的 `## 1.` / `## 3.`）。

**三个真坑（都是「看着对、跑起来不对」）**：

- **`\b` 在中文里不成立**：图号锚点原本用 `图\s*3\b` 收尾，但 CJK 字符也算 `\w`，「图3的架构」里
  `3` 后面直接跟汉字，没有词边界 → 中文问法永远命中不了图号。改用 `(?!\d)` 收尾，既修好中文，
  又挡住「查图3 却命中图30」。
- **降级回答按位置重编号**：`_compose_degraded_answer` 原先用 `enumerate` 打印 `[E1]…[En]`。
  分级 / RCS / 预算裁剪后编号会有空洞（E1、E3、E5），按位置重数会打出对不上的编号，
  而 `parse_citations` 又会把对不上的引用**静默丢掉**——引用看起来「消失」了，实际是编号错位。
  改为用证据自带的 `citation_ref`。
- **测试用例自己写错了两次**：`split_sentences` 的第三句只有 9 个字符（低于 `MIN_SENTENCE_CHARS=12`）
  被当碎片丢掉；`_three_blocks()` 的正文太短，抽不出关键句导致 `key_sentences` 为空。
  两处都是**用例的期望值错了，不是实现错了**——先按规则手算一遍再断言，比照抄实现跑出来的结果可靠。

**顺带修正的口径**：`select_summaries` 的 `reordered` 原本按裁剪后的 `kept` 算，
`max_sources=1` 时单元素列表永远「有序」，会把「最优证据其实原本排在最后」这件事藏掉；改为按裁剪前算。

**验证**：完整 pytest **554 passed / 1 skipped**（§6.21 当时 486，本轮 +68，新增 4 个测试文件 68 个用例）；
`check_splits.py` PASS（20/20 覆盖、无重复、四类在两个划分里都有）；
`evaluate.py --split dev` 实跑 12 题通过（本机降级环境 Recall@6 = 0.917，与全量 20 题的 1.000 不可直接比较，
已在该报告里写明不并入指标表）；`cli profiles` / `cli -s fast info` / `cli -s debug` 实测生效。

---

## 6.23 借鉴 ragvia：配置指纹、证据胶囊、切块预览与检索门禁（第 39 轮 · 2026-12-13）

**借鉴来源**：`skygazer42/ragvia`，一个企业级 RAG 知识库平台（多租户、RBAC、文档级 ACL、SCIM/SAML、
Milvus 原生 BM25、30 种解析后端、86 种切块策略、13 类重排器，公开 800 题复测）。**整体借鉴不现实**，
它的重心是多租户隔离与接入治理，与单机研读助手的场景不重叠。本轮只借 4 个「机制」，
明确**不借**：多租户 / RBAC / SCIM / SAML（本项目无租户概念）、Milvus 原生 BM25（自研 BM25 已评测过）、
SPLADE / ColBERT / LTR（要额外模型，降级环境跑不起来）、Dify 兼容层（是它的生态包袱）、Helm / K8s。

1. **检索配置指纹**（`core/fingerprint.py`，`literag.retrieval_config.v1`）：把 **4 组 43 项**
   「会改变检索/生成结果」的参数规范化后算稳定 hash，连同 `effective_config` 写进响应、检索轨迹、
   评测报告与证据胶囊。它解决的歧义很具体：预设只记**名字**，改了 `.env` 里的 `RERANK_TOP_K`
   而预设名不变时，报告里照样写着 `profile=high_quality`——「两份报告能不能比」谁也说不清，
   现在由 `eval_diff` 机器判定。四条口径：① **白名单制**，只纳入会改变结果的参数，黑名单会让将来新增的
   `LOG_LEVEL` 之类无关项自动进指纹、造成无谓漂移；② `CACHE_ENABLED` **不进指纹**（缓存只决定要不要重算，
   命中与否不改变质量口径），`RERANK_DEVICE` 也不进（只决定跑在哪块硬件）；③ 预设名可查但**不进 hash**
   （行为由参数决定，不由名字决定）；④ 浮点统一 `round(…, 6)`，否则 `0.72` 与 `0.7200000000000001`
   会算出两个指纹。另配每组的**分组件 hash**：整体变了能立刻看出是哪一组变的。
2. **证据胶囊与离线校验**（`pipelines/evidence_capsule.py`，`literag.evidence_capsule.v1`）：
   把一次回答的证据固化成 JSON。`citation_hash` 只钉**证据身份**（论文 / 页码 / 元素类型 / 图号 / 表号 / 片段），
   `capsule_hash` 由「问题 + 配置指纹 + 全部 citation hash（**顺序敏感**）」派生，并直接取前 16 位做
   `capsule_id`——于是**同问 + 同配置 + 同证据 = 同 id**，重复跑能判断「这是不是同一次」，不靠随机 uuid 猜。
   校验时**全部重算**，不信文件里的 hash：实测把第 1 条 snippet 的 `high-resolution` 改成 `high resolution`
   （只差一个连字符），`capsule-verify` 报 FAIL 并指出 `[E1].citation_hash` 与 `capsule.capsule_hash`
   两处不匹配，退出码 1。两处刻意的排除：`citation_hash` **不含** score / source_kind / used_images
   （分数随参数漂移、来源标记是派生值，纳进来胶囊会天天变），`capsule_hash` **不含** generated_at 与 answer
   （时间戳每次都变、答案受 temperature 影响，纳进来胶囊就不可复现；两者仍作为审计字段保存）。
3. **切块预览与 A/B 对比**（`pipelines/chunk_preview.py` + `chunking.ChunkParams`）：
   分块参数原先写死，调 `MAX_CHILD_CHARS` 之前没人知道会切成 33 块还是 90 块、会不会切漏、overlap 浪费多少。
   现在 `cli preview` 跑**真实分块器**（不是另写一套近似实现，否则预览说好的参数入库后不一样）给出
   `coverage_ratio` / `overlap_waste_ratio` / `gap_count` / `largest_gap` 与字符分位数，`--compare` 对同一篇论文
   比两组参数并报 Δ块数 / Δ均长 / Δp90 与块内容 Jaccard（用**多重集**不用集合：重复块是真实缺陷，
   集合会把「A 有 3 个同文块」压成 1 个）。
4. **检索质量门禁**（`scripts/retrieval_gate.py` + `tests/retrieval_thresholds.json` +
   `docs/RETRIEVAL_BASELINE.json`）：只跑检索、不生成、不调模型，用 Recall / Precision / Hit / MRR / nDCG
   + 弃答率对阈值判定，输出 PASS/FAIL 与退出码，已接进 `verify.py` 作为**第 5 阶段**（用 held_out + 基线对比）。
   三条口径：① 阈值**按 dev / held_out 分开设**，同一套阈值要么给 held_out 放水、要么误杀；② 阈值文件的
   键名写错要**直接报错**——门禁照报 PASS 却一条没检查，是最危险的失败方式；③ 上界指标在阈值文件里写作
   `max_xxx`，让「越小越好」在配置里自解释。基线对比默认容差 0.02，且**指纹不同时明说「不可直接采信」**。

**四个真坑（三个是「指标看着正常、其实量错了」）**：

- **单元粒度不能跟着 `--chunk-size` 变**：切块预览最初拿分块器同一套切句（会合并到 `max_chars`）当「原文单元」，
  于是同一篇论文在 A 侧算出 11 个单元、B 侧算出 12 个——**覆盖率的分母不同，Δ覆盖率毫无意义**；
  更糟的是单元比块长时永远判不出覆盖，覆盖率会直接塌成 0。改为以**原文整句**为单元（粒度固定），
  并给中文补一条「句号后紧跟 CJK 字符也算断句」，否则中文整段只算一个单元。
- **重叠浪费按整句统计恒报 0**：overlap 是 `last[-overlap:]`，末句超长时带过去的是**半句**，永远对不上整句；
  而直接比块全文又会把「章节索引头」算成重复（同章节每块都带那个头），把真浪费淹掉。
  改为量「相邻两块 A 的后缀与 B 的前缀最长共同长度」，先剥索引头再比。
  实测该篇论文 A 侧（620/93）重复 372 字 / 1752 字正文 = **21.2%**，B 侧（300/60）359 / 1740 = 20.6%。
- **`overlap` 成了死变量**：给 `ChunkParams` 加「overlap 不得超过半个块长」的钳制时，`build_chunks` 里
  算出一个 `overlap` 却没人用（下面那行还传着 `p.child_overlap`）。真正该做的是把钳制放进
  `__post_init__`——预览会把 params 原样打印，钳制若发生在下游，打印出来的就是一组「没真正生效」的数字。
- **基线对比方向写反**：下界指标（Recall 等）变差是 `before - now` 为正，上界指标（弃答率）变差是
  `now - before` 为正，写反的后果是「Recall 掉 10 个点仍报无回归」。顺带发现 `max_abstain_rate` 与
  实测字段 `abstain_rate` 名字不同，基线对比要按「去掉 `max_` 前缀」取值，否则这个指标一条都不检查。

**顺带修的两个口径**：① `_percentile` 原先用 `round(q × (n−1))` 取下标，4 个样本时 p50 会算成 30
（中位数偏到偏上位置），改为最近秩法 `ceil(q × n) − 1`，p50 回到 20，可手算复核；② 新写的护栏测试
当场抓出 `EVIDENCE_CAPSULE_ENABLED` / `EVIDENCE_CAPSULE_PERSIST` 命中检索词根却没登记——
这正是白名单制必须配护栏测试的理由。

**验证**：完整 pytest **650 passed / 3 skipped**（§6.22 当时 554，本轮 +96，新增 4 个测试文件
`test_fingerprint.py` / `test_evidence_capsule.py` / `test_chunk_preview.py` / `test_retrieval_gate.py`）；
`cli info` 打印指纹 `literag.retrieval_config.v1 186361f2fe07bb0d`（43 项）；
`cli preview --compare --chunk-size 300 --overlap 60` 实跑出 A/B 表；
`cli capsule` 重算 4 条 citation_hash 全 PASS、`capsule-verify` 对篡改文件 FAIL 且退出码 1；
门禁实测 dev Recall@6 **0.9167** / held_out **0.9375** / 全量 **0.9250**，hit@k 三档均 1.0000，
弃答率 0.0000，`verify.py` 五阶段 5/5 PASS。
`docs/EVAL_REPORT.md` **未重跑**（它是加指纹行之前生成的历史报告，`eval_diff` 会如实提示「缺少检索配置指纹、
Δ 仅作参考」，不补造分数）。

---

## 6.24 可观测性、异常路径、并发压测与万级语料基准（第 40 轮 · 2026-12-13）

用户点出的短板是「缺并发压测、真实大语料评测、可观测性」，四项全做：异常路径集成测试、
可观测性埋点、并发压测、万级真实大语料基准。

**1）可观测性底座（`literag.observability.v1`）**
- 与 devlog 分工：devlog 记 **Prompt / 输出全文**（比赛要求全链路留痕），观测记**机器可聚合事件**
  （召回条数、精排分阶梯、门控阈值、token、降级、告警）。两者互补，不重复。
- 三条硬约束：观测写失败**一律吞掉**不影响回答；密钥用 `logging._mask_value` 同款规则打码；
  告警只写事件**不改业务行为**（避免「打开监控导致结果变了」）。
- `ContextVar` 按请求绑定事件桶 / token 累加器。`BaseHTTPMiddleware` 会把下游放进新 task，
  但绑定发生在 `call_next` 之前且绑定的是**可变对象**，下游 append / 累加对同一对象生效，
  `finally` 能完整取回；响应头回 `X-Observability-Event-Count`，便于现场确认埋点是否生效。
- 聚合口径：端到端 p95 **只取 `request` 事件**，检索 p95 **只取 `retrieval` 事件**，不能把所有带
  `elapsed_ms` 的事件混算——那会把「阶段耗时」当「请求耗时」。
- `cli obs-report` 输出报告；实测空库时正常打印 0 事件报告，不报错。

**2）异常路径集成测试**（`tests/test_exception_paths.py`，6 passed / 1 skipped）
- 加密 / 损坏 PDF：上传 202 → 手动驱动入库 → 论文落 `failed`，消息里要有「去除密码」这类可操作提示；
  真解析器那条用 `pytest.importorskip("fitz")`，本环境没装 PyMuPDF 就跳过，不为了凑绿数字造假。
- LLM 超时 / 429 / 401：统一降级为**证据摘录**，响应如实标 `degraded=true` 且 `degraded_reason` 带异常类型，
  断言 `llm_generate_failed` 降级事件存在；不能返回 500，也不能假装模型生成。
- 向量库不可用：dense 路失败被观测到（`vector_ok=false`），BM25 路仍给出证据；
  降级事件 `reason=vector_recall_failed / fallback=bm25_only`。
- 全部用容器实例注入 stub，monkeypatch 自动还原，不碰线上 `data/`。

**3）并发压测**（`backend/scripts/stress_test.py`，非验收指标）
- 作业方式：直接并发调 `GenerationService.answer`，每个 worker 自己 bind request_id / 事件桶 /
  token 累加器，专门验证**高并发下请求间不串味**。
- 24 请求 / 并发 6 / chaos 0.25 实测：0 失败，35.24 rps，p50 363ms / p95 648ms；
  重试探针 24/24 成功（前两次 429、第三次成功，并发退避不串扰）；
  注入 6 条只观测到 3 条 degraded（另 3 条走免检索/拒答，根本没调模型），
  **越界降级 0 / 事件串扰 0 / token 串扰 0**。
- 判据刻意写成「没注入的请求不能被污染」的集合差，而不是「注入数 == 降级数」：
  后者会被免检索分支误报红。
- **请求级限流没有实现**，报告里如实写 `request_level_limiter: false`；
  上游 429 由适配器指数退避 + 生成侧降级处理。不拿「没崩」冒充「限流生效」。
- `tests/test_stress_test.py` 小样本跑通并锁住报告口径。

**4）万级真实语料基准（已完成）**
- 数据集：`kishormorol/researchscope-papers`，**CC BY 4.0**，`data/papers.jsonl` 约 34k 篇 / 121 MB。
  `fetch_large_corpus.py` 流式下载 + 字段归一 + sha256 清单，`--local-raw` 支持手动下载后离线规范化。
- **踩坑**：官方 `huggingface.co` resolve 直链在本机代理下 `ProxyError: 502 Bad Gateway`；
  换 `hf-mirror.com` 同路径（官方 CDN 镜像）后 206 Range 正常、完整流下载成功。
  脚本默认 URL 已改成镜像，官方源仍可用 `--url` 指定；清单里如实记录实际 `source_url`。
- 实抓 **12000 篇真实论文**（跳过 25 条无正文行），sha256
  `9c291db3…b2117b3`，清单 `data/large_corpus/papers.jsonl.manifest.json`。
- 真实基准（`data/corpus_benchmark_real_12000.json`，隔离临时 DATA_DIR，未碰线上 33 点）：
  **12000 篇 / 38689 块，入库 43.23s（277.6 docs/s / 894.9 chunks/s）；
  BM25 重建 26689 文档 / 1.51s；检索 p50 4023.0ms / p95 4284.6ms / max 4514.4ms
  （20/20 非空命中）；进程工作集 49.4 → 1727.3 MB（检索后 1943.4 MB）。**
- 口径：`hash embedding + 内存 Qdrant`，不是 BGE/Milvus 生产性能；只测延迟与可用性，
  **不是 Recall / 忠实度等质量指标**。合成语料那组数字（10000 篇 / 2 次 24.29s 与 85.64s）
  留在测试回归里，仅用于压链路，不与真实基准混用。
- **第二个真坑**：真实语料的 `doc_id` 会重复，直接入库撞 `papers.paper_id` 主键；
  基准脚本改为「重复 id 加序号后缀」，并加测试断言 12 行全部入库、不悄悄丢行。
- `tests/test_corpus_benchmark.py` 锁住来源标注、真实/合成区分、报告 schema 与重复 id 处理。

**验证**：完整 pytest **672 passed / 3 skipped**（650 → +22：observability 10、exception_paths 6、
stress 1、corpus_benchmark 4，另有 1 项真解析器因缺 PyMuPDF skip，合计 3 skipped 与历史持平）。
`verify.py` 与数字收据见收尾记录。

---

## 6.25 补上真正的端到端测试（第 41 轮 · 2026-12-17）

**问题**：此前有一个 `test_full_research_flow_end_to_end`，但它先查库里有没有 `ready` 论文，
样本不足就 `pytest.skip`，而且只串项目、批注、导出、术语表，没有走 RAG 主链路。
这就是「每个模块都测了，但上传 PDF 到带引用回答这一整条线没人守」。

**新增**：`tests/test_end_to_end.py`，用真实 FastAPI app 和临时数据目录跑完整链路：

1. `/api/v1/health/ready` 检查依赖就绪；
2. 用 PyMuPDF 现场生成一页真实 PDF，经 `/api/v1/papers` 上传；
3. 轮询论文详情直到后台 ingest 完成，断言 `n_chunk >= 1`；
4. 从 `/elements` 和 `/file` 取回版面元素与原始 PDF 字节；
5. `/api/v1/chat/query` 提问，限定 `paper_ids`，断言证据、引用、trace、
   配置指纹、引用校验、证据胶囊都非空，且证据只来自这篇论文；
6. `/api/v1/sessions/{id}` 验证问答落库，刷新后仍在；
7. 从 devlog 与 observability 事件里验证 ingest / embed / request /
   retrieval / generation 全链路留痕；
8. 删除本测试上传的论文，保持测试库干净。

**踩坑**：第一次跑是 `1 skipped`。原因不是测试写错，而是 `.venv` 里没有
`requirements.txt` 已声明的 `pymupdf`，真实解析器根本起不来。
跳过不算通过，补装 `pymupdf` 后重跑才是 `1 passed`。
安装时 `pymupdf 2.x` 的 63 MB wheel 在慢网下超时中断，
改用 `pip install --no-deps "pymupdf>=1.24,<2"` 的 19.8 MB wheel 成功。

**验证**：单测 `tests/test_end_to_end.py` **1 passed in 1.44s**；
全量 pytest **674 passed / 2 skipped**（672 → +2：新增端到端 1 项，
补装 PyMuPDF 后原真解析器测试从 skipped 变 passed）。

---

## 6.26 交赛材料数字与 GitHub 首屏订正（第 42 轮 · 2026-12-19）

**统一三个数字**：作品介绍文档里三处旧口径与仓库现状不一致。按当前源码重新核算并统一：

- 核心源码 `99 个文件 / 15072 行` → `118 个文件 / 20459 行`
  （`backend/app/**/*.py` 90 个 + `frontend/app/components/lib` 28 个；不含 node_modules/.next）
- 后端接口 `49 个` → `48 个`（`app/api/routes` 下路由装饰器实测）
- 单元测试 `369 项` → `674 项`（全量 pytest 实测 674 passed / 2 skipped）

**删附录假索引**：删除桌面 Word 版“附：关键文件索引”整节。那张表引用了
`核心源码/`、`scripts/smoke_e2e.py`、`scripts/make_doc_figures.py` 这类已不存在或从未入库的路径，
是典型的“看起来有出处、实际不可核对”。静态目录里的同一条目一并删除，并按最新标题重建 TOC。

**补 held-out 分数与实测环境**：在 §3.4 后补入检索质量门禁 held_out 实测：
8 题、k=6、配置指纹 `186361f2fe07`，Recall@6 0.9375、Hit@6 1.0000、MRR@6 0.7708、
nDCG@6 0.7883、Precision@6 0.1875、弃答率 0.0000，六项阈值 PASS 且与基线同指纹无回归。
同时标注实测环境：Windows / Python 3.13.14 / FastAPI 0.165.2 / Pydantic 2.14.4 /
PyMuPDF 1.28.2 / qdrant-client 1.20.0（server）/ httpx 0.29.0 / Node v22.23.4；
运行时 hash embedding、passthrough reranker、stub LLM、degraded=True、Qdrant 33 点。

**修 GitHub 首屏**：README 首屏补 GitHub 仓库地址，§9.1 中“本地仓库当前无远程地址”改为
“GitHub 远程已配置，公开性/评审权限由作者在平台侧确认”；申报文档同口径同步。
作品介绍 PDF 由修订后的 Word 重新导出，15 页 / 4.31MB。

**验证**：Word 回查旧数字 0 命中、新数字与新增段落各就位，假附录 0 命中；
PDF 回查 15 页，118/20459/48/674 与 held_out 分数均命中；
`check_numbers.py` **PASS 6 / WARN 0 / BLOCKED 0**。

---

## 6.27 借鉴 nature-skills 的论文写法：Prompt v1.4、Nature 预设、写作检查与文档一致性（第 43 轮 · 2026-12-20）

**来源**：`Yuan1z0825/nature-skills` 的 `nature-writing`（stance / nature-abstract / output-format）
与 `nature-shared`（consistency-sweep / terminology-ledger / check_consistency.py）。
第一轮（§6.17 前后）已借鉴四项研究辅助机制；本轮只取"Nature 论文怎么写"的表达约束与一致性检查，
不照搬 Skill 包的 SKILL.md / manifest 形态。

**落地的四件事**：
1. **默认答案 Prompt 升到 v1.4**（`pipelines/prompts.py`）：四段输出骨架不动，新增第 7–11 条——
   主张校准（证据 `may/suggest` 不得升级为 `does/proves`；无依据禁用 first ever / unprecedented /
   首次 / 革命性 / 必然 / 所有场景）、证据链五环（缺口→做法→发现→证据边界→意义）、
   数值一致（同一指标统一小数位）、术语一致（同一概念同一写法，首次给英文）、
   边界声明（写清适用数据/设置/条件）。`api/routes/prompts.py` 同步登记 v1.4 档案，
   并把 v1.2/v1.3 残留的 `status="current"` 冗余改为 archived。
2. **第 6 个研读预设 `nature_reading`**：答案按证据链五环分节，要求主张强度与证据一致、
   同一数值全文统一小数位；缺失环节明写"证据中未提及"。
3. **写作规范检查器**（`pipelines/nature_writing.py` + `cli writing-review`）：四项离线检查——
   overclaim 词表、hedge 对齐（复用 `evidence_boundary.check_modality`，不重复造词表）、
   证据链五环状态、同一数值不同小数位；只报 warning 供核对，不自动改写答案。
4. **项目文档一致性扫描**（`pipelines/doc_consistency.py` + `scripts/check_doc_consistency.py` +
   `cli consistency-sweep`）：术语变体（默认 self-reference 与 standard-deviation，支持
   `--term-group NAME=写法1|写法2`）、数值精度、等值长度单位；跳过 Markdown 围栏与 LaTeX 注释。

**本轮踩的坑**：
- 数值精度正则初版 `(?<![\w.])(\d+\.\d+)(?![\w.])` 漏掉句末小数：`0.775.` 的尾随句号被
  `(?![\w.])` 排除，单测 `test_numeric_precision_variant_flagged` 报 `assert 0 == 1`。
  改为 `(?!\w|\.\d)` 后既能抓 `0.775.`，又仍排除 `1.2.3` 这类版本号。
- 文档一致性扫描首次在 12 个文档上跑出 14 项待核对（2 项术语变体来自 README 自己介绍默认术语组，
  12 项为数值精度），逐项看上下文后多为"同值不同口径"：
  `206`（计数）与 `206.0s`（视频时间戳）、`0.80`（逐题数值保真）与 `0.800`（分题型 Recall@6）、
  `29` 与 `+29.0%` 等。这验证了 nature-skills 的定位——机械扫描只负责"计数并给出上下文"，
  改不改必须人工判断，切勿自动统一。

**验证**：完整 pytest **744 passed / 2 skipped**（原 713 + 本轮 31，当时口径）；
`verify.py` 5/5；`check_numbers.py` PASS 6 / WARN 0 / BLOCKED 0；
`check_submission.py` PASS 15 / WARN 0 / BLOCKED 2（工作区 `output/` 未跟踪 + 公开视频链接待填）。

---

## 6.28 参照 PaperSpine 落地三项科研证据能力（第 44 轮 · 2026-12-24）

**来源**：`https://github.com/WUBING2023/PaperSpine.git`（v6.0.0-beta.2 / V5 脚本，MIT）。
PaperSpine 是面向科研 Agent 的 AI for Science Skill 包，五段流程 study → followwriting →
figures → review → deliver；本轮只取与「证据可核查」直接相关的三项机制，改写成 Literag
的离线纯函数管线与 CLI，不引入 Skill 包形态、不代写论文、不增依赖。

**落地的三件事**：
1. **主张—证据支持库**（`pipelines/support_bank.py` + `cli support-bank`，`support-bank-lex-v1`）：
   由答案与证据自动生成 `C01…` 行表，复用 `claim_check` 的逐句判定与 `citation_check` 的逐字口径；
   来源身份按 DOI / arXiv / PMID / BibTeX / URL / 归一化标题稳定派生，避免同一论文换标签抬高唯一来源数。
   `--verify` 区分 error（结构 / 悬空引用）与 warning（未支撑 / 引用错配 / 来源复用），错误退出码 1。
2. **导出稿件守卫**（`pipelines/manuscript_guard.py` + `cli manuscript-guard`，`manuscript-guard-lex-v1`）：
   检查 `[E*]` 引用悬空、`$` / `$$` 定界符、序列化 LaTeX 命令、环境括号、冲突标记、占位符、
   BibTeX cite key、未转义 `&`，并复用 `nature_writing` 的过度宣称与数值精度检查；不替代 LaTeX 编译。
3. **参考文献清单索引**（`pipelines/reference_inventory.py` + `cli reference-inventory`，`reference-inventory-lex-v1`）：
   解析 BibTeX / JSON，按稳定来源身份去重并分配 `REF001` 编号，复用 `ref_verifier.verify_offline`
   做 DOI / 年份 / 页码 / 作者离线核验，输出字段完整度与去重记录。

**两个实现细节**：
- `manuscript_guard` 的「表格/数学环境外未转义 `&`」需要按行维护活跃环境栈；初版把整篇扫完后的栈用于所有行，
  已改为逐行快照 `active_by_line`，再按行判定。
- `support-bank --verify` 要同时接受裸支持库对象与 `--out` 写出的 `{"version":..., "bank":..., "findings":...}`
  包装结构，否则生成后立刻自检会误报 `empty_rows`。

**验证**：新增 17 项单测（`test_paperspine_features.py`）；完整 pytest **761 passed / 2 skipped**
（原 744 + 本轮 17）；`verify.py` 5/5；`check_numbers.py` PASS 6 / WARN 0 / BLOCKED 0。
三个命令均做了真实文件端到端跑通，输出见 `docs/PAPERSPINE_BORROW.md`。

---

## 6.29 参照 PaperSpine 补齐审阅、分析、科学绘图与聊天交付（第 45 轮 · 2026-12-24）

- 输入：用户要求学习并借鉴 `https://github.com/WUBING2023/PaperSpine.git` 的「审阅文献、进行分析、绘制科学数据、通过聊天提交可编辑的论文」等功能。
- 调研：V6 五段 Skill（`study` / `followwriting` / `figures` / `review` / `deliver`）与 V5 脚本
  `results_validation_check.py`、`scientific_evidence_check.py`、`figure_story_check.py`、
  `material_inventory.py`、`execution_receipt.py`、`manuscript_export.py`；
  参考 `research.md`、`results-validation.md`、`scientific-evidence-ledger.md`、
  `evidence-grounded-review.md`、`figure-story.md`、`visual-readiness-gate.md`、`interactive-intake.md`。
- 落地（全部离线纯规则，不增依赖、不引入 Skill 包形态）：
  - `backend/app/pipelines/research_analysis.py`（`research-analysis-lex-v1`）：文献审阅矩阵、
    CSV/TSV/JSON 描述统计与分组对比、Results-as-Validation 表校验、S/C/N/M/O/R 台账校验。
  - `backend/app/pipelines/scientific_figures.py`（`figure-story-lex-v1`）：图表故事契约、
    确定性独立可编辑 SVG（bar/line/scatter + 误差棒/单位/n/数据指纹）、图注生成与正文引用校验。
  - `backend/app/pipelines/manuscript_delivery.py`（`manuscript-delivery-lex-v1`）：聊天 intake
    增量解析与缺失项追问、Markdown + 零依赖 DOCX + SVG + 证据附件 + ZIP + 逐文件哈希收据；
    交付前复用 `manuscript_guard.run_guards` 与 `support_bank.verify_support_bank`，error 阻断打包。
  - CLI 新增 7 个子命令；API 新增 `/api/v1/workflow/{presets,intake,deliver,deliver/zip}`；
    前端新增 `/workflow` 页面与顶栏入口。
- 实现细节：分组对比的基线默认优先匹配 `baseline` / `base` / `control` / `naive` / `基线` / `对照`
  关键词，避免按字母序把 `Ablation` 误当基线；`parse_tabular` 剥离 UTF-8 BOM；
  `_normalize_blocks` 支持单个多行证据文件按 `[E*]` 行首拆块；`review_literature` 用
  `app.schemas.chat.Evidence` 调用现有 `detect_conflicts`，不另起冲突口径。
- 验证：新增 29 项单测（`test_paperspine_workflow.py`）；完整 pytest **790 passed / 2 skipped**
  （原 761 + 本轮 29，零回归）；`verify.py` 5/5；前端 `tsc --noEmit` 零错误；
  `check_numbers.py` PASS 6 / WARN 0 / BLOCKED 0。端到端实测输出见 `docs/PAPERSPINE_WORKFLOW.md`。

---

## 6.30 借鉴 MethodDraw：用公式做机制示意图与规则化寻找创新点（第 46 轮 · 2026-12-25）

- 输入：用户要求借鉴 `https://github.com/whiteMo0623/MethodDraw.git` 中「通过公式做图」以及「寻找创新点」的方法。
- 调研：`references/visual-math.md`（从公式读操作数/作用轴/条件/结果，用可跟踪示例值画出决定性计算，
  保留门控范围/归一化轴/符号方向/截断/软硬选择等限定）、`references/art-direction.md`
  （读图问题 → 沿真实依赖核对 → 删减测试 → 从公式反推图形 → 版面草图 → 成品图复核）、
  `references/design-plan.md`、`references/design-and-priors.md`、`scripts/mechanisms.py`（20 个 recipe）、
  `tranad/method.md`。
- 落地（全部离线纯规则，不增依赖、不引入 Skill 包形态）：
  - `backend/app/pipelines/formula_figure.py`（`formula-figure-lex-v1`）：Unicode 规范化 +
    隐式乘法补全 + Python `ast` 白名单安全解析（拒绝属性/下标/条件表达式/`__` 前缀/非数值常量/非白名单函数）；
    八类机制（残差门控、加权更新、三元组间隔、掩码注意力、Top-k 路由、距离选择、局部滤波、通用表达式）
    确定性示例复算与范围校验（门控/权重 `[0,1]`、核非负且和为 1、概率和为 1、`margin ≥ 0`、行索引范围）；
    独立可编辑 SVG（根元素带 `data-mechanism`/`data-version`，图元独立 `id`）+ 图注 + 示意边界。
  - `backend/app/pipelines/innovation_finder.py`（`innovation-scan-lex-v1`）：方法文本按 `#` 分节与句末标点切句，
    线索词表（新颖/对照/机制/公式/常规细节）打分排序，消融 `delta` / `relative_percent` / `improved` 加权并显式列出
    未匹配项；输出主线、候选（primary/support/context，最多 6 条）、方法图草稿（`derived_by_rule=True`）、
    可移入图注的常规细节、成品图复核问题、`cautions` 与 Markdown 报告；公式候选固定带「不能仅凭公式断言贡献」注意。
  - CLI 新增 `formula-figure`、`innovation-scan` 两个子命令；API 新增
    `POST /api/v1/workflow/formula-figure` 与 `POST /api/v1/workflow/innovation-scan`（参数非法 422）；
    前端 `/workflow` 页面新增两张卡片（SVG 内联预览 + 图注 + sha256）。
- 实现细节：隐式乘法数字规则加 `(?![eE][+-]?\d)` 避免破坏 `1e-3`；`evidence_ids` 去掉方括号改为 `['E1']`；
  `CONTRAST_CUES` 补裸词「不同」；`_fmt_value` 支持 dict 与嵌套 list 以正确显示路由字典和注意力输出矩阵；
  八类机制 SVG 已用无头浏览器逐张截图目视检查并修正 4 处排版问题。
- 验证：新增 46 项单测（`test_methoddraw_borrow.py`）；完整 pytest **836 passed / 2 skipped**
  （原 790 + 本轮 46，零回归）；`verify.py` 5/5；前端 `tsc --noEmit` 零错误；
  `check_numbers.py` PASS 6 / WARN 0 / BLOCKED 0。端到端实测输出见 `docs/METHODDRAW_BORROW.md`。

---

## 7. 当前遗留与下一步

- [x] ~~论文去重（同一 PDF 重复导入）~~ —— 已完成（内容 sha256 + `reused` 标记，前端有提示）
- [x] ~~评测集 + 指标 + Naive 对比~~ —— 已完成（docs/EVAL_REPORT.md，Recall@6 0.775 → 1.000）
- [x] ~~单元测试~~ —— 已完成（368 个用例，另 1 项环境相关 skip）
- [x] ~~Embedding 身份绑定 / 检索指标补齐 / eval-diff~~ —— 已完成（见 6.13）
- [x] ~~上下文增强精排 / 多查询视角融合~~ —— 已完成（见 6.13）
- [x] ~~索引侧章节上下文 / MMR 多样性 / 低置信补召回 / 反馈闭环~~ —— 已完成（见 6.14）
- [x] ~~章节/附录锚点 / 动态选图 / Agentic 证据门禁~~ —— 已完成（见 6.15）
- [x] ~~多轮会话持久化~~ —— 已完成（SQLite 落库 + 研读项目聚合）
- [x] ~~研读项目 / Bad Case 复盘 / Prompt 版本管理 / 术语词典~~ —— 已完成（见 6.8）
- [ ] 多轮 Agentic 迭代：当前是「一次充分性判断 + 一次改写重检」，尚未做多轮反思与停止条件学习
- [ ] 配置 LLM_API_KEY 后重跑评测，补模型生成模式下的 Faithfulness（当前为降级模式数据）
- [ ] 公式识别在 PyMuPDF 降级路径下是启发式的，真实 LaTeX 需要 MinerU 或 Nougat
- [ ] 图表问答目前最多送 3 张给 VLM，可扩展为按问题动态选图
- [ ] 锚点目前只覆盖 Fig/Table/Eq，尚未覆盖章节号与附录编号（`Sec.4.2` / `App.A`）
- [ ] 评测集 20 题覆盖有限，需要扩到 50 题才能统计显著的题型差异
- [x] ~~**真实万级语料基准**~~ —— 已完成：hf-mirror 抓 CC BY 4.0 真实语料 12000 篇，
  隔离跑入库/检索/内存基准并带来源 sha256，见 §6.24 与 `data/corpus_benchmark_real_12000.json`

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

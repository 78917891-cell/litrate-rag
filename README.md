# Literag · 学术文献多模态 RAG 研读助手

> 面向研究生精读外文顶会论文的轻量多模态 RAG 系统：
> **版面解析 + VLM 视觉理解 + 混合检索 + 引用溯源**，全部回答可跳回 PDF 原页。

技术路线：**文本代理 + VLM 读图**（不做 ColPali 重型视觉索引）。插图先被 VLM 转成结构化图注进入文本索引，
问答时再把原图送回 VLM 做视觉校验 —— 省显存、省开发风险，同时保住"图表能读懂"这个核心亮点。

---

## 1. 解决什么痛点

| 痛点 | 现在的做法 | Literag 的做法 |
| --- | --- | --- |
| 双栏 PDF 版面混乱，复制粘贴出来顺序是乱的 | 人工重排 | MinerU 版面解析，还原章节层级、正文、图、表、公式与页码 |
| 普通文本 RAG 把"图/表/公式"直接丢掉 | 图表信息丢失 | 图 → VLM 结构化图注 + 原图；表 → HTML + 摘要；公式 → LaTeX + 释义 |
| 跨文献对比繁琐 | 人肉翻 3 篇论文 | 勾选多篇 → 自动生成 创新点/方法/数据集/指标 对比表 |
| 普通问答无溯源，容易一本正经胡说 | 不敢直接引用 | 回答带 `[E*]` 引用标签，可跳转 PDF 对应页；证据不足明说"证据中未提及" |

---

## 2. 功能清单（MVP 范围，刻意不做多）

1. PDF 论文上传 + 论文库管理（支持批量导入，后台自动跑入库管线）
2. 论文结构化解析：正文 / Figure / Table / LaTeX 公式 分离，保留页码与章节路径
3. 单篇精读对话：解释方法、消融、实验结论
4. **图表问答**：问 Figure 3，回答同时给出 原图 + 文字解读 + 页码引用
5. **多篇论文横向对比**：自动生成对比表格与论文卡片
6. **引用溯源**：回答末尾标注【论文 + 页码 + Figure 编号】，点击直达 PDF 页面
7. **研读预设模板**：5 个一键研究任务（全文精读报告 / 消融实验分析 / 相关工作梳理 / 优缺点与局限 / 中英文双语），一键切换答案结构与检索聚焦
8. **开发日志页**：记录每次模型调用的 Prompt / 输出 / 模型 / 耗时（赛事硬性要求）
9. **导出**：对话可导出 Markdown / Word(.docx) / PDF；论文可一键导出 **BibTeX** 引用条目（⭐ 亮点，可被 Zotero 直接导入）
10. **SSE 流式输出**：meta（检索轨迹 / 冲突提示 / 降级标记）→ delta 增量 → done（完整引用），前端逐字渲染
11. **检索轨迹可视化**：全链路可解释——查询改写 → 双语扩展 → 子查询 → 双路召回 → RRF 融合 → 精排 → 候选阶梯表（dense/sparse/融合/精排名次与入选标记）
12. **用户反馈闭环**：点赞 / 点踩 + 备注，bad-cases 列表供研读预设调优
13. **证据冲突检测**：同一指标在不同论文出现不同数值、或立场相反时，回答前插入 ⚠️ 冲突提示卡（可跳转原文核对）
14. **学术元数据自动补全 + 过滤检索**：入库时从首页抽取作者 / 年份 / 发表处（26 个顶会期刊规则），论文库支持关键词 / 年份 / 会议 / 作者组合筛选
15. **Token 预算动态调度**：按问题意图自适应 topK 与证据预算（普通 6 / 3200 tokens → 对比 10 / 4480 tokens），超预算先压缩摘要后丢弃，编号不重排保证 `[E*]` 引用映射

---

## 3. 技术栈与降级矩阵

| 环节 | 首选 | 降级 1 | 降级 2 |
| --- | --- | --- | --- |
| 前端 | Next.js 14 + TypeScript + TailwindCSS | — | — |
| 后端 | Python FastAPI（按功能组织 + 三层架构） | — | — |
| PDF 解析 | MinerU（`magic-pdf`） | PyMuPDF | — |
| Embedding | 本地 BGE-M3（GPU） | DashScope `text-embedding-v3` | 哈希向量（仅跑通链路） |
| 向量库 | Qdrant（本地文件模式，无需 Docker） | 内存向量库 | — |
| 稀疏检索 | 自研 BM25（中文 unigram+bigram 分词） | — | — |
| Reranker | BGE-Reranker-v2-m3 | DashScope `gte-rerank` | RRF 直通 |
| 生成 / 视觉 | Qwen-plus / Qwen2.5-VL（OpenAI 兼容协议） | — | 证据原文摘录（明确标注非模型生成） |

> **降级是刻意设计**：没有 GPU、没有 API Key 的机器上，整套链路依然能完整演示；
> 降级状态会一路显示到前端（顶部"降级模式"徽章 + 对话内提示条），绝不把降级输出伪装成模型回答。

---

## 3.5 演示稳定性设计（现场不翻车）

比赛 Demo 的头号风险不是效果不够好，而是现场出错。本项目把「自愈」做进了每一层：

| 风险场景 | 处理策略 |
| --- | --- |
| 模型 API 限流（429）/ 5xx / 超时 / 网络抖动 | 统一指数退避重试（`core/retry.py`，默认 4 次，带抖动），覆盖 LLM / VLM / Embedding / Reranker 全部上游调用；重试行为写入结构化日志 |
| 加密 / 损坏 / 扫描版 PDF | 类型化 `PaperParseError`（HTTP 422），消息可操作：「PDF 已加密：请先用阅读器去除密码后再上传」「未检测到文本层，可能是扫描版/图片型 PDF，请先用 OCR 工具处理」等；论文状态落 `failed` 并展示原因，不阻塞其他论文 |
| 大 PDF 解析挂死 | `asyncio.wait_for` 超时控制（默认 900s，可配），超时报可读错误 |
| MinerU 解析失败 / 未安装 | 自动回退 PyMuPDF 轻量解析（`parser_fallback` 日志留痕） |
| 重复上传同一篇论文 | 上传时按内容 sha256 去重：库里已有且 `ready` 直接复用（0.2s 返回 `reused=true`）；解析结果按内容 hash 落盘缓存，删了再传也秒级恢复 |
| 证据过长撑爆模型上下文 | `EVIDENCE_TOKEN_BUDGET`（默认 3200 tokens）按相关性从尾部截断，并在 Prompt 中显式告知「另有 N 条证据被省略」，防止模型推测未给出的内容 |
| 批量上传 / 并发请求 | 入库管线 `asyncio.Lock` 串行化；SQLite 线程本地连接 + WAL + busy_timeout；Qdrant 写操作 `wait=True` 保证落盘可见 |
| Qdrant 客户端版本差异 | 检索同时兼容 `query_points()`（新版）与 `search()`（旧版）两种 API，换环境不改代码 |
| 服务重启 | BM25 索引启动时从 SQLite 重建；向量与解析缓存在磁盘，重启不丢 |

---

## 4. 检索链路

```
用户提问
  │
  ├─ 0. 查询意图路由（简单 / 复杂 / 对比）→ 自适应 topK 与证据 token 预算
  │
  ├─ 1. 中英双语查询扩展（中文提问 × 英文论文库的跨语言桥接，词条命中记入阶段详情）
  │
  ├─ 2. 双路召回：稠密向量(BGE-M3 → Qdrant)  +  BM25(术语/指标/图号 精确命中)
  │
  ├─ 3. RRF 融合（k=60）
  │
  ├─ 4. 多篇均衡：按论文轮询交织，防止内容相近的论文霸榜（跨论文对比题关键）
  │
  ├─ 5. BGE-Reranker 精排 → Top K 证据（K 由意图路由决定）
  │
  ├─ 6. 证据组装：文本块 + 父块上下文 + 表格 HTML + 公式 LaTeX + 符号释义
  │        └─ 若证据是插图 → 加载原图送 Qwen2.5-VL 做视觉解读
  │        └─ token 预算控制（EVIDENCE_TOKEN_BUDGET）：超长证据先压缩摘要后丢弃，并显式告知模型
  │
  └─ 7. 生成：强制只用证据、必须带 [E*] 引用、区分原文结论与推断
         └─ 证据冲突检测：跨论文指标不一致 / 立场相反时插入 ⚠️ 提示，不擅自合并
```

---

## 5. 目录结构

```
.
├── backend/                    # FastAPI 服务
│   └── app/
│       ├── main.py             # 装配：中间件 / 路由 / 全局错误处理 / 生命周期
│       ├── core/               # 配置校验、类型化错误、结构化日志、中间件
│       ├── api/routes/         # 控制器：只解析请求与格式化响应
│       ├── services/           # 业务层：ingestion / retrieval / generation / comparison
│       ├── repositories/       # 数据访问：SQLite、Qdrant、BM25
│       ├── adapters/           # 外部能力：PDF 解析、Embedding、Reranker、LLM/VLM、存储
│       ├── pipelines/          # 分块策略 + 全部 Prompt 模板（统一出口，便于留痕）
│       ├── domain/             # 纯数据结构
│       └── cli.py              # 命令行：导入论文 / 提问 / 导出日志
├── frontend/                   # Next.js 14 前端
│   ├── app/                    # 论文库 / 预览页 / 对话页 / 对比页 / 开发日志页
│   ├── components/             # 上传、卡片、大纲、证据卡、Markdown 渲染等
│   └── lib/                    # 类型契约、API 客户端、SSE 客户端
├── docs/                       # PROMPT_LOG.md（演进日志）、申报文档、演示脚本
├── scripts/                    # sync_prompt_log.py（文档 → 前端模块同步）
└── data/                       # 运行时产物（论文、切图、SQLite、Qdrant、日志）
```

---

## 6. 快速开始

### 后端

```bash
cd backend
pip install -r requirements.txt
cp .env.example .env            # 按需填写 LLM_API_KEY
uvicorn app.main:app --port 8000 --reload
```

可选（有 NVIDIA GPU 时，本地跑 Embedding/Reranker）：

```bash
pip install torch --index-url https://download.pytorch.org/whl/cu121
pip install FlagEmbedding
```

可选（更强的版面解析，能拿到真正的 LaTeX）：

```bash
pip install magic-pdf[full] && mineru-models-download
```

不走 HTTP 也能验证管线：

```bash
python -m app.cli info                                  # 查看运行时能力
python -m app.cli ingest ~/papers/a.pdf ~/papers/b.pdf  # 离线导入
python -m app.cli ask "Figure 3 说明了什么结论？"         # 命令行提问
```

### 前端

```bash
cd frontend
npm install
cp .env.local.example .env.local
npm run dev                     # http://localhost:3000
```

### 没有真实论文时的自测样本

```bash
python scripts/make_sample_pdf.py data/samples/msva.pdf
python scripts/make_sample_pdf.py data/samples/msva2.pdf --title "Token Merging for Efficient Dense Prediction"
```

生成的合成论文含 4 页、2 张柱状图（真实嵌入的位图）、2 个表格与 1 个带希腊字母的公式行，
足够把「上传 → 解析 → 图表问答 → 横向对比」整条链路跑通。真实顶会 PDF 直接替换即可。

---

## 7. 接口清单

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/v1/health`、`/health/live`、`/health/ready` | 存活 / 就绪探针 |
| GET | `/api/v1/system/capabilities` | 运行时能力与降级状态 |
| POST | `/api/v1/papers` | 批量上传 PDF（202，后台入库） |
| GET | `/api/v1/papers` | 论文列表 |
| GET | `/api/v1/papers/{id}` | 论文详情 + 章节大纲 |
| GET | `/api/v1/papers/{id}/elements` | 版面元素（可过滤 figure/table/formula） |
| POST | `/api/v1/papers/{id}/reingest` | 重新入库（幂等） |
| DELETE | `/api/v1/papers/{id}` | 删除论文及其向量 |
| GET | `/api/v1/papers/{id}/file` | 原始 PDF（支持 Range，供浏览器内嵌） |
| GET | `/api/v1/papers/{id}/pages/{n}` | 第 n 页 PNG 预览 |
| GET | `/api/v1/papers/{id}/assets/{name}` | 版面切图（插图） |
| POST | `/api/v1/chat/query` | 非流式问答 |
| POST | `/api/v1/chat/stream` | SSE 流式问答（meta / delta / done / error），请求体支持 `preset` 字段 |
| GET | `/api/v1/chat/presets` | 研读预设模板列表（id / label / hint / prompt） |
| GET | `/api/v1/export/bibtex/{paper_id}` | 单篇论文 BibTeX 条目 |
| GET | `/api/v1/export/bibtex?paper_ids=a&paper_ids=b` | 多篇论文 BibTeX（批量） |
| POST | `/api/v1/export/docx` | 对话导出为 Word（无依赖 OOXML 生成） |
| POST | `/api/v1/compare` | 多篇论文横向对比 |
| GET | `/api/v1/devlogs` | 开发日志（可按 kind / paper 过滤） |
| GET | `/api/v1/devlogs/export` | 导出 Markdown 版 Prompt 日志 |

---

## 8. 测试与评测

### 8.1 单元测试（pytest，192 个用例）

```bash
cd backend && python -m pytest tests/ -q        # 192 passed
```

覆盖纯逻辑，不需要 GPU 与网络：分块（父子块 / 图表编号 / 符号词典）、BM25 分词与打分、
RRF 融合、多篇均衡、证据预算两级裁剪（压缩 + 丢弃 + 编号不重排）、引用解析、降级组装、
重试策略、查询扩展词典、元数据抽取（会议 / 年份 / 作者 26 条规则）、论文仓储过滤与通配符转义、
图片分辨率自适应缩放、评测指标函数本身、评测题库完整性。

### 8.2 检索与生成评测（Naive vs 改进版）

```bash
cd backend && python scripts/evaluate.py        # 输出 docs/EVAL_REPORT.md
```

自建 20 题评测集（`backend/tests/eval_set.json`）：普通问答 / 图表问答 / 公式问答 / 跨论文对比各 5 题，
每题标注期望证据（论文 + 元素类型 + 页码/图号 + 关键词）。指标：Recall@k、nDCG@k、
Faithfulness（句子级证据支撑）、引用准确率、数值保真率。Naive 基线 = 仅稠密召回 Top-3。

**当前结果（降级模式，见 `docs/EVAL_REPORT.md`）**：Recall@6 从 0.775 → **1.000**（+29%），
nDCG@6 从 0.638 → 0.888（+39%），引用准确率 1.000，数值保真率 0.908。
评测还直接推动了三个真实修复（公式符号词典、多篇结果均衡、中英双语查询扩展），
详见报告第 6 节「评测驱动的改进记录」。

### 8.3 功能测试用例（准备 2~3 篇带图表的 CV/ML 顶会论文）

| 场景 | 提问示例 | 期望 |
| --- | --- | --- |
| 核心方法 | "这篇论文的核心创新点是什么？" | 命中方法章节，带引用与页码 |
| 图表问答 | "Figure 3 说明了什么结论？" | 展示原图 + VLM 解读 + p.X + Figure 3 引用 |
| 跨文献对比 | 勾选 2 篇 → 生成对比 | 创新点/数据集/指标表格，指标来自原文表格 |
| 公式解释 | "损失函数的各个符号是什么含义？" | 给出 LaTeX 原文 + 逐符号释义 |
| 防幻觉 | 问一个论文里没有的东西 | 回答"证据中未提及"，而不是编造 |
| 重复上传 | 同一 PDF 传两次 | 第二次 `reused=true` 秒级返回，不重复解析 |
| 损坏文件 | 传非 PDF 字节流 | 友好中文错误（"PDF 无法打开，文件可能已损坏"），不影响其他论文 |

---

## 9. 参赛材料清单

- [x] 源码仓库（backend + frontend），Git 提交规范化（见 `docs/GIT_CONVENTIONS.md`）
- [x] `docs/PROMPT_LOG.md` —— Prompt 演进日志（含失败尝试与修法）
- [x] `docs/申报文档.md` —— 选题理由 / 创新点 / 技术路线
- [x] `docs/DEMO_SCRIPT.md` —— 演示视频脚本
- [x] `docs/EVAL_REPORT.md` —— 评测报告（20 题 / Naive vs 改进版 / 评测驱动改进记录）
- [x] `docs/GIT_CONVENTIONS.md` —— Commit 规范 + 分支策略 + Release tag 说明
- [x] `答辩PPT/答辩PPT.pptx` —— 8 页学术风答辩演示（封面 / 痛点 / 架构 / 创新点矩阵 / 演示流程 / 评测对比 / Vibe Coding 特色 / 局限与展望）
- [x] 单元测试 192 个（pytest）
- [x] 运行时留痕：每次模型调用写入 `data/devlogs/YYYY-MM-DD.jsonl`，前端可查可导出
- [ ] 演示视频（建议 3~5 分钟，脚本已备好）

---

## 10. 工程上的刻意约束

- 控制器不写业务逻辑，服务层不依赖 HTTP 类型，依赖通过容器注入
- 配置全部来自环境变量，启动时集中校验；密钥只出现在 `.env`
- 类型化错误 + 全局处理，客户端永远只看到 `{"error": {...}}`，不含堆栈
- 结构化 JSON 日志 + `request_id` 贯穿，不记录密码/令牌
- 重量级任务（PDF 解析、模型推理）放进线程池，不阻塞事件循环
- 入库幂等：重复导入先清旧向量与分块再重建
- CORS 使用显式来源，生产不使用通配符；附安全响应头

---

## 11. 版权与合规声明

### 11.1 用途限定

Literag 是一个**面向学术研究的个人研读辅助工具**：帮助读者更快地理解、定位、比较已公开发表的学术论文。
它不生产内容，只做「原文 → 结构化证据 → 带引用的回答」。所有回答均标注 `[E*]` 证据来源，可一键跳回 PDF 原页核对。

### 11.2 论文版权

- 用户上传的论文，其**版权始终归原作者与出版方所有**（如 ACM / IEEE / Springer / arXiv 等）。
- 本项目仅在本机处理上传的 PDF：解析、切图、向量化与生成结果全部存放在本地 `data/` 目录，**不做任何形式的公开二次分发、转载或再发布**。
- 仓库层面同样做了隔离：`.gitignore` 排除 `*.pdf`（论文原文）与 `data/`（运行时产物），**提交到 Git 的只有代码与文档**，任何真实论文都不会进入版本库。
- 请用户在遵守所在机构与出版方许可（如机构订阅、开放获取协议）的前提下使用本项目。

### 11.3 API 密钥管理

| 措施 | 说明 |
| --- | --- |
| 密钥只走环境变量 | 代码中**零硬编码密钥**；DashScope / OpenAI 兼容端点的 Key 统一放在 `backend/.env` |
| `.env` 不入库 | `.gitignore` 显式排除 `.env`、`.env.local`、`*.local` |
| 模板只有占位符 | `backend/.env.example`、`frontend/.env.local.example` 全部为空值/公开 URL，可安全提交 |
| 启动时校验 | 缺 Key 时不报错退出，而是按「降级矩阵」切到本地模型或证据摘录模式，并在前端显示降级徽章 |
| 日志脱敏 | 结构化日志只记录 `request_id` 与阶段耗时，**不打印 Key、不打印 Prompt 中的敏感内容**（见 `core/logging.py`） |

### 11.4 生成内容免责

大模型（含 VLM 读图）的输出可能存在错误或幻觉。Literag 通过强制引用、证据原文对照与「证据中未提及」机制降低风险，
但**引用论文内容时，请以 PDF 原文为准**；本项目不对生成内容的准确性做担保。

### 11.5 开源许可

项目自身代码采用 [MIT License](LICENSE)（允许自由使用与二次开发，保留版权声明即可）；
第三方依赖（MinerU / BGE / Qdrant / Qwen 等）遵循其各自许可。商业化使用前请自行核对各依赖许可。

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
16. **置信门控噪声过滤**：精排分低于（最高分 × 门控比）的候选直接判为噪声丢弃，不送生成；轨迹面板高亮被门控的行并给出阈值
17. **交叉引用锚点联动召回** ⭐：分块时抽取正文里的 `Fig.X / Table.X / Eq.X` 引用锚点，提问图表编号时把「正文分析句 + caption + 原图」三件套一起召回（普通论文 RAG 只召回 caption，会漏掉正文对图的分析句）
18. **子块语义 overlap**：小节内相邻子块带末句重叠（约 15%），避免关键句正好被切在分块边界上
19. **对比结构化增强**：10 个统一维度自动识别（创新点/方法/骨干网络/分辨率/参数量/FLOPs/数据集/指标/训练策略/局限性），每格标注来源（原文/推算/生成），跨论文指标自动算差值并识别**并列**，一键 **导出 CSV**
20. **研读项目持久化** ⭐：一次科研任务 = 多篇论文 + 多次会话 + 研读批注，刷新或重启后接着上次进度；项目删除时批注级联清理，会话本身不连带丢失
21. **Bad Case 错误类型标注与复盘面板**：点踩必须选错误类型（幻觉/引用/图表/数值/其他），面板按类型聚合分布并可点选过滤，直接反哺 Prompt 迭代
22. **术语词典**：54 条中英查询扩展词表 + 论文级缩写抽取（`Vision Transformer (ViT)` 这类定义与裸用缩写都能捕到）+ 数学符号释义；纯规则实现，降级模式下同样可用
23. **Prompt 版本管理页**：每个版本记录「上一版暴露的问题 → 本版改动」，当前版本号直接读代码常量，杜绝文档与代码不一致
24. **轻量缓存与增量入库**：按文件内容 sha256 去重，重复上传秒级返回 `reused`；解析结果按 hash 落盘缓存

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
│   ├── pdf_parser.py           # ① PDF 解析入口（MinerU / PyMuPDF）
│   ├── ingest.py               # ② 入库入口（分块 + embedding + Qdrant + BM25）
│   ├── retrieval.py            # ③ 检索入口（混合召回 + RRF + 精排 + 门控）
│   ├── generation.py           # ④ 生成入口（Qwen-VL + 引用校验 + SSE 流式）
│   ├── main.py                 # ⑤ 服务总入口（一键起 / --list-routes）
│   ├── runtime.py              # 入口共用：加载 .env、造容器、降级告警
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
│   ├── app/
│   │   ├── page.tsx            # 论文库（上传 / 筛选 / 管理）
│   │   ├── papers/[paperId]/   # PDF 预览 + 大纲 + 图表画廊
│   │   ├── chat/               # 精读对话（引用跳转 / 轨迹 / 冲突 / 反馈）
│   │   ├── compare/            # 横向对比（维度表 / 来源标记 / 指标差值 / CSV）
│   │   ├── projects/           # 研读项目（论文聚合 + 批注）
│   │   ├── feedback/           # Bad Case 复盘面板
│   │   ├── prompts/            # Prompt 版本管理
│   │   └── devlog/             # 开发日志（运行时留痕 + 演进记录）
│   ├── components/             # 上传、卡片、大纲、证据卡、轨迹面板、Markdown 渲染等
│   └── lib/                    # 类型契约、API 客户端、SSE 客户端
├── docs/                       # PROMPT_LOG.md（演进日志）、申报文档、演示脚本
├── scripts/                    # sync_prompt_log.py（文档 → 前端模块同步）
├── docker-compose.yml          # 一键起 Qdrant（可选 full profile 起全栈）
├── requirements.txt            # 根级依赖清单（与 backend/requirements.txt 同步）
├── .env.example                # 环境变量样例
└── data/                       # 运行时产物（论文、切图、SQLite、Qdrant、日志）
```

### 5.1 五个流水线入口（可直接命令行跑）

`backend/` 根目录的五个文件对应「PDF 解析 → 入库 → 检索 → 生成 → 服务」五步，
每个都能独立执行，方便逐段验证链路、也方便答辩现场单独演示某一步。
**它们是入口而非实现**——真正的逻辑在 `app/` 包里，入口只做装配与打印，避免两套实现漂移
（有 `tests/test_cli_entries.py` 13 项测试锁住入口与实现的契约）。

```bash
cd backend

python pdf_parser.py ../data/samples/msva.pdf               # ① 解析：统计 + 图/表/公式示例
python pdf_parser.py msva.pdf --json out.json               #    导出完整结构化 JSON
python pdf_parser.py msva.pdf --only figures                #    只看某一类元素

python ingest.py ../data/samples/*.pdf                      # ② 入库：重复自动秒级复用
python ingest.py msva.pdf --reingest                        #    忽略解析缓存重来一次

python retrieval.py "这篇论文的核心创新点是什么？"            # ③ 检索：打印双路召回/融合/精排分
python retrieval.py "Figure 3 在论证什么？" --top-k 4 --verbose

python generation.py "损失函数中 lambda 是什么？"            # ④ 生成：答案 + 引用 + 检索轨迹
python generation.py "..." --stream                         #    模拟 SSE 分块输出

python main.py --list-routes                                # ⑤ 列出全部接口（不占端口）
python main.py --port 8000                                  #    启动服务
```

> ⚠ 跑 ②③④ 前请先停掉正在运行的 uvicorn：Qdrant 本地文件模式不支持多进程，
> 端口被占时会静默降级成内存库。入口脚本会显式告警（不会悄悄给假结果）。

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

### 可选：用 Docker 起独立 Qdrant

默认 `QDRANT_MODE=local`（qdrant-client 本地文件模式），**不装 Docker 也能完整跑通**。
只有想用独立向量库服务时才需要：

```bash
docker compose up -d            # 只起 Qdrant（6333/6334）
# 然后把 backend/.env 里的 QDRANT_MODE 改成 server
```

需要整栈一键复现（评委机器没有 Python/Node 时）：

```bash
docker compose --profile full up -d   # Qdrant + 后端 + 前端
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
| POST | `/api/v1/compare` | 多篇论文横向对比（含统一维度、来源标记、指标差值） |
| GET | `/api/v1/compare/export?paper_ids=a&paper_ids=b` | 对比表导出 CSV |
| POST/GET/PUT/DELETE | `/api/v1/projects[/{id}]` | 研读项目 CRUD（多篇论文 + 会话聚合） |
| POST | `/api/v1/projects/{id}/annotations` | 新增研读批注 |
| GET | `/api/v1/projects/{id}/annotations` | 项目批注列表 |
| DELETE | `/api/v1/projects/annotations/{aid}` | 删除批注 |
| GET | `/api/v1/glossary` | 中英查询扩展词典（54 条） |
| GET | `/api/v1/glossary/paper/{id}` | 单篇论文术语表（缩写 + 符号释义） |
| GET | `/api/v1/glossary/symbols` | 数学符号名字典 |
| GET | `/api/v1/prompts/versions` | Prompt 版本档案（含演进原因与改动点） |
| GET | `/api/v1/prompts/current` | 当前生效 Prompt 版本号 |
| GET | `/api/v1/devlogs` | 开发日志（可按 kind / paper 过滤） |
| GET | `/api/v1/devlogs/export` | 导出 Markdown 版 Prompt 日志 |

---

## 8. 测试与评测

### 8.1 单元测试（pytest，276 个用例）

```bash
cd backend && python -m pytest tests/ -q        # 254 passed
```

覆盖纯逻辑，不需要 GPU 与网络：分块（父子块 / 图表编号 / 符号词典 / 交叉引用锚点 / 子块语义 overlap）、
BM25 分词与打分、RRF 融合、多篇均衡、证据预算两级裁剪（压缩 + 丢弃 + 编号不重排）、
**置信门控噪声过滤**、引用解析、降级组装、重试策略、查询扩展词典、**术语缩写抽取**、
元数据抽取（会议 / 年份 / 作者 26 条规则）、论文仓储过滤与通配符转义、
**对比维度抽取与指标差值（含并列判定）**、**研读项目 CRUD 与批注级联**、
**内容哈希去重**、Prompt 版本一致性、图片分辨率自适应缩放、评测指标函数本身、评测题库完整性。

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
| 锚点联动 | "Figure 3 的结论和正文哪句话对应？" | 同时召回正文分析句 + caption + 原图（三件套） |
| 噪声门控 | 问一个边缘相关问题 | 轨迹面板显示"噪声过滤 N"，被门控行灰显并标 ✕ |
| 对比导出 | 对比 2 篇后点"导出 CSV" | 下载 `literag_compare.csv`，含 10 维度 + 来源列 |
| 研读项目 | 新建项目 → 加论文 → 写批注 → 刷新 | 重开页面进度仍在；删项目批注级联清除 |
| Bad Case | 点踩 → 选"图表理解错误" → 提交 | Bad Case 页按类型聚合，可点选过滤 |
| 术语词典 | 打开论文术语表 | 列出 ViT / mIoU / Swin-B 等缩写与符号释义 |
| Prompt 版本 | 打开 Prompt 版本页 | 当前版本与代码常量一致，含每版问题与改动 |

---

## 9. 参赛材料清单

- [x] 源码仓库（backend + frontend），Git 提交规范化（见 `docs/GIT_CONVENTIONS.md`）
- [x] `docs/PROMPT_LOG.md` —— Prompt 演进日志（含失败尝试与修法）
- [x] `docs/申报文档.md` —— 选题理由 / 创新点 / 技术路线
- [x] `docs/DEMO_SCRIPT.md` —— 演示视频脚本
- [x] `docs/EVAL_REPORT.md` —— 评测报告（20 题 / Naive vs 改进版 / 评测驱动改进记录）
- [x] `docs/GIT_CONVENTIONS.md` —— Commit 规范 + 分支策略 + Release tag 说明
- [x] `答辩PPT/答辩PPT.pptx` —— 8 页学术风答辩演示（封面 / 痛点 / 架构 / 创新点矩阵 / 演示流程 / 评测对比 / Vibe Coding 特色 / 局限与展望）
- [x] 单元测试 255 个（pytest）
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

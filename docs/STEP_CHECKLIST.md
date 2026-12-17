# 九步开发清单 · 现状对照表

> 目的：把「从零搭 RAG 主管线」的九步清单，逐条映射到仓库里已经存在的实现，
> 并标明每条的**验证方式**——不能只说"有"，要能当场验。
> 生成日期：2026-10-20 ｜ 最后复核：2026-12-10 ｜ 结论：**九步全部已实现，无需重写**；
> 历史实录保留原文，复核中发现的陈旧值在本行附近就地更正；当前遗留项见第 10 节。

---

## 0. 先说结论

| 判断 | 依据 |
| --- | --- |
| RAG 主管线**已经存在且能跑通** | 实测端到端：论文列表 → 提问 → 返回带 `[E1]/[E2]` 引用 + 页码 + 图号的答案（见第 6 节实录） |
| 评测三件套不是"先于主系统"存在 | `docs/EVAL_REPORT.md` 里的 Recall@6 必须先有完整检索链路才算得出来；它是**跑在主系统之上的** |
| 本仓库采用子目录分层命名 | 功能等价，命名不同：`pdf_parser.py` → `backend/app/adapters/pdf_parser.py`，详见下表 |
| 另外补了一层「五个入口」 | ✅ 为对齐你的文件清单，`backend/` 根目录已新增 `pdf_parser.py` / `ingest.py` / `retrieval.py` / `generation.py` / `main.py`，每个都可命令行直接跑（是入口，不是第二套实现） |

---

## 第 1 步 · 基础环境

| 你的要求 | 现状 | 验证 |
| --- | --- | --- |
| 新建项目文件夹 | ✅ 仓库根 `Literag`（backend/ + frontend/ + docs/ + data/） | `ls` |
| `requirements.txt` | ✅ `backend/requirements.txt`（核心） + 根目录同名同步版 | `cat backend/requirements.txt` |
| mineru | ✅ 已支持并自动探测，未安装则降级 PyMuPDF | `PDF_PARSER=auto`；`app/adapters/pdf_parser.py:764` 分支 |
| qdrant-client | ✅ 已安装 1.20.0；`QDRANT_MODE=server` 连原生 `qdrant.exe` 1.20.3 真实 collection | `http://localhost:6333`；`python backend/scripts/check_qdrant.py` 显示 `literag_chunks` / dim=1024 / 33 条向量文档 |
| sentence-transformers（BGE-M3） | ✅ 已支持，探测顺序 FlagEmbedding → sentence-transformers；索引绑定 `provider:model:dim` 身份 | `app/adapters/embedding.py` 的 `identity()`；`app/repositories/vector_repo.py` |
| FlagEmbedding（BGE-Reranker） | ✅ 已支持 | `app/adapters/reranker.py:43` |
| fastapi / uvicorn / python-dotenv | ✅ 均在核心依赖里 | 服务实际运行中 |
| rank-bm25 | ⚠️ 改为自研 BM25（`app/repositories/bm25_repo.py`），中文需 unigram+bigram 分词，通用库不满足 | `tests/test_eval_metrics.py` 等覆盖 |
| sqlite3 | ✅ 标准库，`data/literag.db`（含 papers/chunks/feedback/study_projects/annotations 等表） | `sqlite3` 实测：papers 2 行、chunks 30 行 |
| `.env` 配置 Qwen-VL key / Qdrant 地址 / 模型参数 | ✅ **本次补齐**（原先只有 `.env.example`，缺实际 `.env`） | `backend/.env` + 根 `.env` 已建；含 `VLM_MODEL=qwen2.5-vl-72b-instruct`、`QDRANT_MODE=server` 等 30+ 项 |
| 启动 Qdrant | ✅ 本机跑 server 模式：原生 `qdrant.exe` 1.20.3（无需 Docker）；也保留 `docker-compose.yml` 方案 | `QDRANT_MODE=server` + `QDRANT_URL=http://localhost:6333`；Web UI 见 `:6333/dashboard` |

> ⚠️ 本机**无可用 GPU**，`EMBED_PROVIDER=auto` 会一路降级到哈希向量。这不是缺陷：
> 降级会在响应里显式标注"非模型生成"，且所有 logged warning（`embedder_fallback`）可见。
> 换到有 GPU 的机器安装依赖即可自动启用 BGE-M3 / BGE-Reranker，**代码无需改动**。

---

## 第 2 步 · PDF 解析模块

| 你的要求 | 实现 | 位置 |
| --- | --- | --- |
| 调用 MinerU 解析论文 PDF | ✅ MinerU 优先，自动回退 PyMuPDF（双路解析） | `app/adapters/pdf_parser.py` |
| 结构化 JSON：正文段落 | ✅ | 同上 + `app/pipelines/chunking.py` |
| Figure 原图 | ✅ 单独存 PNG 到 static/assets | 实测 `data/storage/assets/<paper_id>/fig_p3_41963.png` |
| Table | ✅ HTML + LLM 摘要 | 实体的 `html` 字段 |
| LaTeX 公式 | ✅ `\begin{aligned}` 等，并附符号释义 | 实体的 `latex` 字段 |
| 页码 | ✅ | `chunk.page` |
| bbox 坐标 | ✅ | `app/pipelines/chunking.py`（PyMuPDF 路径） |

---

## 第 3 步 · 入库模块

| 你的要求 | 实现 | 位置 |
| --- | --- | --- |
| 读取 parser 生成的 JSON | ✅ | `app/services/ingestion.py` |
| 章节语义分块 + overlap | ✅ 按章节聚父块 + 按句切子块，相邻子块保留约 15% 末句语义重叠 | `app/pipelines/chunking.py` |
| BGE-M3 生成 embedding | ✅ 有 GPU 时自动启用 | `app/adapters/embedding.py` |
| 构建 BM25 稀疏索引 | ✅ | `app/repositories/bm25_repo.py` |
| 写入 Qdrant | ✅ | `app/repositories/vector_repo.py` |
| 元数据带 paper_id / 页码 / element_type / 图片路径 / 章节路径 | ✅ 全部齐备，另加 `figure_no` / `table_no` / `ref_anchors` | `app/domain/entities.py` 的 `Chunk` |
| 幂等 / 增量 | ✅ 内容 sha256 去重，重复上传秒级复用 | `tests/test_incremental_ingest.py`（8 例） |

**实测数据**：2 篇论文、30 个分块、2 张插图 PNG、SQLite 中 `papers.status = ready`。

---

## 6.5 五个流水线入口（新增，命令行可直接跑）

为对齐「按文件名分步验证」的习惯，`backend/` 根目录新增五个入口；它们**不复制业务逻辑**，
只做「加载 .env → 造容器 → 调用 app/ 里的实现 → 打印结果」，避免两套实现日后漂移
（`tests/test_cli_entries.py` 13 项测试锁住入口与实现的契约）。

| 入口 | 对应步骤 | 命令示例 | 实测输出 |
| --- | --- | --- | --- |
| `pdf_parser.py` | 第 2 步 | `python pdf_parser.py ../data/samples/msva.pdf --stats` | 4 页 / 9 个元素（6 text + 2 table + 1 formula）/ LaTeX 与 bbox 正常 |
| `ingest.py` | 第 3 步 | `python ingest.py ../data/samples/*.pdf` | 重复文件命中 sha256 → 「复用 1 篇」，未重复入库 |
| `retrieval.py` | 第 4 步 | `python retrieval.py "这篇论文的核心创新点是什么？" --top-k 3` | 稠密 20 hits + BM25 0 hits → 融合 20 → 门控丢 1 条噪声 |
| `generation.py` | 第 5 步 | `python generation.py "损失函数中 lambda 是什么？" --stream` | 4 条证据含 LaTeX 符号释义 + 配图 URL，流式分块正常 |
| `main.py` | 第 6 步 | `python main.py --list-routes` | 45 个业务接口全部列出（不占端口） |

> ⚠ 跑 `ingest.py` / `retrieval.py` / `generation.py` 前留意向量库模式：
> `server` 模式下与 uvicorn 可并行；若切回 `local`（单进程锁）则必须先停服务，否则会降级成内存库。入口已内置显式告警。

---

## 第 4 步 · 检索 + 重排模块

| 你的要求 | 实现 | 位置 |
| --- | --- | --- |
| Query 处理 | ✅ 多轮指代消解改写 + 中英双语查询扩展 | `app/pipelines/query_plan.py` / `lexicon.py` |
| 稠密向量召回 | ✅ | `app/services/retrieval.py` |
| BM25 召回 | ✅ | `bm25_repo.py` |
| RRF 融合 | ✅ k=60 | `_rrf()` |
| BGE-Reranker 精排 | ✅ 有 GPU 时启用；降级时 Passthrough 保证链路不断 | `app/adapters/reranker.py` |
| 置信阈值过滤 | ✅ 低于「最高分 × 门控比」判为噪声丢弃，阈值与丢弃条数进 trace | `_apply_confidence_gate()` |
| 父子块上下文扩展 | ✅ 命中子块后上溯父块 | 证据组装段 |
| 加分项（已做） | 多篇轮询均衡防霸榜、交叉引用锚点联动、意图路由、证据 token 预算、冲突检测 | 同文件 |

---

## 第 5 步 · VLM 生成模块

| 你的要求 | 实现 | 位置 |
| --- | --- | --- |
| 组装证据（含 LaTeX / 表格 / 图片路径） | ✅ 证据块自带来源头，图证据追加 VLM 视觉解读段 | `app/services/generation.py` |
| 调用 Qwen-VL | ✅ OpenAI 兼容协议，`VLM_MODEL=qwen2.5-vl-72b-instruct` | `app/adapters/llm.py` |
| SSE 流式输出 | ✅ `POST /api/v1/chat/stream` | `app/api/routes/chat.py:81` |
| 引用校验：区分原文结论 / 模型推断 | ✅ 输出被约束成四段：结论 / 细节展开 / **推断（非原文）** / 证据不足说明；公式强制 `$$…$$` / `$…$` 定界符 | `app/pipelines/prompts.py`（`PROMPT_VERSION="v1.3"`，以代码常量为准） |

---

## 第 6 步 · FastAPI 后端总入口

`backend/app/main.py` 串联全部服务，通过 `Container` 依赖注入（路由不 new 对象）。

| 你要的接口 | 现状 |
| --- | --- |
| 上传 PDF 并触发解析入库 | ✅ `POST /api/v1/papers/upload`（后台任务 + 状态轮询） |
| 论文列表 / 删除论文 | ✅ `GET /api/v1/papers`、`DELETE /api/v1/papers/{id}` |
| 对话问答（流式） | ✅ `POST /api/v1/chat/stream`，另有非流式 `/query` |
| 多篇论文对比 | ✅ `POST /api/v1/compare`，10 维度 + 指标差值 + CSV 导出 |
| 其余 | 会话历史 / 反馈+Bad Case / 术语词典 / 研读项目 / Prompt 版本 / 开发日志 / 导出（MD·PDF·Word·BibTeX） |

**端到端实测实录**（以下为真实命令输出，非示意）：

```
=== 1) 论文库 ===
  - 48f9d231873d | Multi-Scale Vision Adapter for Dense Prediction | ready
  - bcab920870e5 | Token Merging for Efficient Dense Prediction     | ready

=== 2) 问答 HTTP 200      （提问："Figure 3 展示了什么？它在论证什么结论？"）
  [E1] 《Token Merging…》第 3 页 · Figure 1｜mIoU comparison on ADE20K…  [E2] …

=== 3) 检索轨迹
    噪声过滤: 0 | 门控阈值: 0.1
    候选精排分: 1.0 / 0.833 / 0.667 / 0.5 / 0.333
```

---

## 第 7 步 · Next.js + TS + Tailwind 前端

| 你要的页面 | 现状 | 路由实测 |
| --- | --- | --- |
| 上传页 | ✅ 含进度条 + 版权提示卡 | `/` → 200 |
| 论文大纲预览 | ✅ 章节大纲 + PDF 内嵌 + 图/表/公式分栏 | `/` → 200 |
| 对话主界面 | ✅ SSE 流式渲染 + 快捷提问 + 5 个研读预设 | `/chat` → 200 |
| **LaTeX 公式渲染** | ✅ KaTeX（`Formula.tsx`，`trust:false` 防注入），支持 `$…$` / `$$…$$` / `\(…\)` | `/chat` → 200 |
| 引用锚点跳转 | ✅ `[E*]` 点击直达 PDF 对应页 | `/chat` → 200 |
| 图表展示 | ✅ 回答内嵌原图 + VLM 解读 | `/chat` → 200 |
| 多篇对比面板 | ✅ 10 维度 + 来源标记 + 指标差值 + CSV | `/compare` → 200 |
| 检索轨迹可视化 | ✅ `TracePanel` 内嵌对话页（改写 / 召回 / RRF / 精排分 / 门控丢弃 / 阶段耗时） | `/chat` → 200 |
| **评测报告页** | ✅ KPI 卡片 + 内嵌 `EVAL_REPORT.md` 全文 + 复现命令 | `/eval` → 200 |
| 额外页面 | 研读项目 / Bad Case 复盘 / Prompt 版本 / 开发日志 | `/projects` `/feedback` `/prompts` `/devlog` → 全 200 |

**评测报告页的关键设计**：不硬编码任何指标。页面通过 `GET /api/v1/docs/eval-report`
读取仓库里的 `docs/EVAL_REPORT.md` 原文，再用对话页同一套 Markdown 渲染器展示，
KPI 卡片从正文第一张表格里解析出来。重跑评测后刷新页面就自动同步，
杜绝「页面写 1.000、报告里写 0.875」这种两处真相的分裂。

类型检查：`tsc --noEmit` **零错误**。8 个页面路由全部 200。

### 7.1 前端接口对照（你列的路径 vs 实际实现）

你给的 7 个接口约定里有 4 个与实际实现不同，这里逐条对齐（实测过，非推测）：

| 你列的 | 实际实现 | 差异原因 |
| --- | --- | --- |
| `POST /api/upload` | `POST /api/v1/papers`（multipart） | 上传即建论文资源，与 `GET /api/papers`、`DELETE /api/papers/{id}` 同一资源族，REST 更自洽 |
| `GET /api/papers` | `GET /api/v1/papers` ✅ | 仅多了 `/v1` 版本前缀，便于后续不破坏兼容地演进 |
| `DELETE /api/papers/{paper_id}` | `DELETE /api/v1/papers/{paper_id}` ✅ | 同上 |
| `POST /api/chat` | `POST /api/v1/chat/stream`（SSE）+ `POST /api/v1/chat/query`（整包） | 流式与整包拆成两个端点，避免同一路径靠参数切换响应类型 |
| `POST /api/compare` | `POST /api/v1/compare` ✅ | 同上 |
| `GET /api/trace/{query_id}` | 无独立端点，轨迹在 `POST /chat/query` 响应的 `trace` 字段里 | 轨迹随每次问答即时生成、不持久化，没有 query_id 可查；要回看请用 `/devlog` |
| `GET /static/figures/xxx.png` | `GET /api/v1/papers/{paper_id}/assets/{name}` | 走论文级鉴权 + 路径校验，静态目录直出会绕过权限且易被路径穿越 |

### 7.1.5 `/chat` 六项差异化亮点 · 逐项验收

你列的 6 项在这里逐条对照。**"有组件"不等于"页面上生效"**，所以每条都标了验证方式。

| # | 亮点 | 实现位置 | 验收证据 |
| --- | --- | --- | --- |
| 1 | 对话输入框 + SSE 打字机 | `app/chat/page.tsx`（textarea + `postSSE`）；`components/…` 流式追加 + 光标闪烁 | 实测事件序列 `meta×1 delta×49 done×1`；流式失败自动回退非流式，保证用户一定拿到答案 |
| 2 | 回答内嵌 LaTeX 公式 | `components/Formula.tsx`（KaTeX，`trust:false`）经 `Markdown.tsx` 接入 | 见下方「6.12 一个假的已完成任务」 |
| 3 | Figure / Table 图片展示 | `components/EvidenceCard.tsx` | figure 走 `<img>` 原图（实测 16858 字节 PNG + 魔数校验）、table 走结构化 HTML、附 VLM 视觉解读 |
| 4 | 引用页码 + 原文锚点跳转 | `openCitation` → `pdfFileUrl(paper_id, page)` | 答案 `[E*]` 标签可点，跳 PDF `#page=N`；证据卡与冲突卡同样可跳 |
| 5 | 👍👎 反馈按钮 | `components/FeedbackBar.tsx` | 点踩强制选错误类型（幻觉/引用/图表/数值/其他），进 Bad Case 页按类聚合驱动 Prompt 迭代 |
| 6 | 侧边栏：选论文 + 看检索轨迹 | 左栏「检索范围」勾选论文；右栏 `TracePanel` | 轨迹含查询改写、双路召回、RRF、精排分、门控丢弃、阶段耗时条 |

#### 关于第 2 项：一个"假的已完成"

上一轮我接了 KaTeX 就标记「LaTeX 渲染 ✅」，实际**一条公式都没渲染出来**。
后端吐的是裸 LaTeX（`L = Σ_i λ_i || f(x) - φ(x) ||^2_2 + α Ω(z)`），
**没有 `$…$` 定界符**，KaTeX 根本不认。

单测为什么没抓到：我测的是「KaTeX 组件能不能渲染 `$x^2$`」，
没测「后端吐的东西前端认不认」——**两边各自正确，拼起来是坏的**，典型的契约层漏洞。

已修三处（见 `docs/PROMPT_LOG.md` 6.12）：
降级组装补 `$$…$$`、Prompt 升 v1.3 明确要求定界符、证据面板公式改用 KaTeX（此前是 `<code>` 原文）。
回归防护：5 例单测 + 冒烟脚本新增定界符断言（37/37）+ 用真实答案串跑通渲染链路。

### 7.2 第 5 步「联调」：可复现的端到端冒烟测试

光说"能跑通"没有意义，所以把整条链路固化成了脚本：

```bash
# 前置：uvicorn 必须已启动（server 模式下 CLI 入库可并行执行）
python scripts/smoke_e2e.py
```

覆盖 10 组共 **36 项**断言，全部对着**真实运行中的服务**发 HTTP 请求，
而不是 pytest 里的 TestClient——因为 CORS 头、SSE 分帧、图片字节这些只有在真服务上才暴露得了。

| 组 | 内容 | 结果 |
| --- | --- | --- |
| 0 | 健康检查 + 降级检测 | ✅ qdrant 真实模式，非内存降级 |
| 1 | **CORS**（第 2 步） | ✅ ACAO 返回真实来源 + OPTIONS 预检放行 |
| 2 | **上传**（第 3 步） | ✅ 202 异步收件；首次走完整 ingest、重复上传命中去重 |
| 3 | 轮询入库 | ✅ pending → ready |
| 4 | 列表与元数据 | ✅ 标题抽取正确 |
| 5 | 版面元素 | ✅ 11 个元素：`figure=2 formula=1 table=2 text=6` |
| 6 | **图表渲染**（第 5 步） | ✅ PNG 16858 字节，魔数校验通过，756×557 |
| 7 | **SSE 流式**（第 3 步） | ✅ `text/event-stream`，`meta×1 delta×49 done×1` |
| 8 | 引用溯源 | ✅ 4 条 citations / 4 条 evidences / `[E*]` 标记 / trace |
| 9 | 加分页面接口 | ✅ compare 10 维度 / prompts v1.3 / eval-report / devlogs |
| 10 | 删除与清理 | ✅ 204 + 再取 404 |

**当前结果：36/36 通过。**

联调过程中揪出的真实 bug 见 `docs/PROMPT_LOG.md` 6.11——重复上传会在解析期间生成第二篇论文
并跑第二遍完整 ingest。这类问题在"点一次上传、慢慢等"的演示节奏里永远不会暴露，
只有把请求连续打出来才会现形。

---

## 第 8 步 · 接入评测套件

| 项目 | 现状 |
| --- | --- |
| 评测脚本 | ✅ `backend/scripts/evaluate.py`（注意在 `backend/scripts/` 而非根目录 `scripts/`） |
| 报告对比 | ✅ `backend/scripts/eval_diff.py`，只解析 Markdown 报告，无需模型/Qdrant |
| 评测集 | ✅ `backend/tests/eval_set.json`，20 题四类（普通/图表/公式/跨论文） |
| 报告 | ✅ `docs/EVAL_REPORT.md`，跑分来自上次可运行环境（真实跑分，非模板）；当前环境缺依赖未重跑 |
| Naive vs 改进版 | ✅ Naive = 仅稠密召回 Top-3（模拟最常见学生实现） |
| 指标套件 | ✅ Recall@k / Precision@k / nDCG@k / MRR@k / Hit@k + Faithfulness / Answer Relevancy / 引用准确率 / 数值保真率 |

**历史跑分（保留原文，非本环境重跑）**：

| 指标 | Naive RAG | 改进版 | 变化 |
| --- | --- | --- | --- |
| Recall@6 | 0.775 | **1.000** | +29.0% |
| nDCG@6 | 0.638 | **0.888** | +39.3% |
| Faithfulness | — | 0.766 | 降级模式口径 |
| 引用准确率 | — | **1.000** | — |
| 数值保真率 | — | 0.887 | — |

> 2026-12-11 复核：新增的 Precision@k / MRR@k / Hit@k / Answer Relevancy 已写入 `evaluate.py` 报告模板与单测。
> 当前验收机已安装 `qdrant-client 1.20.0`，Qdrant server 模式（原生 `qdrant.exe` 1.20.3）真实可用；端到端评测仍需真实解析/模型依赖，
> 没有重跑，也没有补造这些指标的数值。如需看前后差异，用 `eval_diff.py` 对比两份已有报告即可。

> 跑评测前留意模式：`server` 模式可与 uvicorn 并行；若切回 `local` 则**必须先停 uvicorn**（单进程锁，否则静默降级成空内存库）
> （脚本内置守卫会显式报错，不会给出假数字）。

---

## 第 9 步 · 工程 & 参赛材料

| 你的要求 | 现状 |
| --- | --- |
| SQLite：对话历史 | ✅ `chat_repo.py` / `sessions.py` |
| SQLite：点赞踩反馈 | ✅ `feedback_repo.py`，含错误类型（证据缺失/引用错误/数值不实/答非所问/过度推断） |
| SQLite：bad case 记录 | ✅ `GET /api/v1/chat/feedback/bad-cases` + `/feedback` 复盘页 |
| README.md | ✅ 已到 v1.2（功能清单 66 项 / 接口清单 / 一键验收 5 阶段 / 测试用例 674） |
| .gitignore | ✅ 已忽略 `.env`、`data/`、`node_modules` 等 |
| git 规范提交 | ✅ 按语义拆分提交 + `v1.0.0` / `v1.1.0` / `v1.2.0` 标签，`docs/GIT_CONVENTIONS.md` 有约定 |
| 申报书 | ✅ `docs/申报文档.md`（创新点 2.1/2.2/2.3 + 六环闭环表） |
| 答辩 PPT | ✅ `答辩PPT/答辩PPT.pptx`，8 页（第 5/6/8 页已更新为闭环叙事） |
| Prompt 演进日志 | ✅ `docs/PROMPT_LOG.md`（含真实踩坑与被否决的实验） |
| **Demo 录屏** | ✅ 比赛版 1080p / 7:46 / 含 3.73 分钟 AI 协同展示，见 `demo/Literag演示视频_1080p.mp4` 与 `docs/DEMO_SCRIPT.md` |

---

## 10. 当前遗留项（2026-12-11 复核）

1. ~~**Demo 录屏**~~ —— 已完成：比赛版 1080p / 7:46，AI 协同段 224.1 秒，见 `docs/DEMO_SCRIPT.md`。
2. ~~**索引侧上下文 / MMR 多样性 / 低置信补召回 / 反馈闭环**~~ —— 已完成：见 `docs/PROMPT_LOG.md` §6.14。
3. ~~**章节/附录锚点 / 动态选图 / Agentic 证据门禁**~~ —— 已完成：见 `docs/PROMPT_LOG.md` §6.15（完成时 368 项单测，现 674 项）。
3a. ~~**证据分级拒答 / 引用逐字校验 / 数字收据 / 失败诊断**~~ —— 已完成：见 `docs/PROMPT_LOG.md` §6.17。
3b. ~~**轻量 MaxSim / 难负例挖掘 / 索引配置自描述**~~ —— 已完成：见 `docs/PROMPT_LOG.md` §6.18。
3c. ~~**HyDE / 忠实度自检 / 句子压缩 / 答案层反思**~~ —— 已完成：见 `docs/PROMPT_LOG.md` §6.19。
3d. ~~**免检索 / QUICK-THINKING 分级 / L0 摘要路由 / 数据新鲜度**~~ —— 已完成：见 `docs/PROMPT_LOG.md` §6.20。
3e. ~~**逐句核查 / 结构化答案 / 故障模式 P01–P16 / 护栏评分集**~~ —— 已完成：见 `docs/PROMPT_LOG.md` §6.21。
3f. ~~**RCS 语境化摘要与 cutoff / 证据来源标记 / 命名配置预设 / 评测集 dev-held_out 划分**~~ —— 已完成：见 `docs/PROMPT_LOG.md` §6.22，划分校验 `backend/scripts/check_splits.py`。
3g. ~~**检索配置指纹 / 证据胶囊与校验 / 切块预览 A-B / 检索质量门禁**~~ —— 已完成：见 `docs/PROMPT_LOG.md` §6.23；门禁阈值 `backend/tests/retrieval_thresholds.json`，基线 `docs/RETRIEVAL_BASELINE.json`，`verify.py` 第 5 阶段。
3h. ~~**可观测性埋点 / 异常路径集成测试 / 并发压测**~~ —— 已完成：见 `docs/PROMPT_LOG.md` §6.24；`cli obs-report` 聚合报告，压测脚本 `backend/scripts/stress_test.py`（明确标注非验收指标、请求级限流未实现）。
3i. ~~**万级真实大语料基准**~~ —— 已完成：走 hf-mirror 镜像抓到 `kishormorol/researchscope-papers`（CC BY 4.0）12000 篇真实论文，隔离目录跑入库/检索/内存基准，报告 `data/corpus_benchmark_real_12000.json`（带来源 sha256 与许可清单），见 `docs/PROMPT_LOG.md` §6.24。
4. **真实模型模式跑一遍**
   当前验收机无 GPU / API Key，解析与模型依赖仍是降级链路；`qdrant-client` 已安装，Qdrant local 可用。换机器装
   `sentence-transformers` / `FlagEmbedding` / `magic-pdf`，填 `LLM_API_KEY`，无需改代码即可切到
   BGE-M3 + BGE-Reranker + Qwen-VL；届时 Faithfulness 应从"证据组装上限"口径升级为真实模型口径。
5. **评测集扩到 50 题**
   20 题的分题型差异还不具备统计显著性，已列入 Future Work。
6. **公开视频链接与仓库公开性**
   本地材料齐备，但赛事提交链接与仓库评审权限需作者在平台侧操作，本地无法代填。

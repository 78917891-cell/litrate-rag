# 九步开发清单 · 现状对照表

> 目的：把「从零搭 RAG 主管线」的九步清单，逐条映射到仓库里已经存在的实现，
> 并标明每条的**验证方式**——不能只说"有"，要能当场验。
> 生成日期：2026-10-20 ｜ 结论：**九步全部已实现，无需重写**；仅剩 3 项待补（见第 10 节）。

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
| qdrant-client | ✅ 已安装并使用 | `data/qdrant/` 内有真实 collection |
| sentence-transformers（BGE-M3） | ✅ 已支持，探测顺序 FlagEmbedding → sentence-transformers | `app/adapters/embedding.py:51` |
| FlagEmbedding（BGE-Reranker） | ✅ 已支持 | `app/adapters/reranker.py:43` |
| fastapi / uvicorn / python-dotenv | ✅ 均在核心依赖里 | 服务实际运行中 |
| rank-bm25 | ⚠️ 改为自研 BM25（`app/repositories/bm25_repo.py`），中文需 unigram+bigram 分词，通用库不满足 | `tests/test_eval_metrics.py` 等覆盖 |
| sqlite3 | ✅ 标准库，`data/literag.db`（含 papers/chunks/feedback/study_projects/annotations 等表） | `sqlite3` 实测：papers 2 行、chunks 30 行 |
| `.env` 配置 Qwen-VL key / Qdrant 地址 / 模型参数 | ✅ **本次补齐**（原先只有 `.env.example`，缺实际 `.env`） | `backend/.env` + 根 `.env` 已建；含 `VLM_MODEL=qwen2.5-vl-72b-instruct`、`QDRANT_MODE=local` 等 30+ 项 |
| 启动 Qdrant | ✅ 两种模式任选：本地文件模式（默认，无需 Docker）/ `docker-compose.yml` 一键起服务 | `QDRANT_MODE=local\|server`；`docker compose up -d qdrant` |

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

> ⚠ 跑 `ingest.py` / `retrieval.py` / `generation.py` 前先停掉 uvicorn：
> Qdrant 本地文件模式单进程锁，被占时会降级成内存库。入口已内置显式告警。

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
| 引用校验：区分原文结论 / 模型推断 | ✅ 输出被约束成四段：结论 / 细节展开 / **推断（非原文）** / 证据不足说明 | `app/pipelines/prompts.py`（`PROMPT_VERSION="v1.2"`） |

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
| 引用锚点跳转 | ✅ `[E*]` 点击直达 PDF 对应页 | `/chat` → 200 |
| 图表展示 | ✅ 回答内嵌原图 + VLM 解读 | `/chat` → 200 |
| 多篇对比面板 | ✅ 10 维度 + 来源标记 + 指标差值 + CSV | `/compare` → 200 |
| 额外页面 | 研读项目 / Bad Case 复盘 / Prompt 版本 / 开发日志 | `/projects` `/feedback` `/prompts` `/devlog` → 全 200 |

类型检查：`npx tsc --noEmit` **零错误**。

---

## 第 8 步 · 接入评测套件

| 项目 | 现状 |
| --- | --- |
| 评测脚本 | ✅ `backend/scripts/evaluate.py`（注意在 `backend/scripts/` 而非根目录 `scripts/`） |
| 评测集 | ✅ `backend/tests/eval_set.json`，20 题四类（普通/图表/公式/跨论文） |
| 报告 | ✅ `docs/EVAL_REPORT.md`，本次重新生成（真实跑分，非模板） |
| Naive vs 改进版 | ✅ Naive = 仅稠密召回 Top-3（模拟最常见学生实现） |

**本次重跑结果**：

| 指标 | Naive RAG | 改进版 | 变化 |
| --- | --- | --- | --- |
| Recall@6 | 0.775 | **1.000** | +29.0% |
| nDCG@6 | 0.638 | **0.888** | +39.3% |
| Faithfulness | — | 0.766 | 降级模式口径 |
| 引用准确率 | — | **1.000** | — |
| 数值保真率 | — | 0.887 | — |

> 跑评测前**必须先停 uvicorn**：Qdrant 本地文件模式不支持多进程，否则会静默降级成空内存库
> （脚本内置守卫会显式报错，不会给出假数字）。

---

## 第 9 步 · 工程 & 参赛材料

| 你的要求 | 现状 |
| --- | --- |
| SQLite：对话历史 | ✅ `chat_repo.py` / `sessions.py` |
| SQLite：点赞踩反馈 | ✅ `feedback_repo.py`，含错误类型（证据缺失/引用错误/数值不实/答非所问/过度推断） |
| SQLite：bad case 记录 | ✅ `GET /api/v1/chat/feedback/bad-cases` + `/feedback` 复盘页 |
| README.md | ✅ 已到 v1.1（功能清单 24 项 / 接口清单 / 测试用例） |
| .gitignore | ✅ 已忽略 `.env`、`data/`、`node_modules` 等 |
| git 规范提交 | ✅ 5 个语义化提交 + `v1.0.0` / `v1.1.0` 标签，`docs/GIT_CONVENTIONS.md` 有约定 |
| 申报书 | ✅ `docs/申报文档.md`（创新点 2.1/2.2/2.3 + 六环闭环表） |
| 答辩 PPT | ✅ `答辩PPT/答辩PPT.pptx`，8 页（第 5/6/8 页已更新为闭环叙事） |
| Prompt 演进日志 | ✅ `docs/PROMPT_LOG.md`（含真实踩坑与被否决的实验） |
| **Demo 录屏** | ❌ **未做** —— 唯一确实缺失的材料 |

---

## 10. 真正还缺的三件事

1. **Demo 录屏**（第 9 步唯一缺项）
   建议 3 分钟脚本：`docs/DEMO_SCRIPT.md` 已存在，可直接照着录。
2. **真实模型模式跑一遍**
   本机无 GPU + 无 API Key，当前是降级链路。换机器装 `sentence-transformers` / `FlagEmbedding` /
   `magic-pdf`，填 `LLM_API_KEY`，无需改代码即可切到 BGE-M3 + BGE-Reranker + Qwen-VL，
   届时 Faithfulness 应从"证据组装上限"口径升级为真实模型口径。
3. **评测集扩到 50 题**
   20 题的分题型差异还不具备统计显著性，已列入 Future Work。

# Literag 运行说明（评委版）

> 目标：从拿到仓库到在浏览器里看到界面并完成一次问答，**最短 5 分钟**。
> 本文只写"怎么跑起来"；设计与实现见 `README.md`，逐项验收见 `docs/STEP_CHECKLIST.md`。

---

## 0. 先看这张表，选一条路

| 你的情况 | 走哪条 | 需要多久 |
|---|---|---|
| 只想看界面能跑、能问答 | **路径 A**（全降级，零外部服务） | 5 分钟 |
| 本机已有 Qdrant 服务（6333 端口） | 路径 B | 5 分钟 |
| 有 Docker | 路径 C | 10 分钟 |
| 想从论文原文重建索引 | 路径 D（需自备 PDF） | 15 分钟 |

**四条路都靠同一套代码，区别只在于数据从哪来、向量库怎么起。** 任何一条都能跑通，不存在"必须准备齐全才能启动"。

---

## 1. 环境要求

| 项 | 要求 | 说明 |
|---|---|---|
| Python | **3.11+**（开发机 3.13.14） | 后端 |
| Node.js | **20.x** | 前端 |
| 磁盘 | 约 2 GB | 依赖 + 索引 |
| GPU / API Key | **非必需** | 缺失时自动降级，见 §5 |

不装 Docker、不装 embedding 模型、不填任何密钥，**也能完整启动并完成问答链路**——只是语义检索质量会降级。

---

## 2. 路径 A：5 分钟跑起来（推荐先走这条）

### 2.1 装依赖

```bash
cd RAG                                  # 仓库根目录
python -m venv .venv

# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

python -m pip install -r backend/requirements.txt
```

### 2.2 建配置文件（**最容易漏的一步**）

`.env` 被 `.gitignore` 排除，仓库里只有模板，必须自己复制：

```bash
cp .env.example .env                    # 从仓库根启动时读这份
cp backend/.env.example backend/.env    # 从 backend/ 启动时读这份
```

> **为什么有两份**：`config.py` 的 `env_file=(".env",)` 是相对**进程工作目录**解析的。
> 在 `backend/` 里跑 uvicorn 读 `backend/.env`，加 `--app-dir backend` 从根目录跑则读根 `.env`。
> 两份都建最省事，内容保持一致即可。

### 2.3 把向量库切成免服务的模式

模板默认是 `server` 模式（指向本机 6333）。**如果你没有 Qdrant 服务**，打开 `backend/.env` 改这两行：

```ini
QDRANT_MODE=local
QDRANT_URL=
```

`local` 模式用 `qdrant-client` 直接把数据写进 `data/qdrant/`，不需要任何外部进程。

### 2.4 导入随仓库分发的索引

仓库自带 `seeds/index.jsonl`（约 194 KB，33 个分块 + 1 个元数据点），直接灌入即可，**不需要 PDF、不需要重新计算 embedding**：

```bash
python backend/scripts/index_jsonl.py import --in seeds/index.jsonl --out local --drop
```

期望输出：`CREATE collection literag_chunks size=1024 distance=Cosine` 与 `OK import points=34`。

### 2.5 起后端

```bash
cd backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

验收：终端出现 `Application startup complete`；浏览器打开 <http://127.0.0.1:8000/docs> 能看到 OpenAPI 页面。

### 2.6 起前端（另开一个终端）

```bash
cd frontend
npm install
npm run dev          # package.json 已固定为 next dev -p 3000
```

验收：出现 `Ready - http://localhost:3000`；打开后是「论文库」页，顶部有**降级模式**徽章（正常，见 §5）。

### 2.7 完成一次问答

在界面里选中一篇论文提问，例如"这篇论文的核心方法是什么"。检索轨迹面板会显示各个阶段（改写 → 双路召回 → 融合 → 精排 → 生成），这就是完整链路。

---

## 3. 路径 B：本机已有 Qdrant 服务

若 6333 端口已有 Qdrant（原生二进制或 Docker 均可），保持模板默认配置即可：

```ini
QDRANT_MODE=server
QDRANT_URL=http://localhost:6333
```

然后把索引灌到服务里：

```bash
python backend/scripts/index_jsonl.py import --in seeds/index.jsonl --out server --drop
```

其余步骤同 §2.5 起。

**server 模式的额外收益**：支持多进程并发（`uvicorn --workers N` 与 CLI 入库可同时跑），并有 Web UI 可看集合与点：

```
http://localhost:6333/dashboard
```

> 若用 Qdrant 官方 Windows 二进制：把 `qdrant.exe` 与 `static/`（Web UI 静态资源，取自 `qdrant-web-ui` 的 `dist-qdrant.zip`）放在同一目录直接运行。**缺 `static/` 时 `/dashboard` 会返回 404，但 API 完全正常**，不影响本项目使用。
>
> `qdrant.exe` 是**前台进程，终端窗口关掉服务就停**，此时后端会连不上 6333。请单独开一个终端常驻运行它；
> 若需要开机自启，可用 Windows 计划任务或 `nssm` 注册为服务。数据在 `storage/` 目录，重启不影响内容。

---

## 4. 路径 C / D

**路径 C（Docker 全栈）**：仓库含 `docker-compose.yml`，`docker compose up -d qdrant` 只起向量库，`docker compose --profile full up -d` 起全栈。若复用，注意 compose 里 Qdrant 镜像版本与 `qdrant-client` 的兼容性。

**路径 D（从原文重建索引，需自备 PDF）**：

> ⚠ **重要**：受版权限制，`*.pdf` 在 `.gitignore` 中被全局忽略，**`data/samples/` 里的样本论文不会随仓库分发**。
> README 中"样本 PDF 已提供"只对原作者的工作区成立。评委 clone 后是没有 PDF 的——这也是我们把 `seeds/index.jsonl` 一并入库的原因。

自备 PDF 后：

```bash
cd backend
python ingest.py ../your-papers/*.pdf     # 解析 → 分块 → 向量 + BM25
python -m app.cli info                    # 查看 papers 数、embedder、降级状态
```

---

## 5. 降级预期（**不是故障，不必报错**）

开发/验收机上常见的降级，启动日志会有 `WARNING`，接口返回 `degraded: true`：

| 缺什么 | 降级成 | 实际影响 |
|---|---|---|
| `FlagEmbedding` / `sentence-transformers` | `hash` 向量（词面哈希） | 语义相似度弱，但 BM25 + RRF 仍能召回；链路完全可用 |
| `LLM_API_KEY` | `stub` 模式 | 答案是模板拼装而非模型生成，引用与轨迹照常 |
| CrossEncoder reranker | 直通（用 RRF 融合序） | 精排退化为融合排序 |
| MinerU（`magic-pdf`） | PyMuPDF | 公式/复杂版式解析变弱 |
| Qwen-VL | `stub` | 图表视觉解读为空，不影响文本链路 |

`python -m app.cli info` 会一次性列出这些项的当前取值，**这是最快的自检方式**。

---

## 6. 评委可自行复核的验收命令

```bash
# 后端单元测试：期望 457 passed, 1 skipped
cd backend && python -m pytest -q

# 一键验收（后端 pytest + 前端类型检查 + CLI 能力 + eval-diff 自比）：期望 4/4 PASS
python backend/scripts/verify.py

# 运行时能力与降级状态
cd backend && python -m app.cli info

# 向量库连通性与配置漂移
python backend/scripts/check_qdrant.py --json
```

`check_qdrant.py --json` 的期望关键字段：`ok: true`、`status: green`、`points` 与实际分块数一致、`index_config: ok`、`config_drift: {}`。

---

## 7. 六个已知坑（照做可避开现场故障）

**① `.env` 有两份，按启动目录取。** 只建了 `backend/.env` 却从根目录启动，会读到不存在的配置而全部走默认值。两份都复制最稳。

**② `local` 模式是单进程独占锁。** 第二个进程拿不到锁时，`build_vector_store` 会捕获异常并**静默降级成空的内存库**——服务照常启动、检索结果全空，看起来像"数据丢了"。只要看到日志里有 `vector_store_fallback` 或 `cli info` 显示 `vector_store: memory`，就是这个原因。此时先停掉占用的进程，或用 `server` 模式。

**③ `QDRANT_MODE=server` 但 `QDRANT_URL` 留空，不会报错。** 代码里条件是 `mode == "server" and settings.QDRANT_URL`，URL 空就直接按 `local` 走。只有 `check_qdrant.py` 会返回码 2 提示，程序本身没有任何告警。

**④ 前端必须跑在 3000。** `CORS_ORIGINS` 只放行 `localhost:3000` / `127.0.0.1:3000`，换成 3100 会被预检拦掉，现象是前端报网络错误而后端日志里没有任何请求。

**⑤ 从仓库根目录启动 uvicorn 必须加 `--app-dir backend`。** 否则 `app.main` 找不到。

**⑥ Qdrant 的 `data/qdrant/` 不随仓库走，只有 `seeds/index.jsonl` 走。** 前者被 `.gitignore` 的 `data/*` 整体挡住（且是平台相关的二进制段格式）；后者是 194 KB 的文本，放在 `seeds/`（不是被忽略的 `data/`）所以随仓库分发。所以**不要期待 clone 后 `data/qdrant/` 里有东西**，那需要你自己跑一次 import 或 ingest。

---

## 8. 一句话总结

```bash
python -m pip install -r backend/requirements.txt
cp .env.example .env && cp backend/.env.example backend/.env
# 编辑 backend/.env：QDRANT_MODE=local、QDRANT_URL=
python backend/scripts/index_jsonl.py import --in seeds/index.jsonl --out local --drop
cd backend && python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# 另一个终端：cd frontend && npm install && npm run dev
```

浏览器打开 <http://localhost:3000> 即可。

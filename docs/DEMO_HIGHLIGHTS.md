# 答辩 / 演示视频 · 三大高光模块展示脚本

> 给现场答辩和演示视频用的，挑了 3 个模块讲。算法上有深度，工程上能自证，跑起来够稳。
> 里面的命令和输出都在 2026-12-15 用项目的 `.venv` 实跑过，数字是跑出来的，不是编的。
> 现场一定用 `RAG/.venv/Scripts/python.exe`。系统 python 没装 pydantic，会直接报缺模块。

---

## 0. 三条不能讲错的地方（先看，省得现场翻车）

| 说法 | 实际情况 | 现场怎么讲 |
| --- | --- | --- |
| **MaxSim 和 ColBERT** | `maxsim.py` 开头就写明不是 ColBERT，没有逐 token 向量，也没有压缩索引。只是拿词面 n-gram 做逐词取最大相似度再求和。版本 `maxsim-lex-v1`，纯规则，不用模型，能关掉 | 讲成借鉴 ColBERT / RAGatouille 的 late interaction 思路做的轻量近似重排，用来补 mIoU、Swin-B、Fig.3 这些被语义向量冲淡的术语。别说成实现了 ColBERT |
| **脚本叫什么** | 文件真名是 `backend/scripts/check_numbers.py`，没有 `verify_numbers.py` | 敲 `python scripts/check_numbers.py`。口播叫数字收据校验，或者数字反自证都行 |
| **当前跑的状态** | 这台机器的 `.env` 没配 GPU 和 API Key，embedder 是 hash，reranker 是 passthrough，LLM 是 stub，degraded 是 True | 这就是降级矩阵现成的演示现场，不用再改配置 |

---

## 模块一  MaxSim 轻量细粒度重排（算法深度）

### 这块讲啥
纯语义向量会把 `mIoU`、`Swin-B`、`Figure 3` 这类精确术语冲淡。我们借了 ColBERT late interaction 的思路做 MaxSim 近似分，对每个查询词取它跟文档各词的最大相似度，归一化后求和。纯规则，不用模型，也不加新依赖，能按权重并进精排分数，默认 `w=0.15`。

### 现场命令（可直接复制）
```bash
cd RAG/backend
../.venv/Scripts/python.exe -m pytest tests/test_maxsim.py -q
../.venv/Scripts/python.exe -c "
from app.pipelines.maxsim import maxsim_score, MAXSIM_VERSION
q='mIoU Swin-B Figure 3 的消融结果'
rel='方法使用 Swin-B 作为骨干，mIoU 达到 45.2，Figure 3 给出消融结果。'
un='本项目采用随机森林处理表格数据，准确率在测试集上达到 0.91。'
print(MAXSIM_VERSION)
print('相关文档:', round(maxsim_score(q,rel),4))
print('无关文档:', round(maxsim_score(q,un),4))
"
```

### 真实预期输出（2026-12-15 实跑）
```
4 passed in 0.17s
maxsim-lex-v1
相关文档: 0.8462
无关文档: 0.0
```
> 相关 0.8462，无关 0.0，两者拉得很开。

### 画面怎么摆
- 左屏放 `app/pipelines/maxsim.py` 的 `maxsim_score` 函数（第 38 到 47 行），高亮 `max(...)` 和 `/ len(q_tokens)` 那句归一化
- 右屏跑上面那条算分命令
- 可以再补一句，查询词重复三遍分数也不会虚高，对应 `attention attention attention` 和单个 `attention` 得分相同的那个测试

### 口播词（约 40 秒）
> 语义向量抓大意很行，碰到 `mIoU`、`Swin-B`、`Figure 3` 这种词就容易被冲淡。我们从 ColBERT 借了个思路，叫 late interaction，把每个查询词跟文档里的词比一遍、取最大的相似度再加起来。不过没用它的逐 token 向量那套，就用现成的词面 n-gram 算，所以不用模型，也不加装新东西。看现场这个分，相关文档 0.8462，无关的 0.0，拉开得很干净。最后按 0.15 的权重并进精排，补的就是语义向量丢掉的那部分。

---

## 模块二  反自证机制 · 数字收据校验（工程成熟度）

### 这块讲啥
`check_numbers.py` 借了 Notary 那句 No receipt, no number。文档里的关键数字都登记成 claim 加 receipt，每次交付前重跑一遍。收据分三种，`cmd` 是重跑命令、比对退出码和输出片段，`file` 查引用的原文还在不在，`calc` 用受限 AST 重算算术、不走 eval。文档数字跟代码或命令输出对不上，就直接 BLOCKED。

### 现场命令（中间有一步故意改错数字）
```bash
cd RAG/backend
../.venv/Scripts/python.exe scripts/check_numbers.py       # 正常态
# 高光一刻：临时改错一个数字，看它当场抓包（演示完 git checkout 恢复）
sed -i 's/单元测试 674 个/单元测试 999 个/' ../README.md
../.venv/Scripts/python.exe scripts/check_numbers.py | grep pytest_readme
git checkout -- ../README.md                              # 恢复
```

### 真实预期输出（2026-12-15 实跑）
正常态，也就是当前这样。

```
[PASS   ] pytest_readme: README.md: ['674']；exit=0，命中 '674 passed'
[PASS   ] qdrant_points: README.md: ['33']；exit=0，命中 '"points": 33'
[PASS   ] recall_gain: docs/EVAL_REPORT.md: ['29.0']；重算 29.0323 vs 29.032258064516135
PASS 5 / WARN 0 / BLOCKED 1
```
把 `单元测试 674 个` 改成 `999` 之后。

```
[BLOCKED] pytest_readme: README.md: 实际 999 != 期望 674
          → 数字变了：先确认真实值，再同步文档与收据
```

### 现场两个坑
1. **得改对地方**。收据 pattern 盯的是 README 里的 `单元测试 674 个`，不是 `674 passed`。改错地方它不会报错，演示就砸了。动手前先 `grep -n "单元测试 674 个" ../README.md` 确认一下。
2. **提交快照也会过期**。加端到端测试时，文档写的是 `PASS 16 / BLOCKED 1`，实测变成 `PASS 15 / BLOCKED 2`，多出来那条是工作区有没提交的东西。按实测同步成 `PASS 15 / BLOCKED 2` 后，数字收据回到 6 PASS / 0 BLOCKED。提交完工作区一干净，还得再跑一次并同步回去。

### 口播词（约 45 秒）
> 这块我们是吃过亏的。报告里一度写着 301 项测试，代码里其实已经 369 项了。交赛材料最怕这种数字和代码对不上，评审一戳就破。后来干脆做了数字收据，每个关键数字挂一条能重跑的收据，有的重跑命令看输出，有的用受限的 AST 把算式重算一遍，交付前自动核一遍。现在我把 README 里的 674 临时改成 999。您看，当场 BLOCKED，实际 999，期望 674。系统自己就把这个错抓出来了，想吹牛都过不了。

---

## 模块三  降级矩阵（生产级思维）

### 这块讲啥
GPU 和 API Key 全拔掉，链路照样跑得通。embedder 退到 hash，reranker 退到 passthrough，LLM 和 VLM 退到 stub。降级出来的回答会醒目标上非模型生成，不冒充模型输出。每次降级都写进可观测事件和告警。还有 `profiles` 的 high_quality、fast、debug 三档，现场能一键换一整组参数。

### 现场命令（当前环境天然就是降级态）
```bash
cd RAG/backend
../.venv/Scripts/python.exe -m app.cli info          # 看能力徽章 + degraded 标志
../.venv/Scripts/python.exe -m app.cli profiles      # 看命名配置预设
../.venv/Scripts/python.exe -m app.cli ask "Figure 3 说明了什么"   # 降级模式下仍能答
```

### 真实预期输出（2026-12-15 实跑 `info`）
```
=== Literag 运行时能力 ===
  pdf_parser     pymupdf
  embedder       hash
  reranker       passthrough
  vector_store   qdrant
  llm            stub:stub
  vlm            stub:stub:qwen2.5-vl-72b-instruct
  degraded       True
  bm25_docs      33
  vector_docs    33
  index_config   ok
  papers         3
  fingerprint    literag.retrieval_config.v1 186361f2fe07bb0d（profile=默认；43 项）
```
> `degraded True` 就是关键证据。这是把 GPU 和 Key 拔掉后的真实状态，33 篇文档照常检索，回答照常出。

### 降级矩阵表（画面用这张）
| 组件 | 正常路径 | 没 GPU/Key 时 | 可观测 |
| --- | --- | --- | --- |
| 版面解析 | MinerU | PyMuPDF | `mineru_not_found_fallback` 日志 |
| 向量嵌入 | BGE-M3 (cuda) | hash | `embedder_fallback` 日志 |
| 精排 | BGE-reranker | passthrough | `reranker_fallback` 日志 |
| LLM | openai_compat | stub 证据摘录 | `llm_stub_mode` 日志，回答标注非模型生成 |
| VLM | qwen2.5-vl | stub | `degraded=True` |

### 口播词（约 40 秒）
> 真实部署不可能永远有 GPU 和 Key。您看这个运行时能力面板，embedder 是 hash，reranker 是 passthrough，LLM 是 stub，degraded 标着 True。这就是把 GPU 和 Key 全拔掉之后的现场。可 33 篇文档照样检索，问题照样能答。区别只在回答顶上会标一句非模型生成，内容是从检索到的证据原文拼出来的，我们不会把降级的东西假装成模型回答。每次降级也都会记进日志。再加上三档预设，high_quality、fast、debug，一组参数一键切换。

---

## 时长怎么排

| 模块 | 时长 | 想让人看到啥 |
| --- | --- | --- |
| MaxSim | 40s | 算法深度 |
| 反自证 | 45s | 工程成熟度 |
| 降级矩阵 | 40s | 生产级思维 |
| 合计 | 约 2 分钟 | 可以塞进成片当加演，也能现场单独讲 |

> 要放进那条 7 分 46 秒的成片，建议接在镜头 08 检索链路（134.1 到 148.2 秒）后面，当作技术实现的补充。或者单独剪一条两分钟的高光集锦，答辩开场放。

---

## 交付前自检（现场演示当天）
- [ ] 用 `.venv` python，不用系统 python
- [ ] `git status` 为空（否则反自证当场抓 BLOCKED）
- [ ] `check_numbers.py` 实测与文档登记一致（当前 PASS 5/BLOCKED 1，其中 BLOCKED 是已知的视频链接，可在口播里坦然说明）
- [ ] 篡改演示后务必 `git checkout -- README.md` 恢复
- [ ] `check_submission.py` 公开视频链接已填（当前唯一遗留项）

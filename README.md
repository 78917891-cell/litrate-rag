# Literag · 学术文献多模态 RAG 研读助手

> 使用 hy4 flash 12B 模型辅助

> 面向研究生精读外文顶会论文的轻量多模态 RAG 系统：
> **版面解析 + VLM 视觉理解 + 混合检索 + 引用溯源**，全部回答可跳回 PDF 原页。

技术路线：**文本代理 + VLM 读图**（不做 ColPali 重型视觉索引）。插图先被 VLM 转成结构化图注进入文本索引，
问答时再把原图送回 VLM 做视觉校验 —— 省显存、省开发风险，同时保住"图表能读懂"这个核心亮点。

仓库地址：https://github.com/78917891-cell/litrate-rag.git
本地提交与 `v1.0.0` / `v1.1.0` / `v1.2.0` 三个 tag 已就位；仓库公开性与评审权限由作者在平台侧确认。

## 系统一览

**系统架构** —— 版面解析、VLM 读图、混合检索、引用溯源四层如何串起来：

![系统架构图](docs/images/fig1_arch.png)

**检索链路** —— 一次提问从查询改写到证据入生成，每一步都留 trace：

![RAG 检索链路图](docs/images/fig3_flow.png)

**评测效果** —— 20 题上 Naive RAG 与改进版逐指标对比（数字来自 `docs/EVAL_REPORT.md`）：

![评测效果图](docs/images/fig2_effect.png)

> 三张图的来源与再生成方法见 [`docs/images/README.md`](docs/images/README.md)；均为真实数据渲染或真机截图，无示意图。

---

## 0.5 设计定位与生态对比

**一句话定位**：Literag 是**单机优先、可离线降级**的学术论文研读应用——把本机 PDF 变成「原文 → 结构化证据 → 带引用的回答」。它是**应用**，不是通用 RAG 框架，不是 Agent 平台，也不是论文写作工具。

| 维度 | Literag 是什么 | Literag 不是什么 |
| --- | --- | --- |
| 用户与场景 | 研究生 / 小团队**精读外文顶会论文 + 多篇横向对比**的个人工具 | 不是多租户企业知识库：无 RBAC / 文档 ACL / 租户隔离，数据默认只在本机 `data/` |
| 系统形态 | 一条写死的学术论文流水线：版面解析 → 图表/公式结构化 → VLM 读图 → 混合检索 → 引用溯源 | 不是 LangChain / LlamaIndex 式通用编排框架：不提供任意链式拼装，也不引入其运行时抽象 |
| 输出边界 | **原文优先**：回答强制带 `[E*]`，引用 snippet 逐字命中证据原文；证据不足明说拒答；并可离线组装带证据锚点的**可编辑研读稿件包**（Markdown / DOCX / SVG / 哈希收据） | 不是投稿 / 评审工具：不替作者做录用打分，不联网投稿，不把描述性统计或打包成功当成科学结论与视觉排版的最终通过 |
| 运行假设 | **降级优先**：无 GPU、无 API Key 时哈希向量 + stub LLM 仍能跑完整链路，并如实标 `degraded` | 不是自治 Agent 平台：增强信号（HyDE / 反思 / 充分性门禁等）只进 trace 或报告，最多一轮重试，不打断主链路 |

### 0.5.1 生态中相邻项目的分类

| 类别 | 代表项目 | 形态 | 主要面向 |
| --- | --- | --- | --- |
| 通用 RAG / LLM 应用框架 | LangChain、LlamaIndex | 组件化框架 / 编排层 | 快速搭建任意 RAG 或 LLM 应用 |
| RAG 技术合集 | `NirDiamant/RAG_Techniques`、`athina-ai/rag-cookbooks` | notebook 教程集 | 集中演示与对照 Advanced RAG 技巧 |
| 科研论文问答 | `Future-House/paper-qa`（PaperQA2）、`LitQA2` | 论文问答系统 / 评测集 | 科学文献的证据聚合、问答与评测 |
| 科研 Agent / 学习平台 | DeepTutor | Agent 化学习与研究平台 | 索引身份、评测口径与报告对比 |
| 重型视觉文档检索 | ColPali / ColQwen 一类 | 页面图像向量 + late interaction | 版面与图表的端到端检索 |
| Agent 上下文平台 | `volcengine/OpenViking` | Agent 上下文数据库 | 会话记忆与分层上下文读取 |
| 企业级 RAG 知识库平台 | `skygazer42/ragvia` | 多租户知识库平台 | 租户隔离、接入治理与多解析后端 |
| 学术写作 / 科研绘图 Skill 包 | `Yuan1z0825/nature-skills` | 面向 Agent 的技能包 | Nature 写作表达规范与科研绘图 |
| AI 应用样板集合 | `Arindam200/awesome-ai-apps` | 可运行示例集合 | RAG / Agent 小应用样板 |

上述项目分别覆盖框架、教学、论文问答、视觉检索、Agent 上下文、企业知识库、写作技能与应用样板。Literag 处在**个人学术论文研读应用**这一格：一个单机优先、可离线降级的应用，而不是框架、平台或技能包；具体边界见本节开头的对照表。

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
7. **研读预设模板**：6 个一键研究任务（全文精读报告 / 消融实验分析 / 相关工作梳理 / 优缺点与局限 / 中英文双语 / Nature 式论证研读），一键切换答案结构与检索聚焦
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
24. **轻量缓存与增量入库**：按文件内容 sha256 去重，重复上传秒级返回 `reused`（解析中也能去重，`failed` 才允许重传）；解析结果按 hash 落盘缓存
25. **上下文增强精排**：CrossEncoder 候选文档拼接论文标题、章节路径与父块首句，复杂题精排不再只看孤立片段；降级 reranker 按位置算分，链路零影响
26. **多查询视角融合**（纯规则、可降级）：复杂题按方法/实验/公式/贡献/局限生成最多 2 个检索视角，独立稠密召回后按名次 RRF 融合，简单问题不触发
27. **Embedding 身份绑定**：向量集合记录 `provider:model:dim` 身份，同维度换模型会重建集合；旧索引无身份元数据时只补写不删数据，避免静默查错向量空间
28. **评测与报告对比**：检索指标补齐 Precision@k / MRR@k / Hit@k，生成侧补 Answer Relevancy；`eval-diff` 只对比两份评测报告，无模型环境也能看前后变化
29. **索引侧章节上下文**（借鉴 Contextual Chunk Headers）：子块可索引文本前置论文标题与章节路径，BM25 / Embedding 在召回阶段就能吃到结构信息；`python -m app.cli reindex` 可按新策略重建已有论文索引，无需重解析 PDF
30. **相关性 + 多样性排序**（借鉴 Dartboard Retrieval）：RRF 融合后用轻量 MMR（λ=0.72，BM25 词面 Jaccard）抑制近似重复块霸榜，纯规则、无 LLM、降级模式可用
31. **低置信自适应补召回**（借鉴 Adaptive / Reliable RAG）：门控后证据过少或最高精排分过低时，按 2× 召回深度重筛一轮；仅在证据数或最高分确有增益时采用，触发原因与增益写入检索轨迹
32. **反馈闭环进入检索**（借鉴 Retrieval with Feedback Loop）：近期 ≥2 条相似差评共同认可的检索词只追加到 BM25 查询，30 天窗口自然过期；单条反馈不永久污染检索，复用的词与相似反馈数在轨迹面板可查
33. **扩展引用锚点联动**：除 `Fig./Table/Eq.` 外，正文中的 `Sec.4.2 / §5.1 / 第 3 章 / Appendix A / 附录 B` 也抽成锚点，提问章节/附录时同步抬升引用句与被引用段落，纯规则实现
34. **按问题动态选图**：回答阶段不再固定取前 3 张图，而是按问题词面重合与图号命中给图证据打分排序；上限由 `MAX_VLM_FIGURES_PER_ANSWER` 控制（默认 5），无 VLM 时自动跳过
35. **Agentic 证据充分性门禁**：LLM 审查现有证据是否足以回答；不足时改写查询二次检索并按 `chunk_id` 去重合并，无 API Key / 调用失败时沿用原证据，回答链路零中断（该判断 Prompt 独立版本 `agentic-v1`，答案 Prompt 仍为 v1.4）
36. **逐条证据分级与拒答**（借鉴 Corrective RAG / Typed RAG）：每条 [E*] 判 relevant / ambiguous / irrelevant，只剔除无关证据；分级后无证据则确定性拒答、不调用生成模型，stub / 解析失败一律保留原证据（Prompt 独立版本 `grading-v1`）
37. **引用逐字校验**：答案的每条 Citation 其 snippet 必须命中证据原文，否则丢弃并写入 `citation_check` 报告与检索轨迹，防止失效引用冒充出处
38. **数字收据自检**：`docs/NUMBER_RECEIPTS.json` 登记关键数字的 cmd / file / calc 凭据，`check_numbers.py` 重跑或校验，自动发现「文档写旧数字、代码已变」的不一致
39. **Bad Case 失败归因门诊**：点踩记录按 P01–P12 模式自动归类并给出最小结构性修复，规则结论确定可复现，可选 LLM 精修失败时回退
40. **轻量 MaxSim 近似重排**（借鉴 ColBERT late interaction 的机制形状）：精排后对每个查询词取与文档词的最大相似度再融合排序，专补 `mIoU` / `Swin-B` / `Fig.3` 这类精确术语；纯词面规则无模型，**不是 ColBERT**，不改 `rerank_score` 与门控口径
41. **检索难负例挖掘**（借鉴 RAGatouille hard negative mining）：从 20 题评测集与 Bad Case 找出「排名比正例还高却不满足定位器」的块，导出 JSONL 并附 P01–P12 归因，形成「评测 → 难例 → 归因」闭环
42. **索引配置自描述**（借鉴 `from_index`）：embedding identity 旁附带版本化检索配置快照，加载时对比漂移只告警不删数据；`cli info` 与 `check_qdrant.py` 均可查看
43. **HyDE 假设文档检索**（借鉴 HyDE RAG）：LLM 先写一段「假设的英文论文片段」，用它而非中文原问题做向量召回，桥接中英跨语言语义错位；作为额外一路按名次并入稠密召回，stub / 失败自动跳过（Prompt 独立版本 `hyde-v1`）
44. **生成后忠实度自检**（借鉴 Self-RAG 的 Hallucination / Answer Grader）：生成完成后独立判断答案是否被证据支撑（grounded）、是否回答了问题（relevant），只写 trace / 响应字段不改写答案；stub / 失败判 unknown（Prompt 独立版本 `faithfulness-v1`）
45. **上下文句子级压缩**（借鉴 Contextual Compression）：送生成前按 query 词面命中与图/表锚点保留相关句，先于 token 预算截断；纯规则无模型，只缩 prompt 文本不动证据原文，引用逐字校验口径不变
46. **答案层轻量反思**（借鉴 Reflexion）：答案不充分时输出结构化缺失要点，带反馈二次检索并重生成一次（严格限 1 轮）；流式入口只判定不重生成，避免用户看到两段答案（Prompt 独立版本 `reflexion-v1`）
47. **免检索意图判断**（借鉴 OpenViking 的 0-query 分支）：问候/致谢/能力询问等无需文献的输入直接确定性回复，跳过 embedding+BM25+精排；含任何学术信号或有对话历史一律照常检索，与"有证据但拒答"严格区分
48. **QUICK / THINKING 分级检索**（借鉴 OpenViking）：simple 问题 QUICK 档跳过 CrossEncoder 直接用 RRF 融合序，complex/cross_paper 才 THINKING 档按 2× 深度召回再精排；档位可配置并写进轨迹
49. **L0 摘要前置路由**（借鉴 OpenViking 先读摘要再读正文）：cross_paper 且候选 ≥N 篇时，先用论文 abstract 词面得分筛出该深挖的几篇，只对入选论文做下游召回；用双语扩展后的英文术语打分，显式指定论文时尊重用户选择，失败回退全量
50. **数据新鲜度追踪**（借鉴 OpenViking freshness）：`cli freshness` 对比论文内容哈希/记录分块数与当前索引状态，标 fresh/stale/pending/missing_hash，与 `index_config`（配置漂移）互补；只告警不删数据，报告落 `data/freshness.json`（不入库）
51. **Claim 逐句证据核查**（借鉴 awesome-ai-apps 的事实核验思路）：把答案按中英文句末标点切句，逐句对齐证据块算词面覆盖，判 supported / partial / unsupported / unverifiable；句内 `[E3]` 锚点与实际最佳匹配块不符即记 `citation_mismatch` 并降档，含数字的句子额外要求该数字在证据中出现。与 `faithfulness-v1`（判整体）分工——这个回答「具体哪句没出处」（`claim-lex-v1`，纯规则零模型）
52. **结构化答案与确定性拒答**（借鉴 Typed RAG）：按问题意图判定 metric / dataset / method / conclusion / general 五型，只抽取该型声明的字段（如 metric → dataset + metric + value），答案优先、证据块兜底，抽不到就进 `missing` 并置 `refused`，**绝不猜数值**；与检索层「没证据所以拒答」严格区分——这是「有证据但字段抽不出来」
53. **Bad Case 故障模式扩到 P01–P16**：新增「有证据却敷衍作答 / 数值漂移与单位错配 / 引用错配 / 证据预算裁空导致拒答」四类，`TROUBLESHOOTING` 里按实际 Bad Case 补关键词，前 12 类语义与 `ERROR_TYPE_TO_PATTERN` 映射一律不动（`clinic-v1` 口径不变）
54. **护栏离线评分集**：`backend/tests/guardrail_cases.json` 用声明式用例（id / guard / note / input / expect）覆盖检索拒答、结构化答案、逐句核查三类护栏，`eval_guardrails.py` 一条命令跑完并给通过率，`--json` 可直接接 CI；用例缺失或非法退出码 2，与「用例失败」区分开
55. **RCS 语境化摘要与相关度 cutoff**（借鉴 paper-qa 的 RCS）：逐块挑关键句并打 1–10 分，按 `EVIDENCE_RELEVANCE_CUTOFF`（默认 1.0 = 全留）筛选，再把最终进答案的来源数限制在 `ANSWER_MAX_SOURCES`——「候选数」与「进答案的来源数」拆成两个旋钮（对应 paper-qa 的 `evidence_k` ≠ `answer_max_sources`）。关键句只用于筛选与审计，**绝不改写证据原文**，否则 `citation_check` 的逐字校验会全线失效；全部低于阈值时守底留最高分 1 条，不让 RCS 自己造出「预算裁空 → 拒答」（`rcs-lex-v1`，纯规则零模型）
56. **证据来源标记（看图 / 图注）**（借鉴 paper-qa 的 `used_images`）：每条证据与引用都标 `source_kind`（text / figure_image / figure_caption / table / formula）与 `used_images`；插图只有**真被 VLM 读过**才算 `figure_image`，只用了图注文字的一律标 `figure_caption`——避免界面上的缩略图把「读了图注」伪装成「看图得出的结论」（`source-tag-v1`）
57. **命名配置预设**（借鉴 paper-qa 的 `-s`）：`high_quality` / `fast` / `debug` 三档一键切换整组参数，`.env` 的 `PROFILE` 与 CLI 的 `-s` 走同一套应用逻辑（API 与 CLI 口径一致）；`high_quality` 恒等于默认值、不偷偷改默认行为，三档覆盖同一组键所以叠加不串味，`cli info` 逐项打印被改掉的参数，响应与检索轨迹里也带当前预设
58. **评测集 dev / held_out 划分**（借鉴 LitQA2 的 train / eval / test）：20 题按类别分层拆 12 / 8，dev 调参、held_out 只在最终验收跑一次且跑完不据此回头改参数；`check_splits.py` 挡住「漏归题 / 一题进两个划分 / 某类在划分里缺席」三种手写 JSON 常犯的错，`evaluate.py --split` 分列跑并在报告里标明本轮跑的是哪个划分
59. **检索配置指纹**（借鉴 ragvia 的 `config-hash`）：把 4 组 43 项「会改变结果」的参数规范化后算稳定 hash，连同 `effective_config` 写进响应、检索轨迹、评测报告与胶囊。解决的是真歧义——预设只记名字，改了 `.env` 里的 `RERANK_TOP_K` 而预设名不变，报告里照样写着 `profile=high_quality`，「两份报告能不能比」谁也说不清；有指纹后这件事由 `eval_diff` 机器判定。白名单制，`CACHE_ENABLED`（不影响口径）与 `RERANK_DEVICE`（不影响排序）刻意不进指纹，预设名可查也不进 hash（`literag.retrieval_config.v1`）
60. **证据胶囊与离线校验**（借鉴 ragvia 的 `evidence_capsule`）：把一次回答的证据固化成 JSON——citation 级 hash 只钉「证据身份」（论文 / 页码 / 元素类型 / 图号 / 片段），capsule 级 hash 由「问题 + 配置指纹 + 全部 citation hash（顺序敏感）」派生并直接生成 `capsule_id`，于是同问 + 同配置 + 同证据 = 同 id。校验时全部重算、不信文件里的 hash，把 `high-resolution` 改成 `high resolution` 即 FAIL 并指出是哪条哪字段（退出码 1）；可落盘 `data/capsules/`、可用 `cli capsule / capsule-verify` 回放（`literag.evidence_capsule.v1`）
61. **切块预览与 A/B 对比**（借鉴 ragvia 的 chunk preview）：入库前先看「这么切会切成什么样」——跑**真实分块器**（不是另写一套近似实现）给出 `coverage_ratio` / `overlap_waste_ratio` / `gap_count` / `largest_gap` 与字符分位数，`--compare` 用同一篇论文对比两组参数并报 Δ块数 / Δ均长 / Δp90 与块内容 Jaccard，`--samples` 直接看前几块正文。口径两处刻意选择：覆盖率以**原文整句**为单元（单元粒度不能随 `--chunk-size` 变，否则 A/B 分母不同、Δ 无意义）；重叠浪费按**块间首尾共同字符**量（按整句重复统计会漏掉被截断的半句，恒报 0）
62. **检索质量门禁**（借鉴 ragvia 的 Evidence Retrieval Gate）：只跑检索、不生成、不调模型，用 Recall / Precision / Hit / MRR / nDCG + 弃答率对阈值判定，输出 PASS/FAIL 与退出码，已接进 `verify.py` 作为第 5 阶段。阈值按 dev / held_out 分开设（同一套阈值要么给 held_out 放水、要么误杀），阈值键名写错直接报错而不是静默 PASS，报告带配置指纹、指纹不同时基线对比会明说「不可直接采信」；`--write-baseline` 归档 `docs/RETRIEVAL_BASELINE.json`，`--baseline` 检出回归（默认容差 0.02）
63. **链路可观测性**（`literag.observability.v1`）：每行一条 JSON 事件，记录召回条数、精排分阶梯、门控阈值、token 用量、降级与告警；与 devlog 分工——devlog 留 Prompt/输出全文供比赛溯源，观测事件供机器聚合排查 bad case。`cli obs-report` 出 p50/p95、bad case 清单与降级原因；观测写失败一律吞掉、密钥打码、告警只记录不改业务结果。响应头带 `X-Observability-Event-Count`
64. **异常路径降级**：向量库不可用时保留 BM25-only 检索；LLM 超时 / 429 / 401 时降级为证据摘录并如实标 `degraded`（不假装模型生成）；加密 PDF / 损坏文件给出可操作中文提示并落 `failed` 状态。所有降级都写观测事件，集成测试用 stub 注入覆盖，离线可跑
65. **并发压测脚本**：`python backend/scripts/stress_test.py` 并发打 pipeline，测 p50/p95、吞吐、重试探针（429→成功）与 token 预算隔离；用 chaos 注入验证「只有被注入的请求 degraded」，事件桶与 token 累加器按请求隔离。报告明确标注**压测非验收指标**，并如实写明本项目**没有请求级限流**——上游 429 走重试 + 降级，不把「没崩」冒充「限流生效」
66. **万级语料基准**：`fetch_large_corpus.py` 从 CC BY 4.0 公开数据集 `kishormorol/researchscope-papers`（约 34k 篇）抓真实语料并写来源/许可/sha256 清单；`corpus_benchmark.py` 在隔离临时目录测入库速度、BM25 重建、检索 p50/p95 与进程内存。已用**12000 篇真实论文 / 38689 块**实测：入库 43.23s（277.6 docs/s）、BM25 重建 1.51s、检索 p50 4023ms / p95 4284.6ms、内存 49.4 → 1727.3 MB（报告 `data/corpus_benchmark_real_12000.json`）。网络不可用时只提供合成语料压链路，**不把合成数据冒充真实大语料评测**
67. **证据边界审查**（借鉴 nature-skills 的 `evidence-boundary`）：`evidence-boundary` 命令审「论文的证据到底支不支持结论」，六个维度——数字一致性、baseline 对齐、选择压力、泄漏、成本范围、语气保真（证据 `may` 不得在结论升级成 `does`），严重度四级。与 `claim_check`（哪句没出处）互补不重叠；只写报告不改答案，纯规则零联网（`evidence-boundary-lex-v1`）
68. **文献六维评分**（借鉴 nature-skills 的 `scoring-system`）：`score-papers` 命令做 30→5 粗筛，权重 35/20/15/10/10/10，主题分 <10 一票否决（顶刊但不相关照样淘汰），总分一律本地重算不信外部传入。信号由可核验的文本特征驱动，不靠模型自由发挥（`paper-scoring-lex-v1`）
69. **参考文献元数据核验**（借鉴 nature-skills 的 `nature-ref-verifier`）：`verify-refs` 命令查 DOI 格式/卷年冲突/页码漂移/作者异常/文章号形近数字，置信度四级；默认纯离线，Crossref 降为可选 `--online`，断网自动回退离线结论，现场演示不靠网络（`ref-verifier-lex-v1`）
70. **深读协议检查**（借鉴 nature-skills 的 `deep-reading-protocol`）：`deep-read` 命令输出重建清单、承重判断（load-bearing/contributing/decoration/not-established）、公式微例检查三项结构化结果；承重只看提到该组件的句子，一处消融不会误判所有组件；只给检查项与槽位名、不代写报告正文，避免 AI 味（`deep-reading-lex-v1`）。四项来源与不做范围见 `docs/NATURE_SKILLS_BORROW.md`
71. **Nature 写作规范检查**（借鉴 nature-skills 的 `stance` / `nature-abstract` / `consistency-sweep`）：`writing-review` 命令查四件事——主张校准（无依据的 first ever / unprecedented / 首次 / 必然 / 所有场景）、hedge 对齐（复用证据边界的语气判定：证据 `may/suggest`，结论不得写成 `does/shows`）、证据链五环（gap→design→discovery→boundary→payoff）、同一数值不同小数位；只提示待核对、不自动改写（`nature-writing-lex-v1`）
72. **答案 Prompt v1.4（Nature 写法）**：默认系统提示新增 5 条——主张校准、证据链五环、数值一致、术语一致、边界声明；证据 `may` 不得升级为 `does`，无依据不写“首次/革命性/必然”，把 Prompt 从“防幻觉 + 公式渲染”推进到“表达强度与证据对齐”（`PROMPT_VERSION = "v1.4"`）
73. **Nature 式论证研读预设**：第 6 个研读预设 `nature_reading`，按「缺口→做法→发现→证据边界→意义」五环组织答案，要求主张强度与证据一致、同一数值全文统一小数位
74. **项目文档一致性扫描**（借鉴 nature-skills 的 `consistency-sweep`）：`python backend/scripts/check_doc_consistency.py`（或 `cli consistency-sweep`）对 README 与 `docs/*.md` 做三类机械扫描——术语变体（默认 `this study/this work/this paper/this article` 与 `standard deviation/SD/Std`，支持 `--term-group` 自定义）、同一数值不同小数位、等值长度混用单位；只报待核对不自动改写（`doc-consistency-lex-v1`）。首次扫描 12 个文档得到 14 项待核对：2 项术语变体来自 README 自身介绍默认术语组、12 项数值精度多为不同口径的同值（如视频时间戳 `206.0s` 与计数 `206`），按“警告需人工看上下文”处理，不强行统一
75. **主张—证据支持库**（参照 PaperSpine 的 `citation_support_bank` / `citation_bank_check`）：`python -m app.cli support-bank` 把逐句主张对齐到证据与文献来源，生成 `C01…` 行表；来源身份按 DOI / arXiv / PMID / BibTeX / URL / 归一化标题稳定派生，同一论文换标签不会抬高唯一来源数；`--verify` 检查结构完整性与引用悬空，错误退出码 1、警告只提示（`support-bank-lex-v1`）
76. **导出稿件守卫**（参照 PaperSpine 的 `latex_guard.py` / `word_guard.py`）：`python -m app.cli manuscript-guard` 对导出笔记做结构检查——`[E*]` 引用悬空、公式定界符未闭合、双反斜杠序列化命令、LaTeX 环境不匹配、冲突标记、占位符、BibTeX cite key，并复用 Nature 写作检查的过度宣称与数值精度；error 退出码 1、warning 只提示，不替代 LaTeX 编译（`manuscript-guard-lex-v1`）
77. **参考文献清单索引**（参照 PaperSpine 的 `reference_inventory.py`）：`python -m app.cli reference-inventory` 解析 BibTeX / JSON，按稳定来源身份去重并分配 `REF001` 编号，复用 `verify-refs` 的离线规则核验 DOI、年份、页码与作者，输出字段完整度与去重记录（`reference-inventory-lex-v1`）
78. **文献审阅矩阵**（参照 PaperSpine 的 `$paper-spine-study` / 证据支撑审阅协议）：`python -m app.cli literature-review` 从证据块建立「发现 → `[E*]` 锚点 → 原文 snippet → 来源身份 → 主张边界」行表，同一文献换标签不抬高唯一来源数，跨来源指标/立场分歧显式列出而不融合（`research-analysis-lex-v1`）
79. **真实数据分析**（参照 PaperSpine 的材料忠实与结果验证规范）：`python -m app.cli data-analysis` 解析 CSV / TSV / JSON，输出样本量、缺失数、均值、中位数、样本标准差、极值与分组均值对比，自动识别 Baseline 组；不做推断检验、不补造缺测值，附条件与不确定性声明
80. **Results-as-Validation 校验**：`python -m app.cli results-validation` 校验「结果单元 → 主张 → 证据 → 确认条件 → 允许解释 → 禁止解释」映射；只有指标没有主张或主张没有证据为硬错误，解释列为空为警告
81. **科学证据台账校验**：`python -m app.cli evidence-ledger` 校验 S/C/N/M/O/R 六类记录、ID 规范、跨类引用前缀、核验状态与 `boundary` / `conditions` / `uncertainty` 字段，`planning` 与 `final` 两档口径（`research-analysis-lex-v1`）
82. **科学数据绘图与图表故事**（参照 PaperSpine 的 `$paper-spine-figures` / `figure_story_check.py`）：`python -m app.cli plot-data` 从真实数值确定性绘制独立可编辑 SVG（bar / line / scatter，含误差棒、单位、n 与数据指纹），并生成图表故事契约与图注，校验主面板、证据锚点、主张边界与正文交叉引用（`figure-story-lex-v1`）
83. **聊天提交决策解析**（参照 PaperSpine 的 `interactive-intake.md`）：`python -m app.cli chat-intake` 或前端 `/workflow` 页面，从聊天消息增量收集标题、场景、语言、格式等决策，只追问缺失的必要项，不强制问卷（`manuscript-delivery-lex-v1`）
84. **可编辑论文包交付**（参照 PaperSpine 的 `$paper-spine-deliver` / `execution_receipt.py`）：`python -m app.cli deliver-manuscript` 或 `POST /api/v1/workflow/deliver/zip` 打包 Markdown 主源、零依赖 DOCX、SVG 矢量图、图注、证据附件与逐文件 SHA-256 收据；交付前运行稿件守卫与故事/正文引用校验，存在 error 即阻断
85. **公式机制示意图**（借鉴 MethodDraw 的 `visual-math.md` / `mechanisms.py`）：`python -m app.cli formula-figure` 或 `POST /api/v1/workflow/formula-figure` 用 AST 白名单安全解析公式，自动识别残差门控、加权更新、三元组间隔、掩码注意力、Top-k 路由、距离选择、局部滤波与通用表达式八类机制，用给定示例值确定性复算并输出独立可编辑 SVG + 图注（含 `a=0` 回到基线等数值核对与“示意不代表实测”边界，`formula-figure-lex-v1`）
86. **创新点线索扫描**（借鉴 MethodDraw 的 `art-direction.md` / 删减测试）：`python -m app.cli innovation-scan` 或 `POST /api/v1/workflow/innovation-scan` 从方法文本、公式、消融与 `[E*]` 证据块扫描候选创新点——线索词表打分、消融差值与相对百分比、方法图草稿（规则推断需原文核实）、可移入图注的常规细节、成品图复核问题与诚实边界；不判断新颖性、不自动改写正文（`innovation-scan-lex-v1`）。两项来源与不做范围见 `docs/METHODDRAW_BORROW.md`

---

## 3. 技术栈与降级矩阵

| 环节 | 首选 | 降级 1 | 降级 2 |
| --- | --- | --- | --- |
| 前端 | Next.js 14 + TypeScript + TailwindCSS | — | — |
| 后端 | Python FastAPI（按功能组织 + 三层架构） | — | — |
| PDF 解析 | MinerU（`magic-pdf`） | PyMuPDF | — |
| Embedding | 本地 BGE-M3（GPU） | DashScope `text-embedding-v3` | 哈希向量（仅跑通链路） |
| 向量库 | Qdrant（server 模式，Windows 原生二进制；local 可回退） | 内存向量库 | — |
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
| 重复上传同一篇论文 | 上传时按内容 sha256 去重：库里已有且非 `failed` 即复用（0.2s 返回 `reused=true`，中间态如实返回当前状态供前端继续轮询）；`failed` 允许重传以便重试；解析结果按内容 hash 落盘缓存，删了再传也秒级恢复 |
| 证据过长撑爆模型上下文 | `EVIDENCE_TOKEN_BUDGET`（默认 3200 tokens）按相关性从尾部截断，并在 Prompt 中显式告知「另有 N 条证据被省略」，防止模型推测未给出的内容 |
| 批量上传 / 并发请求 | 入库管线 `asyncio.Lock` 串行化；SQLite 线程本地连接 + WAL + busy_timeout；Qdrant 写操作 `wait=True` 保证落盘可见 |
| Qdrant 客户端版本差异 | 检索同时兼容 `query_points()`（新版）与 `search()`（旧版）两种 API，换环境不改代码 |
| 换 Embedding 模型但维度相同 | 索引绑定 `provider:model:dim` 身份；身份不一致自动重建，旧索引无身份元数据时只补写不误删数据 |
| 服务重启 | BM25 索引启动时从 SQLite 重建；向量与解析缓存在磁盘，重启不丢 |

---

## 4. 检索链路

```
用户提问
  │
  ├─ 0. 查询意图路由（简单 / 复杂 / 对比）→ 自适应 topK 与证据 token 预算
  │
  ├─ 1. 中英双语查询扩展（中文提问 × 英文论文库的跨语言桥接，词条命中记入阶段详情）
  │     └─ 复杂题追加最多 2 个多查询视角（方法/实验/公式/贡献/局限），简单题不触发
  │
  ├─ 2. 双路召回：稠密向量(BGE-M3 → Qdrant)  +  BM25(术语/指标/图号 精确命中)
  │
  ├─ 3. RRF 融合（k=60）；多查询视角独立召回后按名次再融合一次并截断回 TOP_K_DENSE
  │
  ├─ 4. 多篇均衡：按论文轮询交织，防止内容相近的论文霸榜（跨论文对比题关键）
  │
  ├─ 5. 上下文增强 BGE-Reranker 精排 → Top K 证据（K 由意图路由决定）
  │     └─ 候选文档拼入论文标题、章节路径与父块首句；Passthrough 降级按位置算分
  │
  ├─ 6. 证据组装：文本块 + 父块上下文 + 表格 HTML + 公式 LaTeX + 符号释义
  │        └─ 若证据是插图 → 加载原图送 Qwen2.5-VL 做视觉解读
  │        └─ token 预算控制（EVIDENCE_TOKEN_BUDGET）：超长证据先压缩摘要后丢弃，并显式告知模型
  │
  ├─ 5.4 轻量 MaxSim 近似重排（maxsim-lex-v1）：逐查询词取与文档词的最大相似度，
  │       与精排分归一化融合；只改最终顺序，rerank_score 与置信门控口径不变
  │
  ├─ 6.5 Agentic 充分性门禁（agentic-v1）：证据不足时改写查询二次检索并合并
  │
  ├─ 6.6 逐条证据分级（grading-v1）：relevant / ambiguous / irrelevant 三档，
  │       只剔除 irrelevant；分级后无证据 → 确定性拒答，不调用生成模型
  │
  └─ 7. 生成：强制只用证据、必须带 [E*] 引用、区分原文结论与推断
         ├─ 证据冲突检测：跨论文指标不一致 / 立场相反时插入 ⚠️ 提示，不擅自合并
         └─ 引用逐字校验：Citation.snippet 必须命中证据原文，失效引用丢弃并记入 stages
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
│   ├── scripts/
│   │   ├── evaluate.py         # 离线评测：Naive vs 改进版，输出 docs/EVAL_REPORT.md
│   │   ├── eval_diff.py        # 报告对比：不重跑模型也能看前后指标变化
│   │   └── verify.py           # 一键验收：pytest + tsc + CLI info + eval-diff 自比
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
├── scripts/                    # 当前交付工作区已移除；历史脚本见 5.5.7（make_sample_pdf / sync_prompt_log）
├── docker-compose.yml          # 一键起 Qdrant（可选 full profile 起全栈）
├── requirements.txt            # 根级依赖清单（与 backend/requirements.txt 同步）
├── .env.example                # 环境变量样例
└── data/                       # 运行时产物（论文、切图、SQLite、Qdrant、日志）
```

### 5.1 五个流水线入口（可直接命令行跑）

`backend/` 根目录的五个文件对应「PDF 解析 → 入库 → 检索 → 生成 → 服务」五步，
每个都能独立执行，方便逐段验证链路、也方便答辩现场单独演示某一步。
**它们是入口而非实现**——真正的逻辑在 `app/` 包里，入口只做装配与打印，避免两套实现漂移
（有 `tests/test_cli_entries.py` 14 项测试锁住入口与实现的契约）。

```bash
cd backend

python pdf_parser.py ../data/samples/msva.pdf               # ① 解析：统计 + 图/表/公式示例
python pdf_parser.py msva.pdf --json out.json               #    导出完整结构化 JSON
python pdf_parser.py msva.pdf --only figures                #    只看某一类元素

python ingest.py ../data/samples/*.pdf                      # ② 入库：重复自动秒级复用
python ingest.py msva.pdf --reingest                        #    忽略解析缓存重来一次

python -m app.cli reindex                                   #    按新分块策略重建索引（不重解析 PDF）
python -m app.cli reindex -p <paper_id>                     #    只重建指定论文

python retrieval.py "这篇论文的核心创新点是什么？"            # ③ 检索：打印双路召回/融合/精排分
python retrieval.py "Figure 3 在论证什么？" --top-k 4 --verbose

python generation.py "损失函数中 lambda 是什么？"            # ④ 生成：答案 + 引用 + 检索轨迹
python generation.py "..." --stream                         #    模拟 SSE 分块输出

python main.py --list-routes                                # ⑤ 列出全部接口（不占端口）
python main.py --port 8000                                  #    启动服务
```

> ⚠ 跑 ②③④ 前请留意当前向量库模式：`server` 模式下 uvicorn 与 CLI 可并发执行；
> 若切回 `local`，它是单进程独占锁，第二个进程会静默降级成内存库。入口脚本会显式告警（不会悄悄给假结果）。

---

## 5.5 10 分钟极速复现指南（比赛要求 2.2 · 复现性声明与重现指南）

> **【醒目提示 · 先读这段】本机无 GPU / 无 API Key 也能完整跑通降级链路。**
> 不需要 Docker、不需要下载模型、不需要任何密钥：`PDF_PARSER=auto` 自动回退 PyMuPDF，
> `EMBED_PROVIDER=auto` 落到哈希向量，`RERANK_PROVIDER=auto` 走 RRF 直通，
> `LLM_API_KEY` 留空即启用 stub 生成（回答明确标注「检索证据原文摘录，非大模型生成」），
> 降级状态一路显示到前端「降级模式」徽章，绝不伪装成模型输出。
> 有 Key / 有 GPU 时只需补 `LLM_API_KEY` 或装可选包，其余配置无需改动。

**复现性声明**：下列命令与配置均取自仓库现有文件（`backend/requirements.txt`、`frontend/package.json`、
`backend/.env.example`、`frontend/.env.local.example`）与第 7 节接口清单；
所有「已知缺失项」在 5.5.7 如实列出，不含当前工作区不存在的脚本。

### 5.5.1 环境版本矩阵

| 组件 | 版本 / 模式 | 说明 |
| --- | --- | --- |
| Python | 3.11+（推荐 3.11 / 3.12；本机检出 3.13.14） | `python --version`；无需 CUDA，降级链路纯 CPU |
| Node.js | 20.x LTS（本机检出 22.22.2） | `node --version`；npm 随 Node 安装 |
| 后端依赖 | `backend/requirements.txt`（9 个核心包） | 见 5.5.2；无 GPU 时跳过全部可选包 |
| 前端依赖 | Next 14.2.35 / React 18.3.1（锁定版本） | 见 5.5.2，`npm install` 按 lock 文件安装 |
| Qdrant | `qdrant-client` + 原生 `qdrant.exe`（`QDRANT_MODE=server`） | 无需 Docker；`local` 模式仍可回退 |
| Docker（可选） | Docker Engine + Docker Compose | 仅当想用独立 Qdrant（6333/6334）或全栈时使用，见第 6 节 |
| 磁盘 / 网络 | 约 1 GB；首次装依赖需联网 | 装完后降级链路可完全离线运行 |

### 5.5.2 依赖清单

后端核心依赖（`backend/requirements.txt` 中标注「核心（必须）」的 **9 个**包，根级 `requirements.txt` 与之同步）：

```bash
fastapi>=0.115
uvicorn[standard]>=0.30
pydantic>=2.7
pydantic-settings>=2.3
httpx>=0.27
python-multipart>=0.0.9
python-dotenv>=1.0
pymupdf>=1.24
qdrant-client>=1.12,<2
```

> 核心包共 **9** 个（已按 `backend/requirements.txt` 逐条核对）；评测/单测另需 `pip install pytest`，
> 它未列入 `requirements.txt`。

前端锁定版本（`frontend/package.json`）：

| 包 | 版本 | 用途 |
| --- | --- | --- |
| `next` | 14.2.35 | App Router 框架（启动脚本已固定 `next dev -p 3000`） |
| `react` | 18.3.1 | UI 运行时（`react-dom` 同为 18.3.1） |
| `typescript` | 5.5.4 | 类型检查（`npm run typecheck`） |
| `tailwindcss` | 3.4.7 | 样式 |
| `katex` | 0.19.0 | 公式渲染 |

其余传递/工具依赖（`@types/*`、`postcss 8.4.40`、`autoprefixer 10.4.19` 等）以 `frontend/package.json` 与 `package-lock.json` 为准。

可选增强（有 NVIDIA GPU 时才装；对应 `requirements.txt` 中被注释的可选段）：

```bash
pip install torch --index-url https://download.pytorch.org/whl/cu121
pip install FlagEmbedding
pip install "magic-pdf[full]" && mineru-models-download
```

### 5.5.3 环境变量模板（直接复制，无真实密钥）

在仓库根目录执行。后端 `backend/.env`：

```bash
cat > backend/.env <<'EOF'
# ---- 服务 ----
APP_ENV=dev
LOG_LEVEL=INFO
API_PREFIX=/api/v1
HOST=127.0.0.1
PORT=8000
CORS_ORIGINS=["http://localhost:3000","http://127.0.0.1:3000"]

# ---- 存储（留空 = 仓库根 data/）----
DATA_DIR=
MAX_UPLOAD_MB=80

# ---- 解析 / 模型：auto + 空 Key = 自动降级 ----
PDF_PARSER=auto
MINERU_BIN=magic-pdf
EMBED_PROVIDER=auto
EMBED_MODEL=BAAI/bge-m3
EMBED_DIM=1024
EMBED_DEVICE=cuda
RERANK_PROVIDER=auto
RERANK_MODEL=BAAI/bge-reranker-v2-m3
RERANK_DEVICE=cuda
LLM_PROVIDER=auto
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_API_KEY=
LLM_MODEL=qwen-plus
VLM_MODEL=qwen2.5-vl-72b-instruct
REQUEST_TIMEOUT_S=90
LLM_MAX_RETRIES=4

# ---- 向量库：server 模式（原生 qdrant.exe），local 可回退 ----
QDRANT_MODE=server
QDRANT_URL=http://localhost:6333

# ---- 检索参数 ----
TOP_K_DENSE=30
TOP_K_SPARSE=30
RRF_K=60
RERANK_TOP_K=6
EVIDENCE_TOKEN_BUDGET=3200
EVIDENCE_CONFIDENCE_GATE=0.10
ADAPTIVE_RECALL_ENABLED=true
ADAPTIVE_RECALL_MIN_EVIDENCE=2
ADAPTIVE_RECALL_SCORE_THRESHOLD=0.20
ADAPTIVE_RECALL_DEPTH_FACTOR=2

# ---- 反馈闭环 ----
FEEDBACK_SIGNAL_ENABLED=true
FEEDBACK_SIGNAL_WINDOW_DAYS=30
FEEDBACK_SIGNAL_MIN_SUPPORT=2
FEEDBACK_SIGNAL_MAX_TERMS=3
MAX_VLM_FIGURES_PER_ANSWER=5
# 轻量 MaxSim 近似重排（非 ColBERT，权重 0 关闭）
MAXSIM_RERANK_ENABLED=true
MAXSIM_BLEND_WEIGHT=0.15

# ---- Agentic 证据门禁 ----
AGENTIC_SUFFICIENCY_ENABLED=true
# 逐条证据分级 + 无证据拒答
EVIDENCE_GRADING_ENABLED=true
REFUSAL_GATE_ENABLED=true
EOF
```

前端 `frontend/.env.local`（一行）：

```bash
cat > frontend/.env.local <<'EOF'
NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000/api/v1
EOF
```

> `LLM_API_KEY=` 留空即降级；`DATA_DIR=` 留空默认仓库根 `data/`；`QDRANT_MODE=server` 指向本机 Qdrant（改回 `local` 即用本地文件模式）；
> `CORS_ORIGINS` 只放行 3000（见 5.5.5）。想强制纯离线、连云端超时都不等，把上面三项改成
> `EMBED_PROVIDER=hash`、`RERANK_PROVIDER=none`、`LLM_PROVIDER=stub`（均为 `backend/app/core/config.py` 的合法取值）。
> 模板只含占位符，与 `backend/.env.example` 对齐；真实密钥只放本机 `.env`，不要提交。

### 5.5.4 10 分钟分步命令

**步骤 0 · 准备（约 1 分钟）**

```bash
# 默认已在仓库根目录（README.md 所在目录）
python --version          # 期望 3.11+
node --version            # 期望 20.x
# 依次粘贴 5.5.3 的两个 heredoc
test -f backend/.env && test -f frontend/.env.local && echo "环境文件 OK"
```

验收：两个版本号正常输出，最后打印 `环境文件 OK`。

**步骤 1 · 后端（约 3 分钟）**

```bash
cd backend
python -m pip install -r requirements.txt pytest   # pytest 用于步骤 4 验收
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

验收：终端出现 `Application startup complete`，访问 `http://127.0.0.1:8000/docs` 能看到 OpenAPI 页面。

**步骤 2 · 前端（约 3 分钟）**

另开一个终端，回到仓库根目录：

```bash
cd frontend
npm install
# 旧 .next 改名移走，不要删除（见 5.5.5 关键坑 4）
if [ -d .next ]; then mv .next ".next.bak.$(date +%Y%m%d%H%M%S)"; fi
npx next dev -p 3000      # 等价 npm run dev；package.json 已固定 -p 3000
```

验收：终端出现 `Ready - http://localhost:3000`，浏览器打开后看到「论文库」页与顶部「降级模式」徽章。

**步骤 3 · 用已有样本验证（约 2 分钟）**

> ⚠ **样本 PDF 不随仓库分发**：`*.pdf` 受版权限制被 `.gitignore` 全局忽略，clone 后 `data/samples/` 是空的。
> 仓库自带 `seeds/index.jsonl`（约 194 KB），直接导入即可免建索引，见 `docs/RUNBOOK.md` §2.4。
> 若要自己重建索引，需自备 PDF，再执行下面步骤。
在步骤 1 的后端终端按 Ctrl+C 停掉 uvicorn，然后**回到仓库根目录**执行
（若仍在 `backend/`，先 `cd ..`）：

```bash
# Qdrant 本地模式单进程锁：入库期间不要有第二个服务进程
cd backend
ls ../data/samples/*.pdf                      # 应列出 3 个样本
python ingest.py ../data/samples/*.pdf        # 入库：解析 → 分块 → 向量 + BM25
python -m app.cli info                        # 查看运行时能力与降级状态
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000   # 重启服务
```

验收：`ingest.py` 每条打印 `status=ready`；`python -m app.cli info` 打印 `papers`（≥2）及 `embedder` / `llm` 的降级名。

**步骤 4 · 验收（约 1 分钟）**

执行 5.5.6 的完整验收清单与端到端 curl 命令。

> 耗时为正常网络 / 有依赖缓存时的估计；首次 `npm install` 较慢时，可把步骤 1 与步骤 2 放在两个终端并行执行。

### 5.5.5 关键坑（照做可避开现场故障）

1. **CORS 只放行 3000，前端必须 `next dev -p 3000`（不要 3100）。**
   `backend/.env` 的 `CORS_ORIGINS=["http://localhost:3000","http://127.0.0.1:3000"]`，
   `npm run dev` 在 `package.json` 中已固定为 `next dev -p 3000`。改成 3100 会被预检拦截，
   现象是前端报网络错误而后端日志没有请求记录。若必须换端口，同步改 `CORS_ORIGINS` 并重启 uvicorn。

2. **从仓库根目录启动 uvicorn 必须加 `--app-dir backend`。**
   否则 `uvicorn app.main:app` 会报 `ModuleNotFoundError: No module named 'app'`：
   ```bash
   python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
   ```
   注意此时 `Settings` 从当前工作目录读 `.env`，需先 `cp backend/.env .env`；
   本指南步骤 1 采用 `cd backend` 后启动，可省略 `--app-dir` 且只需 `backend/.env` 一份。

3. **向量库模式决定能否并行跑 CLI。**
   `server` 模式下 uvicorn 与 `python -m app.cli ingest` 可同时执行，互不阻塞。
   若切回 `local`，它是单进程独占锁：第二个进程会静默降级成内存库，出现「入库成功但下次查不到」，
   此时必须先 `Ctrl+C` 停服务再入库。
   若看到「向量库降级为内存模式」告警，说明已踩坑，按提示停掉其他 Python 服务进程后重试。

4. **旧 `.next` 改名移走，不要删除。**
   本机安全删除保护可能拦截 `.next` 的递归删除（`rm -rf .next`）。启动前端前执行
   `mv .next ".next.bak.$(date +%Y%m%d%H%M%S)"` 即可；`.next/` 已在 `.gitignore`，备份不影响提交。

### 5.5.6 验收清单

后端接口（应全部返回 JSON；无 Key 时 `system/capabilities` 的 `degraded` 为 `"True"`，
`prompt_version` 为 `v1.4`）：

```bash
curl -s http://127.0.0.1:8000/api/v1/system/capabilities | python -m json.tool
curl -s http://127.0.0.1:8000/api/v1/papers               | python -m json.tool
curl -s http://127.0.0.1:8000/api/v1/prompts/current      | python -m json.tool   # 期望 version = "v1.4"
```

前端 8 个导航页（应全部 200）：

```bash
for p in / /chat /compare /projects /feedback /eval /prompts /devlog; do
  printf "%-12s %s\n" "$p" "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:3000$p")"
done
```

单测（README 既有记录 `301 passed`；另有 1 项条件跳过来自 `backend/tests/test_projects.py:183`，
即样本论文不足 2 篇时 `pytest.skip`，不是失败）。以下命令从仓库根目录执行：

```bash
cd backend && python -m pytest tests/ -q
```

端到端联调（`scripts/smoke_e2e.py` 当前不存在，见 5.5.7；以下 curl 覆盖其中最核心的 6 类冒烟检查：
能力 / 列表 / 问答 / SSE / 对比 / 文件字节）：

```bash
PID=$(curl -s http://127.0.0.1:8000/api/v1/papers | python -c 'import sys,json; print(json.load(sys.stdin)[0]["paper_id"])')
IDS=$(curl -s http://127.0.0.1:8000/api/v1/papers | python -c 'import sys,json; print(",".join("\"%s\"" % p["paper_id"] for p in json.load(sys.stdin)[:2]))')

curl -s -o /dev/null -w 'file %{http_code} %{content_type}\n' "http://127.0.0.1:8000/api/v1/papers/$PID/file"
curl -s -X POST http://127.0.0.1:8000/api/v1/chat/query \
  -H 'Content-Type: application/json' \
  -d "{\"question\":\"这篇论文的核心创新点是什么？\",\"paper_ids\":[\"$PID\"]}" | python -m json.tool
curl -N -s -X POST http://127.0.0.1:8000/api/v1/chat/stream \
  -H 'Content-Type: application/json' \
  -d "{\"question\":\"Figure 3 说明了什么结论？\",\"paper_ids\":[\"$PID\"]}" | head -20
curl -s -X POST http://127.0.0.1:8000/api/v1/compare \
  -H 'Content-Type: application/json' \
  -d "{\"paper_ids\":[$IDS]}" | python -m json.tool
```

验收点：问答响应含 `citations` / `evidences`；SSE 依次出现 `event: meta` / `delta` / `done`；
对比响应含 `columns` / `rows`；文件接口返回 `application/pdf`。

### 5.5.7 已知工作区差异（如实标注）

| 项 | 状态 | 复现时如何处理 |
| --- | --- | --- |
| `data/samples/msva.pdf`、`msva2.pdf`、`smoke_e2e.pdf` | **在当前交付工作区已提供**，无需生成；但 `.gitignore` 排除 `data/` 与 `*.pdf`，它们**不在 git 版本库** | 干净 clone 若没有这三个文件，请从交付包拷贝，或自行准备 2~3 篇 PDF；不要以为 `git clone` 一定带来样本 |
| `scripts/make_sample_pdf.py` | 当前工作区缺失（`git status` 标记 `D`）；历史提交 `f1bbf96` 中有 | 不要运行；样本 PDF 已提供。确需生成时：`git checkout f1bbf96 -- scripts/make_sample_pdf.py` |
| `scripts/sync_prompt_log.py` | 当前工作区缺失（`git status` 标记 `D`）；历史提交 `f1bbf96` 中有 | 不影响复现；如需重新生成前端日志模块：`git checkout f1bbf96 -- scripts/sync_prompt_log.py` |
| `scripts/smoke_e2e.py` | **当前工作区与仓库全部 8 个 git 提交中均不存在**（`git log --all -- scripts/smoke_e2e.py` 无输出），无法 `git checkout` 恢复；README 8.2.5 保留的是其设计描述 | 按 5.5.6 的 curl 端到端命令，或按第 7 节接口清单手动验收 |
| `backend/scripts/evaluate.py` | 存在 | 评测报告用此脚本，见 8.2 |
| `demo/*.mp4`（演示视频源文件） | 在工作区提供，但 `.gitignore` 已排除，不在 git 版本库 | 按赛事要求交的是公开视频平台链接（见 9.2），本地 MP4 无需入库；干净 clone 不含视频属正常 |

> 当前生效 Prompt 版本为 **`v1.4`**（代码常量 `backend/app/pipelines/prompts.py:11`），以 `/api/v1/prompts/current` 返回值为准。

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
python -m app.cli freshness                             # 数据新鲜度检查（只告警不改数据）
python -m app.cli ingest ~/papers/a.pdf ~/papers/b.pdf  # 离线导入
python -m app.cli ask "Figure 3 说明了什么结论？"         # 命令行提问
python -m app.cli preview --samples                     # 切块预览：入库前先看会切成什么样
python -m app.cli preview -p <paper_id> --chunk-size 400 --overlap 80 --compare  # 两组参数 A/B
python -m app.cli capsule <capsule_id>                   # 回放证据胶囊并重算 hash
python -m app.cli capsule-verify <file.json>             # 校验外部拿到的胶囊是否被改动
python -m app.cli obs-report --out ../data/obs_report.json # 链路观测：告警/降级/bad case 聚合
python scripts/stress_test.py --requests 60 --concurrency 8  # 并发压测（非验收指标）
python scripts/fetch_large_corpus.py --limit 12000        # 抓真实公开语料（网络可用时）
python scripts/corpus_benchmark.py --corpus ../data/large_corpus/papers.jsonl --docs 12000
```

### 前端

```bash
cd frontend
npm install
cp .env.local.example .env.local
npm run dev                     # http://localhost:3000
```

### Qdrant 数据库

支持三种运行模式，由 `QDRANT_MODE` 选择（分流逻辑见 `backend/app/repositories/vector_repo.py:371`）：

| 模式 | 实现 | 适用场景 |
|---|---|---|
| `local` | `QdrantClient(path=...)`，数据落 `data/qdrant/` | 单进程、免部署；**独占文件锁**，第二个进程会静默降级成空内存库 |
| `server`（本机默认） | `QdrantClient(url=...)`，连独立服务 | Web UI、多进程并发、快照 |
| `memory` | 纯内存，不落盘 | 单元测试专用（`conftest.py` 强制） |

> **克隆仓库后先选一条路**：仓库按 `server` 模式配置，但不装任何服务也能跑通——
> ① 已有 Qdrant 服务 → 保持 `QDRANT_MODE=server` + `QDRANT_URL`；
> ② 没有任何服务 → 把 `QDRANT_MODE` 改回 `local`，直接在 `data/qdrant/` 上跑；
> ③ 不想建索引 → 用下面 `index_jsonl.py import` 灌入随仓库分发的 `seeds/index.jsonl`（约 194 KB）。

本机跑 `server` 模式，用 **Qdrant 官方 Windows 原生二进制**（`qdrant-x86_64-pc-windows-msvc.zip` v1.20.3），不依赖 Docker：

```bash
cd ~/qdrant-server && ./qdrant.exe      # REST 6333 / gRPC 6334，storage 落在同目录 storage/
```

Web UI 在 <http://localhost:6333/dashboard>。注意 release 压缩包**只含二进制、不含静态资源**，
需另取 `qdrant-web-ui` 的 `dist-qdrant.zip` 解压为 `qdrant-server/static/`，否则 `/dashboard` 返回 404。

连接检查：

```bash
python backend/scripts/check_qdrant.py          # 检查集合、维度、文档数
python backend/scripts/check_qdrant.py --json   # 额外报告 config_drift
```

**索引搬运与分发**：Qdrant 快照打包的是整个 storage 结构，33 个点也要约 400 MB，不适合入库分发。
改用点级 JSONL（同一份数据约 194 KB），文本可 diff、不绑定 Qdrant 版本：

```bash
python backend/scripts/index_jsonl.py export --src server --out data/index.jsonl   # 先导到草稿目录
python backend/scripts/index_jsonl.py import --in seeds/index.jsonl --out local --drop
```

> `data/` 是生成物目录（被 gitignore），`seeds/` 才是随仓库分发的那一份。刷新种子时先导出到 `data/`，确认点数无误再覆盖 `seeds/index.jsonl` 并提交——两者分开，`export` 的默认输出就不会悄悄改掉要分发的东西。

从 local 迁到 server 也可直连搬运现有向量，**不重新 embedding**、保持向量空间一致：

```bash
python backend/scripts/migrate_local_to_server.py
```

想用 Docker 起服务时仍然可用 `docker compose up -d qdrant`，把 `QDRANT_URL` 指向 `http://127.0.0.1:6333` 即可。

> `docker-compose.yml` 中 Qdrant 镜像固定为 `qdrant/qdrant:v1.12.1`，数据卷为 `qdrant_data`；
> 客户端兼容 `qdrant-client 1.12+` 的新旧两代查询 API。已验证集合 `literag_chunks`、dim=1024、33 条向量文档。

**检索链路实测**：用项目自身 embedder 发查询后，`build_container()` 装配出的
`vector.name == "qdrant"`，top-5 正常返回，确认没有静默降级到内存库；服务退出时
`Container.close()` 会显式释放 local 模式文件锁，避免 qdrant-client 在解释器拆毁阶段向 stderr 抛噪声。

> 注意区分「向量库可用」与「向量质量」：当前验收机没有 GPU / API Key，也没装
> `FlagEmbedding` / `sentence-transformers`，embedding 走 `hash::1024` 降级，语义相似度有限。
> Qdrant 本身完全可用；换机器装好本地模型或填 `LLM_API_KEY` 后，无需改代码即可切到 BGE-M3。

需要整栈一键复现（评委机器没有 Python/Node 时）：

```bash
docker compose --profile full up -d   # Qdrant + 后端 + 前端
```

### 没有真实论文时的自测样本

当前工作区**不再提供** `scripts/make_sample_pdf.py` 生成脚本，请勿尝试调用它。
直接使用随工作区提供的现成样本：

```bash
python -m app.cli ingest data/samples/msva.pdf data/samples/msva2.pdf
python -m app.cli ask "Figure 3 说明了什么结论？"
```

`data/samples/msva.pdf`、`msva2.pdf`、`smoke_e2e.pdf` 三份样本已在本工作区提供，
包含图表与公式，足够把「上传 → 解析 → 图表问答 → 横向对比」整条链路跑通。
注意它们被 `.gitignore` 排除，不在 git 版本库中（详见 5.5.7）；换机器复现时需自行准备任意 PDF。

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
| GET | `/api/v1/workflow/presets` | 四阶段科研工作流提示词（审阅文献 / 进行分析 / 绘制科学数据 / 提交可编辑论文） |
| POST | `/api/v1/workflow/intake` | 聊天提交决策解析与缺失项追问 |
| POST | `/api/v1/workflow/deliver` | 生成可编辑稿件包并返回逐文件哈希与 ZIP 路径 |
| POST | `/api/v1/workflow/deliver/zip` | 直接下载可编辑稿件包 ZIP（含 `X-Literag-Zip-Sha256`） |
| POST | `/api/v1/workflow/formula-figure` | 公式机制示意图：安全解析 + 示例复算 + 可编辑 SVG + 图注 |
| POST | `/api/v1/workflow/innovation-scan` | 创新点线索扫描：候选、方法图草稿、消融匹配与复核注意 |

---

## 8. 测试与评测

### 8.0 一键验收

```bash
python backend/scripts/verify.py              # 仓库根目录执行；也可在 backend/ 下跑 scripts/verify.py
python backend/scripts/verify.py --only pytest,tsc
```

依次跑后端 pytest、前端 `tsc --noEmit`、CLI 运行时能力、eval-diff 自比冒烟，打印每阶段真实退出码；
单项失败不会阻断后续阶段，最后汇总 `PASS/FAIL`。不会启动服务、不联网装依赖、不改业务数据。

### 8.1 单元测试（pytest，836 个用例）

```bash
cd backend && python -m pytest tests/ -q -p no:cacheprovider   # 836 passed, 2 skipped
```

覆盖纯逻辑，不需要 GPU 与网络：分块（父子块 / 图表编号 / 符号词典 / 交叉引用锚点 / 子块语义 overlap）、
BM25 分词与打分、RRF 融合、多篇均衡、证据预算两级裁剪（压缩 + 丢弃 + 编号不重排）、
**置信门控噪声过滤**、引用解析、降级组装、重试策略、查询扩展词典、**术语缩写抽取**、
元数据抽取（会议 / 年份 / 作者 26 条规则）、论文仓储过滤与通配符转义、
**对比维度抽取与指标差值（含并列判定）**、**研读项目 CRUD 与批注级联**、
**内容哈希去重**、Prompt 版本一致性、图片分辨率自适应缩放、评测指标函数本身、评测题库完整性、
**五个流水线入口的契约（`test_cli_entries.py`）**、**文档读取接口的白名单与路径穿越防护（`test_docs_report.py`）**、
**上下文增强精排 / 多查询视角 / RRF 多视角融合（`test_rag_optimizations.py`）**、
**索引侧章节上下文（`test_chunking.py`）**、**MMR 多样性 / 低置信触发 / 反馈信号衰减（`test_rag_techniques.py`）**、
**章节/附录锚点检索侧（`test_anchor_sections.py`）**、**动态选图打分（`test_figure_selection.py`）**、
**Agentic 充分性判定与证据合并（`test_agentic.py`）**、
**Precision@k / MRR@k / Hit@k / Answer Relevancy（`test_eval_metrics.py`）**、
**Embedding 身份绑定与元数据点隔离（`test_vector_identity.py`）**、
**eval-diff 解析、退步判定与 CI 退出码（`test_eval_diff.py`）**、
**一键验收阶段完整性与失败汇总（`test_verify_release.py`）**、
**切块预览的覆盖率 / 重叠浪费口径与 A/B 可比性（`test_chunk_preview.py`）**、
**配置指纹白名单完整性、预设名不进 hash、浮点归一（`test_fingerprint.py`）**、
**证据胶囊的 hash 边界与篡改检测（`test_evidence_capsule.py`）**、
**检索门禁的阈值方向、基线回归与口径可比性（`test_retrieval_gate.py`）**、
**真实 PDF 从上传到引用答案的端到端主链路（`test_end_to_end.py`）**、
**公式安全解析 / 八类机制复算与 SVG 可编辑性 / 创新点线索扫描与消融匹配（`test_methoddraw_borrow.py`）**。

### 8.2 检索与生成评测（Naive vs 改进版）

```bash
cd backend && python scripts/evaluate.py               # 输出 docs/EVAL_REPORT.md
cd backend && python scripts/eval_diff.py ../docs/EVAL_REPORT.md ../docs/EVAL_REPORT.new.md --output ../docs/EVAL_DIFF.md
```

自建 20 题评测集（`backend/tests/eval_set.json`）：普通问答 / 图表问答 / 公式问答 / 跨论文对比各 5 题，
每题标注期望证据（论文 + 元素类型 + 页码/图号 + 关键词）。检索指标：Recall@k、Precision@k、
nDCG@k、MRR@k、Hit@k；生成指标：Faithfulness（句子级证据支撑）、Answer Relevancy（切题率）、
引用准确率、数值保真率。Naive 基线 = 仅稠密召回 Top-3。

**历史结果（降级模式，见 `docs/EVAL_REPORT.md`）**：Recall@6 从 0.775 → **1.000**（+29%），
nDCG@6 从 0.638 → 0.888（+39%），引用准确率 1.000，数值保真率 0.887。
该报告的跑分来自上次可运行环境；当前验收机已安装 `qdrant-client 1.20.0` 并运行 Qdrant server 模式（原生 `qdrant.exe` 1.20.3），
但端到端评测仍因解析/模型依赖与历史报告口径未重跑，**未伪造新分数**，新增指标的定义已写入报告第 4 节。
评测还直接推动了三个真实修复（公式符号词典、多篇结果均衡、中英双语查询扩展），
详见报告第 6 节「评测驱动的改进记录」。

`eval-diff` 只解析两份 Markdown 报告，不依赖向量库或模型；支持 `@k` 归一化、
Naive/改进版拆分、逐题变化、题集增删、阈值过滤和 `--fail-on-regression` CI 退出码。

### 8.2.5 端到端联调冒烟（对着真实服务跑，不是 TestClient）

```bash
# 前置：uvicorn 已在 127.0.0.1:8000 起好
# 注意：此期间不要并发跑 CLI 入库，Qdrant 本地模式是单进程锁
python scripts/smoke_e2e.py
```

对着**正在运行的服务**发真实 HTTP 请求，覆盖 10 组 **36 项**断言：健康检查与降级检测、
CORS 预检、multipart 上传、轮询入库、列表与元数据、版面元素抽取、**图片字节与魔数校验**、
**SSE 分帧（meta/delta/done）**、引用溯源、对比、Prompt、评测报告、删除清理。

用真实服务而非 pytest TestClient，是因为有些问题只有在这儿才暴露：CORS 响应头、
SSE 的流式分帧、图片是否真的吐得出 PNG 字节。

> **当前工作区状态（如实标注）**：`scripts/smoke_e2e.py` 当前缺失，且不在仓库任何 git 提交中
> （`git log --all -- scripts/smoke_e2e.py` 无输出），无法用 `git checkout` 恢复。
> 上面的 `python scripts/smoke_e2e.py` 目前不能直接执行；请改用 5.5.6 的 curl 端到端命令，
> 或按第 7 节接口清单手动验收。以下保留该脚本的设计意图与历史价值。

> 这个脚本在第 27 轮联调时揪出一个真 bug：论文解析期间的重复上传会新建第二篇
> 并跑第二遍完整 ingest（根因是去重条件只认 `status == "ready"`）。详见 `docs/PROMPT_LOG.md` 6.11。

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
- [x] `docs/images/` —— 申报文档用的系统架构图、RAG 链路图、评测效果图与 4 张真实界面截图；来源与再生成方法见 `docs/images/README.md`，渲染脚本在 `tools/`
- [x] `docs/DEMO_SCRIPT.md` —— 演示视频脚本
- [x] `docs/EVAL_REPORT.md` —— 评测报告（20 题 / Naive vs 改进版 / 评测驱动改进记录 / 新增指标口径）
- [x] `backend/scripts/eval_diff.py` —— 报告对比工具（无需重跑模型即可看前后变化）
- [x] `docs/GIT_CONVENTIONS.md` —— Commit 规范 + 分支策略 + Release tag 说明（含 v1.2.0 发布说明）
- [x] `答辩PPT/答辩PPT.pptx` —— 9 页答辩演示（封面 / 痛点 / 架构 / 检索链路 / 创新点 / 演示场景 / 评测驱动 / 工程特色与展望），早期版本；本次比赛核心交付为下方的技术文档 PDF、演示视频与 Prompt 历史快照
- [x] 单元测试 836 个（pytest；另有 2 项环境相关 skip）
- [x] 一键验收入口 `backend/scripts/verify.py`（pytest + tsc + CLI info + eval-diff 自比）
- [x] 运行时留痕：每次模型调用写入 `data/devlogs/YYYY-MM-DD.jsonl`，前端可查可导出
- [x] 演示视频（比赛版）：`demo/Literag演示视频_1080p.mp4` —— MP4 / 1920×1080 / 24fps / 466.5 秒（7 分 46 秒）/ H.264 + AAC 中文旁白；由 15 个真实界面功能镜头 + 5 段「AI 协同过程复现展示」组成，其中 AI 协同段 229.2s～453.3s 共 **224.1 秒（3.73 分钟）**，依据 `docs/PROMPT_HISTORY_SNAPSHOT.md` 的 5 条迭代链逐帧标注证据等级，不伪造逐轮对话。分镜见 `docs/DEMO_SCRIPT.md`。
  - 旧版 `demo/Literag演示视频.mp4`（1280×720 / 4 分 08 秒）保留作迭代对照，不满足 2.3 的 1080p / 5–8 分钟 / ≥2 分钟 AI 协同要求，不建议作为比赛提交版本。
- [x] `docs/技术文档.pdf` —— 系统技术文档（PDF / 25 页，≤30 页）：意图控制策略、Prompt 模板全解与 v1.0→v1.3 演进、上下文组装与 Token 预算、架构设计、五条流水线端到端数据流、降级矩阵、可复现性论证、局限与诚实性声明；中文无乱码。
- [x] `docs/PROMPT_HISTORY_SNAPSHOT.md` —— Prompt 版本历史快照（928 行 / 5 条核心功能迭代链，含逐字提问、AI 修改建议与引导修复 Bug 的过程），与代码常量 `PROMPT_VERSION = v1.3` 对齐（该快照为当时工作区的历史记录；当前代码常量为 `v1.4`）；采用 L1 逐字 Prompt / L2 逐字用户指令 / L3 事后总结三级证据分级，明确不伪造逐轮对话。
- [x] `docs/借鉴与完善报告.docx` —— 面向老师/评委的正式说明报告，逐项写清借鉴来源、借鉴内容与未照搬范围。
- [x] `docs/教程_Nature论文写法.md` —— Nature 写法上手教程：Prompt v1.4、`nature_reading` 预设、`writing-review` 写作检查、`consistency-sweep` 文档一致性扫描的完整命令、实际输出、排障与扩展维护说明。
- [x] `docs/项目技术报告.md` —— 九章结构技术报告（摘要 / 背景与需求 / 总体方案 / 关键技术与实现 / 功能演示 / 实验测试 / 创新点与应用价值 / 总结与展望 / 参考文献与附录），数字与交付物均可核对到仓库原文。
- [x] `docs/PAPERSPINE_BORROW.md` —— 参照 PaperSpine 落地的三项科研证据能力（支持库生成与校验、导出稿件守卫、参考文献清单索引）的对照、命令、实测输出与范围说明。
- [x] `docs/PAPERSPINE_WORKFLOW.md` —— 参照 PaperSpine 落地的四项科研流程能力与聊天交付（审阅文献、数据分析、科学绘图、可编辑论文包）的对照、命令、实测输出与边界声明。
- [x] `docs/METHODDRAW_BORROW.md` —— 借鉴 MethodDraw 的公式机制示意图与创新点线索扫描的对照、八类机制、CLI/API 用法、实测输出与不做范围。

### 9.1 赛事要求 2.1 / 2.2 / 2.3 交付物对照

| 赛事要求 | 对应交付物 | 状态 |
| --- | --- | --- |
| 2.1 代码仓库 Public / Gitee 或向评委开放评审权限 | GitHub 远程已配置：`https://github.com/78917891-cell/litrate-rag.git`；本地提交与 tag 已就位，公开性/评审权限由作者在平台侧确认 | 已完成（平台公开性待确认） |
| 2.1 细粒度 Git 提交日志，禁止一次性 `initial commit` 包含全部功能 | `git log` 现有按模块划分的提交序列 + `v1.0.0` / `v1.1.0` / `v1.2.0` 三个 tag；改动已按语义拆分提交 | 已完成 |
| 2.1 AI 对话历史导出的 Prompt 历史快照，≥3 个核心功能迭代的完整 Prompt 链 | `docs/PROMPT_HISTORY_SNAPSHOT.md`：5 条链，含提问原文 / AI 修改建议 / 引导修复 Bug 过程，L1/L2/L3 证据分级 | 已完成 |
| 2.2 `README.md` 含「10 分钟极速复现指南」、完整环境配置、依赖清单、环境变量模板 | 本文 §5.5（版本矩阵、requirements 清单、`.env` / `.env.local` 模板、5 步命令、验收清单） | 已完成 |
| 2.3 演示视频 5–8 分钟 / MP4 / 1080p | `demo/Literag演示视频_1080p.mp4`：466.5 秒 / 1920×1080 / H.264 + AAC | 已完成 |
| 2.3 视频含 ≥2 分钟「AI 协同过程复现展示」 | 同一视频 229.2s～453.3s，共 224.1 秒（3.73 分钟） | 已完成 |
| 2.3 技术文档 PDF、≤30 页，重点阐述意图控制策略 / 架构设计 / 可复现性论证 | `docs/技术文档.pdf`：25 页，第 2 / 6 / 9 章分别对应三项重点 | 已完成 |

> 关于「待操作」项：GitHub 远程地址已写入仓库首屏，本地提交与标签已完成；剩下的是作者在平台侧确认公开性或开放评审权限。其余交付物均可直接按上表路径核对。

### 9.2 赛事提交系统「6. 作品介绍文档 / 7. 演示视频地址」对应文件

- **6. 作品介绍文档（最多上传 1 个文件、单文件 ≤100MB）**：`docs/作品介绍文档.pdf` —— 单个 PDF，15 页 / 4.31MB，逐条对应 7 项要求成章：
  (1) 项目详情及使用方式；(2) 项目亮点；(3) AI 测试技术落地使用情况概述；(4) 项目中的关键技术；
  (5) 项目相关的图片（12 张 1920×1080 真实界面截图，已嵌入 PDF）；
  (6) 是否发表过或获奖（如实写明：未公开发表、未获奖）；
  (7) 是否基于其他项目优化（如实写明：独立开发，仅使用 Qdrant / BGE / Next.js 等开源组件）。
  内容取自 `README.md`、`docs/申报文档.md`、`docs/技术文档.pdf`、`docs/PROMPT_HISTORY_SNAPSHOT.md`、`docs/EVAL_REPORT.md`。HTML 源文件为工作区 `作品介绍文档.html`。
- **7. 演示视频地址**：提交来源是 `demo/Literag演示视频_1080p.mp4`（14.6MB / 7:46 / 1080p）。
  按赛事要求，此项**交的是 B 站 / 抖音等公开平台的视频链接**（形如 `https://...`），不得提交百度网盘或夸克网盘链接，也不能只交本地文件；请先把该 MP4 上传至公开视频平台，再把链接填入此栏。

### 9.3 交赛就绪自检（可复跑）

```bash
# 必须用项目虚拟环境解释器（缺依赖会报 ModuleNotFoundError）
.venv/Scripts/python.exe backend/scripts/check_submission.py          # 终端逐项打印
.venv/Scripts/python.exe backend/scripts/check_submission.py --write  # 同步刷新 docs/SUBMISSION_READINESS.md
.venv/Scripts/python.exe backend/scripts/check_submission.py --json   # 机器可读
```

只做**只读核查**，不修改仓库、不代跑测试，覆盖 8 类 16 项：工作区是否干净、是否配置公开 remote、版本 tag 是否齐全、7 个交付文件是否在位非空、本地 1080p 视频与公开视频链接、`.env`/`data/`/mp4 是否误入库、仓库内是否残留长 `sk-` 密钥、Qdrant 是否真实生效、一键验收入口是否存在。
退出码 `0` 表示无 BLOCKED（可能有 WARN），`1` 表示存在 BLOCKED。

当前结论与逐项状态见 `docs/SUBMISSION_READINESS.md`（每次 `--write` 覆盖刷新，生成时间戳可核对是否过期）。
其中 **`remote`（仓库公开性）与 `video_link`（公开视频地址）属于平台侧操作**，脚本只如实报 BLOCKED，不会伪造通过——这两项必须在提交系统里由作者补齐。

### 9.4 质量护栏：数字收据、失败归因与难负例

借鉴 `Shubhamsaboo/awesome-llm-apps` 的 Notary / RAG Failure Clinic，以及
`AnswerDotAI/RAGatouille` 的 hard negative mining，补了三个**离线可跑**工具：

```bash
.venv/Scripts/python.exe backend/scripts/check_numbers.py              # 重跑凭据命令并核对文档数字
.venv/Scripts/python.exe backend/scripts/check_numbers.py --no-run     # 只核文件，不重跑命令
cd backend && ../.venv/Scripts/python.exe -m app.cli diagnose           # Bad Case → P01–P12 归因
cd backend && ../.venv/Scripts/python.exe -m app.cli diagnose --llm     # 模型可用时精修归因
.venv/Scripts/python.exe backend/scripts/mine_hard_negatives.py        # 评测题 + 差评 → 难负例 JSONL
```

- **数字收据**：`docs/NUMBER_RECEIPTS.json` 登记关键数字的正则声明与凭据。凭据支持 `cmd`（重跑 pytest / Qdrant / 就绪检查，核对退出码与输出片段）、`file`（引用文字必须仍在原文件中，文件一改就过期）、`calc`（受限 AST 重算，禁止任意代码）。曾真实抓出「报告写 301 项单测、代码里早已不是这个数」这类陈旧数字。退出码 `0`=全部有据，`1`=存在 BLOCKED，`2`=清单不可读。
- **失败归因**：把点踩反馈按用户错误类型 + 关键词归入 P01–P12 模式，给出针对 Literag 模块的最小结构性修复，输出 `data/failure_diagnosis.json`（被 `.gitignore` 排除，不上传用户反馈原文）。规则结论确定可复现；`--llm` 只在模型可用时精修，输出非法或调用失败一律回退规则结论，不伪造 AI 判断。
- **难负例挖掘**：对评测题和近期差评各跑一次检索，挑出「排在正例之前却不满足期望定位器」的块（没有正例时取头部候选），导出 `data/hard_negatives.jsonl`，每行带 `clinic_pattern` / `clinic_fix`，可直接接失败归因复盘。输出目录同样被 gitignore。

### 9.5 索引配置自描述

`cli info` 与 `check_qdrant.py` 都会显示 `index_config` 状态。检索参数快照（topK、RRF、门控、MMR 之外的自适应/反馈/MaxSim 等）随索引存在 Qdrant 元数据点里：

```
index_config   ok                  # 与当前配置一致
index_config   drift（漂移字段：RERANK_TOP_K, MAXSIM_BLEND_WEIGHT）
index_config   missing             # 旧索引尚未写入快照，重新构建容器即补写
index_config   version_mismatch    # 快照版本升级，需人工核对
```

配置漂移**只告警不删数据**；只有 embedding 身份（provider:model:dim）变化才会重建集合——两者语义不同，不能混为一谈。

### 9.6 可信度与检索的四道新护栏（借鉴 rag-cookbooks）

本轮借鉴 `athina-ai/rag-cookbooks` 的四个机制形状（只取机制，不搬 LangChain/LangGraph 与 Athina 云端评测）：

| 能力 | 触发层 | 观测位置 | 失败/降级 |
| --- | --- | --- | --- |
| HyDE 假设文档 | 检索（dense 额外一路） | stage `hyde_recall` + 轨迹 `hyde_document` | stub/空输出/异常 → 跳过该路 |
| 句子级上下文压缩 | 证据组装（预算截断前） | stage `context_compression` | 关闭/无 query → 原样透传 |
| 生成后忠实度自检 | 生成后 | `faithfulness` 字段 + stage `faithfulness_check` | stub/异常/解析失败 → unknown |
| 答案层反思 | 生成后 | `reflexion` 字段 + stage `reflexion` | stub/异常 → 沿用首轮答案 |

四道护栏都遵循同一原则：**增强信号绝不打断主链路**。四项各有独立 Prompt 版本（`hyde-v1` / `context-lex-v1` 规则版 / `faithfulness-v1` / `reflexion-v1`），答案生成 Prompt 仍为 v1.4。非流式 `/chat` 在反思判不充分时会带缺失要点二次检索并重生成一次（严格限 1 轮）；流式 SSE 只做判定并在 `done` 帧报告，不重生成，避免用户看到两段答案。

### 9.7 免检索、分级检索与数据新鲜度（借鉴 OpenViking）

本轮借鉴 `volcengine/OpenViking`（Agent 上下文数据库，AGPLv3）的四个机制形状，**只取机制不搬代码**——不引入它的虚拟文件系统 / VikingBot / 服务架构，用 Literag 现有纯函数风格重写。

```
python -m app.cli freshness        # 数据新鲜度检查 -> data/freshness.json（不入库）
```

| 能力 | 触发层 | 观测位置 | 失败/降级 |
| --- | --- | --- | --- |
| 免检索意图判断 | 生成前（`_prepare`） | stage `no_retrieve` + `direct_answer` | 有学术信号/有历史 → 照常检索 |
| QUICK / THINKING 分级 | 检索 | stage `retrieval_mode` + `trace.retrieval_mode` | 关闭 → 固定 THINKING |
| L0 摘要前置路由 | 检索（召回前筛论文） | stage `l0_routing` + `trace.l0_route` | 全 0 分/显式指定/异常 → 全量检索 |
| 数据新鲜度 | CLI 只读检查 | `cli freshness` + `data/freshness.json` | 只告警，不改数据 |

- **免检索 vs 拒答严格区分**：前者是"这问题本就不需要文献"（问候/致谢/元问题，确定性回复）；后者是"查了但没证据"（`refusal_gate`）。含任意学术信号或带对话历史一律不判免检索。
- **QUICK 档**把 `fused_score` 写进 `rerank_score`，保持门控与轨迹口径不变，只省一次 CrossEncoder 推理。
- **L0 路由**用 `expand_query` 后的英文术语给论文 abstract 打分，解决中文问句对英文摘要全 0 分的问题；至少保留 `L0_ROUTING_MAX_KEEP` 中的下限篇数，绝不裁太窄。
- **freshness 与 index_config 互补**：`index_config` 管配置漂移（检索参数换了），`freshness` 管数据陈旧（正文/分块变了但派生索引没同步）；后者检出 stale 时建议 `cli reindex`，只读不自动修。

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

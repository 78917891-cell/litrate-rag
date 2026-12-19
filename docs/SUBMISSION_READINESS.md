# 竞赛提交就绪检查

> 生成时间：2026-12-19T16:40:00+08:00
> 结论：**不可提交**；PASS 15 / WARN 0 / BLOCKED 2

| 状态 | 检查项 | 说明 | 处理建议 |
| --- | --- | --- | --- |
| BLOCKED | 工作区干净 | 有 5 个未提交改动（已排除检查产物 docs/SUBMISSION_READINESS.md） | 先按语义提交或撤销 README / 申报文档 / 作品介绍 PDF 及数字收据改动 |
| PASS | 公开仓库 / 评审权限 | origin	https://github.com/78917891-cell/litrate-rag.git (fetch) | — |
| PASS | 版本 tag | 已有 v1.0.0 / v1.1.0 / v1.2.0；最近 tag=v1.2.0 | — |
| PASS | 交付文件 README.md | 77,475 bytes，已入库 | — |
| PASS | 交付文件 docs/技术文档.pdf | 2,151,001 bytes，已入库 | — |
| PASS | 交付文件 docs/作品介绍文档.pdf | 4,514,775 bytes，已入库 | — |
| PASS | 交付文件 docs/PROMPT_HISTORY_SNAPSHOT.md | 75,228 bytes，已入库 | — |
| PASS | 交付文件 docs/PROMPT_LOG.md | 76,698 bytes，已入库 | — |
| PASS | 交付文件 docs/EVAL_REPORT.md | 9,430 bytes，已入库 | — |
| PASS | 交付文件 docs/借鉴与完善报告.docx | 4,324,088 bytes，已入库 | — |
| PASS | 交付文件 答辩PPT/答辩PPT.pptx | 53,133 bytes，已入库 | — |
| PASS | 本地 1080p 演示视频 | 15,311,238 bytes | — |
| BLOCKED | 公开视频链接 | README 中没有 B 站/抖音/腾讯视频/YouTube 链接 | 把 1080p 视频上传到公开平台，将链接填入 README §9.2 和提交系统（不要交网盘链接） |
| PASS | .env 未入库 | 未跟踪 .env / data / mp4 | — |
| PASS | 疑似真实 API Key | 未发现长 sk- 密钥 | — |
| PASS | Qdrant 数据库 | server / literag_chunks / dim=1024 / points=33 | — |
| PASS | 一键验收入口 | backend/scripts/verify.py 存在；本检查不代跑（请在提交前单独执行） | — |

## 说明

- 本检查只覆盖仓库内可核查项，不代替平台侧提交。
- `remote`（仓库公开性）与 `video_link`（公开视频地址）属于作者平台侧操作，脚本只如实报 BLOCKED，不会伪造通过。
- 当前 2 项 BLOCKED 是工作区未提交改动与公开视频链接；前者提交后会自动消失，后者需要上传公开视频并回填链接。
- 本次使用解释器：`C:\Users\ASUS\Desktop\RAG\.venv\Scripts\python.exe`；若在别的环境复跑请用项目 `.venv`，否则 Qdrant 项会因缺依赖报 WARN。
- 提交前建议再跑：`python backend/scripts/verify.py`（本检查不代跑测试）。

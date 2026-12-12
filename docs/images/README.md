# 文档配图

`docs/申报文档.md` 引用的全部图片都在这里。**没有一张是示意图或设计稿**，每张都能追到来源。

| 文件 | 用在哪 | 怎么来的 |
| --- | --- | --- |
| `fig1_arch.png` | 申报文档 §1.1 | `tools/diagrams/arch.html` 渲染（手写 HTML/CSS 布局，数据取自 `backend/app/` 实际目录结构） |
| `fig2_effect.png` | 申报文档 §2.4 | `tools/diagrams/effect.html` 渲染，数字全部来自 `docs/EVAL_REPORT.md` |
| `fig3_flow.png` | 申报文档 §3.1 | `tools/diagrams/flow.html` 渲染，阶段名与顺序取自 `/chat` 检索轨迹面板真实上报的 trace |
| `fig4_ui_home.png` | 申报文档 §4.1 | 本地起后端 + 前端后，用 Edge 无头 + CDP 截真机页面（`tools/capture_screens.py`） |
| `fig5_ui_chat.png` | 申报文档 §4.1 | 同上；脚本在页内真实输入「Figure 3 说明了什么结论？」并等 SSE 完成再截 |
| `fig6_ui_eval.png` | 申报文档 §4.1 | 同上 |
| `fig7_ui_prompts.png` | 申报文档 §4.1 | 同上 |
| `arch.png` `flow.png` `effect.png` | 答辩 PPT / 打印复用 | 上述三张图的原始尺寸（2490 px 宽），文档里用的是缩到 1800 px 的 `fig*` 版 |

## 关于截图里的「降级模式」

`fig4`–`fig7` 右上角显示「降级模式」，回答区带「未配置 LLM_API_KEY，非大模型生成」提示条。

这是**产品的真实状态**，不是出错：截图环境没有 API Key，生成那一步由证据原文拼装，并由产品主动标注。
检索链路、证据块、阶段耗时、引用页码全部是真实数据。文档里也按这个口径写了图注，没有裁掉提示条。

## 怎么重新生成

```bash
# 1) 三张图（改 HTML 后重渲染，需要 Edge；先在 tools/diagrams 起静态服务）
cd tools/diagrams && python -m http.server 8899 --bind 127.0.0.1 &
cd ../.. && python tools/render_diagrams.py arch flow effect

# 2) 界面截图（先另开两个终端把后端 8000 与前端 3000 跑起来）
python -m uvicorn app.main:app --app-dir backend --port 8000 --host 127.0.0.1
cd frontend && npx next dev -p 3000
# 然后回到仓库根：
python tools/capture_screens.py home chat eval prompts
```

两个脚本都依赖 Windows 自带的 Edge（走 `--remote-debugging-port` 裸 CDP），
不依赖 Playwright——本机装不上，但 Edge 的 CDP 足够完成「导航 → 注入 JS 交互 → 截图」。

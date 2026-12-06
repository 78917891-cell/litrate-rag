"""Prompt 版本路由：把提示词演进过程暴露成可查询接口。

当前生效版本直接读 `pipelines.prompts.PROMPT_VERSION`，避免"文档写 v1.2、
代码其实还是 v1.1"这种答辩现场最尴尬的不一致。
"""
from __future__ import annotations

from fastapi import APIRouter

from app.pipelines import prompts as prompt_defs
from app.schemas.prompt import PromptVersionListOut, PromptVersionOut

router = APIRouter(prefix="/prompts", tags=["prompts"])

# 版本演进档案：每一条都对应一次真实的 bad case 复盘（详见 docs/PROMPT_LOG.md）
CHANGELOG: list[PromptVersionOut] = [
    PromptVersionOut(
        version="v1.0",
        status="archived",
        summary="最朴素的问答提示，只把证据和问题拼在一起。",
        problem="模型大量补充“论文外常识”，输出里分不清哪些是原文、哪些是它自己想的；"
                "评测集上引用准确率低，bad case 集中在“看起来对但查无此据”。",
        changes=[],
        snippet="你是论文助手，请根据以下内容回答问题：{evidence}\n问题：{question}",
    ),
    PromptVersionOut(
        version="v1.1",
        status="archived",
        summary="加入防幻觉硬约束：只能用证据、没有就说不知道、必须标来源。",
        problem="约束写得太粗，来源标注不稳定：经常漏标 [E*]，甚至编造页码和图号——"
                "而页码恰恰是研读场景最需要可核验的字段。",
        changes=[
            "新增“只能使用证据回答，没有就说不知道”约束",
            "要求回答附带来源标注",
        ],
        snippet="只能使用证据回答，没有就说不知道，并标注来源。",
    ),
    PromptVersionOut(
        version="v1.2",
        status="current",
        summary="结构化证据头 + 固定输出骨架 + 区分“原文/推断”，让引用可被程序校验。",
        problem="v1.1 下来源仍是自由文本，无法自动校验；且模型会把推断混进正文陈述，"
                "读者无法分辨事实与推测。",
        changes=[
            "系统提示明确 6 条硬约束（只用证据 / 必带 [E*] / 区分原文与推断 / "
            "图表要图号页码 / 公式给 LaTeX 并解释符号 / 证据不足要明说）",
            "输出固定为四小节：结论、细节展开、推断（非原文）、证据不足说明",
            "证据块自带来源头 [E1] 来源：论文《X》第 N 页 · 章节 · Figure 3，模型无需猜页码",
            "图证据额外追加【VLM 视觉解读】段落",
        ],
        snippet="【证据】（Prompt 版本 {version}）\n[E1] 来源：论文《X》第 N 页 · 章节：… · Figure 3",
    ),
    PromptVersionOut(
        version="v1.3",
        status="current",
        summary="公式强制 $$…$$ 定界符，让 LaTeX 真正渲染出来。",
        problem="v1.2 只要求“给出 LaTeX 原文”，没规定定界符。模型输出的裸 LaTeX "
                "（如 L = Σ_i λ_i …）前端 KaTeX 识别不了，原样吐成字符串——"
                "页面上写了“公式已渲染”，实际一条都没渲染。降级模式的证据拼装同样漏了这层。",
        changes=[
            "系统提示第 4 条明确：独立公式用 $$…$$、行内公式用 $…$，不写定界符用户看不懂",
            "降级答案组装给公式证据自动补 $$…$$（优先 latex 字段，无则回退 text）",
        ],
        snippet="涉及公式时，必须给出 LaTeX 原文…必须**用 $$…$$ 包裹（独立成段）或 $…$ 包裹（行内）",
    ),
]


@router.get("/versions", response_model=PromptVersionListOut)
def list_prompt_versions() -> PromptVersionListOut:
    """列出全部 Prompt 版本档案，并标注当前生效版本。

    当前版本以代码常量为准：若有人改了 `PROMPT_VERSION` 却没来得及补档案，
    这里会把缺失版本补一条占位记录，保证接口始终自洽。
    """
    current = prompt_defs.PROMPT_VERSION
    items = [
        PromptVersionOut(
            version=v.version,
            status="current" if v.version == current else "archived",
            summary=v.summary,
            problem=v.problem,
            changes=list(v.changes),
            snippet=v.snippet.replace("{version}", current),
        )
        for v in CHANGELOG
    ]
    known = {v.version for v in CHANGELOG}
    if current not in known:
        items.append(
            PromptVersionOut(
                version=current,
                status="current",
                summary="当前生效版本（尚未补充演进档案，请同步更新 CHANGELOG 与 docs/PROMPT_LOG.md）。",
            )
        )
    return PromptVersionListOut(current=current, items=items)


@router.get("/current")
def current_prompt_version() -> dict:
    """轻量接口：只返回当前生效版本号，供证据头 / 前端角标快速对齐。"""
    return {"version": prompt_defs.PROMPT_VERSION}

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
        status="archived",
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
        status="archived",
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
    PromptVersionOut(
        version="v1.4",
        status="current",
        summary="答案按 Nature 论文写法校准：主张强度对齐证据、证据链五环、数值与术语一致。",
        problem="v1.3 解决了公式渲染，但答案文字仍像“摘要拼盘”：证据只说 may/suggest，结论却写成 "
                "does/proves；总结里出现“首次/革命性/必然”等无依据强断言；论文的缺口、适用边界"
                "与意义经常缺失；同一指标在不同小节写成不同小数位（0.775 与 0.7750），术语也有多种写法。"
                "评审核对时这类问题最容易被当成过度宣称或数据不自洽。",
        changes=[
            "第 7 条 主张校准：证据 may/suggest 不得升级为 does/proves；无依据禁用“首次/首创/"
            "unprecedented/革命性/完全解决/所有场景”等强断言",
            "第 8 条 证据链五环：按 缺口→做法→发现→边界→意义 组织贡献叙述，缺哪环明说，不编造",
            "第 9 条 数值一致：同一指标保持相同小数位，同一物理量不混用两种单位",
            "第 10 条 术语一致：同一概念全文同一种写法，首次出现给英文原文",
            "第 11 条 边界声明：写清适用数据/设置/条件，不确定处用校准表述",
            "新增第 6 个研读预设 nature_reading（Nature 式论证研读），配套 writing-review 离线检查命令",
        ],
        snippet="主张强度不得超过证据：证据 say may，结论不写 does；无依据不写“首次/革命性”；"
                "同一数值保持同一小数位。",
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

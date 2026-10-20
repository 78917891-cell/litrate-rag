"""中英双语查询扩展词典。

场景：中文用户提问，论文库是英文论文。降级模式（哈希向量 + 自研 BM25）
无法像 BGE-M3 那样做跨语言语义匹配，需要显式的双语桥接。
即使是正式模式，查询扩展也能提升召回（标准 IR 技术）。

设计约束：
- 只做「追加同义词」，不改写用户原问题（原问题仍然完整参与检索）；
- 词条保持精简，覆盖 CV/NLP 论文高频概念，避免过度扩展引入噪声；
- 命中情况记入检索阶段详情，保证可解释、可复现。
"""
from __future__ import annotations

import re

# key = 中文查询词，value = 追加的英文检索词（空格分隔）
QUERY_LEXICON: dict[str, str] = {
    "核心贡献": "contribution contributions",
    "贡献": "contribution contributions",
    "创新点": "novel novelty contribution",
    "主干网络": "backbone",
    "骨干网络": "backbone",
    "网络结构": "architecture network structure",
    "损失函数": "loss function objective",
    "目标函数": "objective loss function",
    "数据集": "dataset datasets benchmark",
    "评价指标": "metric metrics evaluation",
    "指标": "metric metrics",
    "消融": "ablation",
    "基线": "baseline",
    "参数量": "parameters params",
    "可训练参数": "trainable parameters",
    "精度": "accuracy",
    "对比": "comparison compare versus vs",
    "比较": "comparison compare versus vs",
    "实验": "experiment experiments",
    "实验设置": "experimental setup setting",
    "表格": "table",
    "表中": "table",
    "插图": "figure",
    "如图": "figure",
    "公式": "formula equation",
    "方法": "method approach",
    "结论": "conclusion",
    "训练": "training train",
    "推理": "inference",
    "特征": "feature features",
    "模块": "module",
    "设计": "design",
    "架构": "architecture",
    "性能": "performance",
    "效率": "efficiency",
    "适配器": "adapter",
    "预训练": "pretrained pretrain",
    "微调": "finetune fine-tune",
    "冻结": "frozen freeze",
    "视觉": "vision visual",
    "语义": "semantic",
    "分割": "segmentation",
    "检测": "detection",
    "分类": "classification",
    "泛化": "generalization",
    "鲁棒": "robust robustness",
    "瓶颈": "bottleneck",
    "上采样": "upsample upsampling",
    "下采样": "downsample",
    "卷积": "convolution conv",
    "注意力": "attention",
    "transformer": "transformer",
    "编码器": "encoder",
    "解码器": "decoder",
}


# 「Long Name (LN)」形式的缩写定义，例如 "Vision Transformer (ViT)"
ACRONYM_DEF_RE = re.compile(
    r"\b([A-Z][A-Za-z0-9\-]+(?:\s+[A-Za-z0-9\-]+){0,4})\s*\(([A-Z][A-Za-z0-9\-]{1,10})\)"
)
# 论文正文里出现的候选缩写 token（2~10 位字母数字，允许连字符）
BARE_ACRONYM_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9\-]{1,9})\b")
# 句首大写、常见英文词、会议名一律不算术语
_STOP_ACRONYMS = {
    "I", "A", "AN", "THE", "IN", "ON", "AT", "OF", "TO", "AND", "OR", "IF",
    "WE", "OUR", "THIS", "THAT", "IT", "IS", "AS", "BY", "FOR", "FROM", "WITH",
    "TABLE", "FIGURE", "EQUATION", "EQ", "FIG", "TAB", "ET", "AL", "EG", "IE",
    "CVPR", "ICCV", "ECCV", "NIPS", "ICML", "ICLR", "AAAI", "ACM", "IEEE",
}


def extract_acronyms(text: str, limit: int = 40) -> list[dict[str, str]]:
    """从论文文本里抽取术语缩写（含首次出现的全称），供术语词典面板展示。

    两种来源：
    1. 显式的「全称 (缩写)」定义 —— 最可靠，直接成对录入；
    2. 正文里裸用的大写缩写 —— 兜底补充，只有缩写没有全称。

    这是纯规则抽取、零模型调用：降级模式下同样可用，
    也不会因为模型不可用就让术语面板变成空壳。
    """
    src = text or ""
    seen: set[str] = set()
    out: list[dict[str, str]] = []

    for m in ACRONYM_DEF_RE.finditer(src):
        abbr = m.group(2).strip()
        full = m.group(1).strip()
        key = abbr.lower()
        if key in seen or abbr.upper() in _STOP_ACRONYMS:
            continue
        seen.add(key)
        out.append({"term": abbr, "full": full, "source": "definition"})
        if len(out) >= limit:
            return out

    for m in BARE_ACRONYM_RE.finditer(src):
        abbr = m.group(1).strip()
        key = abbr.lower()
        if key in seen or abbr.upper() in _STOP_ACRONYMS:
            continue
        # 学术缩写通常含 ≥2 个大写字母：mIoU / ViT / FLOPs 都满足，
        # 而句首大写的普通词（Method / However）不满足，天然被过滤掉。
        if sum(1 for ch in abbr if ch.isupper()) < 2:
            continue
        seen.add(key)
        out.append({"term": abbr, "full": "", "source": "usage"})
        if len(out) >= limit:
            break
    return out


def expand_query(query: str) -> tuple[str, list[str]]:
    """返回 (扩展后的查询, 命中的词条列表)。

    扩展词追加在末尾：原问题完整保留，BM25 对新增词条的命中只会提升
    相关块的排名，不会把原问题的匹配信号挤掉。
    """
    q = query or ""
    hits: list[str] = []
    extras: list[str] = []
    for zh, en in QUERY_LEXICON.items():
        if zh in q:
            hits.append(zh)
            extras.append(en)
    if not extras:
        return q, []
    expanded = f"{q} {' '.join(extras)}".strip()
    return expanded, hits


__all__ = ["QUERY_LEXICON", "expand_query", "extract_acronyms"]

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


__all__ = ["QUERY_LEXICON", "expand_query"]

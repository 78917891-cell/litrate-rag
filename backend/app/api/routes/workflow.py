"""科研工作流路由：四阶段提示词、聊天提交解析、可编辑稿件包交付。

只暴露纯函数管线的薄包装；交付前执行稿件守卫与图表故事/正文引用校验，
存在 error 时以 422 返回可定位的问题列表，不产出误导性的"已交付"状态。
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.core.errors import ValidationFailedError
from app.pipelines.formula_figure import export_formula_figure
from app.pipelines.innovation_finder import export_innovation_scan
from app.pipelines.manuscript_delivery import (
    DELIVERY_VERSION,
    WORKFLOW_PRESETS,
    assemble_manuscript,
    parse_chat_intake,
)

router = APIRouter(prefix="/workflow", tags=["workflow"])


class IntakeRequest(BaseModel):
    message: str = ""
    current: dict[str, Any] = Field(default_factory=dict)


class DeliverRequest(BaseModel):
    intake: dict[str, Any] | str
    sections: list[dict[str, str]] | dict[str, str]
    evidence_blocks: list[Any] = Field(default_factory=list)
    support_bank: dict[str, Any] | None = None
    results_validation: dict[str, Any] | None = None
    evidence_ledger: dict[str, Any] | None = None
    literature_review: dict[str, Any] | None = None
    figure_story: dict[str, Any] | None = None
    figure_svg: str | None = None
    figure_caption: str | None = None
    references: list[str] = Field(default_factory=list)


class FormulaFigureRequest(BaseModel):
    formula: str = ""
    mechanism: str | None = None
    values: dict[str, Any] = Field(default_factory=dict)
    spec: dict[str, Any] = Field(default_factory=dict)
    title: str = ""


class InnovationScanRequest(BaseModel):
    method_text: str
    formulas: list[str] = Field(default_factory=list)
    ablations: list[dict[str, Any]] = Field(default_factory=list)
    evidence_blocks: list[Any] = Field(default_factory=list)
    title: str = ""


def _resolve_intake(value: dict[str, Any] | str) -> dict[str, Any]:
    if isinstance(value, str):
        return parse_chat_intake(value)["intake"]
    return dict(value)


def _run_delivery(req: DeliverRequest, output_dir: str | Path) -> dict:
    return assemble_manuscript(
        _resolve_intake(req.intake),
        sections=req.sections,
        evidence_blocks=req.evidence_blocks,
        support_bank=req.support_bank,
        results_validation=req.results_validation,
        evidence_ledger=req.evidence_ledger,
        literature_review=req.literature_review,
        figure_story=req.figure_story,
        figure_svg=req.figure_svg,
        figure_caption=req.figure_caption,
        references=req.references,
        output_dir=output_dir,
    )


def _or_422(result: dict) -> dict:
    if not result["ok"]:
        raise ValidationFailedError("可编辑稿件交付未通过校验", details={
            "version": result.get("version", DELIVERY_VERSION),
            "stage": result.get("stage"),
            "findings": result.get("findings", []),
            "missing_fields": result.get("missing_fields", []),
        })
    return result


@router.get("/presets")
def workflow_presets() -> list[dict]:
    """四阶段聊天提示词：审阅文献 / 进行分析 / 绘制科学数据 / 提交可编辑论文。"""
    return WORKFLOW_PRESETS


@router.post("/formula-figure")
def formula_figure(req: FormulaFigureRequest) -> dict:
    """公式机制图解：示意数值由公式与输入确定性计算，输出可编辑 SVG。"""
    try:
        return export_formula_figure(
            req.formula,
            mechanism=req.mechanism or None,
            values=req.values,
            spec=req.spec,
            title=req.title,
        )
    except ValueError as exc:
        raise ValidationFailedError("公式图解生成失败", details={"error": str(exc)}) from exc


@router.post("/innovation-scan")
def innovation_scan(req: InnovationScanRequest) -> dict:
    """创新点线索扫描：候选线索、方法图草稿、消融匹配与复核清单（advisory only）。"""
    try:
        return export_innovation_scan(
            req.method_text,
            formulas=req.formulas,
            ablations=req.ablations,
            evidence_blocks=req.evidence_blocks,
            title=req.title,
        )
    except ValueError as exc:
        raise ValidationFailedError("创新点线索扫描失败", details={"error": str(exc)}) from exc


@router.post("/intake")
def chat_intake(req: IntakeRequest) -> dict:
    """从聊天消息增量收集提交决策，只追问缺失的必要字段。"""
    return parse_chat_intake(req.message, current=req.current or None)


@router.post("/deliver")
def deliver_manuscript(req: DeliverRequest) -> dict:
    """生成可编辑稿件包并返回逐文件哈希与 ZIP 路径。"""
    out = Path(tempfile.mkdtemp(prefix="literag-delivery-"))
    return _or_422(_run_delivery(req, out))


@router.post("/deliver/zip")
def deliver_manuscript_zip(req: DeliverRequest) -> Response:
    """直接下载可编辑稿件包 ZIP（md + docx + svg + 证据附件 + 哈希收据）。"""
    with tempfile.TemporaryDirectory(prefix="literag-delivery-") as tmp:
        result = _or_422(_run_delivery(req, tmp))
        data = Path(result["zip_path"]).read_bytes()
    return Response(
        content=data,
        media_type="application/zip",
        headers={
            "Content-Disposition": 'attachment; filename="literag_manuscript.zip"',
            "X-Literag-Zip-Sha256": result["zip_sha256"],
        },
    )

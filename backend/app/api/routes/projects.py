"""研读项目路由：项目 CRUD + 批注管理。

项目把"多篇论文 + 多次会话 + 报告 + 对比表 + 批注"打包成一个科研任务单元，
刷新页面 / 重启服务后依然能接着上一次的进度研读。
"""
from __future__ import annotations

from fastapi import APIRouter, Query

from app.api.deps import ProjectServiceDep
from app.schemas.project import (
    AnnotationCreateRequest,
    AnnotationOut,
    ProjectCreateRequest,
    ProjectDetailOut,
    ProjectOut,
    ProjectUpdateRequest,
)

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_model=ProjectOut, status_code=201)
def create_project(req: ProjectCreateRequest, service: ProjectServiceDep) -> ProjectOut:
    return ProjectOut(**service.create(
        name=req.name,
        description=req.description,
        paper_ids=req.paper_ids,
        session_ids=req.session_ids,
    ))


@router.get("", response_model=list[ProjectOut])
def list_projects(
    service: ProjectServiceDep,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[ProjectOut]:
    return [ProjectOut(**p) for p in service.list_all(limit=limit)]


@router.get("/{project_id}", response_model=ProjectDetailOut)
def get_project(project_id: str, service: ProjectServiceDep) -> ProjectDetailOut:
    return service.get(project_id)


@router.put("/{project_id}", response_model=ProjectOut)
def update_project(
    project_id: str, req: ProjectUpdateRequest, service: ProjectServiceDep
) -> ProjectOut:
    return ProjectOut(**service.update(
        project_id,
        name=req.name,
        description=req.description,
        paper_ids=req.paper_ids,
        session_ids=req.session_ids,
    ))


@router.delete("/{project_id}")
def delete_project(project_id: str, service: ProjectServiceDep) -> dict:
    service.delete(project_id)
    return {"deleted": project_id}


# ------------------------------------------------------------------ 批注
@router.post("/{project_id}/annotations", response_model=AnnotationOut, status_code=201)
def add_annotation(
    project_id: str, req: AnnotationCreateRequest, service: ProjectServiceDep
) -> AnnotationOut:
    return AnnotationOut(**service.add_annotation(
        project_id,
        req.content,
        paper_id=req.paper_id,
        target_type=req.target_type,
        target_id=req.target_id,
    ))


@router.get("/{project_id}/annotations", response_model=list[AnnotationOut])
def list_annotations(project_id: str, service: ProjectServiceDep) -> list[AnnotationOut]:
    return [AnnotationOut(**a) for a in service.list_annotations(project_id)]


@router.delete("/annotations/{annotation_id}")
def delete_annotation(annotation_id: str, service: ProjectServiceDep) -> dict:
    service.delete_annotation(annotation_id)
    return {"deleted": annotation_id}

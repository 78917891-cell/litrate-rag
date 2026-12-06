"use client";

import { useCallback, useEffect, useState } from "react";
import { Button, Card, Empty, ErrorBar, Input, SectionTitle, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import type { Paper, Project, ProjectDetail } from "@/lib/types";
import { formatTime, truncate } from "@/lib/format";

/** 项目卡片：点击展开详情，可删除（级联清除批注） */
function ProjectCard({
  project,
  active,
  onOpen,
  onDelete,
}: {
  project: Project;
  active: boolean;
  onOpen: () => void;
  onDelete: () => void;
}) {
  return (
    <div
      className={`rounded-lg border p-3 transition ${
        active ? "border-brand-300 bg-brand-50/60" : "border-ink-200 bg-white"
      }`}
    >
      <button onClick={onOpen} className="block w-full text-left">
        <p className="truncate text-sm font-medium text-ink-900">{project.name}</p>
        <p className="mt-1.5 text-[11px] text-ink-400">
          {project.paper_ids.length} 篇论文 · {project.session_ids.length} 个会话 ·{" "}
          {formatTime(project.updated_at)}
        </p>
      </button>
      <button
        onClick={onDelete}
        className="mt-2 text-[11px] text-rose-500 underline hover:text-rose-700"
      >
        删除项目
      </button>
    </div>
  );
}

export default function ProjectsPage() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [papers, setPapers] = useState<Paper[]>([]);
  const [detail, setDetail] = useState<ProjectDetail | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [newPaperId, setNewPaperId] = useState("");
  const [note, setNote] = useState("");
  const [notePaperId, setNotePaperId] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [list, paperList] = await Promise.all([api.listProjects(), api.listPapers()]);
      setProjects(list);
      setPapers(paperList);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const refreshDetail = useCallback(async (id: string) => {
    setDetail(await api.getProject(id));
  }, []);

  const open = async (id: string) => {
    try {
      await refreshDetail(id);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const create = async () => {
    setBusy(true);
    try {
      const p = await api.createProject({ name, description });
      setName("");
      setDescription("");
      await load();
      await refreshDetail(p.project_id);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const addPaper = async () => {
    if (!detail || !newPaperId) return;
    const paperIds = detail.paper_ids.includes(newPaperId)
      ? detail.paper_ids
      : [...detail.paper_ids, newPaperId];
    await api.updateProject(detail.project_id, { paper_ids: paperIds });
    setNewPaperId("");
    await refreshDetail(detail.project_id);
    await load();
  };

  const removePaper = async (pid: string) => {
    if (!detail) return;
    await api.updateProject(detail.project_id, {
      paper_ids: detail.paper_ids.filter((x) => x !== pid),
    });
    await refreshDetail(detail.project_id);
    await load();
  };

  const addNote = async () => {
    if (!detail || !note.trim()) return;
    await api.addAnnotation(detail.project_id, {
      content: note.trim(),
      paper_id: notePaperId,
    });
    setNote("");
    setNotePaperId("");
    await refreshDetail(detail.project_id);
    await load();
  };

  const removeNote = async (id: string) => {
    if (!detail) return;
    await api.deleteAnnotation(id);
    await refreshDetail(detail.project_id);
    await load();
  };

  const removeProject = async (id: string) => {
    await api.deleteProject(id);
    setDetail(null);
    await load();
  };

  const titleOf = (pid: string) => papers.find((p) => p.paper_id === pid)?.title || pid;
  const availablePapers = papers.filter((p) => !detail?.paper_ids.includes(p.paper_id));

  return (
    <div className="space-y-4">
      <Card>
        <SectionTitle
          title="研读项目"
          hint="把多篇论文、多次对话、批注打包成一个科研任务单元，刷新或重启后接着研读"
          right={
            <Button className="btn-ghost" onClick={load}>
              刷新
            </Button>
          }
        />

        <div className="mb-3 flex flex-wrap items-end gap-2">
          <div className="min-w-[180px] flex-1">
            <p className="mb-1 text-[11px] text-ink-500">项目名称</p>
            <Input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="如：语义分割综述对比"
            />
          </div>
          <div className="min-w-[220px] flex-[2]">
            <p className="mb-1 text-[11px] text-ink-500">研究问题（可选）</p>
            <Input
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="想回答的核心问题"
            />
          </div>
          <Button className="btn-primary" onClick={create} disabled={busy}>
            {busy ? "创建中…" : "新建项目"}
          </Button>
        </div>

        {error ? <ErrorBar message={error} onRetry={load} /> : null}

        {loading ? (
          <Spinner label="加载项目…" />
        ) : projects.length === 0 ? (
          <Empty title="还没有研读项目" hint="起个名字创建一个，之后可以把论文和对话挂进去" />
        ) : (
          <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
            {projects.map((p) => (
              <ProjectCard
                key={p.project_id}
                project={p}
                active={detail?.project_id === p.project_id}
                onOpen={() => open(p.project_id)}
                onDelete={() => removeProject(p.project_id)}
              />
            ))}
          </div>
        )}
      </Card>

      {detail ? (
        <Card>
          <SectionTitle title={detail.name} hint={detail.description || "未填写研究问题"} />

          <p className="mb-1.5 text-[11px] font-semibold text-ink-600">项目论文</p>
          {detail.papers.length === 0 ? (
            <p className="mb-3 text-[11px] text-ink-400">还没有加入论文</p>
          ) : (
            <ul className="mb-3 space-y-1">
              {detail.papers.map((p) => (
                <li
                  key={p.paper_id}
                  className="flex items-center gap-2 rounded-xl border border-ink-200/70 bg-white px-2.5 py-1.5 shadow-sm"
                >
                  <span className="min-w-0 flex-1 truncate text-xs text-ink-700">
                  {truncate(p.title || p.paper_id, 60)}
                  </span>
                  {p.year ? (
                    <span className="chip bg-ink-100 text-ink-600">{p.year}</span>
                  ) : null}
                  <button
                    onClick={() => removePaper(p.paper_id)}
                    className="shrink-0 text-[11px] text-rose-500 hover:text-rose-700"
                  >
                    移除
                  </button>
                </li>
              ))}
            </ul>
          )}

          <div className="mb-4 flex flex-wrap items-end gap-2">
            <div className="min-w-[200px] flex-1">
              <p className="mb-1 text-[11px] text-ink-500">添加论文</p>
            <select
              className="input"
              value={newPaperId}
              onChange={(e) => setNewPaperId(e.target.value)}
            >
              <option value="">选择论文…</option>
              {availablePapers.map((p) => (
                <option key={p.paper_id} value={p.paper_id}>
                  {truncate(p.title || p.paper_id, 50)}
                </option>
              ))}
            </select>
          </div>
          <Button className="btn-primary" onClick={addPaper} disabled={!newPaperId}>
            加入项目
          </Button>
        </div>

        <div className="border-t border-ink-100 pt-3">
          <p className="mb-1.5 text-[11px] font-semibold text-ink-600">研读批注</p>
          {detail.annotations.length > 0 ? (
            <ul className="mb-2 space-y-1">
              {detail.annotations.map((a) => (
                <li
                  key={a.annotation_id}
                  className="flex items-start gap-2 rounded-lg bg-ink-50 px-2.5 py-1.5"
                >
                  <span className="min-w-0 flex-1 text-[11px] leading-relaxed text-ink-800">
                    {a.content}
                    {a.paper_id ? (
                      <span className="ml-1 text-ink-400">（{titleOf(a.paper_id)}）</span>
                    ) : null}
                  </span>
                  <button
                    onClick={() => removeNote(a.annotation_id)}
                    className="shrink-0 text-[11px] text-rose-500 hover:text-rose-700"
                  >
                    删除
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="mb-2 text-[11px] text-ink-400">还没有批注</p>
          )}

          <div className="flex flex-wrap items-end gap-2">
            <div className="min-w-[200px] flex-[2]">
            <p className="mb-1 text-[11px] text-ink-500">新增批注</p>
            <Input
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="如：这篇的 Table 2 指标疑似统计口径不同"
            />
          </div>
          <div className="min-w-[160px] flex-1">
            <p className="mb-1 text-[11px] text-ink-500">关联论文（可选）</p>
            <select
              className="input"
              value={notePaperId}
              onChange={(e) => setNotePaperId(e.target.value)}
            >
              <option value="">不限</option>
              {detail.papers.map((p) => (
                <option key={p.paper_id} value={p.paper_id}>
                {truncate(p.title || p.paper_id, 30)}
              </option>
            ))}
          </select>
        </div>
        <Button className="btn-primary" onClick={addNote} disabled={!note.trim()}>
          添加批注
        </Button>
        </div>
        </div>
      </Card>
      ) : null}
    </div>
  );
}

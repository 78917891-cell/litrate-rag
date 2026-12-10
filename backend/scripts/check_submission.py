"""竞赛提交就绪检查：把仓库内可核查项和作者平台侧操作分开。

用法（仓库任意目录）：
    python backend/scripts/check_submission.py
    python backend/scripts/check_submission.py --write
    python backend/scripts/check_submission.py --json

退出码：
    0 = 无 BLOCKED（可能有 WARN）
    1 = 存在 BLOCKED 项
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND = REPO_ROOT / "backend"
OUTPUT = REPO_ROOT / "docs" / "SUBMISSION_READINESS.md"

REQUIRED_DOCS = [
    "README.md",
    "docs/技术文档.pdf",
    "docs/作品介绍文档.pdf",
    "docs/PROMPT_HISTORY_SNAPSHOT.md",
    "docs/PROMPT_LOG.md",
    "docs/EVAL_REPORT.md",
    "docs/借鉴与完善报告.docx",
    "答辩PPT/答辩PPT.pptx",
]

VIDEO_PATTERN = re.compile(r"(bilibili\.com|douyin\.com|v\.qq\.com|youtube\.com|youtu\.be)", re.I)


@dataclass
class Check:
    key: str
    name: str
    status: str  # PASS / WARN / BLOCKED
    detail: str
    fix: str = ""


def _git(*args: str) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8"
    )
    return proc.stdout.strip()


def _check_git_clean() -> Check:
    # 本脚本 --write 的目标文件本身就是检查产物：刷新它会把自己标记成脏改动，
    # 形成"改一次报告就永远不干净"的死循环，因此单独排除（其余改动一律计数）。
    report_rel = str(OUTPUT.relative_to(REPO_ROOT)).replace("\\", "/")
    dirty = [
        line for line in _git("status", "--porcelain").splitlines()
        if line.strip() and not line.endswith(report_rel)
    ]
    if dirty:
        return Check(
            "git_clean", "工作区干净", "BLOCKED",
            f"有 {len(dirty)} 个未提交改动",
            "先按语义提交或撤销，确保评审看到的是一致版本",
        )
    return Check("git_clean", "工作区干净", "PASS", f"git status 为空（已排除检查产物 {report_rel}）")


def _check_remote() -> Check:
    remotes = _git("remote", "-v")
    if not remotes:
        return Check(
            "remote", "公开仓库 / 评审权限", "BLOCKED",
            "本地仓库没有 remote",
            "推送到 Gitee/GitHub Public，或给评委开放仓库权限；然后把链接填入提交系统",
        )
    return Check("remote", "公开仓库 / 评审权限", "PASS", remotes.splitlines()[0])


def _check_tags() -> Check:
    tags = set(_git("tag", "--list").splitlines())
    missing = {"v1.0.0", "v1.1.0", "v1.2.0"} - tags
    if missing:
        return Check(
            "tags", "版本 tag", "WARN",
            f"缺少 {', '.join(sorted(missing))}",
            "补打本地 annotated tag，确认后再推送",
        )
    latest = _git("describe", "--tags", "--abbrev=0")
    return Check("tags", "版本 tag", "PASS", f"已有 v1.0.0 / v1.1.0 / v1.2.0；最近 tag={latest}")


def _is_tracked(rel: str) -> bool:
    proc = subprocess.run(
        ["git", "ls-files", "--error-unmatch", "--", rel],
        cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8"
    )
    return proc.returncode == 0


def _check_docs() -> list[Check]:
    out: list[Check] = []
    for rel in REQUIRED_DOCS:
        path = REPO_ROOT / rel
        if not path.is_file() or path.stat().st_size == 0:
            out.append(Check(f"doc:{rel}", f"交付文件 {rel}", "BLOCKED", "缺失或为空", "补齐文件后再提交"))
            continue
        # 光在磁盘上存在不够：评委是克隆仓库看的，未跟踪等于没交
        tracked = _is_tracked(rel)
        out.append(
            Check(
                f"doc:{rel}", f"交付文件 {rel}", "PASS" if tracked else "BLOCKED",
                f"{path.stat().st_size:,} bytes，{'已入库' if tracked else '未入库（磁盘有、git 没有）'}",
                "git add -f 该文件，或在 .gitignore 增加例外规则（如 docs/*.pdf 被忽略时）",
            )
        )
    return out


def _check_video() -> list[Check]:
    local = REPO_ROOT / "demo" / "Literag演示视频_1080p.mp4"
    if local.is_file():
        local_check = Check("video_local", "本地 1080p 演示视频", "PASS", f"{local.stat().st_size:,} bytes")
    else:
        local_check = Check("video_local", "本地 1080p 演示视频", "BLOCKED", "文件不存在", "补齐 demo/Literag演示视频_1080p.mp4")

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8", errors="ignore")
    if VIDEO_PATTERN.search(readme):
        link_check = Check("video_link", "公开视频链接", "PASS", "README 中检测到公开视频平台链接")
    else:
        link_check = Check(
            "video_link", "公开视频链接", "BLOCKED",
            "README 中没有 B 站/抖音/腾讯视频/YouTube 链接",
            "把 1080p 视频上传到公开平台，将链接填入 README §9.2 和提交系统（不要交网盘链接）",
        )
    return [local_check, link_check]


def _check_sensitive() -> list[Check]:
    tracked = set(_git("ls-files").splitlines())
    bad = [p for p in tracked if p in (".env", "backend/.env") or p.endswith(".mp4")]
    bad += [p for p in tracked if p.startswith("data/")]
    env_check = Check(
        "env_tracked", ".env 未入库", "PASS" if not bad else "BLOCKED",
        "未跟踪 .env / data / mp4" if not bad else f"发现敏感或大文件被跟踪：{bad[:5]}",
        "git rm --cached 后加入 .gitignore，并轮换已泄露密钥",
    )

    grep = subprocess.run(
        [
            "git", "grep", "-I", "-l", "-E",
            r"sk-[A-Za-z0-9]{20,}",
            "--", ".", ":!backend/tests", ":!*.example", ":!README.md", ":!docs",
        ],
        cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8"
    )
    hits = [x for x in grep.stdout.splitlines() if x.strip()]
    secret_check = Check(
        "secret_scan", "疑似真实 API Key", "PASS" if not hits else "BLOCKED",
        "未发现长 sk- 密钥" if not hits else f"疑似出现在：{hits[:5]}",
        "立即移除并轮换密钥；检查 git 历史后再公开仓库",
    )
    return [env_check, secret_check]


def _check_qdrant() -> Check:
    proc = subprocess.run(
        [sys.executable, str(BACKEND / "scripts" / "check_qdrant.py"), "--json"],
        cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8"
    )
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        stderr = proc.stderr or proc.stdout or ""
        # 最常见的失败原因不是 Qdrant 坏了，而是用了没装依赖的解释器
        if "ModuleNotFoundError" in stderr:
            missing = re.search(r"No module named '([^']+)'", stderr)
            return Check(
                "qdrant", "Qdrant 数据库", "WARN",
                f"当前解释器 {sys.executable} 缺少依赖 {missing.group(1) if missing else ''}",
                "用项目虚拟环境重跑：.venv/Scripts/python.exe backend/scripts/check_submission.py",
            )
        tail = [ln for ln in stderr.strip().splitlines() if ln.strip()]
        return Check(
            "qdrant", "Qdrant 数据库", "WARN",
            (tail[-1] if tail else "无输出")[:200],
            "运行 check_qdrant.py 查看失败原因",
        )
    if proc.returncode == 0 and data.get("ok"):
        return Check(
            "qdrant", "Qdrant 数据库", "PASS",
            f"{data.get('mode')} / {data.get('collection')} / dim={data.get('dim')} / points={data.get('points')}",
        )
    return Check("qdrant", "Qdrant 数据库", "WARN", str(data.get("reason") or "未启用"), "本地可跑 memory 降级，但评审最好看到真实 Qdrant")


def _check_tests_doc() -> Check:
    verify = BACKEND / "scripts" / "verify.py"
    if verify.is_file():
        return Check(
            "verify_entry", "一键验收入口", "PASS",
            "backend/scripts/verify.py 存在；本检查不代跑（请在提交前单独执行）",
        )
    return Check("verify_entry", "一键验收入口", "WARN", "缺少 verify.py", "补一键验收脚本")


def run_checks() -> list[Check]:
    checks: list[Check] = []
    checks.append(_check_git_clean())
    checks.append(_check_remote())
    checks.append(_check_tags())
    checks.extend(_check_docs())
    checks.extend(_check_video())
    checks.extend(_check_sensitive())
    checks.append(_check_qdrant())
    checks.append(_check_tests_doc())
    return checks


def render_markdown(checks: list[Check]) -> str:
    blocked = [c for c in checks if c.status == "BLOCKED"]
    warn = [c for c in checks if c.status == "WARN"]
    lines = [
        "# 竞赛提交就绪检查",
        "",
        f"> 生成时间：{datetime.now().astimezone().isoformat(timespec='seconds')}",
        f"> 结论：**{'不可提交' if blocked else '可提交（仍有警告）'}**；"
        f"PASS {sum(c.status == 'PASS' for c in checks)} / WARN {len(warn)} / BLOCKED {len(blocked)}",
        "",
        "| 状态 | 检查项 | 说明 | 处理建议 |",
        "| --- | --- | --- | --- |",
    ]
    for c in checks:
        detail = c.detail.replace("|", "\\|")
        # PASS 项不该再给"处理建议"，否则读者会以为还有待办
        fix = ((c.fix if c.status != "PASS" else "") or "—").replace("|", "\\|")
        lines.append(f"| {c.status} | {c.name} | {detail} | {fix} |")
    lines += [
        "",
        "## 说明",
        "",
        "- 本检查只覆盖仓库内可核查项，不代替平台侧提交。",
        "- `remote`（仓库公开性）与 `video_link`（公开视频地址）属于作者平台侧操作，脚本只如实报 BLOCKED，不会伪造通过。",
        "- 缺失的 2 项处理完后再跑一次本脚本，BLOCKED 归零即可提交。",
        f"- 本次使用解释器：`{sys.executable}`；若在别的环境复跑请用项目 `.venv`，否则 Qdrant 项会因缺依赖报 WARN。",
        "- 提交前建议再跑：`python backend/scripts/verify.py`（本检查不代跑测试）。",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="检查 Literag 竞赛提交就绪度")
    parser.add_argument("--write", action="store_true", help=f"写入 {OUTPUT.relative_to(REPO_ROOT)}")
    parser.add_argument("--json", action="store_true", help="JSON 输出")
    args = parser.parse_args(argv)

    checks = run_checks()
    blocked = [c for c in checks if c.status == "BLOCKED"]

    if args.json:
        print(json.dumps([c.__dict__ for c in checks], ensure_ascii=False, indent=2))
    else:
        for c in checks:
            print(f"[{c.status:<7}] {c.name}: {c.detail}")
            if c.fix and c.status != "PASS":
                print(f"          → {c.fix}")
        print()
        print(f"PASS {sum(c.status == 'PASS' for c in checks)} / "
              f"WARN {sum(c.status == 'WARN' for c in checks)} / BLOCKED {len(blocked)}")
        if blocked:
            print("存在 BLOCKED：先处理上面标记的项，再重新运行。")

    if args.write:
        OUTPUT.write_text(render_markdown(checks), encoding="utf-8")
        print(f"已写入 {OUTPUT}")

    return 1 if blocked else 0


if __name__ == "__main__":
    raise SystemExit(main())

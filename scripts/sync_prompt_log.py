"""把 docs/PROMPT_LOG.md 同步成前端可直接 import 的 TS 模块。

保持单一数据源：改文档 → 跑一次脚本 → 前端「开发日志」页与下载按钮同步更新。

用法：
    python scripts/sync_prompt_log.py
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs" / "PROMPT_LOG.md"
TARGET = ROOT / "frontend" / "app" / "devlog" / "prompt-log.ts"

HEADER = (
    "// 由 docs/PROMPT_LOG.md 自动生成，请勿手工编辑\n"
    "// 重新生成：python scripts/sync_prompt_log.py\n"
)


def escape_template_literal(text: str) -> str:
    return text.replace("\\", "\\\\").replace("`", "\\`").replace("${", "\\${")


def main() -> int:
    if not SOURCE.exists():
        print(f"[fail] 源文件不存在：{SOURCE}")
        return 1
    content = SOURCE.read_text(encoding="utf-8").rstrip("\n")
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(
        f"{HEADER}export const PROMPT_LOG_MARKDOWN = `{escape_template_literal(content)}`;\n",
        encoding="utf-8",
    )
    print(f"[ok] {SOURCE.relative_to(ROOT)} -> {TARGET.relative_to(ROOT)} ({len(content)} 字符)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

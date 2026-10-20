"""⑤ FastAPI 后端总入口。

真正的应用工厂在 `app/main.py`（create_app），这里只是一个「双击即可启动」的入口：
自动加载 .env、装配容器、并把已注册的路由清单打出来。

用法（在 backend/ 目录执行）：
    python main.py                          # 默认 127.0.0.1:8000，开启热重载
    python main.py --port 8080 --no-reload
    python main.py --list-routes            # 只打印已注册接口，不启动服务

主要接口：
    POST   /api/v1/papers/upload            上传 PDF 并触发解析入库
    GET    /api/v1/papers                   论文列表（支持年份/会议/作者过滤）
    GET    /api/v1/papers/{id}              论文详情（大纲 + 图/表/公式）
    DELETE /api/v1/papers/{id}              删除论文
    POST   /api/v1/chat/query               问答（非流式，带检索轨迹）
    POST   /api/v1/chat/stream              问答（SSE 流式）
    POST   /api/v1/compare                  多篇论文横向对比
    GET    /api/v1/compare/csv              对比表导出 CSV
    GET    /api/v1/system/capabilities      当前运行能力（含是否降级）
"""
from __future__ import annotations

import argparse
import sys

from runtime import BACKEND_DIR, bootstrap, warn_if_degraded

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def print_routes(app) -> None:
    """从 OpenAPI schema 枚举接口。

    为什么不遍历 app.routes：新版 FastAPI 会把 include_router 包成 `_IncludedRouter`
    嵌套结构（老版本的 `r.routes` 遍历会拿到 0 条），schema 才是稳定契约。
    """
    schema = app.openapi()
    rows: list[tuple[str, str, str, str]] = []
    for path, methods in schema.get("paths", {}).items():
        if not path.startswith("/api"):
            continue
        for method, spec in methods.items():
            if method.lower() in ("head", "options", "parameters"):
                continue
            tags = ",".join(spec.get("tags", []) or [])
            rows.append((method.upper(), path, tags, spec.get("summary", "")))

    print(f"已注册 {len(rows)} 个业务接口：\n")
    for method, path, tags, summary in sorted(rows, key=lambda x: (x[1], x[0])):
        line = f"  {method:<7}{path:<48}{tags}"
        print(line + (f"  {summary[:26]}" if summary else ""))
    print()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Literag FastAPI 服务入口")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-reload", action="store_true", help="关闭热重载（生产/演示用）")
    ap.add_argument("--list-routes", action="store_true", help="只列出接口，不启动服务")
    args = ap.parse_args(argv)

    # 先建一次 settings/container，用于在启动前发现「降级」这类会毁掉演示的问题
    settings, container = bootstrap("INFO")
    degraded = warn_if_degraded(settings, container)

    from app.main import create_app
    from app.pipelines.prompts import PROMPT_VERSION

    app = create_app()
    print_routes(app)

    if args.list_routes:
        # 只列清单不占端口：容器不必起来，避免和已运行的服务抢 Qdrant 锁
        return 0

    caps = container.capabilities()
    caps["prompt_version"] = PROMPT_VERSION
    caps["bm25_docs"] = container.bm25.count()
    caps["vector_docs"] = container.vector.count()
    print("运行能力：")
    for k, v in caps.items():
        print(f"  {k:<16}{v}")
    if degraded:
        print("\n⚠ 当前为降级模式：服务可演示，但向量写入不会持久化。")
    print(f"\n服务即将启动： http://{args.host}:{args.port}/docs\n")

    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=args.host,
        port=args.port,
        reload=not args.no_reload,
        app_dir=str(BACKEND_DIR),
        log_level="info",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

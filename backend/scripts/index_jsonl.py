"""Export or import Qdrant collection points as JSONL.

Qdrant snapshots pack the entire storage layout, which for this dataset means
~400 MB regardless of how few points exist. The actual payload is tiny, so a
JSONL dump (id + vector + payload) is the right artifact to version, review or
ship alongside the repository.

The first line is a header describing how to recreate the collection; every
following line is one point.

Examples:
    python backend/scripts/index_jsonl.py export --src local --out data/index.jsonl
    python backend/scripts/index_jsonl.py export --src server --out data/index.jsonl
    python backend/scripts/index_jsonl.py import --out local --in seeds/index.jsonl --drop

`data/` 是运行时生成物目录（被 gitignore），导出到那里是默认行为——它只是草稿。
随仓库分发的种子固定在 `seeds/index.jsonl`：确认草稿可用后再覆盖过去并提交，
这样"生成物"与"要分发的输入"不会互相覆盖。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from qdrant_client import QdrantClient  # noqa: E402
from qdrant_client import models as qm  # noqa: E402


def open_client(kind: str, path: str | None, url: str | None) -> QdrantClient:
    if kind == "local":
        return QdrantClient(path=path or str(REPO_ROOT / "data" / "qdrant"))
    return QdrantClient(url=url or "http://localhost:6333", timeout=120)


def do_export(args) -> int:
    client = open_client(args.src, args.src_path, args.src_url)
    col = args.collection
    if not client.collection_exists(col):
        print(f"FAIL collection {col} not found on source")
        return 2

    info = client.get_collection(col)
    vectors = info.config.params.vectors
    size = getattr(vectors, "size", None)
    distance = getattr(vectors, "distance", None)
    distance_str = getattr(distance, "value", distance)

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    written = 0
    offset = None
    with out.open("w", encoding="utf-8", newline="\n") as fh:
        header = {
            "_header": {
                "collection": col,
                "size": size,
                "distance": str(distance_str),
            }
        }
        fh.write(json.dumps(header, ensure_ascii=False) + "\n")
        while True:
            recs, offset = client.scroll(
                col, limit=256, offset=offset, with_vectors=True, with_payload=True
            )
            for r in recs:
                fh.write(
                    json.dumps(
                        {"id": r.id, "vector": r.vector, "payload": r.payload},
                        ensure_ascii=False,
                    )
                    + "\n"
                )
                written += 1
            if offset is None:
                break
    client.close()
    print(f"OK export points={written} size={size} distance={distance_str} file={out}")
    print(f"BYTES {out.stat().st_size}")
    return 0


def do_import(args) -> int:
    src = Path(args.inp)
    if not src.exists():
        print(f"FAIL input missing: {src}")
        return 2

    lines = src.read_text(encoding="utf-8").splitlines()
    if not lines:
        print("FAIL empty input")
        return 3

    header = json.loads(lines[0]).get("_header", {})
    col = args.collection or header.get("collection") or "literag_chunks"
    size = header.get("size")
    distance_name = str(header.get("distance") or "Cosine").capitalize()
    if size is None:
        print("FAIL header missing vector size")
        return 4

    client = open_client(args.out, args.out_path, args.out_url)
    if client.collection_exists(col):
        if args.drop:
            client.delete_collection(col)
            print(f"DROP collection {col}")
    if not client.collection_exists(col):
        client.create_collection(
            col,
            vectors_config=qm.VectorParams(
                size=size, distance=getattr(qm.Distance, distance_name.upper(), qm.Distance.COSINE)
            ),
        )
        print(f"CREATE collection {col} size={size} distance={distance_name}")

    batch: list[qm.PointStruct] = []
    total = 0
    for line in lines[1:]:
        if not line.strip():
            continue
        row = json.loads(line)
        batch.append(
            qm.PointStruct(id=row["id"], vector=row["vector"], payload=row.get("payload"))
        )
        if len(batch) >= 128:
            client.upsert(col, points=batch)
            total += len(batch)
            batch.clear()
    if batch:
        client.upsert(col, points=batch)
        total += len(batch)

    # local 模式下必须显式关闭，否则写入可能未刷盘，下一个进程打开会看不到集合
    client.close()
    print(f"OK import points={total} collection={col}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    ex = sub.add_parser("export", help="dump points to JSONL")
    ex.add_argument("--src", choices=["local", "server"], default="local")
    ex.add_argument("--src-path", default=None)
    ex.add_argument("--src-url", default=None)
    ex.add_argument("--collection", default="literag_chunks")
    ex.add_argument("--out", default=str(REPO_ROOT / "data" / "index.jsonl"))

    im = sub.add_parser("import", help="load points from JSONL")
    im.add_argument("--in", dest="inp", required=True)
    im.add_argument("--out", choices=["local", "server"], default="local")
    im.add_argument("--out-path", default=None)
    im.add_argument("--out-url", default=None)
    im.add_argument("--collection", default=None)
    im.add_argument("--drop", action="store_true")

    args = ap.parse_args()
    return do_export(args) if args.cmd == "export" else do_import(args)


if __name__ == "__main__":
    raise SystemExit(main())

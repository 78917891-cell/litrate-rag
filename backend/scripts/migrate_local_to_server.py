"""Migrate Qdrant collection from local file mode to a running server.

Copies every point (vectors + payload) verbatim, including the special meta
point that carries the embedding identity and index manifest. No re-embedding
happens, so the vector space is bit-identical to the source.

Usage:
    python backend/scripts/migrate_local_to_server.py [--src PATH] [--url URL] [--collection NAME]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from qdrant_client import QdrantClient  # noqa: E402
from qdrant_client import models as qm  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(REPO_ROOT / "data" / "qdrant"))
    ap.add_argument("--url", default="http://localhost:6333")
    ap.add_argument("--collection", default="literag_chunks")
    ap.add_argument("--keep-existing", action="store_true")
    args = ap.parse_args()

    src_path = Path(args.src)
    if not src_path.exists():
        print(f"FAIL source missing: {src_path}")
        return 2

    src = QdrantClient(path=str(src_path))
    dst = QdrantClient(url=args.url, timeout=120)

    col = args.collection
    if not src.collection_exists(col):
        print(f"FAIL collection {col} not found in source")
        return 3

    info = src.get_collection(col)
    vectors = info.config.params.vectors
    size = getattr(vectors, "size", None)
    distance = getattr(vectors, "distance", None)
    print(f"SOURCE collection={col} size={size} distance={distance}")

    if size is None:
        print("FAIL cannot determine vector size from source")
        return 4

    if dst.collection_exists(col):
        if args.keep_existing:
            print(f"KEEP existing collection {col} on destination")
        else:
            dst.delete_collection(col)
            print(f"DROP existing collection {col} on destination")

    if not dst.collection_exists(col):
        dst.create_collection(
            col,
            vectors_config=qm.VectorParams(size=size, distance=distance),
        )
        print(f"CREATE collection {col} on destination")

    moved = 0
    offset = None
    while True:
        recs, offset = src.scroll(
            col,
            limit=256,
            offset=offset,
            with_vectors=True,
            with_payload=True,
        )
        if recs:
            dst.upsert(
                col,
                points=[
                    qm.PointStruct(id=r.id, vector=r.vector, payload=r.payload)
                    for r in recs
                ],
            )
            moved += len(recs)
            print(f"UPSERT {moved}")
        if offset is None:
            break

    src_count = src.count(col).count
    dst_count = dst.count(col).count
    print(f"COUNT source={src_count} destination={dst_count}")

    meta = dst.retrieve(col, ids=[1], with_payload=True)
    src.close()

    if src_count != dst_count:
        print("FAIL count mismatch")
        return 5
    print(f"OK migrated {moved} points ({'meta point present' if meta else 'meta point NOT found'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""从公开数据集抓万级真实语料，供 corpus_benchmark.py 做入库/检索压测。

**只做下载与规范化，不碰线上 data/、不写 Qdrant、不改数字收据。**

来源：Hugging Face `kishormorol/researchscope-papers`
- 许可：CC BY 4.0（数据集卡片）
- 文件：data/papers.jsonl（约 34k 篇论文元数据，121 MB）
- 固定 URL：见 DEFAULT_URL。默认走 hf-mirror.com（HF 官方 resolve 的镜像，
  同一份文件，只是 CDN 域名）；官方直链在本机代理下 CONNECT 502，镜像可用。
  需要官方源时传 `--url https://huggingface.co/datasets/.../resolve/main/data/papers.jsonl`

产物：
- <out>             规范化 JSONL，每行 {"doc_id","title","text","year","venue","authors"}
- <out>.manifest.json  来源/许可/行数/sha256/字段映射，基准报告会原样带上

网络不可用时**不生成假数据**：明确报错并给出手动下载命令。宁可没有基准，
也不能把合成语料冒充「真实大语料评测」。

用法：
    python backend/scripts/fetch_large_corpus.py --limit 12000
    python backend/scripts/fetch_large_corpus.py --out ../data/large_corpus/papers.jsonl --limit 10000
    python backend/scripts/fetch_large_corpus.py --dry-run     # 只打印计划，不联网
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_URL = (
    "https://hf-mirror.com/datasets/kishormorol/researchscope-papers/"
    "resolve/main/data/papers.jsonl?download=true"
)
OFFICIAL_URL = (
    "https://huggingface.co/datasets/kishormorol/researchscope-papers/"
    "resolve/main/data/papers.jsonl?download=true"
)
DATASET = "kishormorol/researchscope-papers"
LICENSE = "CC BY 4.0"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="抓取真实万级论文语料（CC BY 4.0）")
    p.add_argument("--url", default=DEFAULT_URL)
    p.add_argument("--out", default=str(Path(__file__).resolve().parents[2] / "data" / "large_corpus" / "papers.jsonl"))
    p.add_argument("--limit", type=int, default=12000, help="最多保留多少条（0=全部）")
    p.add_argument("--timeout", type=int, default=60)
    p.add_argument("--local-raw", default="", help="从已下载的原始 JSONL 规范化，不联网")
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args(argv)


def normalize(row: dict) -> dict:
    """不同版本字段名会变；用多级兜底，不因为缺一个字段就丢掉整条。"""
    raw_id = (
        row.get("paper_id") or row.get("id") or row.get("arxiv_id")
        or row.get("doi") or ""
    )
    title = str(row.get("title") or "")
    if not raw_id:
        raw_id = hashlib.sha256(
            (title + str(row.get("abstract") or ""))[:2000].encode("utf-8")
        ).hexdigest()[:16]
    abstract = str(row.get("abstract") or row.get("summary") or "")
    parts = [abstract]
    sections = row.get("sections") or []
    if isinstance(sections, list):
        for section in sections:
            if isinstance(section, dict):
                parts.append(str(section.get("text") or section.get("content") or ""))
            elif isinstance(section, str):
                parts.append(section)
    text = "\n\n".join(p.strip() for p in parts if p and p.strip())
    return {
        "doc_id": str(raw_id)[:80],
        "title": title[:300],
        "text": text,
        "year": str(row.get("year") or "")[:16],
        "venue": str(row.get("venue") or "")[:80],
        "authors": str(row.get("authors") or "")[:300],
    }


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    out = Path(args.out)
    manifest = out.with_name(out.name + ".manifest.json")
    print(f"数据集：{DATASET}｜许可：{LICENSE}")
    print(f"来源：{args.url}")
    print(f"目标：{out}（最多 {args.limit or '全部'} 条）")
    if args.dry_run:
        print("dry-run：未联网、未写文件")
        return 0

    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".partial")
    count = 0
    skipped = 0

    try:
        if args.local_raw:
            source_url = f"local:{Path(args.local_raw).resolve()}"

            def lines():
                with Path(args.local_raw).open("r", encoding="utf-8") as fh:
                    yield from fh

        else:
            import httpx

            source_url = args.url

            def lines():
                with httpx.stream(
                    "GET", args.url, timeout=args.timeout, follow_redirects=True
                ) as resp:
                    resp.raise_for_status()
                    yield from resp.iter_lines()

        with tmp.open("w", encoding="utf-8") as fh:
            for line in lines():
                if not line.strip():
                    continue
                if args.limit and count >= args.limit:
                    break
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    skipped += 1
                    continue
                if not isinstance(row, dict):
                    skipped += 1
                    continue
                item = normalize(row)
                if not item["text"]:
                    skipped += 1
                    continue
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")
                count += 1
                if count % 1000 == 0:
                    print(f"  已写入 {count} 条…", flush=True)
    except Exception as exc:  # noqa: BLE001 - 网络错误要给出可操作指引
        print(f"读取语料失败：{type(exc).__name__}: {str(exc)[:300]}")
        print("网络不可用时不会伪造语料。手动下载原始文件后用 --local-raw 规范化：")
        print(f"  curl -L \"{args.url}\" -o papers.raw.jsonl")
        print(f"  python backend/scripts/fetch_large_corpus.py --local-raw papers.raw.jsonl")
        return 2

    if count == 0:
        print("没有拿到任何有效记录，不写 manifest（避免留下误导性的空基准）")
        tmp.unlink(missing_ok=True)
        return 2

    tmp.replace(out)
    digest = hashlib.sha256()
    with out.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    meta = {
        "dataset": DATASET,
        "license": LICENSE,
        "source_url": source_url,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "rows": count,
        "skipped_rows": skipped,
        "file": out.name,
        "sha256": digest.hexdigest(),
        "source_kind": "real_public_dataset",
        "field_mapping": {
            "doc_id": ["paper_id", "id", "arxiv_id", "doi", "sha256(title+abstract)"],
            "text": ["abstract", "summary", "sections[*].text", "sections[*].content"],
            "title": ["title"],
        },
    }
    manifest.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"完成：{count} 条真实语料 → {out}")
    print(f"sha256 {digest.hexdigest()}")
    print(f"清单：{manifest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

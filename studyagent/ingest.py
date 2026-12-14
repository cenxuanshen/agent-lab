"""文档导入：把 data/docs 下的 PDF/TXT/MD 切块并建立 BM25 索引。

用法：
    python ingest.py                 # 导入默认 docs 目录
    python ingest.py --dir your_dir  # 导入指定目录
"""
from __future__ import annotations

import argparse

from config import DOCS_DIR, INDEX_PATH
from tools import BM25Index, chunk_text

SUPPORTED = {".txt", ".md", ".pdf"}


def load_file(path) -> str:
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        return "\n".join((p.extract_text() or "") for p in reader.pages)
    return path.read_text(encoding="utf-8", errors="ignore")


def ingest(docs_dir=DOCS_DIR, index_path=INDEX_PATH) -> int:
    docs_dir = docs_dir if hasattr(docs_dir, "exists") else __import__("pathlib").Path(docs_dir)
    if not docs_dir.exists():
        print(f"目录不存在：{docs_dir}")
        return 0
    chunks: list[dict] = []
    for f in sorted(docs_dir.iterdir()):
        if f.suffix.lower() not in SUPPORTED or f.name.startswith("."):
            continue
        text = load_file(f)
        for i, chunk in enumerate(chunk_text(text), 1):
            chunks.append({"text": chunk, "source": f"{f.name}#chunk{i}"})
    index = BM25Index()
    index.build(chunks)
    index.save(index_path)
    print(f"已导入 {len([f for f in docs_dir.iterdir() if f.suffix.lower() in SUPPORTED])} 个文件，"
          f"切分为 {len(chunks)} 个片段，索引写入 {index_path}")
    return len(chunks)


def main():
    ap = argparse.ArgumentParser(description="导入文档建立检索索引")
    ap.add_argument("--dir", default=str(DOCS_DIR), help="文档目录")
    args = ap.parse_args()
    from pathlib import Path
    ingest(Path(args.dir))


if __name__ == "__main__":
    main()

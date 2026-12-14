"""RAG 工具：纯 Python BM25 段落检索（无第三方依赖）。

真实 Agent 岗常问「向量检索 / 召回」。这里刻意保留两条路径：
- BM25：零依赖基线，开箱即用；
- EmbeddingRetriever：可插拔接口，填入 embedding 函数即可升级为向量检索（README 有说明）。
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

from config import INDEX_PATH

_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]|[a-zA-Z0-9]+")


def tokenize(text: str) -> list[str]:
    """中文按字、英文数字按词切分——足够支撑 BM25，无需 jieba。"""
    return _TOKEN_RE.findall(text.lower())


def chunk_text(text: str, size: int = 300, overlap: int = 60) -> list[str]:
    """按字符滑窗切块，保留重叠以防语义被切断。"""
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    chunks, start, n = [], 0, len(text)
    while start < n:
        chunks.append(text[start:start + size])
        if start + size >= n:
            break
        start += size - overlap
    return chunks


class BM25Index:
    """经典 BM25 排序，k1=1.5, b=0.75。"""

    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.docs: list[dict] = []          # {text, source}
        self.doc_tokens: list[list[str]] = []
        self.df: Counter = Counter()
        self.doc_len: list[int] = []
        self.avgdl = 0.0
        self._built = False

    def build(self, docs: list[dict]) -> None:
        self.docs = docs
        self.doc_tokens = [tokenize(d["text"]) for d in docs]
        self.doc_len = [len(t) for t in self.doc_tokens]
        self.avgdl = sum(self.doc_len) / len(self.doc_len) if self.doc_len else 0.0
        for toks in self.doc_tokens:
            self.df.update(set(toks))
        self._built = True

    def _idf(self, term: str) -> float:
        n = len(self.docs)
        df = self.df.get(term, 0)
        return math.log(1 + (n - df + 0.5) / (df + 0.5))

    def search(self, query: str, top_k: int = 4) -> list[dict]:
        if not self._built or not self.docs:
            return []
        q = tokenize(query)
        tf_all = [Counter(t) for t in self.doc_tokens]
        scores = []
        for i, tf in enumerate(tf_all):
            score = 0.0
            dl = self.doc_len[i]
            for term in q:
                if term not in tf:
                    continue
                freq = tf[term]
                denom = freq + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1))
                score += self._idf(term) * freq * (self.k1 + 1) / denom
            if score > 0:
                scores.append((score, i))
        scores.sort(reverse=True)
        return [
            {"score": round(s, 4), "text": self.docs[i]["text"], "source": self.docs[i]["source"]}
            for s, i in scores[:top_k]
        ]

    def save(self, path: Path = INDEX_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"docs": self.docs}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def load(self, path: Path = INDEX_PATH) -> bool:
        if not path.exists():
            return False
        data = json.loads(path.read_text(encoding="utf-8"))
        self.build(data.get("docs", []))
        return True


class EmbeddingRetriever:
    """向量检索插槽：注入 embed(text)->list[float] 与余弦相似度即可切换。

    示例：
        retriever = EmbeddingRetriever(embed=my_embedding_fn)
        retriever.build(docs)
        retriever.search("问题", top_k=4)
    默认未启用，避免引入 numpy / 模型下载依赖。
    """

    def __init__(self, embed):
        self.embed = embed

    @staticmethod
    def cosine(a: list[float], b: list[float]) -> float:
        dot = sum(x * y for x, y in zip(a, b))
        na = math.sqrt(sum(x * x for x in a))
        nb = math.sqrt(sum(y * y for y in b))
        return dot / (na * nb) if na and nb else 0.0

    def build(self, docs: list[dict]) -> None:
        self.docs = docs
        self.vectors = [self.embed(d["text"]) for d in docs]

    def search(self, query: str, top_k: int = 4) -> list[dict]:
        qv = self.embed(query)
        scored = [(self.cosine(qv, v), i) for i, v in enumerate(self.vectors)]
        scored.sort(reverse=True)
        return [
            {"score": round(s, 4), "text": self.docs[i]["text"], "source": self.docs[i]["source"]}
            for s, i in scored[:top_k] if s > 0
        ]


class RagTool:
    """供 Agent 调用的 search_docs 工具封装。"""

    def __init__(self, index: BM25Index):
        self.index = index

    def search(self, query: str, top_k: int = 4) -> str:
        hits = self.index.search(query, top_k=top_k)
        if not hits:
            return "__NO_HIT__ 知识库中未检索到相关内容。"
        parts = []
        for i, h in enumerate(hits, 1):
            parts.append(
                f"[{i}] 来源：{h['source']}（相关度 {h['score']}）\n{h['text']}"
            )
        return "\n\n".join(parts)

"""Optional embeddings for textbook chunks / lesson matching.

Default backend is a lightweight hashing embedder (numpy only) so PDF
ingest stays usable without loading CLIP/torch.

When ``backend='clip'`` and CLIP is available, uses ``lib.clip_embedder``
text embeddings for stronger semantic matching.

Embeddings are used only when analysis recommends them, or the caller
forces ``use_embeddings=True`` — e.g. fuzzy title select, weak TOC.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np

from lib.textbook_pdf.chunking import TextChunk


_TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)


def _tokenize(text: str) -> list[str]:
    return [t.lower() for t in _TOKEN_RE.findall(text or "")]


def hashing_embed(
    texts: Sequence[str],
    *,
    dim: int = 256,
) -> np.ndarray:
    """Fast unsigned hashing trick embeddings; L2-normalised float32."""
    mat = np.zeros((len(texts), dim), dtype=np.float32)
    for i, text in enumerate(texts):
        toks = _tokenize(text)
        if not toks:
            continue
        for tok in toks:
            digest = hashlib.md5(tok.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "little") % dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            mat[i, idx] += sign
        norm = float(np.linalg.norm(mat[i]))
        if norm > 0:
            mat[i] /= norm
    return mat


def clip_text_embed(texts: Sequence[str]) -> np.ndarray:
    """CLIP text embeddings when the optional stack is installed."""
    from lib.clip_embedder import embed_texts

    return embed_texts(list(texts)).astype(np.float32)


@dataclass
class ChunkEmbeddingIndex:
    chunk_ids: list[str]
    vectors: np.ndarray  # (N, D)
    backend: str
    dim: int

    def search(self, query: str, *, top_k: int = 5) -> list[tuple[str, float]]:
        if self.vectors.size == 0:
            return []
        q = embed_texts([query], backend=self.backend, dim=self.dim)[0]
        sims = self.vectors @ q
        order = np.argsort(-sims)[: max(1, top_k)]
        return [(self.chunk_ids[i], float(sims[i])) for i in order]


def embed_texts(
    texts: Sequence[str],
    *,
    backend: str = "hashing",
    dim: int = 256,
) -> np.ndarray:
    key = (backend or "hashing").strip().lower()
    if key == "clip":
        try:
            return clip_text_embed(texts)
        except Exception:
            # Fall back rather than failing ingest
            return hashing_embed(texts, dim=dim)
    return hashing_embed(texts, dim=dim)


def build_chunk_index(
    chunks: Sequence[TextChunk],
    *,
    backend: str = "hashing",
    dim: int = 256,
    min_chars: int = 20,
) -> ChunkEmbeddingIndex:
    usable = [c for c in chunks if c.char_count >= min_chars and c.text.strip()]
    if not usable:
        return ChunkEmbeddingIndex([], np.zeros((0, dim), dtype=np.float32), backend, dim)
    texts = [c.text[:4000] for c in usable]
    vectors = embed_texts(texts, backend=backend, dim=dim)
    return ChunkEmbeddingIndex(
        chunk_ids=[c.id for c in usable],
        vectors=vectors,
        backend=backend if vectors.shape[1] == dim or backend != "clip" else "clip",
        dim=int(vectors.shape[1]),
    )


def best_chunk_matches(
    index: ChunkEmbeddingIndex,
    query: str,
    chunks_by_id: dict[str, TextChunk],
    *,
    top_k: int = 8,
) -> list[dict]:
    """Return top chunk hits with page provenance for structure/select helpers."""
    out = []
    for cid, score in index.search(query, top_k=top_k):
        chunk = chunks_by_id.get(cid)
        if not chunk:
            continue
        out.append(
            {
                "chunk_id": cid,
                "score": round(score, 4),
                "page_start": chunk.page_start,
                "page_end": chunk.page_end,
                "heading": chunk.heading,
                "preview": chunk.text[:160],
            }
        )
    return out


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom <= 0:
        return 0.0
    return float(np.dot(a, b) / denom)

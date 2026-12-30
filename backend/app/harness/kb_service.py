import logging
import re
from pathlib import Path
from typing import Any

import httpx
import yaml
from rank_bm25 import BM25Okapi
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import KbChunk, KbDocument

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[3]
_KB_DOCS_DIR = _REPO_ROOT / "data" / "seeds" / "kb_docs"
_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)
_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]")


def parse_markdown_frontmatter(raw_md: str) -> tuple[dict[str, Any], str]:
    match = _FRONTMATTER_RE.match(raw_md.lstrip("\ufeff"))
    if not match:
        return {}, raw_md.strip()
    meta = yaml.safe_load(match.group(1)) or {}
    body = match.group(2).strip()
    return dict(meta), body


def chunk_markdown(
    content_md: str,
    *,
    target_chars: int = 1000,
    max_chars: int = 1500,
) -> list[tuple[str, str]]:
    """Split markdown by headings and paragraphs into ~250-400 token chunks with section_path."""
    lines = content_md.splitlines()
    sections: list[tuple[str, list[str]]] = []
    heading_stack: list[tuple[int, str]] = []
    current_lines: list[str] = []

    def _flush_section() -> None:
        text_block = "\n".join(current_lines).strip()
        if text_block:
            path = " > ".join(h[1] for h in heading_stack) or "root"
            sections.append((path, [p.strip() for p in text_block.split("\n\n") if p.strip()]))
        current_lines.clear()

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("#"):
            _flush_section()
            level = len(stripped) - len(stripped.lstrip("#"))
            title = stripped.lstrip("#").strip()
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
        else:
            current_lines.append(line)
    _flush_section()

    chunks: list[tuple[str, str]] = []
    for section_path, paragraphs in sections:
        buf = ""
        for para in paragraphs:
            if not buf:
                buf = para
            elif len(buf) + len(para) + 2 <= target_chars:
                buf = f"{buf}\n\n{para}"
            else:
                chunks.append((section_path, buf))
                buf = para
            while len(buf) > max_chars:
                chunks.append((section_path, buf[:max_chars]))
                buf = buf[max_chars:].strip()
        if buf:
            chunks.append((section_path, buf))

    if not chunks and content_md.strip():
        chunks.append(("root", content_md.strip()[:max_chars]))
    return chunks


def _tokenize_for_bm25(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def embed_texts(texts: list[str]) -> tuple[list[list[float]] | None, str | None]:
    """Call OpenAI-compatible Embedding API; gracefully degrade to bm25_only on failure."""
    settings = get_settings()
    if not texts:
        return [], None
    if not settings.embedding_api_key.strip():
        logger.warning(
            "EMBEDDING_API_KEY is empty; degrading RAG retrieval to bm25_only"
        )
        return None, "bm25_only"

    url = f"{settings.embedding_base_url.rstrip('/')}/embeddings"
    headers = {
        "Authorization": f"Bearer {settings.embedding_api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": settings.embedding_model,
        "input": texts,
    }
    try:
        with httpx.Client(timeout=settings.embedding_timeout_sec) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
        items = sorted(data.get("data", []), key=lambda x: x.get("index", 0))
        vectors = [item["embedding"] for item in items]
        if len(vectors) != len(texts):
            logger.warning("Embedding response count mismatch; falling back to bm25_only")
            return None, "bm25_only"
        if any(len(vec) != settings.embedding_dim for vec in vectors):
            logger.warning(
                "Embedding dimension mismatch (expected %d); falling back to bm25_only",
                settings.embedding_dim,
            )
            return None, "bm25_only"
        return vectors, None
    except Exception as exc:
        logger.warning("Embedding API failed (%s); falling back to bm25_only", exc)
        return None, "bm25_only"


def reindex_document(db: Session, doc: KbDocument) -> tuple[int, str | None]:
    """Rebuild kb_chunks (and embeddings when available) for a single document."""
    db.execute(delete(KbChunk).where(KbChunk.doc_id == doc.id))
    chunks = chunk_markdown(doc.content_md)
    vectors, rag_fallback = embed_texts([c[1] for c in chunks])

    for idx, (section_path, content) in enumerate(chunks):
        emb = vectors[idx] if vectors is not None else None
        db.add(
            KbChunk(
                doc_id=doc.id,
                chunk_index=idx,
                section_path=section_path[:255],
                content=content,
                doc_type=doc.doc_type,
                category=doc.category,
                embedding=emb,
            )
        )
    db.flush()
    return len(chunks), rag_fallback


def reindex_all_kb(db: Session) -> dict[str, Any]:
    docs = db.scalars(
        select(KbDocument).where(KbDocument.is_active.is_(True)).order_by(KbDocument.id.asc())
    ).all()
    total_chunks = 0
    rag_fallback: str | None = None
    for doc in docs:
        count, fb = reindex_document(db, doc)
        total_chunks += count
        if fb:
            rag_fallback = fb
    db.commit()
    return {
        "documents_indexed": len(docs),
        "chunks_created": total_chunks,
        "rag_fallback": rag_fallback,
    }


def seed_kb_documents(db: Session, docs_dir: Path = _KB_DOCS_DIR) -> dict[str, Any]:
    if not docs_dir.exists():
        return {"seeded": 0, "updated": 0, "chunks_created": 0, "rag_fallback": None}

    seeded = 0
    updated = 0
    for md_path in sorted(docs_dir.glob("*.md")):
        raw = md_path.read_text(encoding="utf-8")
        meta, body = parse_markdown_frontmatter(raw)
        doc_key = str(meta.get("doc_key") or md_path.stem).strip()
        title = str(meta.get("title") or doc_key).strip()
        doc_type = str(meta.get("doc_type") or "brand").strip()
        category = str(meta.get("category") or "all").strip()

        existing = db.scalar(select(KbDocument).where(KbDocument.doc_key == doc_key))
        if existing is None:
            doc = KbDocument(
                doc_key=doc_key,
                title=title,
                doc_type=doc_type,
                category=category,
                content_md=body,
                version=1,
                is_active=True,
            )
            db.add(doc)
            seeded += 1
        elif existing.content_md != body or existing.title != title:
            existing.title = title
            existing.doc_type = doc_type
            existing.category = category
            existing.content_md = body
            existing.version += 1
            updated += 1
    db.commit()

    idx_summary = reindex_all_kb(db)
    return {
        "seeded": seeded,
        "updated": updated,
        **idx_summary,
    }


def search_kb(
    db: Session,
    *,
    query: str,
    category: str | None = None,
    doc_type: str | None = None,
    top_k: int | None = None,
) -> dict[str, Any]:
    """Hybrid pgvector + BM25 + RRF (K=30) retrieval with automatic BM25-only fallback."""
    settings = get_settings()
    final_k = top_k or settings.rag_final_top_k
    channel_k = settings.rag_top_k_per_channel
    rrf_k = settings.rag_rrf_k

    stmt = (
        select(KbChunk, KbDocument.doc_key, KbDocument.title)
        .join(KbDocument, KbDocument.id == KbChunk.doc_id)
        .where(KbDocument.is_active.is_(True))
    )
    if category and category != "all":
        stmt = stmt.where(KbChunk.category.in_([category, "all"]))
    if doc_type:
        stmt = stmt.where(KbChunk.doc_type == doc_type)

    rows = db.execute(stmt).all()
    if not rows:
        return {"query": query, "rag_fallback": None, "total": 0, "items": []}

    chunk_map: dict[int, tuple[KbChunk, str, str]] = {
        row[0].id: (row[0], row[1], row[2]) for row in rows
    }

    # 1. BM25 channel
    corpus_ids = [row[0].id for row in rows]
    tokenized_corpus = [
        _tokenize_for_bm25(f"{row[2]} {row[0].section_path or ''} {row[0].content}")
        for row in rows
    ]
    query_tokens = _tokenize_for_bm25(query)
    bm25_ranks: list[int] = []
    if query_tokens and any(tokenized_corpus):
        bm25 = BM25Okapi(tokenized_corpus)
        scores = bm25.get_scores(query_tokens)
        scored_pairs = sorted(
            zip(corpus_ids, scores, strict=True),
            key=lambda kv: kv[1],
            reverse=True,
        )
        bm25_ranks = [cid for cid, sc in scored_pairs[:channel_k] if sc > 0]
        if not bm25_ranks:
            bm25_ranks = [cid for cid, _ in scored_pairs[:channel_k]]

    # 2. Vector channel (pgvector cosine distance)
    vectors, rag_fallback = embed_texts([query])
    vector_ranks: list[int] = []
    has_stored_embeddings = any(row[0].embedding is not None for row in rows)
    if vectors is not None and has_stored_embeddings:
        q_vec = vectors[0]
        vec_stmt = (
            select(KbChunk.id)
            .join(KbDocument, KbDocument.id == KbChunk.doc_id)
            .where(KbDocument.is_active.is_(True), KbChunk.embedding.is_not(None))
        )
        if category and category != "all":
            vec_stmt = vec_stmt.where(KbChunk.category.in_([category, "all"]))
        if doc_type:
            vec_stmt = vec_stmt.where(KbChunk.doc_type == doc_type)
        vec_stmt = vec_stmt.order_by(KbChunk.embedding.cosine_distance(q_vec)).limit(channel_k)
        vector_ranks = list(db.scalars(vec_stmt).all())
    elif vectors is not None and not has_stored_embeddings:
        rag_fallback = "bm25_only"
        logger.warning("KB chunks have no embeddings stored; using bm25_only retrieval")

    # 3. RRF Fusion (K=30)
    rrf_scores: dict[int, float] = {}
    for rank_idx, cid in enumerate(bm25_ranks, start=1):
        rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (rrf_k + rank_idx)
    for rank_idx, cid in enumerate(vector_ranks, start=1):
        rrf_scores[cid] = rrf_scores.get(cid, 0.0) + 1.0 / (rrf_k + rank_idx)

    ranked_ids = sorted(rrf_scores.keys(), key=lambda cid: rrf_scores[cid], reverse=True)[:final_k]
    items: list[dict[str, Any]] = []
    for cid in ranked_ids:
        chunk, doc_key, doc_title = chunk_map[cid]
        items.append(
            {
                "doc_key": doc_key,
                "doc_title": doc_title,
                "chunk_id": chunk.id,
                "section_path": chunk.section_path or "",
                "doc_type": chunk.doc_type,
                "category": chunk.category,
                "score": round(rrf_scores[cid], 6),
                "content": chunk.content,
            }
        )

    return {
        "query": query,
        "rag_fallback": rag_fallback,
        "total": len(items),
        "items": items,
    }

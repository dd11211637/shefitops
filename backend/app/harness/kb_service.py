import logging
import re
from pathlib import Path
from typing import Any

import httpx
import yaml
from rank_bm25 import BM25Okapi
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_repo_root, get_settings
from app.db.models import KbChunk, KbDocument

logger = logging.getLogger(__name__)

_REPO_ROOT = get_repo_root()
_KB_DOCS_DIR = _REPO_ROOT / "data" / "seeds" / "kb_docs"
_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)
_TOKEN_RE = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]")

_CATEGORY_ALIASES: dict[str, str] = {
    "all": "general",
    "general": "general",
    "jeans": "jeans",
    "intimates": "intimates",
    "swimwear": "swimwear",
    "shapewear": "shapewear",
}

_PLATFORM_ALIASES: dict[str, str] = {
    "all": "general",
    "general": "general",
    "tiktok": "tiktok",
    "tiktok_ads": "tiktok",
    "tiktok_shop": "tiktok",
    "meta": "meta",
    "meta_ads": "meta",
    "facebook": "meta",
    "instagram": "meta",
    "shopify": "shopify",
    "amazon": "amazon",
    "amazon_ads": "amazon",
    "google_ads": "google",
    "walmart": "walmart",
}

_SEMANTIC_TO_DB_DOC_TYPE: dict[str, str] = {
    "brand": "brand",
    "brand_voice": "brand",
    "product": "product",
    "product_card": "product",
    "size_chart": "size_chart",
    "compliance": "compliance",
    "experience": "experience",
    "reject_experience": "experience",
}

_DB_TO_SEMANTIC_DOC_TYPE: dict[str, str] = {
    "brand": "brand_voice",
    "product": "product_card",
    "size_chart": "size_chart",
    "compliance": "compliance",
    "experience": "experience",
}


def normalize_category(category: str | None) -> str:
    if not category:
        return "general"
    return _CATEGORY_ALIASES.get(category.strip().lower(), category.strip().lower())


def normalize_platform(platform: str | None) -> str:
    if not platform:
        return "general"
    return _PLATFORM_ALIASES.get(platform.strip().lower(), platform.strip().lower())


def resolve_kb_metadata(
    *,
    doc_key: str,
    title: str,
    doc_type: str,
    category: str,
    content_md: str = "",
    frontmatter: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Deterministically resolve structured metadata (category, platform, doc_type)."""
    fm = frontmatter or {}
    norm_cat = normalize_category(str(fm.get("category") or category))

    raw_platform = str(fm.get("platform") or "").strip().lower()
    if raw_platform:
        norm_plat = normalize_platform(raw_platform)
    else:
        probe = f"{doc_key} {title}".lower()
        if "tiktok" in probe:
            norm_plat = "tiktok"
        elif "meta" in probe or "facebook" in probe:
            norm_plat = "meta"
        elif "shopify" in probe:
            norm_plat = "shopify"
        elif "amazon" in probe:
            norm_plat = "amazon"
        else:
            norm_plat = "general"

    raw_dt = str(fm.get("doc_type") or doc_type).strip().lower()
    if raw_dt == "reject_experience":
        semantic_dt = "reject_experience"
    elif raw_dt == "experience":
        key_lower = f"{doc_key} {title}".lower()
        is_reject_doc = (
            doc_key.startswith("exp_")
            or "reject" in key_lower
            or "复盘" in title
            or "冲突" in title
            or "避坑" in title
            or "驳回" in content_md[:200]
        )
        semantic_dt = "reject_experience" if is_reject_doc else "experience"
    else:
        semantic_dt = _DB_TO_SEMANTIC_DOC_TYPE.get(raw_dt, raw_dt)

    return {
        "category": norm_cat,
        "platform": norm_plat,
        "doc_type": semantic_dt,
    }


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
        raw_doc_type = str(meta.get("doc_type") or "brand").strip().lower()
        doc_type = _SEMANTIC_TO_DB_DOC_TYPE.get(raw_doc_type, raw_doc_type)
        raw_cat = str(meta.get("category") or "all").strip().lower()
        category = "all" if raw_cat == "general" else raw_cat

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


def _matches_metadata_filters(
    meta: dict[str, str],
    *,
    target_category: str | None,
    target_platform: str | None,
    target_doc_type: str | None,
    include_general: bool,
    exclude_doc_types: set[str] | None,
) -> bool:
    if exclude_doc_types and meta["doc_type"] in exclude_doc_types:
        return False

    # Category hard filter: never leak other categories
    if target_category and target_category != "general":
        if include_general:
            if meta["category"] not in (target_category, "general"):
                return False
        else:
            if meta["category"] != target_category:
                return False

    # Platform hard filter: never leak other platforms (e.g. meta rules into tiktok)
    if target_platform and target_platform != "general":
        if include_general:
            if meta["platform"] not in (target_platform, "general"):
                return False
        else:
            if meta["platform"] != target_platform:
                return False

    # Doc-type hard filter (supports both semantic and DB canonical names)
    if target_doc_type:
        want = target_doc_type.strip().lower()
        db_equiv = _SEMANTIC_TO_DB_DOC_TYPE.get(want, want)
        sem_equiv = _DB_TO_SEMANTIC_DOC_TYPE.get(want, want)
        if want == "reject_experience":
            if meta["doc_type"] != "reject_experience":
                return False
        elif meta["doc_type"] not in (want, sem_equiv) and _SEMANTIC_TO_DB_DOC_TYPE.get(
            meta["doc_type"], meta["doc_type"]
        ) != db_equiv:
            return False

    return True


def search_kb(
    db: Session,
    *,
    query: str,
    category: str | None = None,
    platform: str | None = None,
    doc_type: str | None = None,
    include_general: bool = True,
    exclude_doc_types: set[str] | None = None,
    top_k: int | None = None,
) -> dict[str, Any]:
    """Hybrid pgvector + BM25 + RRF (K=30) retrieval with strict metadata hard-filtering."""
    settings = get_settings()
    final_k = top_k or settings.rag_final_top_k
    channel_k = settings.rag_top_k_per_channel
    rrf_k = settings.rag_rrf_k

    target_cat = normalize_category(category) if category else None
    target_plat = normalize_platform(platform) if platform else None
    db_doc_type = (
        _SEMANTIC_TO_DB_DOC_TYPE.get(doc_type.strip().lower(), doc_type.strip().lower())
        if doc_type
        else None
    )

    stmt = (
        select(KbChunk, KbDocument.doc_key, KbDocument.title, KbDocument.content_md)
        .join(KbDocument, KbDocument.id == KbChunk.doc_id)
        .where(KbDocument.is_active.is_(True))
    )
    if target_cat and target_cat != "general":
        allowed_db_cats = [target_cat, "all"] if include_general else [target_cat]
        stmt = stmt.where(KbChunk.category.in_(allowed_db_cats))
    if db_doc_type:
        stmt = stmt.where(KbChunk.doc_type == db_doc_type)

    raw_rows = db.execute(stmt).all()
    filtered_rows: list[tuple[KbChunk, str, str, dict[str, str]]] = []
    for chunk, d_key, d_title, d_body in raw_rows:
        meta = resolve_kb_metadata(
            doc_key=d_key,
            title=d_title,
            doc_type=chunk.doc_type,
            category=chunk.category,
            content_md=d_body or chunk.content,
        )
        if _matches_metadata_filters(
            meta,
            target_category=target_cat,
            target_platform=target_plat,
            target_doc_type=doc_type,
            include_general=include_general,
            exclude_doc_types=exclude_doc_types,
        ):
            filtered_rows.append((chunk, d_key, d_title, meta))

    if not filtered_rows:
        return {"query": query, "rag_fallback": None, "total": 0, "items": []}

    allowed_ids = {row[0].id for row in filtered_rows}
    chunk_map: dict[int, tuple[KbChunk, str, str, dict[str, str]]] = {
        row[0].id: row for row in filtered_rows
    }

    # 1. BM25 channel
    corpus_ids = [row[0].id for row in filtered_rows]
    tokenized_corpus = [
        _tokenize_for_bm25(f"{row[2]} {row[0].section_path or ''} {row[0].content}")
        for row in filtered_rows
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

    # 2. Vector channel (pgvector cosine distance, strictly restricted to allowed_ids)
    vectors, rag_fallback = embed_texts([query])
    vector_ranks: list[int] = []
    has_stored_embeddings = any(row[0].embedding is not None for row in filtered_rows)
    if vectors is not None and has_stored_embeddings:
        q_vec = vectors[0]
        vec_stmt = (
            select(KbChunk.id)
            .where(KbChunk.id.in_(allowed_ids), KbChunk.embedding.is_not(None))
            .order_by(KbChunk.embedding.cosine_distance(q_vec))
            .limit(channel_k)
        )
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
        chunk, doc_key, doc_title, meta = chunk_map[cid]
        items.append(
            {
                "doc_key": doc_key,
                "doc_title": doc_title,
                "chunk_id": chunk.id,
                "section_path": chunk.section_path or "",
                "doc_type": chunk.doc_type,
                "semantic_doc_type": meta["doc_type"],
                "category": chunk.category,
                "platform": meta["platform"],
                "metadata": meta,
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


def get_reject_experiences(
    db: Session,
    *,
    category: str | None = None,
    platform: str | None = None,
    top_k: int = 3,
) -> list[dict[str, Any]]:
    """Extract negative examples (doc_type == 'reject_experience') for prompt injection."""
    res = search_kb(
        db,
        query=f"{category or ''} {platform or ''} reject conflict avoid compliance".strip(),
        category=category,
        platform=platform,
        doc_type="reject_experience",
        include_general=True,
        top_k=top_k,
    )
    return [
        {
            "doc_key": item["doc_key"],
            "doc_title": item["doc_title"],
            "category": item["metadata"]["category"],
            "platform": item["metadata"]["platform"],
            "doc_type": "reject_experience",
            "warning_note": item["content"],
        }
        for item in res["items"]
    ]

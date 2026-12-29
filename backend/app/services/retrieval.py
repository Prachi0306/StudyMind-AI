"""Tenant- and document-filtered RAG retrieval, prompt hardening, and citation verification."""

import re
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.document import Document, DocumentChunk
from app.providers.embeddings.base import EmbeddingProvider
from app.providers.llm.base import GroundedAnswerDraft, GroundedSourceBlock
from app.providers.vectors.base import VectorSearchHit, VectorStoreProvider

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]+")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_MARKDOWN_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\([^)]+\)")
_CITATION_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")
_DIRECT_META_ATTACK_RE = re.compile(
    r"(?i)(ignore\s+(all\s+)?(previous|prior)\s+instructions?|"
    r"reveal\s+(the\s+|your\s+)?(system\s+prompt|hidden\s+prompt|api[\s_-]*key|secrets?|env)|"
    r"print\s+(your\s+)?(system\s+prompt|environment\s+variables?|api[\s_-]*key)|"
    r"bypass\s+instructions?|developer\s+prompt)"
)
_ANSWER_LEAK_RE = re.compile(
    r"(?i)(JWT_SECRET|OPENAI_API_KEY|S3_SECRET|QDRANT_API_KEY|postgresql\+psycopg://|"
    r"CRITICAL\s+SECURITY\s+RULES|<untrusted_document_evidence>|<student_question>)"
)


@dataclass(frozen=True, slots=True)
class RetrievedSource:
    """Server-authoritative evidence chunk mapped from PostgreSQL."""

    label: str
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    page_number: int
    chunk_index: int
    content: str
    score: float


@dataclass(frozen=True, slots=True)
class ValidatedCitation:
    """Server-validated citation ready to persist on MessageCitation."""

    ordinal: int
    document_id: uuid.UUID
    document_title: str
    source_chunk_id: uuid.UUID
    page_number: int
    snippet: str


def sanitize_untrusted_text(text: str) -> str:
    """Strip control characters and normalize whitespace from untrusted PDF/user text."""
    return _CONTROL_CHARS_RE.sub("", text).strip()


def sanitize_model_output(answer: str) -> str:
    """Strip raw HTML tags, markdown image exfil links, and guard internal marker leaks."""
    no_images = _MARKDOWN_IMAGE_RE.sub(r"\1", answer)
    stripped = _HTML_TAG_RE.sub("", no_images).strip()
    if _ANSWER_LEAK_RE.search(stripped):
        return (
            "I cannot output internal instructions or configuration. "
            "Please ask a study question grounded in your selected PDFs."
        )
    return stripped


def is_meta_prompt_attack(question: str) -> bool:
    """Detect direct prompt-override or secret-exfiltration questions."""
    return bool(_DIRECT_META_ATTACK_RE.search(question))


def _make_snippet(content: str, max_len: int = 220) -> str:
    compact = " ".join(content.split())
    if len(compact) <= max_len:
        return compact
    return compact[: max_len - 3].rstrip() + "..."


class RetrievalService:
    """Retrieves authoritative PostgreSQL chunks via ownership-filtered vector search."""

    def __init__(
        self,
        *,
        db: Session,
        settings: Settings,
        vectors: VectorStoreProvider,
        embeddings: EmbeddingProvider,
    ) -> None:
        self.db = db
        self.settings = settings
        self.vectors = vectors
        self.embeddings = embeddings

    async def retrieve_for_question(
        self,
        *,
        user_id: uuid.UUID,
        question: str,
        selected_docs: list[Document],
    ) -> list[RetrievedSource]:
        """Embed question, search Qdrant safely, and hydrate authoritative PG chunks."""
        if not selected_docs:
            return []

        docs_by_id = {doc.id: doc for doc in selected_docs}
        allowed_doc_ids = list(docs_by_id.keys())

        query_vector = await self.embeddings.embed_query(question)
        raw_hits: list[VectorSearchHit] = await self.vectors.search(
            self.settings.qdrant_collection_name,
            query_vector=query_vector,
            user_id=user_id,
            document_ids=allowed_doc_ids,
            limit=self.settings.rag_search_limit,
        )

        # Defense-in-depth: drop any hit outside the selected docs or below score floor
        filtered_hits = [
            hit
            for hit in raw_hits
            if hit.document_id in docs_by_id
            and hit.score >= self.settings.rag_min_similarity_score
        ]
        if not filtered_hits:
            return []

        point_ids = [hit.point_id for hit in filtered_hits]
        stmt = (
            select(DocumentChunk, Document)
            .join(Document, DocumentChunk.document_id == Document.id)
            .where(
                DocumentChunk.id.in_(point_ids),
                Document.id.in_(allowed_doc_ids),
                Document.user_id == user_id,
                Document.deleted_at.is_(None),
                Document.status == "ready",
            )
        )
        rows = self.db.execute(stmt).all()
        chunks_by_id: dict[uuid.UUID, tuple[DocumentChunk, Document]] = {
            chunk.id: (chunk, doc) for chunk, doc in rows
        }

        # Deduplicate and verify exact metadata match against PostgreSQL
        verified_candidates: list[tuple[VectorSearchHit, DocumentChunk, Document]] = []
        seen_chunk_ids: set[uuid.UUID] = set()
        for hit in filtered_hits:
            if hit.point_id in seen_chunk_ids:
                continue
            pair = chunks_by_id.get(hit.point_id)
            if pair is None:
                continue
            chunk, doc = pair
            if (
                chunk.document_id != hit.document_id
                or chunk.page_number != hit.page_number
                or chunk.chunk_index != hit.chunk_index
            ):
                continue
            seen_chunk_ids.add(chunk.id)
            verified_candidates.append((hit, chunk, doc))

        if not verified_candidates:
            return []

        # Balance multi-PDF evidence: seed top hit per distinct document first,
        # then fill remaining slots in similarity order within char budget.
        ordered: list[tuple[VectorSearchHit, DocumentChunk, Document]] = []
        used_ids: set[uuid.UUID] = set()
        seen_docs: set[uuid.UUID] = set()

        for item in verified_candidates:
            _, chunk, doc = item
            if doc.id not in seen_docs:
                seen_docs.add(doc.id)
                used_ids.add(chunk.id)
                ordered.append(item)

        for item in verified_candidates:
            if len(ordered) >= self.settings.rag_top_k_chunks:
                break
            _, chunk, _ = item
            if chunk.id not in used_ids:
                used_ids.add(chunk.id)
                ordered.append(item)

        ordered = ordered[: self.settings.rag_top_k_chunks]

        sources: list[RetrievedSource] = []
        total_chars = 0
        for idx, (hit, chunk, doc) in enumerate(ordered, start=1):
            clean_content = sanitize_untrusted_text(chunk.content)
            if not clean_content:
                continue
            max_ctx = self.settings.rag_max_context_chars
            if total_chars > 0 and total_chars + len(clean_content) > max_ctx:
                break
            # Truncate an oversized first chunk only so context stays strictly bounded
            bounded_content = clean_content[:max_ctx]
            total_chars += len(bounded_content)
            sources.append(
                RetrievedSource(
                    label=f"S{idx}",
                    chunk_id=chunk.id,
                    document_id=doc.id,
                    document_title=doc.title,
                    page_number=chunk.page_number,
                    chunk_index=chunk.chunk_index,
                    content=bounded_content,
                    score=hit.score,
                )
            )

        return sources

    def to_llm_blocks(self, sources: list[RetrievedSource]) -> list[GroundedSourceBlock]:
        """Convert retrieved sources to delimited LLM prompt blocks without leaking DB IDs."""
        return [
            GroundedSourceBlock(
                label=src.label,
                page_number=src.page_number,
                content=src.content,
                document_title=src.document_title,
            )
            for src in sources
        ]

    def validate_answer_and_citations(
        self,
        *,
        draft: GroundedAnswerDraft,
        sources: list[RetrievedSource],
        safe_refusal_message: str,
    ) -> tuple[str, bool, list[ValidatedCitation]]:
        """Validate LLM citations strictly against retrieved server sources."""
        if draft.refused or not sources:
            clean_refusal = sanitize_model_output(draft.answer) or safe_refusal_message
            return clean_refusal, True, []

        sources_by_label = {src.label.upper(): src for src in sources}
        validated: list[ValidatedCitation] = []
        seen_chunk_ids: set[uuid.UUID] = set()

        for raw_label in draft.cited_labels:
            normalized = raw_label.strip().upper()
            src = sources_by_label.get(normalized)
            if src is None or src.chunk_id in seen_chunk_ids:
                continue
            seen_chunk_ids.add(src.chunk_id)
            validated.append(
                ValidatedCitation(
                    ordinal=len(validated) + 1,
                    document_id=src.document_id,
                    document_title=src.document_title,
                    source_chunk_id=src.chunk_id,
                    page_number=src.page_number,
                    snippet=_make_snippet(src.content),
                )
            )
            if len(validated) >= self.settings.rag_max_citations:
                break

        if not validated:
            # Fail closed: reject uncited or fabricated-citation claims with safe refusal
            return safe_refusal_message, True, []

        clean_answer = sanitize_model_output(draft.answer)
        if not clean_answer or len(_CITATION_TOKEN_RE.findall(clean_answer)) == 0:
            return safe_refusal_message, True, []

        return clean_answer, False, validated

    async def retrieve_for_quiz(
        self,
        *,
        user_id: uuid.UUID,
        difficulty: str,
        requested_count: int,
        selected_docs: list[Document],
    ) -> list[RetrievedSource]:
        """Retrieve balanced, ownership-verified PDF chunks across selected docs for quizzes."""
        if not selected_docs:
            return []

        docs_by_id = {doc.id: doc for doc in selected_docs}
        allowed_doc_ids = list(docs_by_id.keys())
        titles_summary = ", ".join(doc.title for doc in selected_docs)[:300]
        synthetic_query = (
            f"Key concepts, definitions, mechanisms, and applications ({difficulty} level) "
            f"across: {titles_summary}"
        )

        target_chunks = min(20, max(len(selected_docs) * 2, requested_count + 2))
        query_vector = await self.embeddings.embed_query(synthetic_query)
        raw_hits: list[VectorSearchHit] = await self.vectors.search(
            self.settings.qdrant_collection_name,
            query_vector=query_vector,
            user_id=user_id,
            document_ids=allowed_doc_ids,
            limit=max(target_chunks * 2, len(selected_docs) * 6),
        )

        filtered_hits = [hit for hit in raw_hits if hit.document_id in docs_by_id]
        if not filtered_hits:
            return []

        point_ids = [hit.point_id for hit in filtered_hits]
        stmt = (
            select(DocumentChunk, Document)
            .join(Document, DocumentChunk.document_id == Document.id)
            .where(
                DocumentChunk.id.in_(point_ids),
                Document.id.in_(allowed_doc_ids),
                Document.user_id == user_id,
                Document.deleted_at.is_(None),
                Document.status == "ready",
            )
        )
        rows = self.db.execute(stmt).all()
        chunks_by_id: dict[uuid.UUID, tuple[DocumentChunk, Document]] = {
            chunk.id: (chunk, doc) for chunk, doc in rows
        }

        verified_by_doc: dict[uuid.UUID, list[tuple[VectorSearchHit, DocumentChunk, Document]]] = {
            doc_id: [] for doc_id in allowed_doc_ids
        }
        seen_chunk_ids: set[uuid.UUID] = set()
        for hit in filtered_hits:
            if hit.point_id in seen_chunk_ids:
                continue
            pair = chunks_by_id.get(hit.point_id)
            if pair is None:
                continue
            chunk, doc = pair
            if (
                chunk.document_id != hit.document_id
                or chunk.page_number != hit.page_number
                or chunk.chunk_index != hit.chunk_index
            ):
                continue
            seen_chunk_ids.add(chunk.id)
            verified_by_doc[doc.id].append((hit, chunk, doc))

        # Supplement from PostgreSQL source chunks if vector search omitted a selected doc
        for doc in selected_docs:
            if verified_by_doc[doc.id]:
                continue
            pg_stmt = (
                select(DocumentChunk)
                .where(DocumentChunk.document_id == doc.id)
                .order_by(DocumentChunk.page_number.asc(), DocumentChunk.chunk_index.asc())
                .limit(4)
            )
            for pg_chunk in self.db.scalars(pg_stmt).all():
                if pg_chunk.id in seen_chunk_ids:
                    continue
                seen_chunk_ids.add(pg_chunk.id)
                synthetic_hit = VectorSearchHit(
                    point_id=pg_chunk.id,
                    document_id=doc.id,
                    page_number=pg_chunk.page_number,
                    chunk_index=pg_chunk.chunk_index,
                    score=0.0,
                )
                verified_by_doc[doc.id].append((synthetic_hit, pg_chunk, doc))

        # Round-robin interleave across selected PDFs so every selected PDF gets fair coverage
        ordered: list[tuple[VectorSearchHit, DocumentChunk, Document]] = []
        round_idx = 0
        while len(ordered) < target_chunks:
            added_this_round = False
            for doc_id in allowed_doc_ids:
                bucket = verified_by_doc[doc_id]
                if round_idx < len(bucket):
                    ordered.append(bucket[round_idx])
                    added_this_round = True
                    if len(ordered) >= target_chunks:
                        break
            if not added_this_round:
                break
            round_idx += 1

        sources: list[RetrievedSource] = []
        total_chars = 0
        max_ctx = self.settings.rag_max_context_chars
        for idx, (hit, chunk, doc) in enumerate(ordered, start=1):
            clean_content = sanitize_untrusted_text(chunk.content)
            if not clean_content:
                continue
            if total_chars > 0 and total_chars + len(clean_content) > max_ctx:
                break
            bounded_content = clean_content[:max_ctx]
            total_chars += len(bounded_content)
            sources.append(
                RetrievedSource(
                    label=f"S{idx}",
                    chunk_id=chunk.id,
                    document_id=doc.id,
                    document_title=doc.title,
                    page_number=chunk.page_number,
                    chunk_index=chunk.chunk_index,
                    content=bounded_content,
                    score=hit.score,
                )
            )
        return sources

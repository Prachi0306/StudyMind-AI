"""Comprehensive M3 tests for PDF upload, validation, ingestion, jobs, Qdrant, and cleanup."""

import asyncio
import json
import logging
import uuid
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI, UploadFile
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from starlette.types import Message as AsgiMessage

from app.core.config import Settings
from app.db.base import Base
from app.db.session import get_db
from app.main import create_app
from app.models.conversation import Conversation, Message, MessageCitation
from app.models.document import Document, DocumentChunk
from app.models.job import Job
from app.providers.embeddings.dev import DevDeterministicEmbeddingProvider
from app.providers.errors import ProviderTransientError
from app.providers.storage.dev import DevLocalStorageProvider
from app.providers.vectors.base import VectorPointRecord
from app.providers.vectors.dev import DevMemoryVectorStoreProvider
from app.repositories.job import JobRepository
from app.services.ingestion import IngestionService
from app.workers.runner import BackgroundJobWorker


def _make_pdf_bytes(
    page_texts: list[str],
    *,
    encrypt_password: str | None = None,
    owner_password: str | None = None,
) -> bytes:
    """Create a real multi-page PDF with Helvetica text streams readable by pypdf."""
    writer = PdfWriter()
    for text in page_texts:
        page = writer.add_blank_page(width=612, height=792)
        if text:
            font_dict = DictionaryObject(
                {
                    NameObject("/Type"): NameObject("/Font"),
                    NameObject("/Subtype"): NameObject("/Type1"),
                    NameObject("/BaseFont"): NameObject("/Helvetica"),
                }
            )
            font_ref = writer._add_object(font_dict)
            resources = DictionaryObject(
                {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
            )
            page[NameObject("/Resources")] = resources
            safe_text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            stream = DecodedStreamObject()
            stream.set_data(f"BT /F1 12 Tf 72 720 Td ({safe_text}) Tj ET".encode())
            content_ref = writer._add_object(stream)
            page[NameObject("/Contents")] = content_ref

    if encrypt_password is not None:
        writer.encrypt(encrypt_password, owner_password=owner_password)
    elif owner_password is not None:
        writer.encrypt("", owner_password=owner_password)

    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


@pytest.fixture
def m3_env(
    tmp_path: Path,
) -> Generator[
    tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
    ],
    None,
    None,
]:
    db_path = tmp_path / "m3.db"
    storage_dir = tmp_path / "storage"
    engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _fk(conn: object, _rec: object) -> None:
        cur = conn.cursor()  # type: ignore[attr-defined]
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    settings = Settings(
        environment="test",
        database_url=f"sqlite:///{db_path.as_posix()}",
        cors_origins=["http://localhost:5173"],
        worker_enabled=False,
        storage_provider="dev_local",
        dev_local_storage_dir=str(storage_dir),
        vector_provider="dev_memory",
        embedding_provider="dev_deterministic",
        embedding_dimension=64,
        max_documents_per_user=5,
        max_pdf_pages=5,
    )
    storage = DevLocalStorageProvider(storage_dir)
    vectors = DevMemoryVectorStoreProvider()
    embeddings = DevDeterministicEmbeddingProvider(dimension=64)

    app = create_app(settings)
    app.state.storage_provider = storage

    def _get_db() -> Generator[Session, None, None]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _get_db

    try:
        with TestClient(app) as client:
            yield app, client, session_factory, settings, storage, vectors, embeddings
    finally:
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def _signup_and_headers(client: TestClient, email: str) -> dict[str, str]:
    res = client.post(
        "/api/v1/auth/signup",
        json={"email": email, "password": "StudyPassword1"},
    )
    assert res.status_code == 201
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _run_worker_until_idle(
    session_factory: sessionmaker[Session],
    settings: Settings,
    storage: DevLocalStorageProvider,
    vectors: DevMemoryVectorStoreProvider,
    embeddings: DevDeterministicEmbeddingProvider,
) -> int:
    worker = BackgroundJobWorker(
        session_factory=session_factory,
        settings=settings,
        storage_factory=lambda: storage,
        vector_factory=lambda: vectors,
        embedding_factory=lambda: embeddings,
    )

    async def _drain() -> int:
        count = 0
        while await worker.run_once():
            count += 1
        return count

    return asyncio.run(_drain())


# ---------------------------------------------------------------------------
# Upload Validation & Quotas
# ---------------------------------------------------------------------------


def test_upload_requires_authentication_and_rejects_bad_files(
    m3_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
    ],
) -> None:
    _, client, _, _, _, _, _ = m3_env
    pdf = _make_pdf_bytes(["Hello World"])

    # Unauthenticated
    unauth = client.post(
        "/api/v1/documents",
        files={"file": ("notes.pdf", pdf, "application/pdf")},
    )
    assert unauth.status_code == 401

    headers = _signup_and_headers(client, "val@example.edu")

    # Spoofed .pdf extension and MIME type
    spoofed = client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("malicious.pdf", b"<html>not a pdf</html>", "application/pdf")},
    )
    assert spoofed.status_code == 422
    assert spoofed.json()["error"]["code"] == "invalid_pdf_signature"

    # Empty file
    empty = client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert empty.status_code == 422
    assert empty.json()["error"]["code"] == "empty_file"


def test_upload_enforces_size_limit_and_user_quota(
    m3_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
    ],
) -> None:
    app, client, _, settings, _, _, _ = m3_env
    headers = _signup_and_headers(client, "quota@example.edu")

    # Oversized upload
    small_limit_settings = settings.model_copy(update={"max_upload_bytes": 1024})
    app.state.settings = small_limit_settings
    oversized_pdf = _make_pdf_bytes(["A" * 2000])
    big_res = client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("big.pdf", oversized_pdf, "application/pdf")},
    )
    assert big_res.status_code == 413
    assert big_res.json()["error"]["code"] == "payload_too_large"

    # Restore normal limit and exceed per-user document quota (5)
    app.state.settings = settings
    small_pdf = _make_pdf_bytes(["Page one text"])
    for idx in range(5):
        res = client.post(
            "/api/v1/documents",
            headers=headers,
            files={"file": (f"doc_{idx}.pdf", small_pdf, "application/pdf")},
        )
        assert res.status_code == 201

    over_quota = client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("doc_6.pdf", small_pdf, "application/pdf")},
    )
    assert over_quota.status_code == 422
    assert over_quota.json()["error"]["code"] == "document_quota_exceeded"


# ---------------------------------------------------------------------------
# Full Ingestion Pipeline, Subprocess Extraction, Chunks & Qdrant Verification
# ---------------------------------------------------------------------------


def test_valid_pdf_upload_extraction_chunking_and_vector_verification(
    m3_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
    ],
) -> None:
    _, client, session_factory, settings, storage, vectors, embeddings = m3_env
    headers = _signup_and_headers(client, "ingest@example.edu")

    pdf_bytes = _make_pdf_bytes(
        [
            "Chapter One discusses linear algebra and matrix multiplication.",
            "Chapter Two introduces eigenvalues and eigenvectors on page two.",
        ]
    )
    # Path-traversal filename should be sanitized cleanly
    up_res = client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("../../etc/Lecture_Notes.pdf", pdf_bytes, "application/pdf")},
    )
    assert up_res.status_code == 201
    doc_payload = up_res.json()
    assert doc_payload["status"] == "processing"
    assert doc_payload["title"] == "Lecture_Notes"
    assert doc_payload["original_filename"] == "Lecture_Notes.pdf"
    assert "storage_key" not in doc_payload

    doc_id = uuid.UUID(doc_payload["id"])

    # Run background worker
    processed_jobs = _run_worker_until_idle(
        session_factory, settings, storage, vectors, embeddings
    )
    assert processed_jobs == 1

    # Verify status became ready with accurate page & chunk counts
    status_res = client.get(f"/api/v1/documents/{doc_id}/status", headers=headers)
    assert status_res.status_code == 200
    status_body = status_res.json()
    assert status_body["status"] == "ready"
    assert status_body["page_count"] == 2
    assert status_body["chunk_count"] == 2

    # Verify PostgreSQL chunks preserve exact page numbers & Qdrant holds exact matching points
    with session_factory() as db:
        doc = db.get(Document, doc_id)
        assert doc is not None
        chunks = list(
            db.scalars(
                select(DocumentChunk)
                .where(DocumentChunk.document_id == doc_id)
                .order_by(DocumentChunk.chunk_index.asc())
            ).all()
        )
        assert [c.page_number for c in chunks] == [1, 2]
        assert "linear algebra" in chunks[0].content
        assert "eigenvalues" in chunks[1].content

        points = asyncio.run(
            vectors.scroll_document_points(
                settings.qdrant_collection_name,
                user_id=doc.user_id,
                document_id=doc_id,
            )
        )
        assert {p.point_id for p in points} == {c.id for c in chunks}
        assert {p.page_number for p in points} == {1, 2}

    # Verify ownership-checked PDF file streaming
    file_res = client.get(f"/api/v1/documents/{doc_id}/file", headers=headers)
    assert file_res.status_code == 200
    assert file_res.headers["content-type"] == "application/pdf"
    assert file_res.content == pdf_bytes


def test_owner_restricted_pdf_with_empty_user_password_succeeds_while_locked_fails(
    m3_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
    ],
) -> None:
    _, client, session_factory, settings, storage, vectors, embeddings = m3_env
    headers = _signup_and_headers(client, "owner-restricted@example.edu")

    owner_only_pdf = _make_pdf_bytes(
        ["Semester transcript course grades and GPA summary."],
        owner_password="registrar-lock-secret",
    )
    up_res = client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("transcript.pdf", owner_only_pdf, "application/pdf")},
    )
    assert up_res.status_code == 201
    doc_id = uuid.UUID(up_res.json()["id"])

    _run_worker_until_idle(session_factory, settings, storage, vectors, embeddings)

    res = client.get(f"/api/v1/documents/{doc_id}", headers=headers)
    assert res.status_code == 200
    assert res.json()["status"] == "ready"
    assert res.json()["failure_code"] is None
    assert res.json()["page_count"] == 1
    assert res.json()["chunk_count"] == 1

    with session_factory() as db:
        chunks = list(
            db.scalars(
                select(DocumentChunk).where(DocumentChunk.document_id == doc_id)
            ).all()
        )
        assert len(chunks) == 1
        assert "Semester transcript" in chunks[0].content


@pytest.mark.parametrize(
    ("bad_pdf", "expected_code"),
    [
        (b"%PDF-1.4\nnot-valid-pdf-objects", "corrupt_pdf"),
        (_make_pdf_bytes(["Secret"], encrypt_password="pass"), "encrypted_pdf"),
        (_make_pdf_bytes([""]), "scanned_or_empty_pdf"),
        (_make_pdf_bytes(["p1", "p2", "p3", "p4", "p5", "p6"]), "page_limit_exceeded"),
    ],
)
def test_permanent_pdf_failures_mark_failed_with_stable_reason_and_allow_retry(
    m3_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
    ],
    bad_pdf: bytes,
    expected_code: str,
) -> None:
    _, client, session_factory, settings, storage, vectors, embeddings = m3_env
    headers = _signup_and_headers(client, f"fail-{expected_code}@example.edu")

    up_res = client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("bad.pdf", bad_pdf, "application/pdf")},
    )
    assert up_res.status_code == 201
    doc_id = up_res.json()["id"]

    _run_worker_until_idle(session_factory, settings, storage, vectors, embeddings)

    get_res = client.get(f"/api/v1/documents/{doc_id}", headers=headers)
    assert get_res.status_code == 200
    assert get_res.json()["status"] == "failed"
    assert get_res.json()["failure_code"] == expected_code
    assert get_res.json()["failure_message"]

    # Eligible failed document can be retried
    retry_res = client.post(f"/api/v1/documents/{doc_id}/retry", headers=headers)
    assert retry_res.status_code == 200
    assert retry_res.json()["status"] == "processing"


def test_mixed_readable_and_blank_pages_sets_warning_and_becomes_ready(
    m3_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
    ],
) -> None:
    _, client, session_factory, settings, storage, vectors, embeddings = m3_env
    headers = _signup_and_headers(client, "mixed@example.edu")
    mixed_pdf = _make_pdf_bytes(["Readable content on page one", ""])

    up_res = client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("mixed.pdf", mixed_pdf, "application/pdf")},
    )
    doc_id = up_res.json()["id"]

    _run_worker_until_idle(session_factory, settings, storage, vectors, embeddings)

    res = client.get(f"/api/v1/documents/{doc_id}", headers=headers)
    assert res.status_code == 200
    assert res.json()["status"] == "ready"
    assert "1 of 2 pages" in res.json()["warning"]


# ---------------------------------------------------------------------------
# Reliability: Retries, Partial Failure, Lease Recovery, Concurrency
# ---------------------------------------------------------------------------


def test_transient_vector_failure_retries_idempotently_without_marking_ready_early(
    m3_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
    ],
) -> None:
    _, client, session_factory, settings, storage, vectors, embeddings = m3_env
    headers = _signup_and_headers(client, "retry@example.edu")
    pdf = _make_pdf_bytes(["Reliable durable ingestion test text."])

    up_res = client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("durable.pdf", pdf, "application/pdf")},
    )
    doc_id = uuid.UUID(up_res.json()["id"])

    class FlakyVectorStore(DevMemoryVectorStoreProvider):
        def __init__(self) -> None:
            super().__init__()
            self.fail_next_upsert = True

        async def upsert_points(
            self, collection_name: str, points: list[VectorPointRecord]
        ) -> None:
            if self.fail_next_upsert:
                self.fail_next_upsert = False
                raise ProviderTransientError("Temporary Qdrant outage", retry_after=1)
            await super().upsert_points(collection_name, points)

    flaky_vectors = FlakyVectorStore()
    worker = BackgroundJobWorker(
        session_factory=session_factory,
        settings=settings,
        storage_factory=lambda: storage,
        vector_factory=lambda: flaky_vectors,
        embedding_factory=lambda: embeddings,
    )

    # First run fails transiently and requeues; doc MUST stay "processing"
    assert asyncio.run(worker.run_once()) is True
    mid_res = client.get(f"/api/v1/documents/{doc_id}", headers=headers)
    assert mid_res.json()["status"] == "processing"

    # Make scheduled retry immediately runnable and re-run worker
    with session_factory() as db:
        job = db.scalar(select(Job).where(Job.document_id == doc_id))
        assert job is not None
        assert job.status == "queued"
        job.run_after = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()

    assert asyncio.run(worker.run_once()) is True
    done_res = client.get(f"/api/v1/documents/{doc_id}", headers=headers)
    assert done_res.json()["status"] == "ready"
    assert done_res.json()["chunk_count"] == 1


def test_partial_qdrant_verification_mismatch_prevents_ready_state(
    m3_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
    ],
) -> None:
    app, client, session_factory, settings, storage, _, embeddings = m3_env
    headers = _signup_and_headers(client, "verify@example.edu")
    pdf = _make_pdf_bytes(["Vector verification must match all points."])

    app.state.settings = settings.model_copy(update={"worker_max_attempts": 1})
    up_res = client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("verify.pdf", pdf, "application/pdf")},
    )
    app.state.settings = settings
    doc_id = up_res.json()["id"]

    class DroppingVectorStore(DevMemoryVectorStoreProvider):
        async def scroll_document_points(
            self,
            collection_name: str,
            *,
            user_id: uuid.UUID,
            document_id: uuid.UUID,
        ) -> list[VectorPointRecord]:
            del collection_name, user_id, document_id
            return []  # Simulate missing points in Qdrant!

    _run_worker_until_idle(
        session_factory,
        settings.model_copy(update={"worker_max_attempts": 1}),
        storage,
        DroppingVectorStore(),
        embeddings,
    )

    res = client.get(f"/api/v1/documents/{doc_id}", headers=headers)
    assert res.json()["status"] == "failed"
    assert res.json()["failure_code"] == "ingestion_failed_retry_exhausted"


def test_expired_worker_lease_recovery_and_single_ingest_concurrency(
    m3_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
    ],
) -> None:
    _, client, session_factory, settings, storage, vectors, embeddings = m3_env
    headers = _signup_and_headers(client, "lease@example.edu")
    pdf = _make_pdf_bytes(["Lease recovery test content."])

    r1 = client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("one.pdf", pdf, "application/pdf")},
    )
    r2 = client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("two.pdf", pdf, "application/pdf")},
    )
    doc1_id = uuid.UUID(r1.json()["id"])

    with session_factory() as db:
        repo = JobRepository(db)
        claimed_1 = repo.claim_next_job(lease_seconds=120)
        assert claimed_1 is not None
        assert claimed_1.document_id == doc1_id

        # Second ingest job CANNOT be claimed while first ingest lease is active!
        assert repo.claim_next_job(lease_seconds=120) is None

        # Simulate crashed worker whose lease expired
        claimed_1.lease_expires_at = datetime.now(UTC) - timedelta(seconds=10)
        stale_lease = claimed_1.lease_token
        db.commit()

        # New worker reclaims expired job with a fresh lease_token
        reclaimed = repo.claim_next_job(lease_seconds=120)
        assert reclaimed is not None
        assert reclaimed.id == claimed_1.id
        assert reclaimed.lease_token != stale_lease

        # Old stale worker cannot mutate job
        assert stale_lease is not None
        assert repo.complete_job_if_lease_valid(claimed_1.id, stale_lease) is False

        # Release/expire the second simulated lease so normal worker can run
        reclaimed.lease_expires_at = datetime.now(UTC) - timedelta(seconds=10)
        db.commit()

    # Let normal worker finish both documents
    _run_worker_until_idle(session_factory, settings, storage, vectors, embeddings)
    d1_res = client.get(f"/api/v1/documents/{r1.json()['id']}", headers=headers)
    d2_res = client.get(f"/api/v1/documents/{r2.json()['id']}", headers=headers)
    assert d1_res.json()["status"] == "ready"
    assert d2_res.json()["status"] == "ready"


# ---------------------------------------------------------------------------
# Ownership Isolation, Rename, Listing, and Durable Deletion Cleanup
# ---------------------------------------------------------------------------


def test_cross_user_isolation_and_rename_and_durable_delete_cleanup(
    m3_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
    ],
) -> None:
    _, client, session_factory, settings, storage, vectors, embeddings = m3_env
    headers_a = _signup_and_headers(client, "owner-a@example.edu")
    headers_b = _signup_and_headers(client, "other-b@example.edu")

    pdf_a = _make_pdf_bytes(["User A confidential notes."])
    pdf_b = _make_pdf_bytes(["User B study guide."])

    doc_a = client.post(
        "/api/v1/documents",
        headers=headers_a,
        files={"file": ("a.pdf", pdf_a, "application/pdf")},
    ).json()
    doc_b = client.post(
        "/api/v1/documents",
        headers=headers_b,
        files={"file": ("b.pdf", pdf_b, "application/pdf")},
    ).json()

    _run_worker_until_idle(session_factory, settings, storage, vectors, embeddings)

    doc_a_id = uuid.UUID(doc_a["id"])
    doc_b_id = uuid.UUID(doc_b["id"])

    # User B cannot see, read, stream, rename, retry, or delete User A's document (all 404)
    b_list = client.get("/api/v1/documents", headers=headers_b).json()["items"]
    assert doc_a["id"] not in [d["id"] for d in b_list]
    assert client.get(f"/api/v1/documents/{doc_a_id}", headers=headers_b).status_code == 404
    assert client.get(f"/api/v1/documents/{doc_a_id}/status", headers=headers_b).status_code == 404
    assert client.get(f"/api/v1/documents/{doc_a_id}/file", headers=headers_b).status_code == 404
    assert (
        client.patch(
            f"/api/v1/documents/{doc_a_id}",
            headers=headers_b,
            json={"title": "Stolen"},
        ).status_code
        == 404
    )
    assert client.post(f"/api/v1/documents/{doc_a_id}/retry", headers=headers_b).status_code == 404
    assert client.delete(f"/api/v1/documents/{doc_a_id}", headers=headers_b).status_code == 404

    # User A renames their document
    renamed = client.patch(
        f"/api/v1/documents/{doc_a_id}",
        headers=headers_a,
        json={"title": "Linear Algebra Week 1"},
    )
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "Linear Algebra Week 1"

    # Seed a citation referencing doc_a to verify derived snippet redaction on delete
    with session_factory() as db:
        doc_a_row = db.get(Document, doc_a_id)
        doc_b_row = db.get(Document, doc_b_id)
        assert doc_a_row is not None and doc_b_row is not None
        user_a_id = doc_a_row.user_id
        user_b_id = doc_b_row.user_id
        storage_key_a = doc_a_row.storage_key

        conv = Conversation(user_id=user_a_id, title="Study Chat")
        db.add(conv)
        db.flush()
        msg = Message(conversation_id=conv.id, role="assistant", content="Answer")
        db.add(msg)
        db.flush()
        citation = MessageCitation(
            message_id=msg.id,
            ordinal=1,
            document_id=doc_a_id,
            page_number=1,
            snippet="Sensitive snippet from A",
        )
        db.add(citation)
        db.commit()
        citation_id = citation.id

    # User A deletes doc_a
    del_res = client.delete(f"/api/v1/documents/{doc_a_id}", headers=headers_a)
    assert del_res.status_code == 200
    assert client.get(f"/api/v1/documents/{doc_a_id}", headers=headers_a).status_code == 404

    # Run cleanup worker
    _run_worker_until_idle(session_factory, settings, storage, vectors, embeddings)

    # Verify DB chunks removed, citation redacted, purged_at set, storage deleted, vectors deleted,
    # AND User B's vectors/storage remain 100% intact!
    with session_factory() as db:
        assert (
            list(
                db.scalars(
                    select(DocumentChunk).where(DocumentChunk.document_id == doc_a_id)
                ).all()
            )
            == []
        )
        redacted = db.get(MessageCitation, citation_id)
        assert redacted is not None
        assert redacted.snippet is None
        assert redacted.source_unavailable is True

        purged_doc = db.get(Document, doc_a_id)
        assert purged_doc is not None
        assert purged_doc.purged_at is not None

    assert asyncio.run(storage.head(storage_key_a)) is None
    assert (
        asyncio.run(
            vectors.scroll_document_points(
                settings.qdrant_collection_name,
                user_id=user_a_id,
                document_id=doc_a_id,
            )
        )
        == []
    )
    assert (
        len(
            asyncio.run(
                vectors.scroll_document_points(
                    settings.qdrant_collection_name,
                    user_id=user_b_id,
                    document_id=doc_b_id,
                )
            )
        )
        == 1
    )


# ---------------------------------------------------------------------------
# Audit Regression Tests: ASGI Upload Streaming Limits, Tx Compensation, Races
# ---------------------------------------------------------------------------


def test_asgi_streaming_limit_aborts_before_multipart_spooling(
    m3_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
    ],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, client, session_factory, settings, storage, _, _ = m3_env
    headers = _signup_and_headers(client, "stream@example.edu")

    app.state.settings = settings.model_copy(update={"max_upload_bytes": 1024})
    upload_read_called = False
    original_read = UploadFile.read

    async def spy_read(self: UploadFile, size: int = -1) -> bytes:
        nonlocal upload_read_called
        upload_read_called = True
        return await original_read(self, size)

    monkeypatch.setattr(UploadFile, "read", spy_read)

    # Simulate chunked multipart HTTP upload WITHOUT Content-Length exceeding 256 KiB + 1 KiB
    preamble = (
        b"------boundary\r\n"
        b'Content-Disposition: form-data; name="file"; filename="big.pdf"\r\n'
        b"Content-Type: application/pdf\r\n\r\n%PDF-1.4\n"
    )
    chunks = [preamble] + [b"A" * 65536 for _ in range(6)] + [b"\r\n------boundary--\r\n"]
    chunk_iter = iter(chunks)
    consumed_chunks = 0
    response_messages: list[AsgiMessage] = []

    async def run_chunked_asgi() -> None:
        nonlocal consumed_chunks
        scope: dict[str, Any] = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/api/v1/documents",
            "raw_path": b"/api/v1/documents",
            "query_string": b"",
            "headers": [
                (b"authorization", headers["Authorization"].encode("ascii")),
                (b"content-type", b"multipart/form-data; boundary=----boundary"),
            ],
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }

        async def receive() -> AsgiMessage:
            nonlocal consumed_chunks
            try:
                data = next(chunk_iter)
                consumed_chunks += 1
                return {"type": "http.request", "body": data, "more_body": True}
            except StopIteration:
                return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message: AsgiMessage) -> None:
            response_messages.append(message)

        await app(scope, receive, send)

    asyncio.run(run_chunked_asgi())

    assert consumed_chunks < len(chunks)
    assert upload_read_called is False
    assert response_messages[0]["status"] == 413
    body_bytes = b"".join(
        m["body"]
        for m in response_messages
        if m["type"] == "http.response.body" and isinstance(m["body"], bytes)
    )
    assert json.loads(body_bytes)["error"]["code"] == "payload_too_large"

    with session_factory() as db:
        assert list(db.scalars(select(Document)).all()) == []
        assert list(db.scalars(select(Job)).all()) == []
    assert list(storage._root.rglob("*.pdf")) == []


def test_storage_and_db_failure_compensation_and_cleanup_error_logging(
    m3_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
    ],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    app, client, session_factory, _, storage, _, _ = m3_env
    headers = _signup_and_headers(client, "txfail@example.edu")
    pdf = _make_pdf_bytes(["Transaction consistency test."])

    # Case A: Storage put succeeds, job enqueue fails -> DB rolled back & storage cleaned up
    def fail_enqueue(*args: object, **kwargs: object) -> object:
        raise RuntimeError("Simulated job table failure")

    monkeypatch.setattr(JobRepository, "enqueue", fail_enqueue)
    with TestClient(app, raise_server_exceptions=False) as safe_client:
        res_a = safe_client.post(
            "/api/v1/documents",
            headers=headers,
            files={"file": ("txa.pdf", pdf, "application/pdf")},
        )
    assert res_a.status_code == 500
    with session_factory() as db:
        assert list(db.scalars(select(Document)).all()) == []
        assert list(db.scalars(select(Job)).all()) == []
    assert list(storage._root.rglob("*.pdf")) == []

    # Case B: Compensating storage.delete ALSO fails -> retries once and logs structured error
    delete_attempts = 0

    async def fail_delete(key: str) -> None:
        nonlocal delete_attempts
        del key
        delete_attempts += 1
        raise RuntimeError("Simulated storage outage during rollback cleanup")

    monkeypatch.setattr(storage, "delete", fail_delete)
    with (
        caplog.at_level(logging.ERROR),
        TestClient(app, raise_server_exceptions=False) as safe_client,
    ):
        res_b = safe_client.post(
            "/api/v1/documents",
            headers=headers,
            files={"file": ("txb.pdf", pdf, "application/pdf")},
        )
    assert res_b.status_code == 500
    assert delete_attempts == 2
    assert any(
        "Compensating storage delete failed" in rec.message for rec in caplog.records
    )


def test_delete_during_ingest_cannot_finalize_or_leave_orphaned_vectors_or_retry(
    m3_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
    ],
) -> None:
    _, client, session_factory, settings, storage, vectors, embeddings = m3_env
    headers = _signup_and_headers(client, "delrace@example.edu")
    pdf = _make_pdf_bytes(["Race test page one."])

    up_res = client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("race.pdf", pdf, "application/pdf")},
    )
    assert up_res.status_code == 201
    doc_id = uuid.UUID(up_res.json()["id"])

    # Intercept upsert_points: delete the document & run cleanup WHILE upsert finishes
    class ConcurrentDeleteVectorStore(DevMemoryVectorStoreProvider):
        async def upsert_points(
            self, collection_name: str, points: list[VectorPointRecord]
        ) -> None:
            await super().upsert_points(collection_name, points)
            del_res = client.delete(f"/api/v1/documents/{doc_id}", headers=headers)
            assert del_res.status_code == 200
            # Simulate cleanup running concurrently right before worker advances
            await vectors.delete_document_points(
                collection_name,
                user_id=points[0].user_id,
                document_id=doc_id,
            )

    racing_vectors = ConcurrentDeleteVectorStore()
    with session_factory() as db:
        repo = JobRepository(db)
        claimed = repo.claim_next_job(lease_seconds=120)
        assert claimed is not None
        service = IngestionService(
            db=db,
            settings=settings,
            storage=storage,
            vectors=racing_vectors,
            embeddings=embeddings,
        )
        asyncio.run(service.process_ingest_job(claimed))

    with session_factory() as db:
        doc_row = db.get(Document, doc_id)
        assert doc_row is not None
        assert doc_row.deleted_at is not None
        assert doc_row.status != "ready"
        assert (
            list(
                db.scalars(
                    select(DocumentChunk).where(DocumentChunk.document_id == doc_id)
                ).all()
            )
            == []
        )
        user_id = doc_row.user_id

    # Neither racing store nor shared store retains points for deleted doc
    assert (
        asyncio.run(
            racing_vectors.scroll_document_points(
                settings.qdrant_collection_name,
                user_id=user_id,
                document_id=doc_id,
            )
        )
        == []
    )
    # Retry on soft-deleted doc must fail 404 and not resurrect
    assert client.post(f"/api/v1/documents/{doc_id}/retry", headers=headers).status_code == 404


def test_concurrent_workers_respect_global_ingest_limit_and_backoff_wait(
    m3_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
    ],
) -> None:
    _, client, session_factory, settings, storage, vectors, embeddings = m3_env
    headers = _signup_and_headers(client, "concurrent-claims@example.edu")
    pdf = _make_pdf_bytes(["Concurrent claim safety check."])

    r1 = client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("c1.pdf", pdf, "application/pdf")},
    )
    r2 = client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("c2.pdf", pdf, "application/pdf")},
    )
    assert r1.status_code == 201 and r2.status_code == 201

    def claim_from_thread(_: int) -> uuid.UUID | None:
        with session_factory() as db:
            job = JobRepository(db).claim_next_job(lease_seconds=120)
            return job.id if job is not None else None

    with ThreadPoolExecutor(max_workers=4) as pool:
        claimed_ids = [cid for cid in pool.map(claim_from_thread, range(4)) if cid is not None]

    # Across 4 simultaneous claimers and 2 queued ingest jobs, EXACTLY 1 ingest job can be claimed
    assert len(claimed_ids) == 1

    # Also verify worker does NOT busy-spin at 0.1s while waiting on active ingest lease
    with session_factory() as db:
        repo = JobRepository(db)
        assert repo.has_pending_work() is True
        delay = repo.next_scheduled_delay_seconds()
        assert delay is not None and delay > 10.0

    # Expire lease so worker can drain cleanly
    with session_factory() as db:
        active = db.get(Job, claimed_ids[0])
        assert active is not None
        active.lease_expires_at = datetime.now(UTC) - timedelta(seconds=5)
        db.commit()

    _run_worker_until_idle(session_factory, settings, storage, vectors, embeddings)
    d1 = client.get(f"/api/v1/documents/{r1.json()['id']}", headers=headers)
    d2 = client.get(f"/api/v1/documents/{r2.json()['id']}", headers=headers)
    assert d1.json()["status"] == "ready"
    assert d2.json()["status"] == "ready"


def test_durable_reindex_job_verifies_qdrant_ids_and_preserves_chunk_citations(
    m3_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
    ],
) -> None:
    app, client, session_factory, settings, storage, vectors, embeddings = m3_env
    headers_a = _signup_and_headers(client, "reindex-owner@example.edu")
    headers_b = _signup_and_headers(client, "reindex-other@example.edu")

    pdf = _make_pdf_bytes(
        [
            "Page one introduces dynamic programming and overlapping subproblems.",
            "Page two covers memoization tables and optimal substructure.",
        ]
    )
    up_res = client.post(
        "/api/v1/documents",
        headers=headers_a,
        files={"file": ("dp_notes.pdf", pdf, "application/pdf")},
    )
    assert up_res.status_code == 201
    doc_id = uuid.UUID(up_res.json()["id"])

    # Unready/processing doc cannot be reindexed (409); foreign user gets 404
    assert client.post(f"/api/v1/documents/{doc_id}/reindex", headers=headers_a).status_code == 409
    assert client.post(f"/api/v1/documents/{doc_id}/reindex", headers=headers_b).status_code == 404

    _run_worker_until_idle(session_factory, settings, storage, vectors, embeddings)

    with session_factory() as db:
        doc_row = db.get(Document, doc_id)
        assert doc_row is not None
        user_id = doc_row.user_id
        old_version = doc_row.index_version
        original_chunks = list(
            db.scalars(
                select(DocumentChunk)
                .where(DocumentChunk.document_id == doc_id)
                .order_by(DocumentChunk.chunk_index.asc())
            ).all()
        )
        original_chunk_ids = [chunk.id for chunk in original_chunks]
        assert len(original_chunk_ids) == 2

        # Attach a citation pointing at original chunk 0 to prove reindex preserves FKs
        conv = Conversation(user_id=user_id, title="DP Thread")
        db.add(conv)
        db.flush()
        msg = Message(conversation_id=conv.id, role="assistant", content="Memoization answer")
        db.add(msg)
        db.flush()
        cit = MessageCitation(
            message_id=msg.id,
            ordinal=1,
            document_id=doc_id,
            source_chunk_id=original_chunks[0].id,
            page_number=1,
            snippet="dynamic programming",
        )
        db.add(cit)
        db.commit()
        cit_id = cit.id

        # Wipe stored PDF file from dev_local storage to prove reindex reads PostgreSQL
        # DocumentChunk rows without re-reading or re-extracting PDF storage.
        asyncio.run(storage.delete(doc_row.storage_key))

    # Simulate model/dimension upgrade (64 -> 128) causing index_version mismatch
    upgraded_settings = settings.model_copy(
        update={"embedding_dimension": 128, "worker_max_attempts": 1}
    )
    upgraded_embeddings = DevDeterministicEmbeddingProvider(dimension=128)
    upgraded_vectors = DevMemoryVectorStoreProvider()
    assert upgraded_settings.index_version != old_version
    app.state.settings = upgraded_settings

    # Cross-user reindex rejected (404); owner queues reindex (200); duplicate active rejected (409)
    assert client.post(f"/api/v1/documents/{doc_id}/reindex", headers=headers_b).status_code == 404
    re_res = client.post(f"/api/v1/documents/{doc_id}/reindex", headers=headers_a)
    assert re_res.status_code == 200
    assert client.post(f"/api/v1/documents/{doc_id}/reindex", headers=headers_a).status_code == 409

    # First run with a corrupted/partial vector store -> verification MUST block index_version bump!
    class DroppingVectorStore(DevMemoryVectorStoreProvider):
        async def scroll_document_points(
            self, collection_name: str, *, user_id: uuid.UUID, document_id: uuid.UUID
        ) -> list[VectorPointRecord]:
            pts = await super().scroll_document_points(
                collection_name, user_id=user_id, document_id=document_id
            )
            return pts[:1]

    partial_worker = BackgroundJobWorker(
        session_factory=session_factory,
        settings=upgraded_settings,
        storage_factory=lambda: storage,
        vector_factory=lambda: DroppingVectorStore(),
        embedding_factory=lambda: upgraded_embeddings,
    )
    assert asyncio.run(partial_worker.run_once()) is True

    with session_factory() as db:
        doc_after_mismatch = db.get(Document, doc_id)
        assert doc_after_mismatch is not None
        assert doc_after_mismatch.index_version == old_version
        failed_job = db.scalar(
            select(Job).where(Job.document_id == doc_id, Job.type == "reindex")
        )
        assert failed_job is not None
        assert failed_job.status == "failed"
        assert failed_job.last_error == "vector_verification_mismatch"

    # Re-enqueue reindex against healthy Qdrant store (with stale unexpected point pre-seeded)
    stale_id = uuid.uuid4()
    asyncio.run(
        upgraded_vectors.ensure_collection(upgraded_settings.qdrant_collection_name, 128)
    )
    asyncio.run(
        upgraded_vectors.upsert_points(
            upgraded_settings.qdrant_collection_name,
            [
                VectorPointRecord(
                    point_id=stale_id,
                    vector=[0.0] * 128,
                    user_id=user_id,
                    document_id=doc_id,
                    page_number=99,
                    chunk_index=99,
                )
            ],
        )
    )
    assert client.post(f"/api/v1/documents/{doc_id}/reindex", headers=headers_a).status_code == 200
    _run_worker_until_idle(
        session_factory,
        upgraded_settings,
        storage,
        upgraded_vectors,
        upgraded_embeddings,
    )

    with session_factory() as db:
        reindexed_doc = db.get(Document, doc_id)
        assert reindexed_doc is not None
        assert reindexed_doc.status == "ready"
        assert reindexed_doc.index_version == upgraded_settings.index_version
        assert reindexed_doc.chunk_count == 2
        cit_after = db.get(MessageCitation, cit_id)
        assert cit_after is not None and cit_after.source_chunk_id == original_chunk_ids[0]

    points = asyncio.run(
        upgraded_vectors.scroll_document_points(
            upgraded_settings.qdrant_collection_name,
            user_id=user_id,
            document_id=doc_id,
        )
    )
    assert {p.point_id for p in points} == set(original_chunk_ids)
    assert all(p.user_id == user_id and p.document_id == doc_id for p in points)
    assert {p.page_number for p in points} == {1, 2}


def test_delete_during_reindex_cannot_update_index_version_or_leave_vectors(
    m3_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
    ],
) -> None:
    app, client, session_factory, settings, storage, vectors, embeddings = m3_env
    headers = _signup_and_headers(client, "del-reindex@example.edu")
    pdf = _make_pdf_bytes(["Concurrent delete during reindex check."])

    up_res = client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("race_reindex.pdf", pdf, "application/pdf")},
    )
    doc_id = uuid.UUID(up_res.json()["id"])
    _run_worker_until_idle(session_factory, settings, storage, vectors, embeddings)

    upgraded_settings = settings.model_copy(update={"embedding_dimension": 128})
    upgraded_embeddings = DevDeterministicEmbeddingProvider(dimension=128)
    app.state.settings = upgraded_settings
    assert client.post(f"/api/v1/documents/{doc_id}/reindex", headers=headers).status_code == 200

    class DeleteDuringReindexVectorStore(DevMemoryVectorStoreProvider):
        async def upsert_points(
            self, collection_name: str, points: list[VectorPointRecord]
        ) -> None:
            await super().upsert_points(collection_name, points)
            assert client.delete(f"/api/v1/documents/{doc_id}", headers=headers).status_code == 200

    racing_vectors = DeleteDuringReindexVectorStore()
    with session_factory() as db:
        claimed = JobRepository(db).claim_next_job(lease_seconds=120)
        assert claimed is not None and claimed.type == "reindex"
        service = IngestionService(
            db=db,
            settings=upgraded_settings,
            storage=storage,
            vectors=racing_vectors,
            embeddings=upgraded_embeddings,
        )
        asyncio.run(service.process_reindex_job(claimed))

    with session_factory() as db:
        row = db.get(Document, doc_id)
        assert row is not None
        assert row.deleted_at is not None
        assert row.index_version != upgraded_settings.index_version
        uid = row.user_id

    assert (
        asyncio.run(
            racing_vectors.scroll_document_points(
                upgraded_settings.qdrant_collection_name,
                user_id=uid,
                document_id=doc_id,
            )
        )
        == []
    )

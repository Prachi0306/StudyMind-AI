"""Comprehensive M5 tests for grounded quiz generation, validation, scoring, and isolation."""

import asyncio
import uuid
from collections.abc import Generator, Sequence
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.db.base import Base
from app.db.session import get_db
from app.main import create_app
from app.models.document import Document, DocumentChunk
from app.models.quiz import Quiz, QuizAttempt, QuizQuestion, QuizQuestionSource
from app.models.usage import UsageEvent
from app.providers.embeddings.dev import DevDeterministicEmbeddingProvider
from app.providers.errors import ProviderTransientError
from app.providers.llm.base import (
    FlashcardDraft,
    GroundedAnswerDraft,
    GroundedSourceBlock,
    LLMProvider,
    QuizQuestionDraft,
)
from app.providers.llm.dev import DevGroundedLLMProvider
from app.providers.storage.dev import DevLocalStorageProvider
from app.providers.vectors.dev import DevMemoryVectorStoreProvider
from app.workers.runner import BackgroundJobWorker


def _make_pdf_bytes(page_texts: list[str]) -> bytes:
    writer = PdfWriter()
    for text in page_texts:
        page = writer.add_blank_page(width=612, height=792)
        font_dict = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        font_resources = DictionaryObject({NameObject("/F1"): font_dict})
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): font_resources}
        )
        safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 12 Tf 72 720 Td ({safe}) Tj ET".encode("latin-1", "replace"))
        stream_ref = writer._add_object(stream)
        page[NameObject("/Contents")] = stream_ref
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


@pytest.fixture
def m5_env(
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
        DevGroundedLLMProvider,
    ],
    None,
    None,
]:
    db_path = tmp_path / "m5.db"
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
        jwt_secret_key="m5-test-secret-key-at-least-32-characters-long",
        cors_origins=["http://localhost:5173"],
        auth_rate_limit_max_attempts=100,
        quiz_rate_limit_max_attempts=100,
        worker_enabled=False,
        worker_max_attempts=1,
        ai_enabled=True,
        storage_provider="dev_local",
        dev_local_storage_dir=str(storage_dir),
        vector_provider="dev_memory",
        embedding_provider="dev_deterministic",
        embedding_dimension=64,
        llm_provider="dev_grounded",
        daily_quiz_limit=5,
        max_quiz_questions=30,
    )

    storage = DevLocalStorageProvider(storage_dir)
    vectors = DevMemoryVectorStoreProvider()
    embeddings = DevDeterministicEmbeddingProvider(dimension=64)
    llm = DevGroundedLLMProvider()

    app = create_app(settings)
    app.state.storage_provider = storage
    app.state.vector_provider = vectors
    app.state.embedding_provider = embeddings
    app.state.llm_provider = llm

    def _override_db() -> Generator[Session, None, None]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    with TestClient(app) as client:
        yield app, client, session_factory, settings, storage, vectors, embeddings, llm

    engine.dispose()


def _signup_headers(client: TestClient, email: str) -> dict[str, str]:
    res = client.post(
        "/api/v1/auth/signup",
        json={"email": email, "password": "StrongPassword123!"},
    )
    assert res.status_code == 201
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _drain_worker(
    session_factory: sessionmaker[Session],
    settings: Settings,
    storage: DevLocalStorageProvider,
    vectors: DevMemoryVectorStoreProvider,
    embeddings: DevDeterministicEmbeddingProvider,
    llm: LLMProvider | None = None,
) -> None:
    worker = BackgroundJobWorker(
        session_factory=session_factory,
        settings=settings,
        storage_factory=lambda: storage,
        vector_factory=lambda: vectors,
        embedding_factory=lambda: embeddings,
        llm_factory=(lambda: llm) if llm is not None else None,
    )
    while asyncio.run(worker.run_once()):
        pass


def _ingest_pdf(
    client: TestClient,
    headers: dict[str, str],
    sf: sessionmaker[Session],
    settings: Settings,
    storage: DevLocalStorageProvider,
    vectors: DevMemoryVectorStoreProvider,
    embeddings: DevDeterministicEmbeddingProvider,
    *,
    filename: str,
    pages: list[str],
) -> str:
    res = client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": (filename, _make_pdf_bytes(pages), "application/pdf")},
    )
    assert res.status_code == 201
    doc_id = str(res.json()["id"])
    _drain_worker(sf, settings, storage, vectors, embeddings)
    assert client.get(f"/api/v1/documents/{doc_id}", headers=headers).json()["status"] == "ready"
    return doc_id


# ---------------------------------------------------------------------------
# Single/Multi-PDF Quiz Generation, Difficulties, Selection & Quota Checks
# ---------------------------------------------------------------------------


def test_quiz_generation_difficulties_multi_pdf_and_document_validation(
    m5_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
        DevGroundedLLMProvider,
    ],
) -> None:
    _, client, sf, settings, storage, vectors, embeddings, _ = m5_env
    headers_a = _signup_headers(client, "quiz-a@example.edu")
    headers_b = _signup_headers(client, "quiz-b@example.edu")

    doc_a1 = _ingest_pdf(
        client,
        headers_a,
        sf,
        settings,
        storage,
        vectors,
        embeddings,
        filename="biology.pdf",
        pages=[
            "Mitochondria synthesize cellular ATP through oxidative phosphorylation.",
            "Ribosomes translate messenger RNA transcripts into polypeptide chains.",
        ],
    )
    doc_a2 = _ingest_pdf(
        client,
        headers_a,
        sf,
        settings,
        storage,
        vectors,
        embeddings,
        filename="chemistry.pdf",
        pages=[
            "Catalysts lower activation energy without being consumed in the reaction.",
            "Covalent bonds share electron pairs between neighboring nonmetal atoms.",
        ],
    )
    doc_b1 = _ingest_pdf(
        client,
        headers_b,
        sf,
        settings,
        storage,
        vectors,
        embeddings,
        filename="foreign.pdf",
        pages=["Foreign user private study content."],
    )

    # Processing / unready PDF for Alice
    unready = client.post(
        "/api/v1/documents",
        headers=headers_a,
        files={"file": ("unready.pdf", _make_pdf_bytes(["Pending"]), "application/pdf")},
    ).json()

    # Reject invalid selection, foreign doc, unready doc, bad difficulty, over-max count
    assert (
        client.post(
            "/api/v1/quizzes",
            headers=headers_a,
            json={"document_ids": [], "difficulty": "easy", "question_count": 2},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/quizzes",
            headers=headers_a,
            json={"document_ids": [doc_a1, doc_b1], "difficulty": "easy", "question_count": 2},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/quizzes",
            headers=headers_a,
            json={"document_ids": [unready["id"]], "difficulty": "easy", "question_count": 2},
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/v1/quizzes",
            headers=headers_a,
            json={"document_ids": [doc_a1], "difficulty": "extreme", "question_count": 2},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/quizzes",
            headers=headers_a,
            json={"document_ids": [doc_a1], "difficulty": "hard", "question_count": 31},
        ).status_code
        == 422
    )

    # Generate quizzes for all three difficulty levels: single PDF + multi PDF
    for diff, docs, count in [
        ("easy", [doc_a1], 2),
        ("medium", [doc_a1, doc_a2], 4),
        ("hard", [doc_a1, doc_a2], 3),
    ]:
        created = client.post(
            "/api/v1/quizzes",
            headers=headers_a,
            json={
                "document_ids": docs,
                "difficulty": diff,
                "question_count": count,
                "client_request_id": f"quiz-{diff}",
            },
        )
        assert created.status_code == 201
        assert created.json()["status"] == "generating"

    _drain_worker(sf, settings, storage, vectors, embeddings)

    listed = client.get("/api/v1/quizzes", headers=headers_a).json()
    assert listed["total"] == 3
    for item in listed["items"]:
        assert item["status"] == "ready"

    # Inspect the medium multi-PDF quiz: verify NO answer keys or explanations leak pre-submit
    medium_summary = next(i for i in listed["items"] if i["difficulty"] == "medium")
    medium_detail = client.get(f"/api/v1/quizzes/{medium_summary['id']}", headers=headers_a)
    assert medium_detail.status_code == 200
    body = medium_detail.json()
    assert len(body["questions"]) == 4
    assert len(body["documents"]) == 2
    for q in body["questions"]:
        assert len(q["options"]) == 4
        assert "correct_index" not in q
        assert "explanation" not in q
        assert "sources" not in q

    # Check server DB persisted valid QuizQuestionSource links across BOTH selected PDFs
    with sf() as db:
        q_ids = [uuid.UUID(q["id"]) for q in body["questions"]]
        src_doc_ids = {
            str(s.document_id)
            for s in db.scalars(
                select(QuizQuestionSource).where(QuizQuestionSource.question_id.in_(q_ids))
            ).all()
        }
        assert doc_a1 in src_doc_ids
        assert doc_a2 in src_doc_ids


# ---------------------------------------------------------------------------
# Strict Model Output Validation, Rollback & Quota Release on Failures
# ---------------------------------------------------------------------------


def test_malformed_llm_bad_options_fabricated_citation_duplicates_and_failures(
    m5_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
        DevGroundedLLMProvider,
    ],
) -> None:
    app, client, sf, settings, storage, vectors, embeddings, _ = m5_env
    headers = _signup_headers(client, "valid-quiz@example.edu")

    doc_id = _ingest_pdf(
        client,
        headers,
        sf,
        settings,
        storage,
        vectors,
        embeddings,
        filename="physics.pdf",
        pages=[
            "Inertia is the resistance of any physical object to a change in velocity.",
            "Conservation of momentum holds in every closed physical system.",
        ],
    )

    class CustomQuizLLM:
        def __init__(self, drafts: list[QuizQuestionDraft] | Exception) -> None:
            self._drafts = drafts

        async def generate_grounded_answer(
            self, *, question: str, sources: list[GroundedSourceBlock], max_output_tokens: int
        ) -> GroundedAnswerDraft:
            del question, sources, max_output_tokens
            return GroundedAnswerDraft(answer="n/a", refused=True, cited_labels=[])

        async def generate_quiz_questions(
            self,
            *,
            difficulty: str,
            count: int,
            sources: list[GroundedSourceBlock],
            max_output_tokens: int,
            exclude_prompts: Sequence[str] | None = None,
        ) -> list[QuizQuestionDraft]:
            del difficulty, count, sources, max_output_tokens, exclude_prompts
            if isinstance(self._drafts, Exception):
                raise self._drafts
            return self._drafts

        async def generate_flashcards(
            self,
            *,
            count: int,
            sources: list[GroundedSourceBlock],
            max_output_tokens: int,
        ) -> list[FlashcardDraft]:
            del count, sources, max_output_tokens
            return []

    bad_cases: list[tuple[str, list[QuizQuestionDraft] | Exception, str]] = [
        (
            "bad-options-duplicate",
            [
                QuizQuestionDraft(
                    prompt="What is inertia in physics?",
                    options=["Same", "Same", "Mass", "Force"],
                    correct_index=0,
                    explanation="Direct definition from passage S1.",
                    source_labels=["S1"],
                )
            ],
            "invalid_model_output",
        ),
        (
            "bad-option-count",
            [
                QuizQuestionDraft(
                    prompt="What is inertia in physics?",
                    options=["Only A", "Only B", "Only C"],
                    correct_index=0,
                    explanation="Direct definition from passage S1.",
                    source_labels=["S1"],
                )
            ],
            "invalid_model_output",
        ),
        (
            "bad-correct-index",
            [
                QuizQuestionDraft(
                    prompt="What is inertia in physics?",
                    options=["A", "B", "C", "D"],
                    correct_index=9,
                    explanation="Direct definition from passage S1.",
                    source_labels=["S1"],
                )
            ],
            "invalid_model_output",
        ),
        (
            "fabricated-source-label",
            [
                QuizQuestionDraft(
                    prompt="What is inertia in physics?",
                    options=["A", "B", "C", "D"],
                    correct_index=0,
                    explanation="Direct definition from passage S1.",
                    source_labels=["S999"],
                )
            ],
            "invalid_model_output",
        ),
        (
            "duplicate-questions-insufficient",
            [
                QuizQuestionDraft(
                    prompt="What is inertia?",
                    options=["Opt 1", "Opt 2", "Opt 3", "Opt 4"],
                    correct_index=0,
                    explanation="Supported by S1.",
                    source_labels=["S1"],
                ),
                QuizQuestionDraft(
                    prompt="what  is  inertia?",
                    options=["Opt A", "Opt B", "Opt C", "Opt D"],
                    correct_index=1,
                    explanation="Supported by S1.",
                    source_labels=["S1"],
                ),
            ],
            "insufficient_evidence",
        ),
        (
            "empty-drafts-insufficient",
            [],
            "insufficient_evidence",
        ),
        (
            "provider-timeout",
            ProviderTransientError("LLM timed out"),
            "quiz_generation_timeout",
        ),
    ]

    app.state.settings = settings.model_copy(update={"daily_quiz_limit": 2})

    for label, llm_result, expected_code in bad_cases:
        res = client.post(
            "/api/v1/quizzes",
            headers=headers,
            json={"document_ids": [doc_id], "difficulty": "medium", "question_count": 2},
        )
        assert res.status_code == 201, f"Failed creating quiz for case {label}"
        quiz_id = res.json()["id"]

        _drain_worker(
            sf,
            app.state.settings,
            storage,
            vectors,
            embeddings,
            llm=CustomQuizLLM(llm_result),
        )

        failed = client.get(f"/api/v1/quizzes/{quiz_id}", headers=headers).json()
        assert failed["status"] == "failed"
        assert failed["failure_code"] == expected_code
        assert failed["questions"] == []
        # Starting an attempt on a failed quiz must be rejected (409)
        assert (
            client.post(f"/api/v1/quizzes/{quiz_id}/attempts/start", headers=headers).status_code
            == 409
        )

    # All 7 failed quizzes released their quota -> user can STILL create a valid quiz!
    with sf() as db:
        remaining_quiz_usage = list(
            db.scalars(select(UsageEvent).where(UsageEvent.kind == "quiz")).all()
        )
        assert remaining_quiz_usage == []
        assert list(db.scalars(select(QuizQuestion)).all()) == []


def test_concurrent_quiz_quota_enforcement_and_idempotency(
    m5_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
        DevGroundedLLMProvider,
    ],
) -> None:
    app, client, sf, settings, storage, vectors, embeddings, _ = m5_env
    headers = _signup_headers(client, "quota-quiz@example.edu")
    doc_id = _ingest_pdf(
        client,
        headers,
        sf,
        settings,
        storage,
        vectors,
        embeddings,
        filename="notes.pdf",
        pages=["Atoms combine in fixed ratios to form stable molecules and compounds."],
    )

    app.state.settings = settings.model_copy(update={"daily_quiz_limit": 2})

    def create_q(idx: int) -> tuple[int, int]:
        res = client.post(
            "/api/v1/quizzes",
            headers=headers,
            json={
                "document_ids": [doc_id],
                "difficulty": "easy",
                "question_count": 1,
                "client_request_id": f"concurrent-q-{idx}",
            },
        )
        return idx, int(res.status_code)

    with ThreadPoolExecutor(max_workers=4) as pool:
        outcomes = list(pool.map(create_q, range(4)))
    statuses = sorted(code for _, code in outcomes)
    assert statuses == [201, 201, 429, 429]

    winner_idx = next(idx for idx, code in outcomes if code == 201)

    # Same client_request_id returns existing quiz idempotently even at quota limit
    dup = client.post(
        "/api/v1/quizzes",
        headers=headers,
        json={
            "document_ids": [doc_id],
            "difficulty": "easy",
            "question_count": 1,
            "client_request_id": f"concurrent-q-{winner_idx}",
        },
    )
    assert dup.status_code == 201


# ---------------------------------------------------------------------------
# Attempt Lifecycle, Server Scoring, Attack Prevention & Deletion Semantics
# ---------------------------------------------------------------------------


def test_attempt_scoring_attacks_ownership_and_doc_deletion_preservation(
    m5_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
        DevGroundedLLMProvider,
    ],
) -> None:
    _, client, sf, settings, storage, vectors, embeddings, _ = m5_env
    headers_a = _signup_headers(client, "attempt-a@example.edu")
    headers_b = _signup_headers(client, "attempt-b@example.edu")

    doc_1 = _ingest_pdf(
        client,
        headers_a,
        sf,
        settings,
        storage,
        vectors,
        embeddings,
        filename="algo.pdf",
        pages=[
            "Binary search splits a sorted array into halves in logarithmic time.",
            "Merge sort divides arrays recursively and merges sorted sublists cleanly.",
            "Hash tables provide average constant time lookup via bucket hashing.",
        ],
    )
    doc_b = _ingest_pdf(
        client,
        headers_b,
        sf,
        settings,
        storage,
        vectors,
        embeddings,
        filename="bob.pdf",
        pages=["Bob private content about distributed consensus protocols."],
    )

    quiz_a_id = client.post(
        "/api/v1/quizzes",
        headers=headers_a,
        json={"document_ids": [doc_1], "difficulty": "hard", "question_count": 3},
    ).json()["id"]
    quiz_b_id = client.post(
        "/api/v1/quizzes",
        headers=headers_b,
        json={"document_ids": [doc_b], "difficulty": "easy", "question_count": 1},
    ).json()["id"]

    _drain_worker(sf, settings, storage, vectors, embeddings)

    # Cross-user isolation on every quiz endpoint (404)
    assert client.get(f"/api/v1/quizzes/{quiz_a_id}", headers=headers_b).status_code == 404
    assert (
        client.post(f"/api/v1/quizzes/{quiz_a_id}/attempts/start", headers=headers_b).status_code
        == 404
    )
    assert client.get(f"/api/v1/quizzes/{quiz_a_id}/attempts", headers=headers_b).status_code == 404
    assert client.delete(f"/api/v1/quizzes/{quiz_a_id}", headers=headers_b).status_code == 404

    # Start attempt -> verify no answer keys leaked
    start_res = client.post(f"/api/v1/quizzes/{quiz_a_id}/attempts/start", headers=headers_a)
    assert start_res.status_code == 201
    attempt_data = start_res.json()
    attempt_id = attempt_data["id"]
    assert attempt_data["status"] == "in_progress"
    assert attempt_data["results"] is None
    questions = attempt_data["questions"]
    assert len(questions) == 3

    # Bob cannot fetch or submit Alice's attempt
    assert client.get(f"/api/v1/quiz-attempts/{attempt_id}", headers=headers_b).status_code == 404
    assert (
        client.post(
            f"/api/v1/quiz-attempts/{attempt_id}/submit",
            headers=headers_b,
            json={"answers": []},
        ).status_code
        == 404
    )

    # Reject invalid option index (4), duplicate question_id, and foreign question_id
    q1_id, q2_id = questions[0]["id"], questions[1]["id"]
    bob_quiz = client.get(f"/api/v1/quizzes/{quiz_b_id}", headers=headers_b).json()
    bob_q_id = bob_quiz["questions"][0]["id"]

    assert (
        client.post(
            f"/api/v1/quiz-attempts/{attempt_id}/submit",
            headers=headers_a,
            json={"answers": [{"question_id": q1_id, "selected_index": 4}]},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/quiz-attempts/{attempt_id}/submit",
            headers=headers_a,
            json={
                "answers": [
                    {"question_id": q1_id, "selected_index": 0},
                    {"question_id": q1_id, "selected_index": 1},
                ]
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/quiz-attempts/{attempt_id}/submit",
            headers=headers_a,
            json={"answers": [{"question_id": bob_q_id, "selected_index": 0}]},
        ).status_code
        == 422
    )

    # Look up true keys in DB to verify deterministic scoring: 1 correct, 1 incorrect, 1 unanswered
    with sf() as db:
        q1_row = db.get(QuizQuestion, uuid.UUID(q1_id))
        q2_row = db.get(QuizQuestion, uuid.UUID(q2_id))
        assert q1_row is not None and q2_row is not None
        q1_correct = q1_row.correct_index
        q2_wrong = (q2_row.correct_index + 1) % 4

    submit_res = client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=headers_a,
        json={
            "answers": [
                {"question_id": q1_id, "selected_index": q1_correct},
                {"question_id": q2_id, "selected_index": q2_wrong},
            ],
            "client_request_id": "sub-1",
        },
    )
    assert submit_res.status_code == 200
    scored = submit_res.json()
    assert scored["status"] == "submitted"
    assert scored["score"] == 1
    assert scored["total"] == 3
    assert scored["correct_count"] == 1
    assert scored["incorrect_count"] == 1
    assert scored["unanswered_count"] == 1
    assert scored["score_percentage"] == 33.3
    assert len(scored["results"]) == 3
    assert scored["results"][0]["explanation"]
    assert scored["results"][0]["sources"][0]["document_id"] == doc_1

    # Idempotent retry with same client_request_id succeeds; mismatched payload rejects 409
    dup_sub = client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=headers_a,
        json={"answers": [], "client_request_id": "sub-1"},
    )
    assert dup_sub.status_code == 200
    assert dup_sub.json()["deduplicated"] is True

    resubmit_attack = client.post(
        f"/api/v1/quiz-attempts/{attempt_id}/submit",
        headers=headers_a,
        json={"answers": [], "client_request_id": "sub-2"},
    )
    assert resubmit_attack.status_code == 409

    # Quiz summary tracks attempt count, latest & best score
    history = client.get("/api/v1/quizzes", headers=headers_a).json()["items"][0]
    assert history["attempt_count"] == 1
    assert history["latest_score_percentage"] == 33.3
    assert history["best_score_percentage"] == 33.3

    # Deleting source PDF keeps quiz/attempt reviewable with redacted unavailable sources
    assert client.delete(f"/api/v1/documents/{doc_1}", headers=headers_a).status_code == 200
    after_doc_del = client.get(f"/api/v1/quiz-attempts/{attempt_id}", headers=headers_a)
    assert after_doc_del.status_code == 200
    first_source = after_doc_del.json()["results"][0]["sources"][0]
    assert first_source["source_unavailable"] is True
    assert first_source["snippet"] is None
    assert first_source["document_id"] is None
    assert first_source["document_title"] == "Deleted document"

    # Deleting quiz removes quiz & attempt but keeps user's remaining PDFs untouched
    doc_2 = _ingest_pdf(
        client,
        headers_a,
        sf,
        settings,
        storage,
        vectors,
        embeddings,
        filename="keep_me.pdf",
        pages=["Second PDF remains untouched after quiz deletion."],
    )
    assert client.delete(f"/api/v1/quizzes/{quiz_a_id}", headers=headers_a).status_code == 200
    assert client.get(f"/api/v1/quizzes/{quiz_a_id}", headers=headers_a).status_code == 404
    assert client.get(f"/api/v1/quiz-attempts/{attempt_id}", headers=headers_a).status_code == 404
    assert client.get(f"/api/v1/documents/{doc_2}", headers=headers_a).status_code == 200

    # Verify DB cascade cleanup
    with sf() as db:
        assert db.get(Quiz, uuid.UUID(quiz_a_id)) is None
        assert db.get(QuizAttempt, uuid.UUID(attempt_id)) is None
        doc2_row = db.get(Document, uuid.UUID(doc_2))
        assert doc2_row is not None and doc2_row.deleted_at is None
        doc2_chunks = list(
            db.scalars(
                select(DocumentChunk).where(DocumentChunk.document_id == uuid.UUID(doc_2))
            ).all()
        )
        assert len(doc2_chunks) == 1


def test_quiz_generation_multi_batch_shared_keywords_and_bullet_table_pdfs(
    m5_env: tuple[
        FastAPI,
        TestClient,
        sessionmaker[Session],
        Settings,
        DevLocalStorageProvider,
        DevMemoryVectorStoreProvider,
        DevDeterministicEmbeddingProvider,
        DevGroundedLLMProvider,
    ],
) -> None:
    app, client, sf, settings, storage, vectors, embeddings, _ = m5_env
    headers = _signup_headers(client, "quiz-phase1-fixes@example.edu")

    # 1. Shared-keyword sentences + bullet/pipe-table-only PDF (zero trailing periods)
    table_pdf = _ingest_pdf(
        client,
        headers,
        sf,
        settings,
        storage,
        vectors,
        embeddings,
        filename="syllabus_bullets_table.pdf",
        pages=[
            (
                "• Algorithms sort records using divide and conquer partitioning\n"
                "• Algorithms balance AVL trees via single and double rotations\n"
                "• Algorithms find shortest paths with nonnegative edge weights\n"
                "• Algorithms hash keys into buckets for amortized constant lookup"
            ),
            (
                "Course Code | Credits | Core Topic\n"
                "CS301 | 4 Credits | Operating systems scheduling queues\n"
                "CS302 | 3 Credits | Relational database ACID transactions\n"
                "CS303 | 4 Credits | Computer networks congestion control"
            ),
        ],
    )

    # Multi-batch generation (15 questions with quiz_batch_size=10) across shared-keyword
    # and bullet/table facts must produce 15 distinct questions without duplicate collapse
    res = client.post(
        "/api/v1/quizzes",
        headers=headers,
        json={
            "title": "Table & Multi-Batch Quiz",
            "document_ids": [table_pdf],
            "difficulty": "medium",
            "question_count": 15,
            "client_request_id": "quiz-multi-batch-15",
        },
    )
    assert res.status_code == 201
    quiz_id = res.json()["id"]
    _drain_worker(sf, app.state.settings, storage, vectors, embeddings)

    detail = client.get(f"/api/v1/quizzes/{quiz_id}", headers=headers).json()
    assert detail["status"] == "ready"
    assert len(detail["questions"]) == 15
    prompts = [q["prompt"] for q in detail["questions"]]
    assert len({p.lower() for p in prompts}) == 15

    # 2. Verify batch runner passes exclude_prompts and does NOT finish early when
    # round 1 includes duplicate drafts that get filtered out
    class DupFirstRoundLLM:
        def __init__(self) -> None:
            self.seen_excludes: list[list[str]] = []
            self.calls = 0

        async def generate_grounded_answer(
            self, *, question: str, sources: list[GroundedSourceBlock], max_output_tokens: int
        ) -> GroundedAnswerDraft:
            del question, sources, max_output_tokens
            return GroundedAnswerDraft(answer="n/a", refused=True, cited_labels=[])

        async def generate_quiz_questions(
            self,
            *,
            difficulty: str,
            count: int,
            sources: list[GroundedSourceBlock],
            max_output_tokens: int,
            exclude_prompts: Sequence[str] | None = None,
        ) -> list[QuizQuestionDraft]:
            del difficulty, count, sources, max_output_tokens
            self.calls += 1
            self.seen_excludes.append(list(exclude_prompts or ()))
            if self.calls == 1:
                return [
                    QuizQuestionDraft(
                        prompt="What does divide and conquer partitioning sort?",
                        options=["Records", "Sockets", "Interrupts", "Blocks"],
                        correct_index=0,
                        explanation="Supported by S1.",
                        source_labels=["S1"],
                    ),
                    QuizQuestionDraft(
                        prompt="what  does divide and conquer partitioning sort?",
                        options=["Records", "Threads", "Packets", "Frames"],
                        correct_index=0,
                        explanation="Duplicate prompt in round 1.",
                        source_labels=["S1"],
                    ),
                ]
            return [
                QuizQuestionDraft(
                    prompt="How do AVL trees stay balanced across updates?",
                    options=[
                        "Single and double rotations",
                        "Packet fragmentation",
                        "Busy-wait polling",
                        "Deadlock detection",
                    ],
                    correct_index=0,
                    explanation="Supported by S1.",
                    source_labels=["S1"],
                )
            ]

        async def generate_flashcards(
            self,
            *,
            count: int,
            sources: list[GroundedSourceBlock],
            max_output_tokens: int,
        ) -> list[FlashcardDraft]:
            del count, sources, max_output_tokens
            return []

    dup_llm = DupFirstRoundLLM()
    res_dup = client.post(
        "/api/v1/quizzes",
        headers=headers,
        json={
            "document_ids": [table_pdf],
            "difficulty": "easy",
            "question_count": 2,
            "client_request_id": "quiz-batch-exclude-test",
        },
    )
    assert res_dup.status_code == 201
    dup_quiz_id = res_dup.json()["id"]

    app.state.settings = settings.model_copy(update={"quiz_batch_size": 2})
    _drain_worker(sf, app.state.settings, storage, vectors, embeddings, llm=dup_llm)

    dup_detail = client.get(f"/api/v1/quizzes/{dup_quiz_id}", headers=headers).json()
    assert dup_detail["status"] == "ready"
    assert len(dup_detail["questions"]) == 2
    assert dup_llm.calls == 2
    assert dup_llm.seen_excludes[1] == ["What does divide and conquer partitioning sort?"]

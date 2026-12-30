"""Comprehensive M6 tests for flashcard decks, AI generation, SM-2 scheduling, and security."""

import asyncio
import uuid
from collections.abc import Generator, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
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
from app.models.flashcard import Flashcard, FlashcardDeck, FlashcardReview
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
from app.services.flashcards import compute_next_sm2_schedule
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
def m6_env(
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
    db_path = tmp_path / "m6.db"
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
        jwt_secret_key="m6-test-secret-key-at-least-32-characters-long",
        cors_origins=["http://localhost:5173"],
        auth_rate_limit_max_attempts=100,
        flashcard_rate_limit_max_attempts=100,
        worker_enabled=False,
        worker_max_attempts=1,
        ai_enabled=True,
        storage_provider="dev_local",
        dev_local_storage_dir=str(storage_dir),
        vector_provider="dev_memory",
        embedding_provider="dev_deterministic",
        embedding_dimension=64,
        llm_provider="dev_grounded",
        daily_flashcard_gen_limit=5,
        max_flashcards_per_generation=30,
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
# Manual Deck & Flashcard CRUD + Cross-Deck Move + Ownership Isolation
# ---------------------------------------------------------------------------


def test_manual_deck_and_card_crud_move_and_ownership_isolation(
    m6_env: tuple[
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
    _, client, _, _, _, _, _, _ = m6_env
    headers_a = _signup_headers(client, "fc-owner-a@example.edu")
    headers_b = _signup_headers(client, "fc-other-b@example.edu")

    # Create empty manual decks
    deck1_res = client.post(
        "/api/v1/flashcards/decks",
        headers=headers_a,
        json={"title": "Organic Chemistry", "card_count": 0},
    )
    assert deck1_res.status_code == 201
    deck1 = deck1_res.json()
    assert deck1["title"] == "Organic Chemistry"
    assert deck1["generation_status"] == "idle"
    assert deck1["card_count"] == 0

    deck2_res = client.post(
        "/api/v1/flashcards/decks",
        headers=headers_a,
        json={"title": "Biochemistry", "card_count": 0},
    )
    assert deck2_res.status_code == 201
    deck2_id = deck2_res.json()["id"]

    # User B also creates a deck
    b_deck_res = client.post(
        "/api/v1/flashcards/decks",
        headers=headers_b,
        json={"title": "User B Deck", "card_count": 0},
    )
    assert b_deck_res.status_code == 201
    b_deck_id = b_deck_res.json()["id"]

    # List & search decks scoped to User A
    list_a = client.get("/api/v1/flashcards/decks?q=organic", headers=headers_a)
    assert list_a.status_code == 200
    assert list_a.json()["total"] == 1
    assert list_a.json()["items"][0]["id"] == deck1["id"]

    # Rename deck
    renamed = client.patch(
        f"/api/v1/flashcards/decks/{deck1['id']}",
        headers=headers_a,
        json={"title": "Organic Chemistry I"},
    )
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "Organic Chemistry I"

    # Add manual card without PDF citation
    card_res = client.post(
        f"/api/v1/flashcards/decks/{deck1['id']}/cards",
        headers=headers_a,
        json={
            "front_text": "What hybridization does methane carbon exhibit?",
            "back_text": "sp3 tetrahedral hybridization with 109.5 degree angles.",
        },
    )
    assert card_res.status_code == 201
    card = card_res.json()
    assert card["source_type"] == "manual"
    assert card["document_id"] is None
    assert card["page_number"] is None
    assert card["ease_factor"] == 2.5
    assert card["repetitions"] == 0

    # Review the card once so it has non-default SM-2 progress
    review_res = client.post(
        f"/api/v1/flashcards/cards/{card['id']}/review",
        headers=headers_a,
        json={"rating": "good", "client_request_id": "rev-before-edit"},
    )
    assert review_res.status_code == 200
    reviewed_card = review_res.json()["card"]
    assert reviewed_card["repetitions"] == 1
    assert reviewed_card["interval_days"] == 1

    # Edit front/back text AND move card to deck2 -> SM-2 review progress MUST be preserved!
    edited_res = client.patch(
        f"/api/v1/flashcards/cards/{card['id']}",
        headers=headers_a,
        json={
            "front_text": "What is the bond geometry of methane (CH4)?",
            "deck_id": deck2_id,
        },
    )
    assert edited_res.status_code == 200
    edited = edited_res.json()
    assert edited["deck_id"] == deck2_id
    assert edited["front_text"] == "What is the bond geometry of methane (CH4)?"
    assert edited["repetitions"] == 1
    assert edited["interval_days"] == 1
    assert edited["ease_factor"] == reviewed_card["ease_factor"]
    assert edited["due_at"] == reviewed_card["due_at"]

    # Ownership isolation: User B cannot read/modify/delete A's deck or card,
    # and User A cannot move a card into User B's deck.
    assert client.get(f"/api/v1/flashcards/decks/{deck2_id}", headers=headers_b).status_code == 404
    assert (
        client.patch(
            f"/api/v1/flashcards/decks/{deck2_id}",
            headers=headers_b,
            json={"title": "Hijacked"},
        ).status_code
        == 404
    )
    assert (
        client.delete(f"/api/v1/flashcards/decks/{deck2_id}", headers=headers_b).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/v1/flashcards/cards/{card['id']}/review",
            headers=headers_b,
            json={"rating": "easy"},
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"/api/v1/flashcards/cards/{card['id']}",
            headers=headers_a,
            json={"deck_id": b_deck_id},
        ).status_code
        == 404
    )

    # Delete individual card, then delete deck
    del_card = client.delete(f"/api/v1/flashcards/cards/{card['id']}", headers=headers_a)
    assert del_card.status_code == 200
    after_del = client.get(f"/api/v1/flashcards/decks/{deck2_id}", headers=headers_a).json()
    assert after_del["cards"] == []

    del_deck = client.delete(f"/api/v1/flashcards/decks/{deck2_id}", headers=headers_a)
    assert del_deck.status_code == 200
    assert client.get(f"/api/v1/flashcards/decks/{deck2_id}", headers=headers_a).status_code == 404


# ---------------------------------------------------------------------------
# AI Flashcard Generation (Single/Multi PDF) + Document Validation + Deletion
# ---------------------------------------------------------------------------


def test_ai_flashcard_generation_single_and_multi_pdf_and_doc_deletion(
    m6_env: tuple[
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
    _, client, sf, settings, storage, vectors, embeddings, _ = m6_env
    headers_a = _signup_headers(client, "ai-fc-a@example.edu")
    headers_b = _signup_headers(client, "ai-fc-b@example.edu")

    doc1_id = _ingest_pdf(
        client,
        headers_a,
        sf,
        settings,
        storage,
        vectors,
        embeddings,
        filename="cell_biology.pdf",
        pages=[
            "Mitochondria synthesize ATP via oxidative phosphorylation in eukaryotic cells.",
            "Ribosomes translate messenger RNA into polypeptide chains.",
        ],
    )
    doc2_id = _ingest_pdf(
        client,
        headers_a,
        sf,
        settings,
        storage,
        vectors,
        embeddings,
        filename="genetics.pdf",
        pages=[
            "DNA polymerase synthesizes DNA in the 5-prime to 3-prime direction.",
        ],
    )

    # Processing doc cannot be used for generation
    proc_res = client.post(
        "/api/v1/documents",
        headers=headers_a,
        files={"file": ("pending.pdf", _make_pdf_bytes(["Unprocessed page"]), "application/pdf")},
    )
    assert proc_res.status_code == 201
    proc_doc_id = proc_res.json()["id"]
    assert (
        client.post(
            "/api/v1/flashcards/decks",
            headers=headers_a,
            json={"document_ids": [proc_doc_id], "card_count": 3},
        ).status_code
        == 409
    )

    # Cross-user document rejected
    assert (
        client.post(
            "/api/v1/flashcards/decks",
            headers=headers_b,
            json={"document_ids": [doc1_id], "card_count": 3},
        ).status_code
        == 404
    )

    # Generate multi-PDF flashcards
    gen_res = client.post(
        "/api/v1/flashcards/decks",
        headers=headers_a,
        json={
            "title": "Bio & Genetics Study Deck",
            "document_ids": [doc1_id, doc2_id],
            "card_count": 4,
            "client_request_id": "gen-multi-1",
        },
    )
    assert gen_res.status_code == 201
    queued = gen_res.json()
    assert queued["generation_status"] == "generating"
    assert queued["card_count"] == 0

    _drain_worker(sf, settings, storage, vectors, embeddings)

    ready = client.get(f"/api/v1/flashcards/decks/{queued['id']}", headers=headers_a).json()
    assert ready["generation_status"] == "ready"
    assert ready["card_count"] == 4
    assert len(ready["cards"]) == 4
    assert {d["id"] for d in ready["documents"]} == {doc1_id, doc2_id}

    for card in ready["cards"]:
        assert card["source_type"] == "ai"
        assert card["document_id"] in {doc1_id, doc2_id}
        assert card["page_number"] is not None and card["page_number"] >= 1
        assert card["source_unavailable"] is False
        assert card["snippet"]

    # Generate more cards into existing deck using a third Ready PDF (doc3_id)
    doc3_id = _ingest_pdf(
        client,
        headers_a,
        sf,
        settings,
        storage,
        vectors,
        embeddings,
        filename="physiology.pdf",
        pages=[
            "Hemoglobin binds oxygen cooperatively inside mammalian erythrocytes.",
            "Alveolar capillaries facilitate rapid gas exchange across thin membranes.",
        ],
    )
    more_res = client.post(
        f"/api/v1/flashcards/decks/{queued['id']}/generate",
        headers=headers_a,
        json={"document_ids": [doc3_id], "card_count": 2},
    )
    assert more_res.status_code == 200
    assert more_res.json()["generation_status"] == "generating"
    _drain_worker(sf, settings, storage, vectors, embeddings)

    updated = client.get(f"/api/v1/flashcards/decks/{queued['id']}", headers=headers_a).json()
    assert updated["generation_status"] == "ready"
    assert updated["card_count"] == 6

    # Deleting source PDF doc1 redacts source fields on its cards without losing study capability
    assert client.delete(f"/api/v1/documents/{doc1_id}", headers=headers_a).status_code == 200

    after_doc_del = client.get(f"/api/v1/flashcards/decks/{queued['id']}", headers=headers_a).json()
    doc1_cards = [c for c in after_doc_del["cards"] if c["source_unavailable"] is True]
    doc2_cards = [c for c in after_doc_del["cards"] if c["document_id"] == doc2_id]
    assert len(doc1_cards) >= 1
    assert len(doc2_cards) >= 1
    for c in doc1_cards:
        assert c["document_id"] is None
        assert c["document_title"] == "Deleted document"
        assert c["source_unavailable"] is True
        assert c["snippet"] is None
    for c in doc2_cards:
        assert c["source_unavailable"] is False
        assert c["snippet"] is not None

    # Deleting the deck does NOT delete remaining source document doc2
    assert (
        client.delete(f"/api/v1/flashcards/decks/{queued['id']}", headers=headers_a).status_code
        == 200
    )
    assert client.get(f"/api/v1/documents/{doc2_id}", headers=headers_a).status_code == 200


# ---------------------------------------------------------------------------
# Strict Model Output Validation, Citation Security & Quota Release on Failure
# ---------------------------------------------------------------------------


def test_ai_generation_rejects_fabricated_citations_duplicates_and_failures(
    m6_env: tuple[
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
    app, client, sf, settings, storage, vectors, embeddings, _ = m6_env
    headers = _signup_headers(client, "fc-validation@example.edu")

    doc_id = _ingest_pdf(
        client,
        headers,
        sf,
        settings,
        storage,
        vectors,
        embeddings,
        filename="thermodynamics.pdf",
        pages=[
            "The first law of thermodynamics states that energy is conserved.",
            "Entropy in an isolated system tends to increase over time.",
        ],
    )

    class CustomFlashcardLLM:
        def __init__(self, result: list[FlashcardDraft] | Exception) -> None:
            self._result = result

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
            return []

        async def generate_flashcards(
            self,
            *,
            count: int,
            sources: list[GroundedSourceBlock],
            max_output_tokens: int,
        ) -> list[FlashcardDraft]:
            del count, sources, max_output_tokens
            if isinstance(self._result, Exception):
                raise self._result
            return self._result

    bad_cases: list[tuple[str, list[FlashcardDraft] | Exception, str]] = [
        (
            "fabricated-citation-label",
            [
                FlashcardDraft(
                    front="What is the first law of thermodynamics?",
                    back="Energy cannot be created or destroyed.",
                    source_labels=["S999"],
                )
            ],
            "invalid_model_output",
        ),
        (
            "missing-citation-label",
            [
                FlashcardDraft(
                    front="What is entropy?",
                    back="Measure of disorder.",
                    source_labels=[],
                )
            ],
            "invalid_model_output",
        ),
        (
            "blank-front-or-back",
            [
                FlashcardDraft(
                    front="   ",
                    back="Energy is conserved.",
                    source_labels=["S1"],
                )
            ],
            "invalid_model_output",
        ),
        (
            "duplicate-cards-leaving-insufficient",
            [
                FlashcardDraft(
                    front="What does the first law state?",
                    back="Energy is conserved.",
                    source_labels=["S1"],
                ),
                FlashcardDraft(
                    front="what   does the first law state?",
                    back="Energy is conserved.",
                    source_labels=["S1"],
                ),
            ],
            "insufficient_evidence",
        ),
        (
            "empty-drafts",
            [],
            "insufficient_evidence",
        ),
        (
            "provider-timeout",
            ProviderTransientError("Upstream request timed out"),
            "flashcard_generation_timeout",
        ),
    ]

    app.state.settings = settings.model_copy(update={"daily_flashcard_gen_limit": 2})

    for label, llm_result, expected_code in bad_cases:
        create_res = client.post(
            "/api/v1/flashcards/decks",
            headers=headers,
            json={"title": f"Bad {label}", "document_ids": [doc_id], "card_count": 2},
        )
        assert create_res.status_code == 201
        deck_id = create_res.json()["id"]

        _drain_worker(
            sf,
            app.state.settings,
            storage,
            vectors,
            embeddings,
            llm=CustomFlashcardLLM(llm_result),
        )

        failed = client.get(f"/api/v1/flashcards/decks/{deck_id}", headers=headers).json()
        assert failed["generation_status"] == "failed"
        assert failed["generation_failure_code"] == expected_code
        assert failed["cards"] == []

    # All failed generations released quota cleanly!
    with sf() as db:
        remaining = list(
            db.scalars(select(UsageEvent).where(UsageEvent.kind == "flashcard_gen")).all()
        )
        assert remaining == []
        assert list(db.scalars(select(Flashcard)).all()) == []


# ---------------------------------------------------------------------------
# Spaced Repetition SM-2 Math, Idempotency, Concurrency & Progress Dashboard
# ---------------------------------------------------------------------------


def test_sm2_scheduling_math_for_all_ratings() -> None:
    t0 = datetime(2026, 6, 1, 10, 0, tzinfo=UTC)

    # First pass with "good" -> 1 day, rep 1
    r1 = compute_next_sm2_schedule(
        rating="good",
        current_ease_factor=2.5,
        current_interval_days=0,
        current_repetitions=0,
        current_lapses=0,
        reviewed_at=t0,
    )
    assert r1.next_interval_days == 1
    assert r1.next_repetitions == 1
    assert r1.next_lapses == 0
    assert r1.next_ease_factor == 2.5
    assert r1.next_due_at == t0 + timedelta(days=1)

    # Second pass with "good" -> 6 days, rep 2
    r2 = compute_next_sm2_schedule(
        rating="good",
        current_ease_factor=r1.next_ease_factor,
        current_interval_days=r1.next_interval_days,
        current_repetitions=r1.next_repetitions,
        current_lapses=r1.next_lapses,
        reviewed_at=t0,
    )
    assert r2.next_interval_days == 6
    assert r2.next_repetitions == 2

    # Third pass with "easy" -> EF rises by 0.15, interval grows with 1.3x boost
    r3 = compute_next_sm2_schedule(
        rating="easy",
        current_ease_factor=r2.next_ease_factor,
        current_interval_days=r2.next_interval_days,
        current_repetitions=r2.next_repetitions,
        current_lapses=r2.next_lapses,
        reviewed_at=t0,
    )
    assert r3.next_ease_factor == 2.65
    assert r3.next_interval_days == round(6 * 2.65 * 1.3)
    assert r3.next_repetitions == 3

    # "hard" reduces EF by 0.14 without resetting repetitions
    r_hard = compute_next_sm2_schedule(
        rating="hard",
        current_ease_factor=2.5,
        current_interval_days=6,
        current_repetitions=2,
        current_lapses=0,
        reviewed_at=t0,
    )
    assert r_hard.next_ease_factor == 2.36
    assert r_hard.next_interval_days == 7  # round(6 * 1.2)
    assert r_hard.next_repetitions == 3

    # "again" resets repetitions to 0, increments lapses, clamps EF >= 1.3, due in 10 min
    r_again = compute_next_sm2_schedule(
        rating="again",
        current_ease_factor=1.35,
        current_interval_days=10,
        current_repetitions=4,
        current_lapses=1,
        reviewed_at=t0,
    )
    assert r_again.next_ease_factor == 1.3
    assert r_again.next_interval_days == 0
    assert r_again.next_repetitions == 0
    assert r_again.next_lapses == 2
    assert r_again.next_due_at == t0 + timedelta(minutes=10)


def test_review_idempotency_concurrency_study_queue_and_progress(
    m6_env: tuple[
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
    app, client, sf, _, _, _, _, _ = m6_env
    headers = _signup_headers(client, "sm2-flow@example.edu")

    deck_id = client.post(
        "/api/v1/flashcards/decks",
        headers=headers,
        json={"title": "Algorithms", "card_count": 0},
    ).json()["id"]

    c1_id = client.post(
        f"/api/v1/flashcards/decks/{deck_id}/cards",
        headers=headers,
        json={"front_text": "Time complexity of binary search?", "back_text": "O(log n)"},
    ).json()["id"]
    c2_id = client.post(
        f"/api/v1/flashcards/decks/{deck_id}/cards",
        headers=headers,
        json={"front_text": "Time complexity of merge sort?", "back_text": "O(n log n)"},
    ).json()["id"]

    # Both cards are initially due
    due_q = client.get(f"/api/v1/flashcards/decks/{deck_id}/study?due_only=true", headers=headers)
    assert due_q.status_code == 200
    assert due_q.json()["total_due"] == 2
    assert len(due_q.json()["cards"]) == 2

    # Concurrent identical client_request_id must deduplicate to a single SM-2 increment
    def _post_review(cid: str, req_id: str) -> tuple[int, bool, int]:
        with TestClient(app) as local_client:
            r = local_client.post(
                f"/api/v1/flashcards/cards/{cid}/review",
                headers=headers,
                json={"rating": "good", "client_request_id": req_id},
            )
            data = r.json()
            return r.status_code, bool(data["deduplicated"]), int(data["card"]["repetitions"])

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: _post_review(c1_id, "same-req-key-1"), range(4)))

    assert all(code == 200 for code, _, _ in results)
    assert sum(1 for _, dedup, _ in results if dedup is False) == 1
    assert all(reps == 1 for _, _, reps in results)

    # Review history only contains 1 review row for c1
    hist = client.get(f"/api/v1/flashcards/cards/{c1_id}/reviews", headers=headers)
    assert hist.status_code == 200
    assert len(hist.json()) == 1

    # Card c1 is now due in 1 day so due_only queue now only shows c2
    due_after = client.get("/api/v1/flashcards/study/due?due_only=true", headers=headers).json()
    assert due_after["total_due"] == 1
    assert [c["id"] for c in due_after["cards"]] == [c2_id]

    # Practice all returns both cards
    all_q = client.get(f"/api/v1/flashcards/decks/{deck_id}/study?due_only=false", headers=headers)
    assert len(all_q.json()["cards"]) == 2

    # Progress stats reflect real DB rows
    progress = client.get("/api/v1/flashcards/progress", headers=headers).json()
    assert progress["total_decks"] == 1
    assert progress["total_cards"] == 2
    assert progress["due_today"] == 1
    assert progress["reviewed_today"] == 1
    assert progress["total_reviews"] == 1
    assert progress["upcoming_7_days"] >= 1
    assert len(progress["review_activity"]) == 7
    assert progress["review_activity"][-1]["reviews"] == 1

    # Ensure daily_flashcard_gen_limit enforced on generation
    doc_id = str(uuid.uuid4())
    with sf() as db:
        deck_row = db.get(FlashcardDeck, uuid.UUID(deck_id))
        assert deck_row is not None
        user_id = deck_row.user_id
        ready_doc = Document(
            id=uuid.UUID(doc_id),
            user_id=user_id,
            title="Notes",
            original_filename="notes.pdf",
            storage_key=f"{user_id}/notes.pdf",
            size_bytes=512,
            sha256="a" * 64,
            status="ready",
            page_count=1,
            chunk_count=1,
            index_version=app.state.settings.index_version,
        )
        chunk = DocumentChunk(
            document_id=ready_doc.id,
            chunk_index=0,
            page_number=1,
            content="Quicksort partitions an array around a pivot element.",
        )
        db.add_all([ready_doc, chunk])
        db.commit()

    # Check flashcard_reviews table directly
    with sf() as db:
        assert len(list(db.scalars(select(FlashcardReview)).all())) == 1

    # Limit daily_flashcard_gen_limit=1 and trigger twice -> 429 on 2nd
    app.state.settings = app.state.settings.model_copy(update={"daily_flashcard_gen_limit": 1})
    first_gen = client.post(
        "/api/v1/flashcards/decks",
        headers=headers,
        json={"document_ids": [doc_id], "card_count": 2},
    )
    assert first_gen.status_code == 201
    second_gen = client.post(
        "/api/v1/flashcards/decks",
        headers=headers,
        json={"document_ids": [doc_id], "card_count": 2},
    )
    assert second_gen.status_code == 429

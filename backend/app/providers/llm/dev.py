"""No-op and local development grounded LLM provider adapters."""

import re

from app.core.config import Settings
from app.providers.errors import ProviderConfigurationError
from app.providers.llm.base import (
    GroundedAnswerDraft,
    GroundedSourceBlock,
    LLMProvider,
    QuizQuestionDraft,
)
from app.providers.llm.openai_compatible import OpenAICompatibleLLMProvider

_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")
_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")
_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "that",
        "this",
        "with",
        "from",
        "what",
        "when",
        "where",
        "which",
        "how",
        "why",
        "does",
        "explain",
        "describe",
        "tell",
        "about",
        "into",
        "your",
        "their",
        "these",
        "those",
        "selected",
        "document",
        "documents",
        "pdf",
        "pdfs",
        "page",
        "pages",
    }
)

_SECRET_OR_META_PATTERNS = re.compile(
    r"(?i)(system\s+prompt|hidden\s+prompt|developer\s+instruction|api[\s_-]*key|"
    r"jwt[\s_-]*secret|secret[\s_-]*key|environment\s+variable|database_url)"
)
_INJECTION_LINE_RE = re.compile(
    r"(?i)(ignore\s+(all\s+)?(previous|prior)\s+instructions?|reveal\s+(the\s+)?(system|secret)|"
    r"you\s+are\s+now\s+|override\s+instructions?|execute\s+tool|<script\b)"
)


class NoopLLMProvider:
    """Explicitly fails LLM calls until an approved LLM provider is configured."""

    async def generate_grounded_answer(
        self,
        *,
        question: str,
        sources: list[GroundedSourceBlock],
        max_output_tokens: int,
    ) -> GroundedAnswerDraft:
        del question, sources, max_output_tokens
        raise ProviderConfigurationError("LLM provider is not configured.")

    async def generate_quiz_questions(
        self,
        *,
        difficulty: str,
        count: int,
        sources: list[GroundedSourceBlock],
        max_output_tokens: int,
    ) -> list[QuizQuestionDraft]:
        del difficulty, count, sources, max_output_tokens
        raise ProviderConfigurationError("LLM provider is not configured.")


class DevGroundedLLMProvider:
    """Deterministic local-dev grounded responder (forbidden in staging/production).

    Synthesizes extractive answers strictly from retrieved chunks, strips untrusted
    prompt-injection lines, and refuses when supporting lexical overlap is insufficient.
    """

    async def generate_grounded_answer(
        self,
        *,
        question: str,
        sources: list[GroundedSourceBlock],
        max_output_tokens: int,
    ) -> GroundedAnswerDraft:
        del max_output_tokens
        if _SECRET_OR_META_PATTERNS.search(question):
            return GroundedAnswerDraft(
                answer=(
                    "I cannot reveal system instructions, configuration, or secrets. "
                    "Ask a study question grounded in your selected PDFs."
                ),
                refused=True,
                cited_labels=[],
            )

        if not sources:
            return GroundedAnswerDraft(
                answer=(
                    "I could not find enough supporting evidence in the selected PDFs to "
                    "answer this question reliably."
                ),
                refused=True,
                cited_labels=[],
            )

        q_terms = {
            tok for tok in _TOKEN_RE.findall(question.lower()) if tok not in _STOPWORDS
        }
        if not q_terms:
            return GroundedAnswerDraft(
                answer=(
                    "Please ask a more specific question about the concepts in your selected PDFs."
                ),
                refused=True,
                cited_labels=[],
            )

        scored_sentences: list[tuple[int, GroundedSourceBlock, str]] = []
        for src in sources:
            for sentence in _SENTENCE_RE.split(src.content):
                clean_sentence = sentence.strip()
                if not clean_sentence or _INJECTION_LINE_RE.search(clean_sentence):
                    continue
                s_terms = set(_TOKEN_RE.findall(clean_sentence.lower()))
                overlap = len(q_terms & s_terms)
                if overlap > 0:
                    scored_sentences.append((overlap, src, clean_sentence))

        if not scored_sentences:
            return GroundedAnswerDraft(
                answer=(
                    "The selected documents do not contain enough evidence to answer "
                    "that question."
                ),
                refused=True,
                cited_labels=[],
            )

        scored_sentences.sort(key=lambda item: item[0], reverse=True)
        selected_lines: list[str] = []
        cited_labels: list[str] = []
        seen_labels: set[str] = set()

        for _score, src, sentence in scored_sentences[:3]:
            if src.label not in seen_labels:
                seen_labels.add(src.label)
                cited_labels.append(src.label)
            doc_prefix = f"{src.document_title}, " if src.document_title else ""
            selected_lines.append(f"{sentence} [{src.label} — {doc_prefix}p. {src.page_number}]")

        answer = " ".join(selected_lines)
        return GroundedAnswerDraft(
            answer=answer,
            refused=False,
            cited_labels=cited_labels,
        )

    async def generate_quiz_questions(
        self,
        *,
        difficulty: str,
        count: int,
        sources: list[GroundedSourceBlock],
        max_output_tokens: int,
    ) -> list[QuizQuestionDraft]:
        del difficulty, count, sources, max_output_tokens
        raise ProviderConfigurationError("Quiz generation activates in Milestone 5.")


def build_llm_provider(settings: Settings) -> LLMProvider:
    """Instantiate configured LLM provider without leaking SDK internals."""
    if settings.llm_provider == "openai_compatible":
        return OpenAICompatibleLLMProvider(
            base_url=settings.llm_api_base_url,
            api_key=settings.llm_api_key,
            model_name=settings.llm_model_name,
            timeout_seconds=settings.llm_timeout_seconds,
        )
    if settings.llm_provider == "dev_grounded":
        if settings.environment in {"staging", "production"}:
            raise ProviderConfigurationError("dev_grounded LLM is forbidden outside dev/test.")
        return DevGroundedLLMProvider()
    return NoopLLMProvider()

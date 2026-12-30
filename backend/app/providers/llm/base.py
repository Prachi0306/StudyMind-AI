"""Protocol for structured-output LLM providers (M6+ after terms approval)."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class GroundedSourceBlock:
    """Delimited untrusted PDF evidence chunk mapped to a temporary source label."""

    label: str
    page_number: int
    content: str
    document_title: str = ""


@dataclass(frozen=True, slots=True)
class GroundedAnswerDraft:
    """Schema-constrained answer output referencing only server-assigned source labels."""

    answer: str
    refused: bool
    cited_labels: list[str]


@dataclass(frozen=True, slots=True)
class QuizQuestionDraft:
    """Schema-constrained MCQ draft referencing server-assigned source labels."""

    prompt: str
    options: list[str]
    correct_index: int
    explanation: str
    source_labels: list[str]


@dataclass(frozen=True, slots=True)
class FlashcardDraft:
    """Schema-constrained flashcard Q&A draft referencing server-assigned source labels."""

    front: str
    back: str
    source_labels: list[str]


class LLMProvider(Protocol):
    """Replaceable LLM contract with strict structured outputs and no tools."""

    async def generate_grounded_answer(
        self,
        *,
        question: str,
        sources: list[GroundedSourceBlock],
        max_output_tokens: int,
    ) -> GroundedAnswerDraft:
        """Generate a grounded answer or refusal from delimited source blocks."""
        ...

    async def generate_quiz_questions(
        self,
        *,
        difficulty: str,
        count: int,
        sources: list[GroundedSourceBlock],
        max_output_tokens: int,
        exclude_prompts: Sequence[str] | None = None,
    ) -> list[QuizQuestionDraft]:
        """Generate validated MCQ questions grounded in delimited source blocks."""
        ...

    async def generate_flashcards(
        self,
        *,
        count: int,
        sources: list[GroundedSourceBlock],
        max_output_tokens: int,
    ) -> list[FlashcardDraft]:
        """Generate concise Q&A flashcards grounded in delimited source blocks."""
        ...

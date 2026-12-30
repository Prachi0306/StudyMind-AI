import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '@/App';
import { ToastProvider } from '@/components/ui/Toast';
import { setAccessToken } from '@/lib/api/client';
import type {
  AuthUser,
  DeckDetail,
  DeckListResponse,
  DocumentItem,
  FlashcardItem,
  FlashcardProgressStats,
  StudyQueueResponse,
  SystemStatus,
} from '@/lib/api/types';
import { AuthProvider } from '@/lib/auth/AuthContext';
import { createAppQueryClient } from '@/lib/queryClient';

const MOCK_USER: AuthUser = {
  id: '00000000-0000-0000-0000-000000000001',
  email: 'student@example.edu',
  created_at: '2026-12-29T10:00:00Z',
};

const MOCK_STATUS: SystemStatus = {
  service: 'StudyMind AI',
  version: '0.6.0',
  milestone: 'M6 Flashcards & Spaced Repetition',
  environment: 'test',
  database: 'ok',
  limits: {
    max_upload_bytes: 10485760,
    max_pdf_pages: 100,
    max_documents_per_user: 10,
    max_selected_docs: 5,
    max_question_chars: 2000,
    daily_question_limit: 30,
    daily_quiz_limit: 5,
    max_quiz_questions: 30,
  },
  capabilities: {
    auth_enabled: true,
    documents_enabled: true,
    chat_enabled: true,
    quizzes_enabled: true,
    ai_enabled: true,
  },
};

const READY_DOC: DocumentItem = {
  id: 'doc-1',
  title: 'Cellular Biology',
  original_filename: 'cell_bio.pdf',
  size_bytes: 2048,
  page_count: 14,
  status: 'ready',
  warning: null,
  chunk_count: 5,
  index_version: 'v1',
  failure_code: null,
  failure_message: null,
  created_at: '2026-12-29T10:00:00Z',
  updated_at: '2026-12-29T10:01:00Z',
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });
}

function makeCard(overrides: Partial<FlashcardItem> = {}): FlashcardItem {
  return {
    id: 'card-1',
    deck_id: 'deck-1',
    front_text: 'What organelle generates ATP via oxidative phosphorylation?',
    back_text: 'Mitochondria synthesize ATP through oxidative phosphorylation.',
    source_type: 'ai',
    document_id: 'doc-1',
    document_title: 'Cellular Biology',
    page_number: 3,
    snippet: 'Mitochondria generate ATP.',
    source_unavailable: false,
    ease_factor: 2.5,
    interval_days: 0,
    repetitions: 0,
    lapses: 0,
    due_at: '2026-12-29T10:00:00Z',
    is_due: true,
    last_reviewed_at: null,
    created_at: '2026-12-29T10:05:00Z',
    updated_at: '2026-12-29T10:05:00Z',
    ...overrides,
  };
}

function renderFlashcardRoute(route: string) {
  setAccessToken('test-access-token');
  const queryClient = createAppQueryClient({ retry: false });
  return render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <AuthProvider>
          <MemoryRouter initialEntries={[route]}>
            <AppRoutes />
          </MemoryRouter>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
  );
}

describe('Flashcards & Spaced Repetition frontend flows', () => {
  beforeEach(() => {
    vi.stubGlobal('crypto', {
      ...globalThis.crypto,
      randomUUID: () => 'req-uuid-1',
    });
  });

  afterEach(() => {
    setAccessToken(null);
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('renders progress dashboard, empty deck state, and error recovery cleanly', async () => {
    const user = userEvent.setup();
    let failProgress = true;

    const emptyProgress: FlashcardProgressStats = {
      total_decks: 0,
      total_cards: 0,
      due_today: 0,
      reviewed_today: 0,
      total_reviews: 0,
      upcoming_7_days: 0,
      review_activity: [
        { date: '2026-12-24', reviews: 0 },
        { date: '2026-12-25', reviews: 0 },
        { date: '2026-12-26', reviews: 0 },
        { date: '2026-12-27', reviews: 0 },
        { date: '2026-12-28', reviews: 0 },
        { date: '2026-12-29', reviews: 0 },
        { date: '2026-12-30', reviews: 0 },
      ],
    };

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/v1/auth/me')) {
        return jsonResponse(MOCK_USER);
      }
      if (url.includes('/v1/flashcards/progress')) {
        if (failProgress) {
          return jsonResponse({ detail: 'Temporary failure' }, 500);
        }
        return jsonResponse(emptyProgress);
      }
      if (url.includes('/v1/flashcards/decks')) {
        const emptyList: DeckListResponse = { items: [], total: 0, limit: 50, offset: 0 };
        return jsonResponse(emptyList);
      }
      if (url.includes('/v1/documents')) {
        return jsonResponse({ items: [READY_DOC], total: 1, limit: 50, offset: 0 });
      }
      return jsonResponse(MOCK_STATUS);
    });

    renderFlashcardRoute('/flashcards');

    expect(await screen.findByText(/Could not load flashcard progress/i)).toBeInTheDocument();
    expect(screen.getByText(/No flashcard decks yet/i)).toBeInTheDocument();

    failProgress = false;
    await user.click(screen.getByRole('button', { name: /Try again/i }));
    expect(await screen.findByText('Due Today')).toBeInTheDocument();
  });

  it('supports deck creation, manual card CRUD, card editing, and deck deletion', async () => {
    const user = userEvent.setup();
    const deckCards: FlashcardItem[] = [makeCard()];
    let deckTitle = 'Biology Deck';
    let deckDeleted = false;

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.includes('/v1/auth/me')) {
        return jsonResponse(MOCK_USER);
      }
      if (url.includes('/v1/flashcards/progress')) {
        return jsonResponse({
          total_decks: deckDeleted ? 0 : 1,
          total_cards: deckDeleted ? 0 : deckCards.length,
          due_today: deckDeleted ? 0 : deckCards.length,
          reviewed_today: 2,
          total_reviews: 5,
          upcoming_7_days: 1,
          review_activity: [{ date: '2026-12-30', reviews: 2 }],
        });
      }
      if (url.endsWith('/v1/flashcards/decks') && method === 'POST') {
        const body = JSON.parse(String(init?.body ?? '{}')) as { title?: string };
        deckTitle = body.title || 'New Deck';
        const created: DeckDetail = {
          id: 'deck-1',
          title: deckTitle,
          generation_status: 'idle',
          generation_failure_code: null,
          generation_failure_message: null,
          requested_card_count: 0,
          card_count: 0,
          due_count: 0,
          reviewed_count: 0,
          documents: [],
          cards: [],
          created_at: '2026-12-29T10:00:00Z',
          updated_at: '2026-12-29T10:00:00Z',
        };
        return jsonResponse(created, 201);
      }
      if (url.includes('/v1/flashcards/decks/deck-1/cards') && method === 'POST') {
        const body = JSON.parse(String(init?.body ?? '{}')) as {
          front_text: string;
          back_text: string;
        };
        const createdCard = makeCard({
          id: 'card-manual-2',
          front_text: body.front_text,
          back_text: body.back_text,
          source_type: 'manual',
          document_id: null,
          document_title: null,
          page_number: null,
          snippet: null,
        });
        deckCards.push(createdCard);
        return jsonResponse(createdCard, 201);
      }
      if (url.includes('/v1/flashcards/cards/card-1') && method === 'PATCH') {
        const body = JSON.parse(String(init?.body ?? '{}')) as {
          front_text?: string;
          back_text?: string;
        };
        const existing = deckCards[0] ?? makeCard();
        deckCards[0] = {
          ...existing,
          front_text: body.front_text ?? existing.front_text,
          back_text: body.back_text ?? existing.back_text,
        };
        return jsonResponse(deckCards[0]);
      }
      if (url.endsWith('/v1/flashcards/decks/deck-1') && method === 'DELETE') {
        deckDeleted = true;
        return jsonResponse({ id: 'deck-1', status: 'deleted' });
      }
      if (url.includes('/v1/flashcards/decks/deck-1')) {
        const detail: DeckDetail = {
          id: 'deck-1',
          title: deckTitle,
          generation_status: 'ready',
          generation_failure_code: null,
          generation_failure_message: null,
          requested_card_count: 1,
          card_count: deckCards.length,
          due_count: deckCards.length,
          reviewed_count: 0,
          documents: [{ id: 'doc-1', title: 'Cellular Biology', status: 'ready' }],
          cards: deckCards,
          created_at: '2026-12-29T10:00:00Z',
          updated_at: '2026-12-29T10:05:00Z',
        };
        return jsonResponse(detail);
      }
      if (url.includes('/v1/flashcards/decks')) {
        const list: DeckListResponse = {
          items: deckDeleted
            ? []
            : [
                {
                  id: 'deck-1',
                  title: deckTitle,
                  generation_status: 'ready',
                  generation_failure_code: null,
                  generation_failure_message: null,
                  requested_card_count: 1,
                  card_count: deckCards.length,
                  due_count: deckCards.length,
                  reviewed_count: 0,
                  documents: [{ id: 'doc-1', title: 'Cellular Biology', status: 'ready' }],
                  created_at: '2026-12-29T10:00:00Z',
                  updated_at: '2026-12-29T10:05:00Z',
                },
              ],
          total: deckDeleted ? 0 : 1,
          limit: 50,
          offset: 0,
        };
        return jsonResponse(list);
      }
      if (url.includes('/v1/documents')) {
        return jsonResponse({ items: [READY_DOC], total: 1, limit: 50, offset: 0 });
      }
      return jsonResponse(MOCK_STATUS);
    });

    renderFlashcardRoute('/flashcards');

    expect(await screen.findByText('Biology Deck')).toBeInTheDocument();
    expect(screen.getByText('Reviewed Today')).toBeInTheDocument();

    // Navigate into Deck detail page
    await user.click(screen.getByRole('link', { name: 'Biology Deck' }));
    expect(
      await screen.findByText('What organelle generates ATP via oxidative phosphorylation?')
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Cellular Biology · p\. 3/i })).toBeInTheDocument();

    // Add manual card
    await user.click(screen.getByRole('button', { name: /Add Card/i }));
    const addDialog = screen.getByRole('dialog');
    await user.type(within(addDialog).getByLabelText(/Front \(Question \/ Prompt\)/i), 'What do ribosomes build?');
    await user.type(within(addDialog).getByLabelText(/Back \(Answer\)/i), 'Polypeptides from mRNA.');
    await user.click(within(addDialog).getByRole('button', { name: 'Add Card' }));

    expect(await screen.findByText('What do ribosomes build?')).toBeInTheDocument();

    // Edit card #1
    await user.click(screen.getByRole('button', { name: 'Edit card 1' }));
    const editFront = screen.getByLabelText('Front');
    await user.clear(editFront);
    await user.type(editFront, 'Which organelle makes ATP?');
    await user.click(screen.getByRole('button', { name: 'Save Changes' }));
    expect(await screen.findByText('Which organelle makes ATP?')).toBeInTheDocument();

    // Delete deck from listing
    await user.click(screen.getByRole('link', { name: /Back to Flashcards/i }));
    await user.click(await screen.findByRole('button', { name: 'Delete deck Biology Deck' }));
    const dialog = screen.getByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Delete Deck' }));
    expect(await screen.findByText(/No flashcard decks yet/i)).toBeInTheDocument();
  });

  it('hides answer until flipped, submits SM-2 ratings, and shows session summary', async () => {
    const user = userEvent.setup();
    const ratedCalls: { cardId: string; rating: string }[] = [];

    const cards = [
      makeCard({
        id: 'card-a',
        front_text: 'Front Question A',
        back_text: 'Secret Answer A',
      }),
      makeCard({
        id: 'card-b',
        front_text: 'Front Question B',
        back_text: 'Secret Answer B',
        page_number: 7,
      }),
    ];

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = typeof input === 'string' ? input : input.toString();
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url.includes('/v1/auth/me')) {
        return jsonResponse(MOCK_USER);
      }
      if (url.includes('/v1/flashcards/study/due')) {
        const queue: StudyQueueResponse = {
          deck_id: null,
          deck_title: null,
          due_only: true,
          total_due: 2,
          total_cards: 2,
          cards,
        };
        return jsonResponse(queue);
      }
      if (url.includes('/review') && method === 'POST') {
        const body = JSON.parse(String(init?.body ?? '{}')) as { rating: string };
        const cardId = url.includes('card-a') ? 'card-a' : 'card-b';
        ratedCalls.push({ cardId, rating: body.rating });
        const target = cards.find((c) => c.id === cardId) ?? cards[0];
        return jsonResponse({
          card: { ...target, repetitions: 1, interval_days: 1, is_due: false },
          review: {
            id: 'rev-1',
            card_id: cardId,
            deck_id: 'deck-1',
            rating: body.rating,
            previous_interval_days: 0,
            new_interval_days: 1,
            previous_ease_factor: 2.5,
            new_ease_factor: 2.5,
            previous_repetitions: 0,
            new_repetitions: 1,
            next_due_at: '2026-12-31T10:00:00Z',
            reviewed_at: '2026-12-30T10:00:00Z',
          },
          deduplicated: false,
        });
      }
      return jsonResponse(MOCK_STATUS);
    });

    renderFlashcardRoute('/flashcards/study');

    expect(await screen.findByText('Front Question A')).toBeInTheDocument();
    expect(screen.getByText('Card 1 of 2')).toBeInTheDocument();
    // Answer must NOT be visible before flip
    expect(screen.queryByText('Secret Answer A')).not.toBeInTheDocument();

    // Flip card 1 and rate Good
    await user.click(screen.getByRole('button', { name: /Show Answer/i }));
    expect(await screen.findByText('Secret Answer A')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Good/i }));

    // Advances to card 2 with back hidden again
    expect(await screen.findByText('Front Question B')).toBeInTheDocument();
    expect(screen.getByText('Card 2 of 2')).toBeInTheDocument();
    expect(screen.queryByText('Secret Answer B')).not.toBeInTheDocument();

    // Flip with keyboard Space and rate Easy with button
    await user.keyboard(' ');
    expect(await screen.findByText('Secret Answer B')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Easy/i }));

    // Session summary rendered
    expect(await screen.findByText('Review Session Complete')).toBeInTheDocument();
    expect(ratedCalls).toEqual([
      { cardId: 'card-a', rating: 'good' },
      { cardId: 'card-b', rating: 'easy' },
    ]);
  });
});

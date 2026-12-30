import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiRequest } from './client';
import type {
  DeckDetail,
  DeckListResponse,
  FlashcardDeleteResponse,
  FlashcardItem,
  FlashcardProgressStats,
  FlashcardReviewRecord,
  FlashcardReviewSubmitResponse,
  ReviewRating,
  StudyQueueResponse,
} from './types';

export const FLASHCARDS_DECKS_QUERY_KEY = ['flashcards', 'decks'] as const;
export const FLASHCARDS_PROGRESS_QUERY_KEY = ['flashcards', 'progress'] as const;
export const FLASHCARDS_STUDY_QUERY_KEY = ['flashcards', 'study'] as const;

export function deckDetailQueryKey(deckId: string) {
  return ['flashcards', 'deck', deckId] as const;
}

export function deckStudyQueryKey(deckId: string | undefined, dueOnly: boolean) {
  return ['flashcards', 'study', deckId ?? 'all', dueOnly ? 'due' : 'all'] as const;
}

export function cardReviewsQueryKey(cardId: string) {
  return ['flashcards', 'card-reviews', cardId] as const;
}

export interface ListDecksParams {
  q?: string;
  limit?: number;
  offset?: number;
}

export function useFlashcardProgressQuery() {
  return useQuery<FlashcardProgressStats>({
    queryKey: FLASHCARDS_PROGRESS_QUERY_KEY,
    queryFn: () => apiRequest<FlashcardProgressStats>('/v1/flashcards/progress'),
  });
}

export function useFlashcardDecksQuery(params: ListDecksParams = {}) {
  const sp = new URLSearchParams();
  if (params.q && params.q.trim()) sp.set('q', params.q.trim());
  sp.set('limit', String(params.limit ?? 30));
  sp.set('offset', String(params.offset ?? 0));

  return useQuery<DeckListResponse>({
    queryKey: [
      ...FLASHCARDS_DECKS_QUERY_KEY,
      params.q?.trim() ?? '',
      params.limit ?? 30,
      params.offset ?? 0,
    ],
    queryFn: () => apiRequest<DeckListResponse>(`/v1/flashcards/decks?${sp.toString()}`),
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? [];
      return items.some((d) => d.generation_status === 'generating') ? 1500 : false;
    },
  });
}

export function useFlashcardDeckDetailQuery(deckId: string | undefined) {
  return useQuery<DeckDetail>({
    queryKey: deckId ? deckDetailQueryKey(deckId) : ['flashcards', 'deck', 'none'],
    queryFn: () => apiRequest<DeckDetail>(`/v1/flashcards/decks/${deckId}`),
    enabled: Boolean(deckId),
    refetchInterval: (query) =>
      query.state.data?.generation_status === 'generating' ? 1500 : false,
  });
}

export function useStudyQueueQuery(deckId: string | undefined, dueOnly: boolean, limit = 50) {
  const path = deckId
    ? `/v1/flashcards/decks/${deckId}/study?due_only=${String(dueOnly)}&limit=${limit}`
    : `/v1/flashcards/study/due?due_only=${String(dueOnly)}&limit=${limit}`;

  return useQuery<StudyQueueResponse>({
    queryKey: deckStudyQueryKey(deckId, dueOnly),
    queryFn: () => apiRequest<StudyQueueResponse>(path),
  });
}

export function useCardReviewsQuery(cardId: string | undefined) {
  return useQuery<FlashcardReviewRecord[]>({
    queryKey: cardId ? cardReviewsQueryKey(cardId) : ['flashcards', 'card-reviews', 'none'],
    queryFn: () => apiRequest<FlashcardReviewRecord[]>(`/v1/flashcards/cards/${cardId}/reviews`),
    enabled: Boolean(cardId),
  });
}

export function useCreateDeckMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: {
      title?: string;
      document_ids: string[];
      card_count: number;
      client_request_id?: string;
    }) =>
      apiRequest<DeckDetail>('/v1/flashcards/decks', {
        method: 'POST',
        body: payload,
      }),
    onSuccess: (created) => {
      queryClient.setQueryData(deckDetailQueryKey(created.id), created);
      void queryClient.invalidateQueries({ queryKey: FLASHCARDS_DECKS_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: FLASHCARDS_PROGRESS_QUERY_KEY });
    },
  });
}

export function useUpdateDeckMutation(deckId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: { title?: string; document_ids?: string[] }) =>
      apiRequest<DeckDetail>(`/v1/flashcards/decks/${deckId}`, {
        method: 'PATCH',
        body: payload,
      }),
    onSuccess: (updated) => {
      queryClient.setQueryData(deckDetailQueryKey(updated.id), updated);
      void queryClient.invalidateQueries({ queryKey: FLASHCARDS_DECKS_QUERY_KEY });
    },
  });
}

export function useDeleteDeckMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (deckId: string) =>
      apiRequest<FlashcardDeleteResponse>(`/v1/flashcards/decks/${deckId}`, {
        method: 'DELETE',
      }),
    onSuccess: (_res, deckId) => {
      queryClient.removeQueries({ queryKey: deckDetailQueryKey(deckId) });
      void queryClient.invalidateQueries({ queryKey: FLASHCARDS_DECKS_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: FLASHCARDS_PROGRESS_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: FLASHCARDS_STUDY_QUERY_KEY });
    },
  });
}

export function useGenerateDeckCardsMutation(deckId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: {
      document_ids: string[];
      card_count: number;
      client_request_id?: string;
    }) =>
      apiRequest<DeckDetail>(`/v1/flashcards/decks/${deckId}/generate`, {
        method: 'POST',
        body: payload,
      }),
    onSuccess: (updated) => {
      queryClient.setQueryData(deckDetailQueryKey(updated.id), updated);
      void queryClient.invalidateQueries({ queryKey: FLASHCARDS_DECKS_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: FLASHCARDS_PROGRESS_QUERY_KEY });
    },
  });
}

export function useAddManualCardMutation(deckId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: { front_text: string; back_text: string }) =>
      apiRequest<FlashcardItem>(`/v1/flashcards/decks/${deckId}/cards`, {
        method: 'POST',
        body: payload,
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: deckDetailQueryKey(deckId) });
      void queryClient.invalidateQueries({ queryKey: FLASHCARDS_DECKS_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: FLASHCARDS_PROGRESS_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: FLASHCARDS_STUDY_QUERY_KEY });
    },
  });
}

export function useUpdateCardMutation(currentDeckId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: {
      cardId: string;
      front_text?: string;
      back_text?: string;
      deck_id?: string;
    }) =>
      apiRequest<FlashcardItem>(`/v1/flashcards/cards/${payload.cardId}`, {
        method: 'PATCH',
        body: {
          front_text: payload.front_text,
          back_text: payload.back_text,
          deck_id: payload.deck_id,
        },
      }),
    onSuccess: (updated) => {
      void queryClient.invalidateQueries({ queryKey: deckDetailQueryKey(currentDeckId) });
      if (updated.deck_id !== currentDeckId) {
        void queryClient.invalidateQueries({ queryKey: deckDetailQueryKey(updated.deck_id) });
      }
      void queryClient.invalidateQueries({ queryKey: FLASHCARDS_DECKS_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: FLASHCARDS_PROGRESS_QUERY_KEY });
    },
  });
}

export function useDeleteCardMutation(deckId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (cardId: string) =>
      apiRequest<FlashcardDeleteResponse>(`/v1/flashcards/cards/${cardId}`, {
        method: 'DELETE',
      }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: deckDetailQueryKey(deckId) });
      void queryClient.invalidateQueries({ queryKey: FLASHCARDS_DECKS_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: FLASHCARDS_PROGRESS_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: FLASHCARDS_STUDY_QUERY_KEY });
    },
  });
}

export function useSubmitCardReviewMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: {
      cardId: string;
      rating: ReviewRating;
      client_request_id?: string;
    }) =>
      apiRequest<FlashcardReviewSubmitResponse>(`/v1/flashcards/cards/${payload.cardId}/review`, {
        method: 'POST',
        body: {
          rating: payload.rating,
          client_request_id: payload.client_request_id,
        },
      }),
    onSuccess: (res) => {
      void queryClient.invalidateQueries({ queryKey: deckDetailQueryKey(res.card.deck_id) });
      void queryClient.invalidateQueries({ queryKey: FLASHCARDS_DECKS_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: FLASHCARDS_PROGRESS_QUERY_KEY });
      void queryClient.invalidateQueries({ queryKey: cardReviewsQueryKey(res.card.id) });
    },
  });
}

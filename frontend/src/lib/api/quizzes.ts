import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiRequest } from './client';
import type {
  QuizAttemptDetail,
  QuizDeleteResponse,
  QuizDetail,
  QuizDifficulty,
  QuizListResponse,
  SubmittedAnswerInput,
} from './types';

export const QUIZZES_QUERY_KEY = ['quizzes'] as const;

export function quizDetailQueryKey(quizId: string) {
  return ['quizzes', 'detail', quizId] as const;
}

export function quizAttemptQueryKey(attemptId: string) {
  return ['quiz-attempts', 'detail', attemptId] as const;
}

export interface ListQuizzesParams {
  difficulty?: QuizDifficulty;
  limit?: number;
  offset?: number;
}

export function useQuizzesQuery(params: ListQuizzesParams = {}) {
  const sp = new URLSearchParams();
  if (params.difficulty) sp.set('difficulty', params.difficulty);
  sp.set('limit', String(params.limit ?? 30));
  sp.set('offset', String(params.offset ?? 0));

  return useQuery<QuizListResponse>({
    queryKey: [
      ...QUIZZES_QUERY_KEY,
      params.difficulty ?? 'all',
      params.limit ?? 30,
      params.offset ?? 0,
    ],
    queryFn: () => apiRequest<QuizListResponse>(`/v1/quizzes?${sp.toString()}`),
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? [];
      return items.some((q) => q.status === 'generating') ? 1500 : false;
    },
  });
}

export function useQuizDetailQuery(quizId: string | undefined) {
  return useQuery<QuizDetail>({
    queryKey: quizId ? quizDetailQueryKey(quizId) : ['quizzes', 'detail', 'none'],
    queryFn: () => apiRequest<QuizDetail>(`/v1/quizzes/${quizId}`),
    enabled: Boolean(quizId),
    refetchInterval: (query) =>
      query.state.data?.status === 'generating' ? 1500 : false,
  });
}

export function useCreateQuizMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: {
      document_ids: string[];
      difficulty: QuizDifficulty;
      question_count: number;
      title?: string;
      client_request_id?: string;
    }) =>
      apiRequest<QuizDetail>('/v1/quizzes', {
        method: 'POST',
        body: payload,
      }),
    onSuccess: (created) => {
      queryClient.setQueryData(quizDetailQueryKey(created.id), created);
      void queryClient.invalidateQueries({ queryKey: QUIZZES_QUERY_KEY });
    },
  });
}

export function useDeleteQuizMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (quizId: string) =>
      apiRequest<QuizDeleteResponse>(`/v1/quizzes/${quizId}`, {
        method: 'DELETE',
      }),
    onSuccess: (_res, quizId) => {
      queryClient.removeQueries({ queryKey: quizDetailQueryKey(quizId) });
      void queryClient.invalidateQueries({ queryKey: QUIZZES_QUERY_KEY });
    },
  });
}

export function useStartAttemptMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (quizId: string) =>
      apiRequest<QuizAttemptDetail>(`/v1/quizzes/${quizId}/attempts/start`, {
        method: 'POST',
      }),
    onSuccess: (attempt) => {
      queryClient.setQueryData(quizAttemptQueryKey(attempt.id), attempt);
      void queryClient.invalidateQueries({
        queryKey: quizDetailQueryKey(attempt.quiz_id),
      });
    },
  });
}

export function useQuizAttemptQuery(attemptId: string | undefined) {
  return useQuery<QuizAttemptDetail>({
    queryKey: attemptId
      ? quizAttemptQueryKey(attemptId)
      : ['quiz-attempts', 'detail', 'none'],
    queryFn: () => apiRequest<QuizAttemptDetail>(`/v1/quiz-attempts/${attemptId}`),
    enabled: Boolean(attemptId),
  });
}

export function useSubmitAttemptMutation(attemptId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: {
      answers: SubmittedAnswerInput[];
      client_request_id: string;
    }) =>
      apiRequest<QuizAttemptDetail>(`/v1/quiz-attempts/${attemptId}/submit`, {
        method: 'POST',
        body: payload,
      }),
    onSuccess: (result) => {
      queryClient.setQueryData(quizAttemptQueryKey(result.id), result);
      void queryClient.invalidateQueries({ queryKey: QUIZZES_QUERY_KEY });
      void queryClient.invalidateQueries({
        queryKey: quizDetailQueryKey(result.quiz_id),
      });
    },
  });
}

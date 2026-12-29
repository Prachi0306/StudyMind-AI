import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiRequest } from './client';
import type {
  AskQuestionResponse,
  ConversationDeleteResponse,
  ConversationDetail,
  ConversationListResponse,
} from './types';

export const CONVERSATIONS_QUERY_KEY = ['conversations'] as const;

export function conversationDetailQueryKey(conversationId: string) {
  return ['conversations', 'detail', conversationId] as const;
}

export interface ListConversationsParams {
  search?: string;
  days?: number;
  limit?: number;
  offset?: number;
}

export function useConversationsQuery(
  params: ListConversationsParams = {},
  options: { enabled?: boolean } = {}
) {
  const sp = new URLSearchParams();
  if (params.search?.trim()) sp.set('q', params.search.trim());
  if (params.days && params.days > 0) sp.set('days', String(params.days));
  sp.set('limit', String(params.limit ?? 30));
  sp.set('offset', String(params.offset ?? 0));

  return useQuery<ConversationListResponse>({
    queryKey: [
      ...CONVERSATIONS_QUERY_KEY,
      params.search?.trim() || '',
      params.days ?? 0,
      params.limit ?? 30,
      params.offset ?? 0,
    ],
    queryFn: () =>
      apiRequest<ConversationListResponse>(`/v1/conversations?${sp.toString()}`),
    enabled: options.enabled ?? true,
  });
}

export function useConversationQuery(conversationId: string | undefined) {
  return useQuery<ConversationDetail>({
    queryKey: conversationId
      ? conversationDetailQueryKey(conversationId)
      : ['conversations', 'detail', 'none'],
    queryFn: () =>
      apiRequest<ConversationDetail>(`/v1/conversations/${conversationId}`),
    enabled: Boolean(conversationId),
  });
}

export function useCreateConversationMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: { document_ids: string[]; title?: string }) =>
      apiRequest<ConversationDetail>('/v1/conversations', {
        method: 'POST',
        body: payload,
      }),
    onSuccess: (created) => {
      queryClient.setQueryData(conversationDetailQueryKey(created.id), created);
      void queryClient.invalidateQueries({ queryKey: CONVERSATIONS_QUERY_KEY });
    },
  });
}

export function useUpdateConversationMutation(conversationId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: { title?: string; document_ids?: string[] }) =>
      apiRequest<ConversationDetail>(`/v1/conversations/${conversationId}`, {
        method: 'PATCH',
        body: payload,
      }),
    onSuccess: (updated) => {
      queryClient.setQueryData(conversationDetailQueryKey(updated.id), updated);
      void queryClient.invalidateQueries({ queryKey: CONVERSATIONS_QUERY_KEY });
    },
  });
}

export function useDeleteConversationMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (conversationId: string) =>
      apiRequest<ConversationDeleteResponse>(`/v1/conversations/${conversationId}`, {
        method: 'DELETE',
      }),
    onSuccess: (_res, conversationId) => {
      queryClient.removeQueries({
        queryKey: conversationDetailQueryKey(conversationId),
      });
      void queryClient.invalidateQueries({ queryKey: CONVERSATIONS_QUERY_KEY });
    },
  });
}

export function useSendMessageMutation(conversationId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (payload: { question: string; client_request_id: string }) =>
      apiRequest<AskQuestionResponse>(
        `/v1/conversations/${conversationId}/messages`,
        {
          method: 'POST',
          body: payload,
        }
      ),
    onSuccess: (res) => {
      queryClient.setQueryData<ConversationDetail | undefined>(
        conversationDetailQueryKey(conversationId),
        (prev) => {
          if (!prev) return prev;
          const existingIds = new Set(prev.messages.map((m) => m.id));
          const nextMessages = [...prev.messages];
          if (!existingIds.has(res.user_message.id)) {
            nextMessages.push(res.user_message);
          }
          if (!existingIds.has(res.assistant_message.id)) {
            nextMessages.push(res.assistant_message);
          }
          return {
            ...prev,
            title: res.conversation_title,
            updated_at: res.assistant_message.created_at,
            messages: nextMessages,
          };
        }
      );
      void queryClient.invalidateQueries({ queryKey: CONVERSATIONS_QUERY_KEY });
    },
  });
}

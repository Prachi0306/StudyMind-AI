import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiRequest, uploadFormDataWithProgress } from './client';
import type {
  DocumentDeleteResponse,
  DocumentItem,
  DocumentListResponse,
  DocumentStatus,
} from './types';

export interface ListDocumentsParams {
  status?: DocumentStatus | 'all';
  q?: string;
  limit?: number;
  offset?: number;
}

export function fetchDocuments(params: ListDocumentsParams = {}): Promise<DocumentListResponse> {
  const search = new URLSearchParams();
  if (params.status && params.status !== 'all') {
    search.set('status', params.status);
  }
  if (params.q && params.q.trim()) {
    search.set('q', params.q.trim());
  }
  if (params.limit !== undefined) {
    search.set('limit', String(params.limit));
  }
  if (params.offset !== undefined) {
    search.set('offset', String(params.offset));
  }
  const qs = search.toString();
  return apiRequest<DocumentListResponse>(`/v1/documents${qs ? `?${qs}` : ''}`);
}

export function uploadDocumentRequest(
  file: File,
  options: { title?: string; onProgress?: (percent: number) => void } = {}
): Promise<DocumentItem> {
  const formData = new FormData();
  formData.append('file', file);
  if (options.title && options.title.trim()) {
    formData.append('title', options.title.trim());
  }
  return uploadFormDataWithProgress<DocumentItem>('/v1/documents', formData, {
    onProgress: options.onProgress,
  });
}

export function renameDocumentRequest(id: string, title: string): Promise<DocumentItem> {
  return apiRequest<DocumentItem>(`/v1/documents/${id}`, {
    method: 'PATCH',
    body: { title },
  });
}

export function retryDocumentRequest(id: string): Promise<DocumentItem> {
  return apiRequest<DocumentItem>(`/v1/documents/${id}/retry`, {
    method: 'POST',
  });
}

export function deleteDocumentRequest(id: string): Promise<DocumentDeleteResponse> {
  return apiRequest<DocumentDeleteResponse>(`/v1/documents/${id}`, {
    method: 'DELETE',
  });
}

export function useDocumentsQuery(params: ListDocumentsParams = {}) {
  return useQuery({
    queryKey: ['documents', params.status ?? 'all', params.q ?? '', params.limit ?? 50],
    queryFn: () => fetchDocuments(params),
    refetchInterval: (query) => {
      const hasProcessing = query.state.data?.items.some(
        (doc) => doc.status === 'processing'
      );
      return hasProcessing ? 2000 : false;
    },
  });
}

export function useUploadDocumentMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      file,
      title,
      onProgress,
    }: {
      file: File;
      title?: string;
      onProgress?: (percent: number) => void;
    }) => uploadDocumentRequest(file, { title, onProgress }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['documents'] });
    },
  });
}

export function useRenameDocumentMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, title }: { id: string; title: string }) =>
      renameDocumentRequest(id, title),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['documents'] });
    },
  });
}

export function useRetryDocumentMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => retryDocumentRequest(id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['documents'] });
    },
  });
}

export function useDeleteDocumentMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => deleteDocumentRequest(id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['documents'] });
    },
  });
}

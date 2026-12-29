import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '@/App';
import { ToastProvider } from '@/components/ui/Toast';
import * as apiClient from '@/lib/api/client';
import type { AuthUser, DocumentItem, SystemStatus } from '@/lib/api/types';
import { AuthProvider } from '@/lib/auth/AuthContext';
import { createAppQueryClient } from '@/lib/queryClient';

const MOCK_USER: AuthUser = {
  id: '00000000-0000-0000-0000-000000000001',
  email: 'student@example.edu',
  created_at: '2026-12-29T10:00:00Z',
};

const MOCK_STATUS: SystemStatus = {
  service: 'StudyMind AI',
  version: '0.3.0',
  milestone: 'M3 PDF Upload & Processing',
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
    chat_enabled: false,
    quizzes_enabled: false,
    ai_enabled: false,
  },
};

function makeDoc(overrides: Partial<DocumentItem>): DocumentItem {
  return {
    id: 'doc-1',
    title: 'Linear Algebra',
    original_filename: 'linear_algebra.pdf',
    size_bytes: 2048,
    page_count: 12,
    status: 'ready',
    failure_code: null,
    failure_message: null,
    warning: null,
    chunk_count: 14,
    index_version: 'dev:d64:v1',
    created_at: '2026-12-29T12:00:00Z',
    updated_at: '2026-12-29T12:00:10Z',
    ...overrides,
  };
}

function renderDocuments(docsState: DocumentItem[]) {
  apiClient.setAccessToken('jwt-token');
  let docs = [...docsState];

  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = typeof input === 'string' ? input : input.toString();
    const method = (init?.method || 'GET').toUpperCase();

    if (url.includes('/v1/auth/me')) {
      return new Response(JSON.stringify(MOCK_USER), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    }
    if (url.includes('/v1/system/status')) {
      return new Response(JSON.stringify(MOCK_STATUS), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    }
    if (url.includes('/v1/documents/doc-fail/retry') && method === 'POST') {
      docs = docs.map((d) =>
        d.id === 'doc-fail'
          ? { ...d, status: 'processing', failure_code: null, failure_message: null }
          : d
      );
      const updated = docs.find((d) => d.id === 'doc-fail');
      return new Response(JSON.stringify(updated), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    }
    if (url.includes('/v1/documents/') && method === 'PATCH') {
      const payload = JSON.parse(String(init?.body)) as { title: string };
      docs = docs.map((d) => (d.id === 'doc-1' ? { ...d, title: payload.title } : d));
      return new Response(JSON.stringify(docs.find((d) => d.id === 'doc-1')), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    }
    if (url.includes('/v1/documents/') && method === 'DELETE') {
      docs = docs.filter((d) => d.id !== 'doc-1');
      return new Response(JSON.stringify({ id: 'doc-1', status: 'deleted' }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    }
    if (url.includes('/v1/documents')) {
      return new Response(
        JSON.stringify({ items: docs, total: docs.length, limit: 50, offset: 0 }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      );
    }
    return new Response('{}', { status: 404 });
  });

  const queryClient = createAppQueryClient({ retry: false });
  return render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <AuthProvider>
          <MemoryRouter initialEntries={['/documents']}>
            <AppRoutes />
          </MemoryRouter>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
  );
}

describe('Documents M3 Workflow', () => {
  afterEach(() => {
    apiClient.setAccessToken(null);
    vi.restoreAllMocks();
  });

  it('displays processing, ready, and failed variants and supports retry, rename, and delete', async () => {
    const user = userEvent.setup();
    renderDocuments([
      makeDoc({ id: 'doc-1', title: 'Linear Algebra', status: 'ready' }),
      makeDoc({
        id: 'doc-proc',
        title: 'Operating Systems',
        status: 'processing',
        page_count: null,
        chunk_count: 0,
      }),
      makeDoc({
        id: 'doc-fail',
        title: 'Scanned Notes',
        status: 'failed',
        failure_code: 'scanned_or_empty_pdf',
        failure_message: 'No readable text was found in this PDF.',
      }),
    ]);

    expect(await screen.findByText('Linear Algebra')).toBeInTheDocument();
    expect(screen.getByText('Operating Systems')).toBeInTheDocument();
    expect(screen.getByText('Scanned Notes')).toBeInTheDocument();
    expect(
      screen.getByText('No readable text was found in this PDF.')
    ).toBeInTheDocument();

    // Retry failed document
    await user.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByText('Processing restarted')).toBeInTheDocument();

    // Rename ready document
    await user.click(screen.getByRole('button', { name: 'Rename Linear Algebra' }));
    const titleInput = await screen.findByLabelText('Document Title');
    await user.clear(titleInput);
    await user.type(titleInput, 'Linear Algebra Ch1');
    await user.click(screen.getByRole('button', { name: 'Save title' }));
    expect(await screen.findByText('Linear Algebra Ch1')).toBeInTheDocument();

    // Delete with confirmation dialog
    await user.click(screen.getByRole('button', { name: 'Delete Linear Algebra Ch1' }));
    expect(screen.getByRole('dialog', { name: 'Delete document?' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Delete permanently' }));
    expect(await screen.findByText('Document deleted')).toBeInTheDocument();
    expect(screen.queryByText('Linear Algebra Ch1')).not.toBeInTheDocument();
  });

  it('handles PDF upload success and server upload failure cleanly', async () => {
    const user = userEvent.setup();
    renderDocuments([]);

    const input = await screen.findByLabelText('Select a PDF file to upload');
    const samplePdf = new File(['%PDF-1.4\nhello'], 'biology.pdf', {
      type: 'application/pdf',
    });

    const uploadSpy = vi
      .spyOn(apiClient, 'uploadFormDataWithProgress')
      .mockResolvedValueOnce(
        makeDoc({ id: 'doc-new', title: 'biology', status: 'processing', chunk_count: 0 })
      );

    await user.upload(input, samplePdf);
    expect(uploadSpy).toHaveBeenCalledTimes(1);
    expect(await screen.findByText('PDF uploaded')).toBeInTheDocument();

    uploadSpy.mockRejectedValueOnce(
      new apiClient.ApiClientError('Uploaded file is not a valid PDF document.', {
        status: 422,
        code: 'invalid_pdf_signature',
      })
    );
    await user.upload(input, samplePdf);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Uploaded file is not a valid PDF document.'
    );
  });
});

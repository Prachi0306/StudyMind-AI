import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '@/App';
import { ToastProvider } from '@/components/ui/Toast';
import * as apiClient from '@/lib/api/client';
import type {
  AuthUser,
  ConversationDetail,
  ConversationSummary,
  DocumentItem,
  MessageItem,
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
  version: '0.4.0',
  milestone: 'M4 Chat over PDFs (RAG)',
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
    quizzes_enabled: false,
    ai_enabled: true,
  },
};

const READY_DOCS: DocumentItem[] = [
  {
    id: 'doc-bio',
    title: 'Cell Biology',
    original_filename: 'cell_biology.pdf',
    size_bytes: 4096,
    page_count: 12,
    status: 'ready',
    failure_code: null,
    failure_message: null,
    warning: null,
    chunk_count: 8,
    index_version: 'dev:d64:v1',
    created_at: '2026-12-29T11:00:00Z',
    updated_at: '2026-12-29T11:00:05Z',
  },
  {
    id: 'doc-chem',
    title: 'Organic Chemistry',
    original_filename: 'ochem.pdf',
    size_bytes: 5120,
    page_count: 20,
    status: 'ready',
    failure_code: null,
    failure_message: null,
    warning: null,
    chunk_count: 10,
    index_version: 'dev:d64:v1',
    created_at: '2026-12-29T11:05:00Z',
    updated_at: '2026-12-29T11:05:05Z',
  },
];

function setupChatApp(initialRoute: string, options: { failFirstSend?: boolean } = {}) {
  apiClient.setAccessToken('jwt-token');
  let conversations: Record<string, ConversationDetail> = {};
  let sendAttempts = 0;

  if (!URL.createObjectURL) {
    URL.createObjectURL = vi.fn(() => 'blob:mock-pdf-url');
  } else {
    vi.spyOn(URL, 'createObjectURL').mockReturnValue('blob:mock-pdf-url');
  }
  if (!URL.revokeObjectURL) {
    URL.revokeObjectURL = vi.fn();
  } else {
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => {});
  }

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
    if (url.includes('/v1/documents/') && url.endsWith('/file')) {
      return new Response(new Blob(['%PDF-1.4\n'], { type: 'application/pdf' }), {
        status: 200,
        headers: { 'content-type': 'application/pdf' },
      });
    }
    if (url.includes('/v1/documents')) {
      return new Response(
        JSON.stringify({ items: READY_DOCS, total: READY_DOCS.length, limit: 100, offset: 0 }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      );
    }

    if (url.endsWith('/v1/conversations') || url.includes('/v1/conversations?')) {
      if (method === 'POST') {
        const body = JSON.parse(String(init?.body)) as { document_ids: string[]; title?: string };
        const docs = READY_DOCS.filter((d) => body.document_ids.includes(d.id)).map((d) => ({
          id: d.id,
          title: d.title,
          status: d.status,
          page_count: d.page_count,
          is_deleted: false,
        }));
        const firstDocTitle = docs[0]?.title ?? 'Study Chat';
        const created: ConversationDetail = {
          id: 'conv-1',
          title: body.title || `${firstDocTitle} + ${Math.max(0, docs.length - 1)} more`,
          documents: docs,
          messages: [],
          created_at: '2026-12-29T12:00:00Z',
          updated_at: '2026-12-29T12:00:00Z',
        };
        conversations[created.id] = created;
        return new Response(JSON.stringify(created), {
          status: 201,
          headers: { 'content-type': 'application/json' },
        });
      }

      const summaries: ConversationSummary[] = Object.values(conversations).map((c) => {
        const lastMessage = c.messages[c.messages.length - 1];
        return {
          id: c.id,
          title: c.title,
          documents: c.documents,
          message_count: c.messages.length,
          last_message_preview: lastMessage ? lastMessage.content : null,
          created_at: c.created_at,
          updated_at: c.updated_at,
        };
      });
      return new Response(
        JSON.stringify({ items: summaries, total: summaries.length, limit: 50, offset: 0 }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      );
    }

    if (url.includes('/v1/conversations/conv-1/messages') && method === 'POST') {
      sendAttempts += 1;
      if (options.failFirstSend && sendAttempts === 1) {
        return new Response(
          JSON.stringify({
            error: {
              code: 'service_unavailable',
              message: 'LLM temporarily unavailable.',
            },
          }),
          { status: 503, headers: { 'content-type': 'application/json' } }
        );
      }

      const payload = JSON.parse(String(init?.body)) as {
        question: string;
        client_request_id: string;
      };
      const userMsg: MessageItem = {
        id: `u-${sendAttempts}`,
        conversation_id: 'conv-1',
        role: 'user',
        content: payload.question,
        status: 'completed',
        reply_to_id: null,
        client_request_id: payload.client_request_id,
        created_at: '2026-12-29T12:01:00Z',
        citations: [],
      };
      const assistantMsg: MessageItem = {
        id: `a-${sendAttempts}`,
        conversation_id: 'conv-1',
        role: 'assistant',
        content: 'Mitochondria synthesize ATP [S1 — Cell Biology, p. 4].',
        status: 'completed',
        reply_to_id: userMsg.id,
        client_request_id: null,
        created_at: '2026-12-29T12:01:01Z',
        citations: [
          {
            id: 'cit-1',
            ordinal: 1,
            document_id: 'doc-bio',
            document_title: 'Cell Biology',
            source_chunk_id: 'chunk-1',
            page_number: 4,
            snippet: 'Mitochondria generate ATP on the inner cristae.',
            source_unavailable: false,
          },
        ],
      };
      const existingConv = conversations['conv-1'];
      if (!existingConv) {
        return new Response(
          JSON.stringify({ error: { code: 'not_found', message: 'Not found' } }),
          { status: 404, headers: { 'content-type': 'application/json' } }
        );
      }
      const updatedConv: ConversationDetail = {
        ...existingConv,
        messages: [...existingConv.messages, userMsg, assistantMsg],
      };
      conversations['conv-1'] = updatedConv;
      return new Response(
        JSON.stringify({
          conversation_id: 'conv-1',
          conversation_title: updatedConv.title,
          user_message: userMsg,
          assistant_message: assistantMsg,
          deduplicated: false,
        }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      );
    }

    if (url.endsWith('/v1/conversations/conv-1')) {
      if (method === 'DELETE') {
        const next = { ...conversations };
        delete next['conv-1'];
        conversations = next;
        return new Response(JSON.stringify({ id: 'conv-1', status: 'deleted' }), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        });
      }
      if (conversations['conv-1']) {
        return new Response(JSON.stringify(conversations['conv-1']), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        });
      }
      return new Response(
        JSON.stringify({ error: { code: 'not_found', message: 'Not found' } }),
        { status: 404, headers: { 'content-type': 'application/json' } }
      );
    }

    return new Response('{}', { status: 404 });
  });

  const queryClient = createAppQueryClient({ retry: false });
  return {
    getSendAttempts: () => sendAttempts,
    ...render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <AuthProvider>
            <MemoryRouter initialEntries={[initialRoute]}>
              <AppRoutes />
            </MemoryRouter>
          </AuthProvider>
        </ToastProvider>
      </QueryClientProvider>
    ),
  };
}

describe('M4 Multi-PDF Chat, Citations, PDF Navigation, and History', () => {
  afterEach(() => {
    apiClient.setAccessToken(null);
    vi.restoreAllMocks();
  });

  it('creates multi-PDF conversation, sends question with retry, renders citation & opens PDF page', async () => {
    const user = userEvent.setup();
    const { getSendAttempts } = setupChatApp('/chat/new', { failFirstSend: true });

    // Select 2 Ready PDFs in Document Selector modal
    await user.click(await screen.findByRole('button', { name: /Select Ready PDFs/i }));
    await user.click(await screen.findByRole('checkbox', { name: /Cell Biology/i }));
    await user.click(screen.getByRole('checkbox', { name: /Organic Chemistry/i }));
    expect(screen.getByText('2 / 5 selected')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Start Conversation' }));
    expect(await screen.findByText(/Cell Biology/i)).toBeInTheDocument();

    // Ask question -> first attempt returns 503 -> Retry succeeds
    const input = screen.getByLabelText('Ask a question about your selected PDFs');
    await user.type(input, 'Where is ATP synthesized?');
    await user.click(screen.getByRole('button', { name: 'Send' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      /LLM temporarily unavailable/i
    );
    await user.click(screen.getByRole('button', { name: 'Retry' }));
    expect(getSendAttempts()).toBe(2);

    expect(await screen.findByText(/Mitochondria synthesize ATP/i)).toBeInTheDocument();

    // Clicking citation opens PDF viewer at physical page 4
    const citationBtn = screen.getByRole('button', { name: /Cell Biology.*p\. 4/i });
    await user.click(citationBtn);

    const pdfIframe = await screen.findByTitle('Cell Biology - Page 4');
    expect(pdfIframe).toHaveAttribute('src', 'blob:mock-pdf-url#page=4');
    expect(screen.getAllByText(/Page 4/i).length).toBeGreaterThanOrEqual(1);

    const backBtn = screen.queryByRole('button', { name: /Back to chat/i });
    if (backBtn) {
      await user.click(backBtn);
    }

    // Navigate to History and delete conversation cleanly
    await user.click(screen.getByRole('link', { name: 'History' }));
    expect(await screen.findByText(/1 saved conversation/i)).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Delete/i }));
    expect(screen.getByRole('dialog', { name: 'Delete conversation?' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Delete permanently' }));
    expect(await screen.findByText(/No conversation history yet/i)).toBeInTheDocument();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:mock-pdf-url');
  });

  it('redirects unauthenticated /chat/new visitors to /login', async () => {
    apiClient.setAccessToken(null);
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/v1/system/status')) {
        return new Response(JSON.stringify(MOCK_STATUS), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        });
      }
      return new Response(
        JSON.stringify({ error: { code: 'unauthorized', message: 'Not signed in' } }),
        { status: 401, headers: { 'content-type': 'application/json' } }
      );
    });

    const queryClient = createAppQueryClient({ retry: false });
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <AuthProvider>
            <MemoryRouter initialEntries={['/chat/new']}>
              <AppRoutes />
            </MemoryRouter>
          </AuthProvider>
        </ToastProvider>
      </QueryClientProvider>
    );

    expect(
      await screen.findByRole('heading', { name: /Sign in to StudyMind AI/i })
    ).toBeInTheDocument();
  });
});

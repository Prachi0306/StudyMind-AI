import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '@/App';
import { ToastProvider } from '@/components/ui/Toast';
import { setAccessToken } from '@/lib/api/client';
import type { AuthUser, SystemStatus } from '@/lib/api/types';
import { AuthProvider } from '@/lib/auth/AuthContext';
import { createAppQueryClient } from '@/lib/queryClient';

const MOCK_USER: AuthUser = {
  id: '00000000-0000-0000-0000-000000000001',
  email: 'student@example.edu',
  created_at: '2026-12-29T10:00:00Z',
};

const MOCK_STATUS: SystemStatus = {
  service: 'StudyMind AI',
  version: '0.5.0',
  milestone: 'M5 Quiz Generation & Scoring',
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

function renderRoute(route: string) {
  setAccessToken('test-access-token');
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
    const url = typeof input === 'string' ? input : input.toString();
    if (url.includes('/v1/auth/me')) {
      return new Response(JSON.stringify(MOCK_USER), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    }
    if (url.includes('/v1/documents')) {
      return new Response(
        JSON.stringify({ items: [], total: 0, limit: 50, offset: 0 }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      );
    }
    if (url.includes('/v1/conversations')) {
      return new Response(
        JSON.stringify({ items: [], total: 0, limit: 30, offset: 0 }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      );
    }
    if (url.includes('/v1/quizzes')) {
      return new Response(
        JSON.stringify({ items: [], total: 0, limit: 30, offset: 0 }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      );
    }
    if (url.includes('/v1/flashcards/progress')) {
      return new Response(
        JSON.stringify({
          total_decks: 0,
          total_cards: 0,
          due_today: 0,
          reviewed_today: 0,
          total_reviews: 0,
          upcoming_7_days: 0,
          review_activity: [],
        }),
        { status: 200, headers: { 'content-type': 'application/json' } }
      );
    }
    return new Response(JSON.stringify(MOCK_STATUS), {
      status: 200,
      headers: { 'content-type': 'application/json' },
    });
  });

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

describe('Page behaviors and honest M1-M3 boundaries', () => {
  afterEach(() => {
    setAccessToken(null);
    vi.restoreAllMocks();
  });

  it('DocumentsPage rejects non-PDF and empty files before upload', async () => {
    const user = userEvent.setup({ applyAccept: false });
    renderRoute('/documents');

    const input = await screen.findByLabelText('Select a PDF file to upload');

    const badFile = new File(['hello'], 'notes.txt', { type: 'text/plain' });
    await user.upload(input, badFile);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      /Only PDF files are accepted by StudyMind AI/i
    );

    const emptyPdf = new File([], 'empty.pdf', { type: 'application/pdf' });
    await user.upload(input, emptyPdf);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      /Selected PDF file is empty/i
    );
  });

  it('ChatWorkspacePage updates character count, opens citation view, and disables Send without active thread', async () => {
    const user = userEvent.setup();
    renderRoute('/chat/new');

    const textarea = await screen.findByLabelText(
      'Ask a question about your selected PDFs'
    );
    await user.type(textarea, 'Explain backpropagation');
    expect(screen.getByText('23 / 2000 characters')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Send' })).toBeDisabled();

    await user.click(screen.getByRole('button', { name: /Citations & PDF/i }));
    expect(
      screen.getByRole('dialog', { name: 'Citations and PDF viewer' })
    ).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /Back to chat/i }));
    expect(
      screen.queryByRole('dialog', { name: 'Citations and PDF viewer' })
    ).not.toBeInTheDocument();
  });

  it('QuizCenterPage switches Easy/Medium/Hard selection and keeps Generate disabled with 0 docs', async () => {
    const user = userEvent.setup();
    renderRoute('/quizzes');

    const hardRadio = await screen.findByRole('radio', { name: /Hard/i });
    await user.click(hardRadio);
    expect(hardRadio).toHaveAttribute('aria-checked', 'true');
    expect(screen.getByRole('button', { name: 'Generate Quiz' })).toBeDisabled();
  });

  it('SettingsPage displays live server limits, account session info, and refreshes status', async () => {
    const user = userEvent.setup();
    renderRoute('/settings');

    expect(await screen.findByText('100 pages')).toBeInTheDocument();
    expect(screen.getByText('30 / day')).toBeInTheDocument();
    expect(screen.getByText('Rotating Cookie + In-Memory JWT')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Refresh Status' }));
    expect(await screen.findByText('Backend status refreshed')).toBeInTheDocument();
  });
});

import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '@/App';
import { ToastProvider } from '@/components/ui/Toast';
import type { SystemStatus } from '@/lib/api/types';
import { createAppQueryClient } from '@/lib/queryClient';

const MOCK_STATUS: SystemStatus = {
  service: 'StudyMind AI',
  version: '0.1.0',
  milestone: 'M1 Foundation',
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
    auth_enabled: false,
    documents_enabled: false,
    chat_enabled: false,
    quizzes_enabled: false,
    ai_enabled: false,
  },
};

function renderApp(initialRoute = '/', retry: boolean | number = false) {
  const queryClient = createAppQueryClient({ retry });
  return render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <MemoryRouter initialEntries={[initialRoute]}>
          <AppRoutes />
        </MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>
  );
}

describe('AppShell & Navigation', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders connected API badge and navigates between all primary sections', async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () =>
      new Response(JSON.stringify(MOCK_STATUS), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      })
    );

    renderApp('/');

    expect(
      await screen.findByRole('heading', { name: 'Welcome to StudyMind AI' })
    ).toBeInTheDocument();
    expect(await screen.findByText('API Connected')).toBeInTheDocument();

    await user.click(screen.getByRole('link', { name: 'My Documents' }));
    expect(
      await screen.findByRole('heading', { name: 'My Documents' })
    ).toBeInTheDocument();

    await user.click(screen.getByRole('link', { name: 'AI Chat' }));
    expect(
      await screen.findByRole('heading', { name: 'AI Study Chat' })
    ).toBeInTheDocument();

    await user.click(screen.getByRole('link', { name: 'Quiz Center' }));
    expect(
      await screen.findByRole('heading', { name: 'Quiz Center' })
    ).toBeInTheDocument();

    await user.click(screen.getByRole('link', { name: 'History' }));
    expect(
      await screen.findByRole('heading', { name: 'History' })
    ).toBeInTheDocument();

    await user.click(screen.getByRole('link', { name: 'Settings' }));
    expect(
      await screen.findByRole('heading', { name: 'Settings' })
    ).toBeInTheDocument();
  });

  it('opens and closes responsive mobile navigation drawer', async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () =>
      new Response(JSON.stringify(MOCK_STATUS), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      })
    );

    renderApp('/');
    const menuBtn = screen.getByRole('button', { name: 'Open navigation menu' });
    await user.click(menuBtn);

    const drawer = screen.getByRole('dialog', { name: 'Mobile navigation' });
    expect(drawer).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Close navigation menu' }));
    expect(
      screen.queryByRole('dialog', { name: 'Mobile navigation' })
    ).not.toBeInTheDocument();
  });

  it('shows honest error state when backend is offline', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'));

    renderApp('/');
    expect(
      await screen.findByText('Backend connection unavailable')
    ).toBeInTheDocument();
    expect(screen.getByText('API Offline')).toBeInTheDocument();
  });
});

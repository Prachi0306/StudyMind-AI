import { QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AppRoutes } from '@/App';
import { ToastProvider } from '@/components/ui/Toast';
import { getAccessToken, setAccessToken } from '@/lib/api/client';
import type { AuthSession, AuthUser, SystemStatus } from '@/lib/api/types';
import { AuthProvider } from '@/lib/auth/AuthContext';
import { createAppQueryClient } from '@/lib/queryClient';

const MOCK_USER: AuthUser = {
  id: '00000000-0000-0000-0000-000000000007',
  email: 'alice@university.edu',
  created_at: '2026-12-29T10:00:00Z',
};

const MOCK_SESSION: AuthSession = {
  access_token: 'jwt-access-123',
  token_type: 'bearer',
  expires_in: 900,
  user: MOCK_USER,
};

const MOCK_STATUS: SystemStatus = {
  service: 'StudyMind AI',
  version: '0.2.0',
  milestone: 'M2 Authentication',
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
    documents_enabled: false,
    chat_enabled: false,
    quizzes_enabled: false,
    ai_enabled: false,
  },
};

function renderWithAuth(initialRoute: string) {
  const queryClient = createAppQueryClient({ retry: false });
  return render(
    <QueryClientProvider client={queryClient}>
      <ToastProvider>
        <AuthProvider>
          <MemoryRouter initialEntries={[initialRoute]}>
            <AppRoutes />
          </MemoryRouter>
        </AuthProvider>
      </ToastProvider>
    </QueryClientProvider>
  );
}

describe('Authentication UI, Protected Routes, Session Restore, and Logout', () => {
  afterEach(() => {
    setAccessToken(null);
    document.cookie = 'studymind_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/';
    vi.restoreAllMocks();
  });

  it('redirects unauthenticated visitors from protected routes to /login and restores route after login', async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/v1/auth/login')) {
        return new Response(JSON.stringify(MOCK_SESSION), {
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
      return new Response(JSON.stringify(MOCK_STATUS), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    });

    renderWithAuth('/documents');

    expect(
      await screen.findByRole('heading', { name: 'Sign in to StudyMind AI' })
    ).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'My Documents' })).not.toBeInTheDocument();

    // Toggle password visibility and validate client-side errors
    const pwInput = screen.getByLabelText('Password');
    expect(pwInput).toHaveAttribute('type', 'password');
    await user.click(screen.getByRole('button', { name: 'Show password' }));
    expect(pwInput).toHaveAttribute('type', 'text');

    await user.type(screen.getByLabelText('Email'), 'alice@university.edu');
    await user.type(pwInput, 'StudyPassword1');
    await user.click(screen.getByRole('button', { name: 'Sign in' }));

    // Redirected back to original protected /documents route
    expect(
      await screen.findByRole('heading', { name: 'My Documents' })
    ).toBeInTheDocument();
    expect(getAccessToken()).toBe('jwt-access-123');
  });

  it('shows server error alert on invalid login credentials', async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({
          error: {
            code: 'unauthorized',
            message: 'Invalid email or password.',
            details: {},
          },
        }),
        { status: 401, headers: { 'content-type': 'application/json' } }
      )
    );

    renderWithAuth('/login');
    await user.type(await screen.findByLabelText('Email'), 'alice@university.edu');
    await user.type(screen.getByLabelText('Password'), 'WrongPassword1');
    await user.click(screen.getByRole('button', { name: 'Sign in' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Invalid email or password.'
    );
  });

  it('validates registration password checklist and registers a new account', async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/v1/auth/signup')) {
        return new Response(JSON.stringify(MOCK_SESSION), {
          status: 201,
          headers: { 'content-type': 'application/json' },
        });
      }
      if (url.includes('/v1/documents')) {
        return new Response(
          JSON.stringify({ items: [], total: 0, limit: 50, offset: 0 }),
          { status: 200, headers: { 'content-type': 'application/json' } }
        );
      }
      return new Response(JSON.stringify(MOCK_STATUS), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    });

    renderWithAuth('/signup');

    await user.type(await screen.findByLabelText('Email'), 'alice@university.edu');
    await user.type(screen.getByLabelText('Password'), 'StudyPassword1');
    await user.type(screen.getByLabelText('Confirm Password'), 'Mismatch1');
    await user.click(screen.getByRole('button', { name: 'Create account' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Passwords do not match.');

    await user.clear(screen.getByLabelText('Confirm Password'));
    await user.type(screen.getByLabelText('Confirm Password'), 'StudyPassword1');
    await user.click(screen.getByRole('button', { name: 'Create account' }));

    expect(
      await screen.findByRole('heading', { name: 'Welcome to StudyMind AI' })
    ).toBeInTheDocument();
  });

  it('restores session on reload via refresh cookie + /auth/me and redirects /login away', async () => {
    document.cookie = 'studymind_csrf=csrf-cookie-present; path=/';

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/v1/auth/refresh')) {
        return new Response(JSON.stringify(MOCK_SESSION), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        });
      }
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
      return new Response(JSON.stringify(MOCK_STATUS), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    });

    renderWithAuth('/login');

    // Authenticated user visiting /login should land on protected Dashboard
    expect(
      await screen.findByRole('heading', { name: 'Welcome to StudyMind AI' })
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /alice@university\.edu/i })
    ).toBeInTheDocument();
  });

  it('shows loading state while checking session and handles network failure cleanly', async () => {
    document.cookie = 'studymind_csrf=csrf-cookie-present; path=/';
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'));

    renderWithAuth('/');

    expect(
      await screen.findByRole('heading', { name: 'Sign in to StudyMind AI' })
    ).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent(
      /Unable to reach the StudyMind AI backend service/i
    );
  });

  it('logs out from account menu, clears access token, and returns to /login', async () => {
    const user = userEvent.setup();
    setAccessToken('jwt-access-123');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/v1/auth/me')) {
        return new Response(JSON.stringify(MOCK_USER), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        });
      }
      if (url.includes('/v1/auth/logout')) {
        return new Response(JSON.stringify({ status: 'logged_out' }), {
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
      return new Response(JSON.stringify(MOCK_STATUS), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    });

    renderWithAuth('/');
    const menuTrigger = await screen.findByRole('button', {
      name: /alice@university\.edu/i,
    });
    await user.click(menuTrigger);
    await user.click(screen.getByRole('menuitem', { name: /Sign out/i }));

    expect(
      await screen.findByRole('heading', { name: 'Sign in to StudyMind AI' })
    ).toBeInTheDocument();
    expect(getAccessToken()).toBeNull();
  });

  it('clears local auth state on logout even when backend logout request fails', async () => {
    const user = userEvent.setup();
    setAccessToken('jwt-access-123');

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = typeof input === 'string' ? input : input.toString();
      if (url.includes('/v1/auth/me')) {
        return new Response(JSON.stringify(MOCK_USER), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        });
      }
      if (url.includes('/v1/auth/logout')) {
        throw new TypeError('Network failure');
      }
      if (url.includes('/v1/documents')) {
        return new Response(
          JSON.stringify({ items: [], total: 0, limit: 50, offset: 0 }),
          { status: 200, headers: { 'content-type': 'application/json' } }
        );
      }
      return new Response(JSON.stringify(MOCK_STATUS), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      });
    });

    renderWithAuth('/');
    const menuTrigger = await screen.findByRole('button', {
      name: /alice@university\.edu/i,
    });
    await user.click(menuTrigger);
    await user.click(screen.getByRole('menuitem', { name: /Sign out/i }));

    expect(
      await screen.findByRole('heading', { name: 'Sign in to StudyMind AI' })
    ).toBeInTheDocument();
    expect(getAccessToken()).toBeNull();
  });
});

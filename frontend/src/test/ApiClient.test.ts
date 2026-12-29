import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  ApiClientError,
  apiRequest,
  coordinateTokenRefresh,
  getAccessToken,
  registerAuthHandlers,
  setAccessToken,
} from '@/lib/api/client';

describe('API Client', () => {
  afterEach(() => {
    setAccessToken(null);
    document.cookie = 'studymind_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/';
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it('parses JSON response and attaches in-memory bearer token', async () => {
    setAccessToken('mem-token-123');
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ status: 'ok' }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      })
    );

    const data = await apiRequest<{ status: string }>('/v1/system/status');

    expect(data.status).toBe('ok');
    expect(getAccessToken()).toBe('mem-token-123');
    const callInit = fetchMock.mock.calls[0]?.[1];
    const headers = new Headers(callInit?.headers);
    expect(headers.get('Authorization')).toBe('Bearer mem-token-123');
  });

  it('normalizes FastAPI error envelope into ApiClientError', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({
          error: {
            code: 'not_found',
            message: 'Document not found.',
            details: {},
          },
        }),
        {
          status: 404,
          headers: { 'content-type': 'application/json' },
        }
      )
    );

    await expect(apiRequest('/v1/documents/123')).rejects.toMatchObject({
      name: 'ApiClientError',
      status: 404,
      code: 'not_found',
      message: 'Document not found.',
    });
  });

  it('normalizes network failures cleanly', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'));

    await expect(apiRequest('/v1/system/status')).rejects.toBeInstanceOf(
      ApiClientError
    );
  });

  it('triggers onColdStart when request exceeds coldStartDelayMs', async () => {
    vi.useFakeTimers();
    const onColdStart = vi.fn();

    vi.spyOn(globalThis, 'fetch').mockImplementation(
      () =>
        new Promise((resolve) => {
          setTimeout(() => {
            resolve(
              new Response(JSON.stringify({ status: 'ok' }), {
                status: 200,
                headers: { 'content-type': 'application/json' },
              })
            );
          }, 3000);
        })
    );

    const promise = apiRequest('/v1/system/status', {
      onColdStart,
      coldStartDelayMs: 1000,
    });

    await vi.advanceTimersByTimeAsync(1100);
    expect(onColdStart).toHaveBeenCalledTimes(1);

    await vi.advanceTimersByTimeAsync(2000);
    await expect(promise).resolves.toEqual({ status: 'ok' });
  });

  it('shares one refresh call across concurrent 401 recoveries', async () => {
    const refreshFn = vi.fn(async () => 'new-access-token');

    const [a, b] = await Promise.all([
      coordinateTokenRefresh(refreshFn),
      coordinateTokenRefresh(refreshFn),
    ]);

    expect(refreshFn).toHaveBeenCalledTimes(1);
    expect(a).toBe('new-access-token');
    expect(b).toBe('new-access-token');
  });

  it('refreshes once on 401 and retries original request with new token', async () => {
    setAccessToken('expired-token');
    const onAuthFailure = vi.fn();
    registerAuthHandlers({
      onRefresh: async () => {
        setAccessToken('fresh-token');
        return 'fresh-token';
      },
      onAuthFailure,
    });

    const fetchMock = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            error: { code: 'unauthorized', message: 'Expired token', details: {} },
          }),
          { status: 401, headers: { 'content-type': 'application/json' } }
        )
      )
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ id: 'u1', email: 'student@example.edu' }), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        })
      );

    const user = await apiRequest<{ id: string; email: string }>('/v1/auth/me');
    expect(user.email).toBe('student@example.edu');
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(onAuthFailure).not.toHaveBeenCalled();

    const retryHeaders = new Headers(fetchMock.mock.calls[1]?.[1]?.headers);
    expect(retryHeaders.get('Authorization')).toBe('Bearer fresh-token');
  });

  it('attaches X-CSRF-Token from studymind_csrf cookie on POST requests', async () => {
    document.cookie = 'studymind_csrf=csrf-abc-123; path=/';
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(JSON.stringify({ status: 'logged_out' }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      })
    );

    await apiRequest('/v1/auth/logout', { method: 'POST', skipAuthRefresh: true });
    const headers = new Headers(fetchMock.mock.calls[0]?.[1]?.headers);
    expect(headers.get('X-CSRF-Token')).toBe('csrf-abc-123');
  });
});


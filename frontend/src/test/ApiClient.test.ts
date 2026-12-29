import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  ApiClientError,
  apiRequest,
  coordinateTokenRefresh,
  getAccessToken,
  setAccessToken,
} from '@/lib/api/client';

describe('API Client', () => {
  afterEach(() => {
    setAccessToken(null);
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
});


import type { ApiErrorEnvelope } from './types';

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(
    message: string,
    options: { status: number; code: string; details?: Record<string, unknown> }
  ) {
    super(message);
    this.name = 'ApiClientError';
    this.status = options.status;
    this.code = options.code;
    this.details = options.details ?? {};
  }
}

export interface RequestOptions extends Omit<RequestInit, 'body'> {
  body?: unknown;
  onColdStart?: () => void;
  coldStartDelayMs?: number;
}

// M2 readiness: keep access token strictly in memory (never localStorage/sessionStorage).
let inMemoryAccessToken: string | null = null;
let refreshPromise: Promise<string | null> | null = null;

export function setAccessToken(token: string | null): void {
  inMemoryAccessToken = token;
}

export function getAccessToken(): string | null {
  return inMemoryAccessToken;
}

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL;
  if (typeof configured === 'string' && configured.trim().length > 0) {
    return configured.replace(/\/+$/, '');
  }
  return '/api';
}

/**
 * Coordinates refresh calls so concurrent 401 responses share one refresh request (M2).
 */
export async function coordinateTokenRefresh(
  refreshFn: () => Promise<string | null>
): Promise<string | null> {
  if (!refreshPromise) {
    refreshPromise = refreshFn().finally(() => {
      refreshPromise = null;
    });
  }
  return refreshPromise;
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const {
    body,
    headers: customHeaders,
    onColdStart,
    coldStartDelayMs = 2500,
    ...fetchOptions
  } = options;

  const baseUrl = getApiBaseUrl();
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  const url = `${baseUrl}${normalizedPath}`;

  const headers = new Headers(customHeaders);
  if (body !== undefined && !(body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  if (inMemoryAccessToken && !headers.has('Authorization')) {
    headers.set('Authorization', `Bearer ${inMemoryAccessToken}`);
  }

  let coldStartTimer: ReturnType<typeof setTimeout> | undefined;
  if (onColdStart) {
    coldStartTimer = setTimeout(onColdStart, coldStartDelayMs);
  }

  let response: Response;
  try {
    response = await fetch(url, {
      ...fetchOptions,
      credentials: 'include',
      headers,
      body:
        body === undefined
          ? undefined
          : body instanceof FormData
            ? body
            : JSON.stringify(body),
    });
  } catch {
    throw new ApiClientError(
      'Unable to reach the StudyMind AI backend service. Check that the API server is running.',
      { status: 0, code: 'network_error' }
    );
  } finally {
    if (coldStartTimer !== undefined) {
      clearTimeout(coldStartTimer);
    }
  }

  const contentType = response.headers.get('content-type') || '';
  const isJson = contentType.includes('application/json');
  const parsed: unknown = isJson ? await response.json().catch(() => null) : null;

  if (!response.ok) {
    const envelope = parsed as Partial<ApiErrorEnvelope> | null;
    const errorCode = envelope?.error?.code || `http_${response.status}`;
    const errorMessage =
      envelope?.error?.message || `Request failed with status ${response.status}.`;
    const details = envelope?.error?.details ?? {};
    throw new ApiClientError(errorMessage, {
      status: response.status,
      code: errorCode,
      details,
    });
  }

  return parsed as T;
}

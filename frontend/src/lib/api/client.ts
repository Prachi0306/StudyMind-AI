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
  skipAuthRefresh?: boolean;
}

// Keep access token strictly in memory (never localStorage/sessionStorage).
let inMemoryAccessToken: string | null = null;
let refreshPromise: Promise<string | null> | null = null;
let refreshHandler: (() => Promise<string | null>) | null = null;
let authFailureHandler: (() => void) | null = null;

export function setAccessToken(token: string | null): void {
  inMemoryAccessToken = token;
}

export function getAccessToken(): string | null {
  return inMemoryAccessToken;
}

export function registerAuthHandlers(handlers: {
  onRefresh: () => Promise<string | null>;
  onAuthFailure: () => void;
}): void {
  refreshHandler = handlers.onRefresh;
  authFailureHandler = handlers.onAuthFailure;
}

export function getCookieValue(name: string): string | null {
  if (typeof document === 'undefined' || !document.cookie) {
    return null;
  }
  const encodedPrefix = `${encodeURIComponent(name)}=`;
  const parts = document.cookie.split(';');
  for (const part of parts) {
    const trimmed = part.trim();
    if (trimmed.startsWith(encodedPrefix)) {
      return decodeURIComponent(trimmed.slice(encodedPrefix.length));
    }
  }
  return null;
}

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL;
  if (typeof configured === 'string' && configured.trim().length > 0) {
    return configured.replace(/\/+$/, '');
  }
  return '/api';
}

/**
 * Coordinates refresh calls so concurrent 401 responses share one refresh request.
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

export async function apiRequest<T>(
  path: string,
  options: RequestOptions = {},
  hasRetried = false
): Promise<T> {
  const {
    body,
    headers: customHeaders,
    onColdStart,
    coldStartDelayMs = 2500,
    skipAuthRefresh = false,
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

  const method = (fetchOptions.method || 'GET').toUpperCase();
  if (method !== 'GET' && method !== 'HEAD' && !headers.has('X-CSRF-Token')) {
    const csrfToken = getCookieValue('studymind_csrf');
    if (csrfToken) {
      headers.set('X-CSRF-Token', csrfToken);
    }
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

  if (
    response.status === 401 &&
    !hasRetried &&
    !skipAuthRefresh &&
    refreshHandler !== null
  ) {
    const nextToken = await coordinateTokenRefresh(refreshHandler);
    if (nextToken) {
      const retryHeaders = new Headers(customHeaders);
      retryHeaders.set('Authorization', `Bearer ${nextToken}`);
      return apiRequest<T>(
        path,
        { ...options, headers: retryHeaders },
        true
      );
    }
    setAccessToken(null);
    authFailureHandler?.();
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

export async function fetchAuthorizedBlob(
  path: string,
  options: { signal?: AbortSignal } = {},
  hasRetried = false
): Promise<Blob> {
  const baseUrl = getApiBaseUrl();
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  const url = `${baseUrl}${normalizedPath}`;

  const headers = new Headers();
  if (inMemoryAccessToken) {
    headers.set('Authorization', `Bearer ${inMemoryAccessToken}`);
  }

  let response: Response;
  try {
    response = await fetch(url, {
      method: 'GET',
      credentials: 'include',
      headers,
      signal: options.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw err;
    }
    throw new ApiClientError(
      'Unable to load the requested PDF file from the backend service.',
      { status: 0, code: 'network_error' }
    );
  }

  if (response.status === 401 && !hasRetried && refreshHandler !== null) {
    const nextToken = await coordinateTokenRefresh(refreshHandler);
    if (nextToken) {
      return fetchAuthorizedBlob(path, options, true);
    }
    setAccessToken(null);
    authFailureHandler?.();
  }

  if (!response.ok) {
    const isJson = (response.headers.get('content-type') || '').includes('application/json');
    const parsed = (isJson ? await response.json().catch(() => null) : null) as
      | Partial<ApiErrorEnvelope>
      | null;
    throw new ApiClientError(
      parsed?.error?.message || `Unable to open PDF (status ${response.status}).`,
      {
        status: response.status,
        code: parsed?.error?.code || `http_${response.status}`,
        details: parsed?.error?.details ?? {},
      }
    );
  }

  return response.blob();
}

export function uploadFormDataWithProgress<T>(
  path: string,
  formData: FormData,
  options: { onProgress?: (percent: number) => void } = {},
  hasRetried = false
): Promise<T> {
  const baseUrl = getApiBaseUrl();
  const normalizedPath = path.startsWith('/') ? path : `/${path}`;
  const url = `${baseUrl}${normalizedPath}`;

  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', url, true);
    xhr.withCredentials = true;

    if (inMemoryAccessToken) {
      xhr.setRequestHeader('Authorization', `Bearer ${inMemoryAccessToken}`);
    }
    const csrfToken = getCookieValue('studymind_csrf');
    if (csrfToken) {
      xhr.setRequestHeader('X-CSRF-Token', csrfToken);
    }

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) {
        const percent = Math.min(100, Math.round((event.loaded / event.total) * 100));
        options.onProgress?.(percent);
      }
    };

    xhr.onerror = () => {
      reject(
        new ApiClientError(
          'Unable to reach the StudyMind AI backend service. Check that the API server is running.',
          { status: 0, code: 'network_error' }
        )
      );
    };

    xhr.onload = async () => {
      if (xhr.status === 401 && !hasRetried && refreshHandler !== null) {
        const nextToken = await coordinateTokenRefresh(refreshHandler);
        if (nextToken) {
          uploadFormDataWithProgress<T>(path, formData, options, true).then(resolve, reject);
          return;
        }
        setAccessToken(null);
        authFailureHandler?.();
      }

      let parsed: unknown = null;
      try {
        parsed = xhr.responseText ? JSON.parse(xhr.responseText) : null;
      } catch {
        parsed = null;
      }

      if (xhr.status < 200 || xhr.status >= 300) {
        const envelope = parsed as Partial<ApiErrorEnvelope> | null;
        reject(
          new ApiClientError(
            envelope?.error?.message || `Upload failed with status ${xhr.status}.`,
            {
              status: xhr.status,
              code: envelope?.error?.code || `http_${xhr.status}`,
              details: envelope?.error?.details ?? {},
            }
          )
        );
        return;
      }

      options.onProgress?.(100);
      resolve(parsed as T);
    };

    xhr.send(formData);
  });
}

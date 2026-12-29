import { useQueryClient } from '@tanstack/react-query';
import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import {
  fetchCurrentUser,
  loginRequest,
  logoutRequest,
  refreshSessionRequest,
  signupRequest,
} from '@/lib/api/auth';
import {
  ApiClientError,
  coordinateTokenRefresh,
  getAccessToken,
  getCookieValue,
  registerAuthHandlers,
  setAccessToken,
} from '@/lib/api/client';
import type { AuthUser, LoginPayload, SignupPayload } from '@/lib/api/types';
import { AuthContext, type AuthStatus } from './useAuth';

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<AuthStatus>('checking');
  const [user, setUser] = useState<AuthUser | null>(null);
  const [isWakingUp, setIsWakingUp] = useState(false);
  const [sessionError, setSessionError] = useState<string | null>(null);
  const [explicitLogout, setExplicitLogout] = useState(false);

  const performTokenRefresh = useCallback(async (): Promise<string | null> => {
    try {
      const session = await refreshSessionRequest(() => setIsWakingUp(true));
      setAccessToken(session.access_token);
      setUser(session.user);
      setStatus('authenticated');
      setSessionError(null);
      return session.access_token;
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 0) {
        setSessionError(err.message);
      }
      return null;
    } finally {
      setIsWakingUp(false);
    }
  }, []);

  const handleAuthFailure = useCallback(() => {
    setAccessToken(null);
    setUser(null);
    setStatus('unauthenticated');
    queryClient.clear();
  }, [queryClient]);

  useEffect(() => {
    registerAuthHandlers({
      onRefresh: performTokenRefresh,
      onAuthFailure: handleAuthFailure,
    });
  }, [performTokenRefresh, handleAuthFailure]);

  const restoreSession = useCallback(async () => {
    setStatus('checking');
    setSessionError(null);
    setIsWakingUp(false);

    try {
      if (getAccessToken()) {
        const currentUser = await fetchCurrentUser();
        setUser(currentUser);
        setStatus('authenticated');
        return;
      }

      if (!getCookieValue('studymind_csrf')) {
        setUser(null);
        setStatus('unauthenticated');
        return;
      }

      const nextToken = await coordinateTokenRefresh(performTokenRefresh);
      if (!nextToken) {
        setAccessToken(null);
        setUser(null);
        setStatus('unauthenticated');
        return;
      }

      const currentUser = await fetchCurrentUser();
      setUser(currentUser);
      setStatus('authenticated');
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 0) {
        setSessionError(err.message);
      }
      setAccessToken(null);
      setUser(null);
      setStatus('unauthenticated');
    } finally {
      setIsWakingUp(false);
    }
  }, [performTokenRefresh]);

  useEffect(() => {
    void restoreSession();
  }, [restoreSession]);

  const login = useCallback(
    async (payload: LoginPayload) => {
      const session = await loginRequest(payload);
      setAccessToken(session.access_token);
      setUser(session.user);
      setStatus('authenticated');
      setSessionError(null);
      setExplicitLogout(false);
      queryClient.clear();
    },
    [queryClient]
  );

  const signup = useCallback(
    async (payload: SignupPayload) => {
      const session = await signupRequest(payload);
      setAccessToken(session.access_token);
      setUser(session.user);
      setStatus('authenticated');
      setSessionError(null);
      setExplicitLogout(false);
      queryClient.clear();
    },
    [queryClient]
  );

  const logout = useCallback(async () => {
    setExplicitLogout(true);
    try {
      await logoutRequest();
    } catch {
      // Even if network/revocation fails transiently, clear client session immediately.
    } finally {
      setAccessToken(null);
      setUser(null);
      setStatus('unauthenticated');
      setSessionError(null);
      queryClient.clear();
    }
  }, [queryClient]);

  const value = useMemo(
    () => ({
      status,
      user,
      isWakingUp,
      sessionError,
      explicitLogout,
      login,
      signup,
      logout,
      retrySessionRestore: restoreSession,
    }),
    [
      status,
      user,
      isWakingUp,
      sessionError,
      explicitLogout,
      login,
      signup,
      logout,
      restoreSession,
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

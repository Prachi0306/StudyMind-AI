import { apiRequest } from './client';
import type {
  AuthSession,
  AuthUser,
  LoginPayload,
  LogoutResponse,
  SignupPayload,
} from './types';

export function signupRequest(payload: SignupPayload): Promise<AuthSession> {
  return apiRequest<AuthSession>('/v1/auth/signup', {
    method: 'POST',
    body: payload,
    skipAuthRefresh: true,
  });
}

export function loginRequest(payload: LoginPayload): Promise<AuthSession> {
  return apiRequest<AuthSession>('/v1/auth/login', {
    method: 'POST',
    body: payload,
    skipAuthRefresh: true,
  });
}

export function refreshSessionRequest(onColdStart?: () => void): Promise<AuthSession> {
  return apiRequest<AuthSession>('/v1/auth/refresh', {
    method: 'POST',
    onColdStart,
    skipAuthRefresh: true,
  });
}

export function logoutRequest(): Promise<LogoutResponse> {
  return apiRequest<LogoutResponse>('/v1/auth/logout', {
    method: 'POST',
    skipAuthRefresh: true,
  });
}

export function fetchCurrentUser(): Promise<AuthUser> {
  return apiRequest<AuthUser>('/v1/auth/me');
}

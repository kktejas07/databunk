import { Platform } from 'react-native';

/**
 * Where the API lives.
 *
 * - Web (production): same origin — nginx proxies /api to the API container.
 * - Web (local dev): set EXPO_PUBLIC_API_URL=http://localhost:3000/api in
 *   apps/mobile/.env, or the browser will call /api on the Expo dev server.
 * - Native: localhost works on simulators only; use your machine's LAN IP or
 *   the deployed URL via EXPO_PUBLIC_API_URL.
 */
const fallback = Platform.select({
  web: '/api',
  default: 'http://localhost:3000/api',
});

export const API_BASE_URL = (process.env.EXPO_PUBLIC_API_URL?.trim() || fallback || '/api').replace(
  /\/+$/,
  '',
);

export class ApiError extends Error {
  readonly status?: number;

  constructor(message: string, status?: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

type ErrorBody = { error?: { code?: string; message?: string } };

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 12_000);

  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: {
        Accept: 'application/json',
        ...(init?.body ? { 'Content-Type': 'application/json' } : null),
        ...init?.headers,
      },
      signal: controller.signal,
    });

    const body = (await response.json().catch(() => null)) as (T & ErrorBody) | null;

    if (!response.ok) {
      throw new ApiError(
        body?.error?.message ?? 'Something went wrong. Please try again.',
        response.status,
      );
    }

    return body as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if ((error as { name?: string } | null)?.name === 'AbortError') {
      throw new ApiError('The request timed out. Please try again.');
    }
    throw new ApiError('Cannot reach the server. Please check your connection.');
  } finally {
    clearTimeout(timeout);
  }
}

export type WaitlistStats = { count: number };

export type JoinResult = {
  status: 'joined' | 'already_joined';
  count: number;
};

export function fetchStats(): Promise<WaitlistStats> {
  return request<WaitlistStats>('/waitlist/stats', { method: 'GET' });
}

export function joinWaitlist(email: string): Promise<JoinResult> {
  return request<JoinResult>('/waitlist', {
    method: 'POST',
    body: JSON.stringify({ email, source: 'coming-soon-web' }),
  });
}

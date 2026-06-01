import axios, { type AxiosError, type AxiosInstance } from 'axios';
import type {
  ReviewResponse,
  ReviewHistoryItem,
  ApiErrorPayload,
  AnalyticsData,
  TokenResponse,
  UserResponse,
} from '../types';

// ---------------------------------------------------------------------------
// Configuration
// ---------------------------------------------------------------------------

const BASE_URL = import.meta.env.VITE_API_BASE_URL ?? '';
const TIMEOUT_MS = 120_000;

export const TOKEN_KEY = 'ai_reviewer_token';
export const REFRESH_KEY = 'ai_reviewer_refresh_token';

// ---------------------------------------------------------------------------
// Typed API error
// ---------------------------------------------------------------------------

export class ApiError extends Error {
  readonly code: string | undefined;
  readonly status: number;

  constructor(message: string, code: string | undefined, status: number) {
    super(message);
    this.name = 'ApiError';
    this.code = code;
    this.status = status;
  }
}

// ---------------------------------------------------------------------------
// Axios instance
// ---------------------------------------------------------------------------

const client: AxiosInstance = axios.create({
  baseURL: BASE_URL,
  timeout: TIMEOUT_MS,
  headers: { 'Content-Type': 'application/json' },
});

// Request interceptor — attach JWT Bearer token to every request
client.interceptors.request.use((config) => {
  const token = localStorage.getItem(TOKEN_KEY);
  if (token) {
    config.headers['Authorization'] = `Bearer ${token}`;
  }
  return config;
});

// Response interceptor — normalize error shapes into ApiError
client.interceptors.response.use(
  (response) => response,
  (error: AxiosError<ApiErrorPayload>) => {
    if (error.response) {
      const { status, data } = error.response;
      // Clear stored tokens when they are rejected so the app re-authenticates
      if (status === 401) {
        localStorage.removeItem(TOKEN_KEY);
        localStorage.removeItem(REFRESH_KEY);
      }
      throw new ApiError(
        data?.detail ?? `HTTP ${status} error`,
        data?.code,
        status,
      );
    }
    if (error.code === 'ECONNABORTED') {
      throw new ApiError(
        'The request timed out. The server may be busy — please try again.',
        'TIMEOUT',
        408,
      );
    }
    throw new ApiError(
      'Network error. Check your connection and try again.',
      'NETWORK_ERROR',
      0,
    );
  },
);

// ---------------------------------------------------------------------------
// Typed API surface
// ---------------------------------------------------------------------------

export const api = {
  // ── Auth ────────────────────────────────────────────────────────────────

  login: async (username: string, password: string): Promise<TokenResponse> => {
    const { data } = await client.post<TokenResponse>('/auth/login', { username, password });
    return data;
  },

  register: async (username: string, email: string, password: string): Promise<UserResponse> => {
    const { data } = await client.post<UserResponse>('/auth/register', { username, email, password });
    return data;
  },

  getMe: async (): Promise<UserResponse> => {
    const { data } = await client.get<UserResponse>('/auth/me');
    return data;
  },

  // ── Reviews ─────────────────────────────────────────────────────────────

  submitReview: async (code: string, language: string): Promise<ReviewResponse> => {
    const { data } = await client.post<ReviewResponse>('/api/v1/reviews/submit', {
      code,
      language,
    });
    return data;
  },

  getReview: async (reviewId: string): Promise<ReviewResponse> => {
    const { data } = await client.get<ReviewResponse>(`/api/v1/reviews/${reviewId}`);
    return data;
  },

  getHistory: async (limit = 20, offset = 0): Promise<ReviewHistoryItem[]> => {
    const { data } = await client.get<ReviewHistoryItem[]>('/api/v1/reviews/history', {
      params: { limit, offset },
    });
    return data;
  },

  deleteReview: async (reviewId: string): Promise<void> => {
    await client.delete(`/api/v1/reviews/${reviewId}`);
  },

  // ── Analytics ───────────────────────────────────────────────────────────

  getAnalytics: async (days = 30): Promise<AnalyticsData> => {
    const { data } = await client.get<AnalyticsData>('/api/v1/analytics', {
      params: { days },
    });
    return data;
  },

  exportAnalyticsCsv: async (days = 30): Promise<void> => {
    const response = await client.get('/api/v1/analytics/export', {
      params: { days },
      responseType: 'blob',
    });
    const url = URL.createObjectURL(new Blob([response.data], { type: 'text/csv' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = `analytics_${days}d.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  },
} as const;

import { useState, useCallback, useRef } from 'react';
import { api, ApiError } from '../services/api';
import type { ReviewResponse } from '../types';

// ---------------------------------------------------------------------------
// Retry helper
// ---------------------------------------------------------------------------

async function retryWithBackoff<T>(
  fn: () => Promise<T>,
  maxAttempts: number,
  baseDelayMs: number,
): Promise<T> {
  let lastError: unknown;
  for (let attempt = 0; attempt < maxAttempts; attempt++) {
    try {
      return await fn();
    } catch (err) {
      lastError = err;
      // Don't retry on client-side errors (4xx) — they won't improve with retries
      if (err instanceof ApiError && err.status >= 400 && err.status < 500) throw err;
      if (attempt < maxAttempts - 1) {
        await new Promise((resolve) =>
          setTimeout(resolve, baseDelayMs * 2 ** attempt),
        );
      }
    }
  }
  throw lastError;
}

// ---------------------------------------------------------------------------
// State shape
// ---------------------------------------------------------------------------

interface ReviewState {
  data: ReviewResponse | null;
  isLoading: boolean;
  error: string | null;
}

interface UseReviewCodeReturn extends ReviewState {
  submitReview: (code: string, language: string) => Promise<void>;
  clearResult: () => void;
}

// ---------------------------------------------------------------------------
// Hook
// ---------------------------------------------------------------------------

export function useReviewCode(): UseReviewCodeReturn {
  const [state, setState] = useState<ReviewState>({
    data: null,
    isLoading: false,
    error: null,
  });

  // Session-scoped in-memory cache: key = "language::code"
  // Avoids redundant network calls for identical submissions within a session.
  const cache = useRef<Map<string, ReviewResponse>>(new Map());

  const submitReview = useCallback(async (code: string, language: string) => {
    const cacheKey = `${language}::${code}`;
    const cached = cache.current.get(cacheKey);

    if (cached) {
      setState({ data: cached, isLoading: false, error: null });
      return;
    }

    setState({ data: null, isLoading: true, error: null });

    try {
      const result = await retryWithBackoff(
        () => api.submitReview(code, language),
        3,   // max 3 attempts
        800, // 800 ms → 1.6 s → 3.2 s
      );
      cache.current.set(cacheKey, result);
      setState({ data: result, isLoading: false, error: null });
    } catch (err) {
      const message =
        err instanceof ApiError
          ? err.message
          : 'An unexpected error occurred. Please try again.';
      setState({ data: null, isLoading: false, error: message });
    }
  }, []);

  const clearResult = useCallback(() => {
    setState({ data: null, isLoading: false, error: null });
  }, []);

  return { ...state, submitReview, clearResult };
}

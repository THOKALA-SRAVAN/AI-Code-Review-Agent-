import React, { useEffect, useState } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { ArrowLeft, Loader2, AlertCircle } from 'lucide-react';
import ReviewResults from '../components/ReviewResults';
import { api, ApiError } from '../services/api';
import type { ReviewResponse } from '../types';

export default function ReviewPage(): React.ReactElement {
  const { reviewId } = useParams<{ reviewId: string }>();
  const navigate = useNavigate();
  const [review, setReview] = useState<ReviewResponse | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!reviewId) return;
    setIsLoading(true);
    api.getReview(reviewId)
      .then((data) => setReview(data))
      .catch((err) => {
        const msg = err instanceof ApiError ? err.message : 'Failed to load review.';
        setError(msg);
      })
      .finally(() => setIsLoading(false));
  }, [reviewId]);

  return (
    <div className="mx-auto max-w-4xl px-4 py-8">
      <button
        type="button"
        onClick={() => navigate(-1)}
        className="mb-6 flex items-center gap-1.5 text-sm text-slate-500 hover:text-slate-700 dark:hover:text-slate-300"
      >
        <ArrowLeft className="h-4 w-4" aria-hidden />
        Back
      </button>

      {isLoading && (
        <div className="flex items-center justify-center py-20">
          <Loader2 className="h-8 w-8 animate-spin text-indigo-500" aria-hidden />
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-700 dark:border-red-800 dark:bg-red-900/20 dark:text-red-300"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          {error}
        </div>
      )}

      {review && (
        <ReviewResults review={review} onClear={() => navigate('/')} />
      )}
    </div>
  );
}

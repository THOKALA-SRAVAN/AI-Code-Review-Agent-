import React from 'react';
import CodeReviewForm from '../components/CodeReviewForm';
import ReviewResults from '../components/ReviewResults';
import { useReviewCode } from '../hooks/useReviewCode';
import type { Language } from '../types';

export default function Dashboard(): React.ReactElement {
  const { data, isLoading, error, submitReview, clearResult } = useReviewCode();

  const handleSubmit = async (code: string, language: Language): Promise<void> => {
    await submitReview(code, language);
  };

  return (
    <div className="mx-auto max-w-4xl px-4 py-8">
      {data ? (
        <ReviewResults review={data} onClear={clearResult} />
      ) : (
        <CodeReviewForm
          onSubmit={handleSubmit}
          isLoading={isLoading}
          error={error}
        />
      )}
    </div>
  );
}

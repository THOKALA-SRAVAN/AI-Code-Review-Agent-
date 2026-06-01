import React from 'react';
import { useNavigate } from 'react-router-dom';
import ReviewHistory from '../components/ReviewHistory';

export default function HistoryPage(): React.ReactElement {
  const navigate = useNavigate();

  return (
    <div className="mx-auto max-w-4xl px-4 py-8">
      <ReviewHistory
        onSelectReview={(id) => navigate(`/review/${id}`)}
      />
    </div>
  );
}

import React, { useState, useEffect, useCallback } from 'react';
import {
  History,
  Trash2,
  ChevronLeft,
  ChevronRight,
  Loader2,
  AlertCircle,
  Clock,
  Code2,
  ExternalLink,
} from 'lucide-react';
import { api, ApiError } from '../services/api';
import type { ReviewHistoryItem } from '../types';

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

const PAGE_SIZE = 10;

function formatDate(iso: string): string {
  try {
    return new Intl.DateTimeFormat(undefined, {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    }).format(new Date(iso));
  } catch {
    return iso;
  }
}

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

interface ReviewHistoryProps {
  onSelectReview?: (reviewId: string) => void;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export default function ReviewHistory({ onSelectReview }: ReviewHistoryProps): React.ReactElement {
  const [items, setItems] = useState<ReviewHistoryItem[]>([]);
  const [page, setPage] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  const fetchPage = useCallback(async (pageIdx: number) => {
    setIsLoading(true);
    setError(null);
    try {
      const data = await api.getHistory(PAGE_SIZE + 1, pageIdx * PAGE_SIZE);
      setHasMore(data.length > PAGE_SIZE);
      setItems(data.slice(0, PAGE_SIZE));
      setPage(pageIdx);
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : 'Failed to load review history. Please try again.';
      setError(msg);
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    void fetchPage(0);
  }, [fetchPage]);

  const handleDelete = useCallback(
    async (reviewId: string) => {
      setDeletingId(reviewId);
      try {
        await api.deleteReview(reviewId);
        // Re-fetch current page; if it becomes empty, go back one page
        const nextItems = items.filter((i) => i.review_id !== reviewId);
        if (nextItems.length === 0 && page > 0) {
          await fetchPage(page - 1);
        } else {
          await fetchPage(page);
        }
      } catch (err) {
        const msg =
          err instanceof ApiError ? err.message : 'Failed to delete review.';
        setError(msg);
      } finally {
        setDeletingId(null);
        setConfirmDeleteId(null);
      }
    },
    [items, page, fetchPage],
  );

  return (
    <div className="flex flex-col gap-4">
      {/* ── Header ── */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <History className="h-5 w-5 text-slate-400" aria-hidden />
          <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-100">
            Review History
          </h2>
        </div>

        <button
          type="button"
          onClick={() => void fetchPage(page)}
          disabled={isLoading}
          className="text-xs text-indigo-600 hover:underline dark:text-indigo-400 disabled:opacity-50"
        >
          Refresh
        </button>
      </div>

      {/* ── Error ── */}
      {error && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700 dark:border-red-800 dark:bg-red-900/20 dark:text-red-300"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          {error}
        </div>
      )}

      {/* ── Loading skeleton ── */}
      {isLoading && (
        <div className="flex flex-col gap-2" aria-busy="true" aria-label="Loading history">
          {Array.from({ length: 5 }).map((_, i) => (
            <div
              key={i}
              className="h-14 animate-pulse rounded-lg bg-slate-100 dark:bg-slate-800"
            />
          ))}
        </div>
      )}

      {/* ── Empty state ── */}
      {!isLoading && !error && items.length === 0 && (
        <div className="flex flex-col items-center gap-3 py-16 text-center">
          <Clock className="h-10 w-10 text-slate-300 dark:text-slate-600" aria-hidden />
          <p className="font-medium text-slate-500 dark:text-slate-400">No reviews yet</p>
          <p className="text-sm text-slate-400 dark:text-slate-500">
            Submit code for review and it will appear here.
          </p>
        </div>
      )}

      {/* ── Table ── */}
      {!isLoading && items.length > 0 && (
        <div className="overflow-hidden rounded-xl border border-slate-200 dark:border-slate-700">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 dark:border-slate-700 dark:bg-slate-800/50">
                <th className="px-4 py-3 text-left font-medium text-slate-500 dark:text-slate-400">
                  Language
                </th>
                <th className="px-4 py-3 text-left font-medium text-slate-500 dark:text-slate-400">
                  Issues
                </th>
                <th className="hidden px-4 py-3 text-left font-medium text-slate-500 dark:text-slate-400 sm:table-cell">
                  Date
                </th>
                <th className="hidden px-4 py-3 text-left font-medium text-slate-500 dark:text-slate-400 xs:table-cell">
                  Cached
                </th>
                <th className="px-4 py-3" />
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
              {items.map((item) => (
                <tr
                  key={item.review_id}
                  className="group transition-colors hover:bg-slate-50 dark:hover:bg-slate-800/40"
                >
                  {/* Language */}
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2">
                      <Code2 className="h-4 w-4 shrink-0 text-slate-400" aria-hidden />
                      <span className="font-medium capitalize text-slate-700 dark:text-slate-300">
                        {item.language}
                      </span>
                    </div>
                  </td>

                  {/* Issue count */}
                  <td className="px-4 py-3">
                    <span
                      className={`inline-block rounded-full px-2 py-0.5 text-xs font-semibold ${
                        item.issue_count === 0
                          ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400'
                          : item.issue_count <= 3
                          ? 'bg-yellow-100 text-yellow-700 dark:bg-yellow-900/30 dark:text-yellow-400'
                          : 'bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400'
                      }`}
                    >
                      {item.issue_count}
                    </span>
                  </td>

                  {/* Date */}
                  <td className="hidden px-4 py-3 text-slate-500 dark:text-slate-400 sm:table-cell">
                    {formatDate(item.created_at)}
                  </td>

                  {/* Cached */}
                  <td className="hidden px-4 py-3 xs:table-cell">
                    {item.cached ? (
                      <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-medium text-amber-700 dark:bg-amber-900/30 dark:text-amber-400">
                        cached
                      </span>
                    ) : (
                      <span className="text-slate-300 dark:text-slate-600">—</span>
                    )}
                  </td>

                  {/* Actions */}
                  <td className="px-4 py-3">
                    <div className="flex items-center justify-end gap-1 opacity-0 transition-opacity group-hover:opacity-100">
                      {/* View */}
                      {onSelectReview && (
                        <button
                          type="button"
                          onClick={() => onSelectReview(item.review_id)}
                          title="View review"
                          className="rounded p-1 text-slate-400 hover:bg-slate-200 hover:text-indigo-600 dark:hover:bg-slate-700 dark:hover:text-indigo-400"
                        >
                          <ExternalLink className="h-4 w-4" aria-hidden />
                        </button>
                      )}

                      {/* Delete with confirmation */}
                      {confirmDeleteId === item.review_id ? (
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            onClick={() => void handleDelete(item.review_id)}
                            disabled={deletingId === item.review_id}
                            className="rounded bg-red-500 px-2 py-0.5 text-[11px] font-medium text-white hover:bg-red-600 disabled:opacity-50"
                          >
                            {deletingId === item.review_id ? (
                              <Loader2 className="h-3 w-3 animate-spin" aria-hidden />
                            ) : (
                              'Confirm'
                            )}
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmDeleteId(null)}
                            className="rounded px-1.5 py-0.5 text-[11px] text-slate-400 hover:text-slate-600 dark:hover:text-slate-300"
                          >
                            Cancel
                          </button>
                        </div>
                      ) : (
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteId(item.review_id)}
                          title="Delete review"
                          className="rounded p-1 text-slate-400 hover:bg-slate-200 hover:text-red-500 dark:hover:bg-slate-700 dark:hover:text-red-400"
                        >
                          <Trash2 className="h-4 w-4" aria-hidden />
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* ── Pagination ── */}
      {!isLoading && (page > 0 || hasMore) && (
        <div className="flex items-center justify-between">
          <button
            type="button"
            onClick={() => void fetchPage(page - 1)}
            disabled={page === 0 || isLoading}
            className="flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium text-slate-600 shadow-sm transition-colors hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
          >
            <ChevronLeft className="h-4 w-4" aria-hidden />
            Previous
          </button>

          <span className="text-sm text-slate-400">Page {page + 1}</span>

          <button
            type="button"
            onClick={() => void fetchPage(page + 1)}
            disabled={!hasMore || isLoading}
            className="flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium text-slate-600 shadow-sm transition-colors hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
          >
            Next
            <ChevronRight className="h-4 w-4" aria-hidden />
          </button>
        </div>
      )}
    </div>
  );
}

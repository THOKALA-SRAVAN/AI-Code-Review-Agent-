import React, { useState, useMemo, useCallback } from 'react';
import {
  CheckCircle2,
  AlertTriangle,
  AlertCircle,
  Info,
  ChevronDown,
  ChevronUp,
  Copy,
  Download,
  Search,
  X,
  Filter,
  Clock,
  Zap,
} from 'lucide-react';
import type { ReviewResponse, Issue, IssueSeverity, IssueCategory } from '../types';

// ---------------------------------------------------------------------------
// Severity helpers
// ---------------------------------------------------------------------------

const SEVERITY_ORDER: IssueSeverity[] = ['critical', 'high', 'medium', 'low', 'info'];

const SEVERITY_CONFIG: Record<
  IssueSeverity,
  { label: string; icon: React.ReactNode; badge: string; row: string }
> = {
  critical: {
    label: 'Critical',
    icon: <AlertCircle className="h-4 w-4" aria-hidden />,
    badge:
      'bg-red-100 text-red-700 border border-red-200 dark:bg-red-900/30 dark:text-red-400 dark:border-red-800',
    row: 'border-l-4 border-red-500 bg-red-50/50 dark:bg-red-900/10',
  },
  high: {
    label: 'High',
    icon: <AlertTriangle className="h-4 w-4" aria-hidden />,
    badge:
      'bg-orange-100 text-orange-700 border border-orange-200 dark:bg-orange-900/30 dark:text-orange-400 dark:border-orange-800',
    row: 'border-l-4 border-orange-400 bg-orange-50/50 dark:bg-orange-900/10',
  },
  medium: {
    label: 'Medium',
    icon: <AlertTriangle className="h-4 w-4" aria-hidden />,
    badge:
      'bg-yellow-100 text-yellow-700 border border-yellow-200 dark:bg-yellow-900/30 dark:text-yellow-400 dark:border-yellow-800',
    row: 'border-l-4 border-yellow-400 bg-yellow-50/50 dark:bg-yellow-900/10',
  },
  low: {
    label: 'Low',
    icon: <Info className="h-4 w-4" aria-hidden />,
    badge:
      'bg-blue-100 text-blue-700 border border-blue-200 dark:bg-blue-900/30 dark:text-blue-400 dark:border-blue-800',
    row: 'border-l-4 border-blue-400 bg-blue-50/50 dark:bg-blue-900/10',
  },
  info: {
    label: 'Info',
    icon: <Info className="h-4 w-4" aria-hidden />,
    badge:
      'bg-slate-100 text-slate-600 border border-slate-200 dark:bg-slate-800 dark:text-slate-400 dark:border-slate-700',
    row: 'border-l-4 border-slate-300 dark:border-slate-600',
  },
};

const CATEGORY_LABELS: Record<IssueCategory, string> = {
  security: 'Security',
  performance: 'Performance',
  style: 'Style',
  bug: 'Bug',
  maintainability: 'Maintainability',
  complexity: 'Complexity',
  documentation: 'Documentation',
};

// ---------------------------------------------------------------------------
// Export helpers
// ---------------------------------------------------------------------------

function exportJson(data: ReviewResponse): void {
  const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `review-${data.review_id.slice(0, 8)}.json`;
  a.click();
  URL.revokeObjectURL(url);
}

function buildMarkdown(data: ReviewResponse): string {
  const lines: string[] = [
    `# Code Review — ${data.review_id.slice(0, 8)}`,
    '',
    `**Status:** ${data.status}`,
    data.processing_time_ms != null
      ? `**Processing time:** ${data.processing_time_ms} ms`
      : '',
    data.cached ? '**Cached:** yes' : '',
    '',
  ];

  if (data.summary) {
    lines.push('## Summary', '', data.summary, '');
  }

  if (data.issues.length === 0) {
    lines.push('## Issues', '', '_No issues found._', '');
  } else {
    lines.push('## Issues', '');
    for (const issue of data.issues) {
      const where = issue.line != null ? ` (line ${issue.line})` : '';
      lines.push(
        `### [${issue.severity.toUpperCase()}] ${issue.message}${where}`,
        '',
        `- **Category:** ${CATEGORY_LABELS[issue.category]}`,
        `- **Confidence:** ${Math.round(issue.confidence * 100)}%`,
      );
      if (issue.suggestion) lines.push(`- **Suggestion:** ${issue.suggestion}`);
      lines.push('');
    }
  }
  return lines.filter((l) => l !== undefined).join('\n');
}

function exportMarkdown(data: ReviewResponse): void {
  const blob = new Blob([buildMarkdown(data)], { type: 'text/markdown' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `review-${data.review_id.slice(0, 8)}.md`;
  a.click();
  URL.revokeObjectURL(url);
}

// ---------------------------------------------------------------------------
// Sub-components
// ---------------------------------------------------------------------------

function SeverityBadge({ severity }: { severity: IssueSeverity }) {
  const cfg = SEVERITY_CONFIG[severity];
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${cfg.badge}`}>
      {cfg.icon}
      {cfg.label}
    </span>
  );
}

function CategoryBadge({ category }: { category: IssueCategory }) {
  return (
    <span className="rounded border border-slate-200 bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium text-slate-500 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-400">
      {CATEGORY_LABELS[category]}
    </span>
  );
}

function IssueRow({ issue }: { issue: Issue }) {
  const [expanded, setExpanded] = useState(false);
  const [copied, setCopied] = useState(false);
  const cfg = SEVERITY_CONFIG[issue.severity];

  const copyIssue = useCallback(async () => {
    const text = [
      `[${issue.severity.toUpperCase()}] ${issue.message}`,
      issue.line != null ? `Line: ${issue.line}` : null,
      `Category: ${CATEGORY_LABELS[issue.category]}`,
      issue.suggestion ? `Suggestion: ${issue.suggestion}` : null,
    ]
      .filter(Boolean)
      .join('\n');
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }, [issue]);

  return (
    <div className={`rounded-lg p-3 ${cfg.row}`}>
      <div className="flex items-start gap-3">
        {/* Toggle */}
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="mt-0.5 shrink-0 text-slate-400 hover:text-slate-600 dark:hover:text-slate-300"
          aria-expanded={expanded}
          aria-label={expanded ? 'Collapse issue' : 'Expand issue'}
        >
          {expanded ? (
            <ChevronUp className="h-4 w-4" aria-hidden />
          ) : (
            <ChevronDown className="h-4 w-4" aria-hidden />
          )}
        </button>

        {/* Main content */}
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <SeverityBadge severity={issue.severity} />
            <CategoryBadge category={issue.category} />
            {issue.line != null && (
              <span className="font-mono text-xs text-slate-500 dark:text-slate-400">
                L{issue.line}
              </span>
            )}
            <span className="ml-auto text-[10px] text-slate-400">
              {Math.round(issue.confidence * 100)}% confidence
            </span>
          </div>

          <p className="mt-1.5 text-sm text-slate-800 dark:text-slate-200">{issue.message}</p>

          {expanded && issue.suggestion && (
            <div className="mt-2 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800 dark:border-emerald-800 dark:bg-emerald-900/20 dark:text-emerald-300">
              <span className="font-medium">Suggestion: </span>
              {issue.suggestion}
            </div>
          )}
        </div>

        {/* Copy */}
        <button
          type="button"
          onClick={() => void copyIssue()}
          title="Copy issue"
          className="shrink-0 text-slate-400 hover:text-slate-600 dark:hover:text-slate-300"
        >
          {copied ? (
            <CheckCircle2 className="h-4 w-4 text-emerald-500" aria-hidden />
          ) : (
            <Copy className="h-4 w-4" aria-hidden />
          )}
        </button>
      </div>
    </div>
  );
}

function SeverityGroup({
  severity,
  issues,
}: {
  severity: IssueSeverity;
  issues: Issue[];
}) {
  const [open, setOpen] = useState(true);
  const cfg = SEVERITY_CONFIG[severity];

  return (
    <section>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center gap-2 rounded-lg px-1 py-1.5 text-left transition-colors hover:bg-slate-100 dark:hover:bg-slate-800"
      >
        <SeverityBadge severity={severity} />
        <span className="text-sm font-medium text-slate-700 dark:text-slate-300">
          {cfg.label}
        </span>
        <span className="rounded-full bg-slate-200 px-1.5 py-0.5 text-xs font-semibold text-slate-600 dark:bg-slate-700 dark:text-slate-300">
          {issues.length}
        </span>
        <span className="ml-auto text-slate-400">
          {open ? (
            <ChevronUp className="h-4 w-4" aria-hidden />
          ) : (
            <ChevronDown className="h-4 w-4" aria-hidden />
          )}
        </span>
      </button>

      {open && (
        <div className="mt-2 flex flex-col gap-2 pl-1">
          {issues.map((issue, idx) => (
            <IssueRow key={idx} issue={issue} />
          ))}
        </div>
      )}
    </section>
  );
}

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

interface ReviewResultsProps {
  review: ReviewResponse;
  onClear: () => void;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export default function ReviewResults({ review, onClear }: ReviewResultsProps): React.ReactElement {
  const [search, setSearch] = useState('');
  const [activeSeverities, setActiveSeverities] = useState<Set<IssueSeverity>>(
    new Set(SEVERITY_ORDER),
  );

  const toggleSeverity = useCallback((s: IssueSeverity) => {
    setActiveSeverities((prev) => {
      const next = new Set(prev);
      if (next.has(s)) {
        next.delete(s);
      } else {
        next.add(s);
      }
      return next;
    });
  }, []);

  const filteredIssues = useMemo(() => {
    const q = search.toLowerCase().trim();
    return review.issues.filter((issue) => {
      if (!activeSeverities.has(issue.severity)) return false;
      if (!q) return true;
      return (
        issue.message.toLowerCase().includes(q) ||
        issue.suggestion?.toLowerCase().includes(q) ||
        issue.category.toLowerCase().includes(q)
      );
    });
  }, [review.issues, activeSeverities, search]);

  const groupedIssues = useMemo(() => {
    const map = new Map<IssueSeverity, Issue[]>();
    for (const sev of SEVERITY_ORDER) map.set(sev, []);
    for (const issue of filteredIssues) {
      map.get(issue.severity)!.push(issue);
    }
    return map;
  }, [filteredIssues]);

  const severityCounts = useMemo(() => {
    const counts: Partial<Record<IssueSeverity, number>> = {};
    for (const issue of review.issues) {
      counts[issue.severity] = (counts[issue.severity] ?? 0) + 1;
    }
    return counts;
  }, [review.issues]);

  const hasIssues = review.issues.length > 0;

  return (
    <div className="flex flex-col gap-6">
      {/* ── Header ── */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-100">
            Review Results
          </h2>
          <p className="mt-0.5 text-sm text-slate-500 dark:text-slate-400">
            {review.issues.length} issue{review.issues.length !== 1 ? 's' : ''} found
            {review.cached && (
              <span className="ml-2 rounded-full bg-amber-100 px-2 py-0.5 text-xs text-amber-700 dark:bg-amber-900/30 dark:text-amber-400">
                cached
              </span>
            )}
            {review.processing_time_ms != null && (
              <span className="ml-2 inline-flex items-center gap-1 text-xs text-slate-400">
                <Clock className="h-3 w-3" aria-hidden />
                {review.processing_time_ms} ms
              </span>
            )}
          </p>
        </div>

        <div className="flex items-center gap-2">
          {/* Export */}
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => exportJson(review)}
              title="Export as JSON"
              className="flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 shadow-sm transition-colors hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
            >
              <Download className="h-3.5 w-3.5" aria-hidden />
              JSON
            </button>
            <button
              type="button"
              onClick={() => exportMarkdown(review)}
              title="Export as Markdown"
              className="flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 shadow-sm transition-colors hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
            >
              <Download className="h-3.5 w-3.5" aria-hidden />
              MD
            </button>
          </div>

          {/* Clear */}
          <button
            type="button"
            onClick={onClear}
            className="flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 shadow-sm transition-colors hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
          >
            <X className="h-3.5 w-3.5" aria-hidden />
            New review
          </button>
        </div>
      </div>

      {/* ── Summary ── */}
      {review.summary && (
        <div className="rounded-xl border border-indigo-200 bg-indigo-50 p-4 dark:border-indigo-800 dark:bg-indigo-900/20">
          <div className="flex items-start gap-2">
            <Zap className="mt-0.5 h-4 w-4 shrink-0 text-indigo-500" aria-hidden />
            <div>
              <p className="text-xs font-semibold uppercase tracking-wide text-indigo-500 dark:text-indigo-400">
                AI Summary
              </p>
              <p className="mt-1 text-sm leading-relaxed text-slate-700 dark:text-slate-300">
                {review.summary}
              </p>
            </div>
          </div>
        </div>
      )}

      {/* ── No issues banner ── */}
      {!hasIssues && (
        <div className="flex flex-col items-center gap-3 rounded-xl border border-emerald-200 bg-emerald-50 py-10 text-center dark:border-emerald-800 dark:bg-emerald-900/20">
          <CheckCircle2 className="h-10 w-10 text-emerald-500" aria-hidden />
          <div>
            <p className="font-semibold text-emerald-700 dark:text-emerald-400">
              No issues found
            </p>
            <p className="mt-1 text-sm text-emerald-600 dark:text-emerald-500">
              Your code looks clean!
            </p>
          </div>
        </div>
      )}

      {/* ── Filters (only when issues exist) ── */}
      {hasIssues && (
        <div className="flex flex-wrap items-center gap-3">
          {/* Search */}
          <div className="relative flex-1 min-w-[200px]">
            <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" aria-hidden />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search issues…"
              className="w-full rounded-lg border border-slate-200 bg-white py-1.5 pl-9 pr-3 text-sm text-slate-700 shadow-sm placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/30 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:placeholder:text-slate-500"
            />
          </div>

          {/* Severity toggles */}
          <div className="flex flex-wrap items-center gap-1.5">
            <Filter className="h-4 w-4 text-slate-400" aria-hidden />
            {SEVERITY_ORDER.map((sev) => {
              const count = severityCounts[sev];
              if (!count) return null;
              const active = activeSeverities.has(sev);
              const cfg = SEVERITY_CONFIG[sev];
              return (
                <button
                  key={sev}
                  type="button"
                  onClick={() => toggleSeverity(sev)}
                  className={`
                    flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-medium transition-opacity
                    ${active ? cfg.badge : 'border border-slate-200 bg-white text-slate-400 dark:border-slate-700 dark:bg-slate-800'}
                  `}
                >
                  {cfg.label}
                  <span className={`rounded-full px-1 ${active ? 'bg-white/40' : 'bg-slate-200 dark:bg-slate-700'}`}>
                    {count}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* ── Issue groups ── */}
      {hasIssues && (
        <div className="flex flex-col gap-5">
          {filteredIssues.length === 0 ? (
            <p className="text-center text-sm text-slate-400">
              No issues match your current filters.
            </p>
          ) : (
            SEVERITY_ORDER.map((sev) => {
              const issues = groupedIssues.get(sev)!;
              if (issues.length === 0) return null;
              return <SeverityGroup key={sev} severity={sev} issues={issues} />;
            })
          )}
        </div>
      )}

      {/* ── Footer meta ── */}
      <p className="text-right text-[11px] text-slate-300 dark:text-slate-600">
        ID: {review.review_id}
      </p>
    </div>
  );
}

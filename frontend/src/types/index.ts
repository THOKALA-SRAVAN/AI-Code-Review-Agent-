// ── Shared domain types — mirror the FastAPI Pydantic schemas ─────────────

export type IssueSeverity = 'critical' | 'high' | 'medium' | 'low' | 'info';

export type IssueCategory =
  | 'security'
  | 'performance'
  | 'style'
  | 'bug'
  | 'maintainability'
  | 'complexity'
  | 'documentation';

export type ReviewStatus = 'processing' | 'completed' | 'failed';

export interface Issue {
  severity: IssueSeverity;
  category: IssueCategory;
  line: number | null;
  message: string;
  suggestion: string | null;
  confidence: number;
}

export interface ReviewResponse {
  review_id: string;
  status: ReviewStatus;
  issues: Issue[];
  summary: string | null;
  processing_time_ms: number | null;
  cached: boolean;
}

export interface ReviewHistoryItem {
  review_id: string;
  language: string;
  issue_count: number;
  cached: boolean;
  created_at: string;
}

// ── UI-only types ──────────────────────────────────────────────────────────

/** Languages shown in the dropdown and sent to the API. */
export type Language =
  | 'python'
  | 'javascript'
  | 'typescript'
  | 'java'
  | 'go'
  | 'rust'
  | 'c++'
  | 'c'
  | 'c#'
  | 'ruby'
  | 'php'
  | 'swift'
  | 'kotlin'
  | 'scala'
  | 'bash'
  | 'sql';

export interface LanguageOption {
  value: Language;
  label: string;
  /** Prism.js grammar key for syntax highlighting. */
  prism: string;
}

export interface ApiErrorPayload {
  detail: string;
  code?: string;
}

export type Theme = 'light' | 'dark' | 'system';

// ── Analytics types — mirror AnalyticsData schema ─────────────────────────

export interface DailyReviewCount {
  date: string;
  count: number;
  cached_count: number;
}

export interface LanguageStat {
  language: string;
  count: number;
}

export interface SeverityStat {
  severity: string;
  count: number;
}

export interface AnalyticsData {
  total_reviews: number;
  total_issues: number;
  avg_processing_time_ms: number | null;
  cache_hit_rate: number;
  reviews_per_day: DailyReviewCount[];
  reviews_by_language: LanguageStat[];
  issues_by_severity: SeverityStat[];
  period_days: number;
}

// ── Auth types ─────────────────────────────────────────────────────────────

export interface TokenResponse {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface UserResponse {
  id: string;
  username: string;
  email: string;
  is_active: boolean;
  created_at: string;
}

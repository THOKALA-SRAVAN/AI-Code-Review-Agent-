import React, { Component, type ReactNode } from 'react';
import {
  BrowserRouter,
  Routes,
  Route,
  NavLink,
  Navigate,
  useLocation,
} from 'react-router-dom';
import { Code2, History, Settings, AlertTriangle, BarChart2, LogOut, User } from 'lucide-react';
import { AuthProvider, useAuth } from './context/AuthContext';
import Dashboard from './pages/Dashboard';
import HistoryPage from './pages/HistoryPage';
import ReviewPage from './pages/ReviewPage';
import SettingsPage from './pages/SettingsPage';
import AnalyticsPage from './pages/AnalyticsPage';
import LoginPage from './pages/LoginPage';
import RegisterPage from './pages/RegisterPage';

// ---------------------------------------------------------------------------
// Error boundary
// ---------------------------------------------------------------------------

interface ErrorBoundaryState {
  hasError: boolean;
  message: string;
}

class ErrorBoundary extends Component<{ children: ReactNode }, ErrorBoundaryState> {
  state: ErrorBoundaryState = { hasError: false, message: '' };

  static getDerivedStateFromError(err: unknown): ErrorBoundaryState {
    return {
      hasError: true,
      message: err instanceof Error ? err.message : String(err),
    };
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="flex min-h-screen flex-col items-center justify-center gap-4 p-8 text-center">
          <AlertTriangle className="h-12 w-12 text-red-500" aria-hidden />
          <h1 className="text-xl font-semibold text-slate-800 dark:text-slate-200">
            Something went wrong
          </h1>
          <p className="max-w-sm text-sm text-slate-500 dark:text-slate-400">
            {this.state.message}
          </p>
          <button
            type="button"
            onClick={() => window.location.reload()}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
          >
            Reload page
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

// ---------------------------------------------------------------------------
// Protected route — redirects to /login when not authenticated
// ---------------------------------------------------------------------------

function ProtectedRoute({ children }: { children: ReactNode }) {
  const { isAuthenticated, isLoading } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return (
      <div className="flex min-h-[calc(100vh-57px)] items-center justify-center">
        <span className="h-8 w-8 animate-spin rounded-full border-4 border-indigo-600/30 border-t-indigo-600" />
      </div>
    );
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  }

  return <>{children}</>;
}

// ---------------------------------------------------------------------------
// Navbar
// ---------------------------------------------------------------------------

const NAV_LINKS = [
  { to: '/', label: 'Review', icon: <Code2 className="h-4 w-4" aria-hidden /> },
  { to: '/history', label: 'History', icon: <History className="h-4 w-4" aria-hidden /> },
  { to: '/analytics', label: 'Analytics', icon: <BarChart2 className="h-4 w-4" aria-hidden /> },
  { to: '/settings', label: 'Settings', icon: <Settings className="h-4 w-4" aria-hidden /> },
];

function Navbar() {
  const location = useLocation();
  const { isAuthenticated, user, logout } = useAuth();

  const isAuthPage =
    location.pathname === '/login' || location.pathname === '/register';

  return (
    <header className="sticky top-0 z-20 border-b border-slate-200 bg-white/90 backdrop-blur dark:border-slate-700 dark:bg-slate-900/90">
      <div className="mx-auto flex max-w-4xl items-center justify-between px-4 py-3">
        {/* Logo */}
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-indigo-600">
            <Code2 className="h-4 w-4 text-white" aria-hidden />
          </div>
          <span className="font-semibold text-slate-900 dark:text-slate-100">AI Review</span>
        </div>

        {/* Nav links — hidden on auth pages */}
        {!isAuthPage && isAuthenticated && (
          <nav className="flex items-center gap-1" aria-label="Main navigation">
            {NAV_LINKS.map(({ to, label, icon }) => {
              const isActive =
                to === '/'
                  ? location.pathname === '/' || location.pathname.startsWith('/review/')
                  : location.pathname.startsWith(to);
              return (
                <NavLink
                  key={to}
                  to={to}
                  end={to === '/'}
                  className={`
                    flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition-colors
                    ${
                      isActive
                        ? 'bg-indigo-50 text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-300'
                        : 'text-slate-600 hover:bg-slate-100 hover:text-slate-800 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200'
                    }
                  `}
                >
                  {icon}
                  <span className="hidden sm:inline">{label}</span>
                </NavLink>
              );
            })}
          </nav>
        )}

        {/* User section */}
        {!isAuthPage && (
          <div className="flex items-center gap-2">
            {isAuthenticated ? (
              <>
                <div className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-sm text-slate-600 dark:text-slate-400">
                  <User className="h-4 w-4" aria-hidden />
                  <span className="hidden max-w-[120px] truncate sm:inline">
                    {user?.username}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={logout}
                  title="Sign out"
                  className="flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-800 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                >
                  <LogOut className="h-4 w-4" aria-hidden />
                  <span className="hidden sm:inline">Sign out</span>
                </button>
              </>
            ) : (
              <NavLink
                to="/login"
                className="rounded-lg bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700"
              >
                Sign in
              </NavLink>
            )}
          </div>
        )}
      </div>
    </header>
  );
}

// ---------------------------------------------------------------------------
// App shell (inside BrowserRouter + AuthProvider)
// ---------------------------------------------------------------------------

function AppShell() {
  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-900 dark:text-slate-100">
      <Navbar />
      <main>
        <Routes>
          {/* Public auth routes */}
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />

          {/* Protected routes */}
          <Route
            path="/"
            element={
              <ProtectedRoute>
                <Dashboard />
              </ProtectedRoute>
            }
          />
          <Route
            path="/history"
            element={
              <ProtectedRoute>
                <HistoryPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/analytics"
            element={
              <ProtectedRoute>
                <AnalyticsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/review/:reviewId"
            element={
              <ProtectedRoute>
                <ReviewPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/settings"
            element={
              <ProtectedRoute>
                <SettingsPage />
              </ProtectedRoute>
            }
          />

          {/* Catch-all */}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  );
}

// ---------------------------------------------------------------------------
// App root
// ---------------------------------------------------------------------------

export default function App(): React.ReactElement {
  return (
    <ErrorBoundary>
      <BrowserRouter>
        <AuthProvider>
          <AppShell />
        </AuthProvider>
      </BrowserRouter>
    </ErrorBoundary>
  );
}

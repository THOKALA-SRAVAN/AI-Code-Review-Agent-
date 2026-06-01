import React, { useState, useCallback, useEffect, useRef } from 'react';
import Editor from 'react-simple-code-editor';
import Prism from 'prismjs';
import 'prismjs/components/prism-python';
import 'prismjs/components/prism-javascript';
import 'prismjs/components/prism-typescript';
import 'prismjs/components/prism-java';
import 'prismjs/components/prism-go';
import 'prismjs/components/prism-rust';
import 'prismjs/components/prism-c';
import 'prismjs/components/prism-cpp';
import 'prismjs/components/prism-csharp';
import 'prismjs/components/prism-ruby';
import 'prismjs/components/prism-markup';
import 'prismjs/components/prism-markup-templating';
import 'prismjs/components/prism-php';
import 'prismjs/components/prism-swift';
import 'prismjs/components/prism-kotlin';
import 'prismjs/components/prism-scala';
import 'prismjs/components/prism-bash';
import 'prismjs/components/prism-sql';
import {
  Code2,
  Send,
  Trash2,
  Loader2,
  AlertCircle,
  Wand2,
  Keyboard,
} from 'lucide-react';
import type { Language, LanguageOption } from '../types';

// ---------------------------------------------------------------------------
// Language registry
// ---------------------------------------------------------------------------

const LANGUAGES: LanguageOption[] = [
  { value: 'python',     label: 'Python',     prism: 'python' },
  { value: 'javascript', label: 'JavaScript', prism: 'javascript' },
  { value: 'typescript', label: 'TypeScript', prism: 'typescript' },
  { value: 'java',       label: 'Java',       prism: 'java' },
  { value: 'go',         label: 'Go',         prism: 'go' },
  { value: 'rust',       label: 'Rust',       prism: 'rust' },
  { value: 'c++',        label: 'C++',        prism: 'cpp' },
  { value: 'c',          label: 'C',          prism: 'c' },
  { value: 'c#',         label: 'C#',         prism: 'csharp' },
  { value: 'ruby',       label: 'Ruby',       prism: 'ruby' },
  { value: 'php',        label: 'PHP',        prism: 'php' },
  { value: 'swift',      label: 'Swift',      prism: 'swift' },
  { value: 'kotlin',     label: 'Kotlin',     prism: 'kotlin' },
  { value: 'scala',      label: 'Scala',      prism: 'scala' },
  { value: 'bash',       label: 'Bash/Shell', prism: 'bash' },
  { value: 'sql',        label: 'SQL',        prism: 'sql' },
];

const MAX_BYTES = 100 * 1024;

// ---------------------------------------------------------------------------
// Heuristic language detection
// ---------------------------------------------------------------------------

function detectLanguage(code: string): Language {
  const trimmed = code.trimStart();
  if (/^(def |class |import |from |if __name__|@)/.test(trimmed)) return 'python';
  if (/^(package |import "|func |type |var )/.test(trimmed))       return 'go';
  if (/^(fn |use |let |impl |pub )/.test(trimmed))                  return 'rust';
  if (/^(public |private |protected |class |import java)/.test(trimmed)) return 'java';
  if (/^(interface |type |enum |const |export )/.test(trimmed))    return 'typescript';
  if (/^(function |const |let |var |import )/.test(trimmed))       return 'javascript';
  if (/^(SELECT|INSERT|UPDATE|DELETE|CREATE|DROP)/i.test(trimmed)) return 'sql';
  if (trimmed.startsWith('#!') || /^(set -|export )/.test(trimmed)) return 'bash';
  return 'python';
}

// ---------------------------------------------------------------------------
// Props
// ---------------------------------------------------------------------------

interface CodeReviewFormProps {
  onSubmit: (code: string, language: Language) => Promise<void>;
  isLoading: boolean;
  error: string | null;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export default function CodeReviewForm({
  onSubmit,
  isLoading,
  error,
}: CodeReviewFormProps): React.ReactElement {
  const [code, setCode] = useState('');
  const [language, setLanguage] = useState<Language>('python');
  const [autoDetect, setAutoDetect] = useState(true);
  const formRef = useRef<HTMLDivElement>(null);

  const byteCount = new TextEncoder().encode(code).length;
  const charCount = code.length;
  const isOverLimit = byteCount > MAX_BYTES;
  const fillPct = Math.min((byteCount / MAX_BYTES) * 100, 100);

  // Auto-detect language when user pastes / types a full snippet
  useEffect(() => {
    if (autoDetect && code.length > 30) {
      setLanguage(detectLanguage(code));
    }
  }, [code, autoDetect]);

  const handleSubmit = useCallback(
    async (e?: React.FormEvent) => {
      e?.preventDefault();
      if (!code.trim() || isLoading || isOverLimit) return;
      await onSubmit(code, language);
    },
    [code, language, isLoading, isOverLimit, onSubmit],
  );

  // Keyboard shortcut: Cmd/Ctrl + Enter submits
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') {
        void handleSubmit();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [handleSubmit]);

  const selectedOption = LANGUAGES.find((l) => l.value === language)!;

  const highlightCode = useCallback(
    (src: string) => {
      const grammar = Prism.languages[selectedOption.prism] ?? Prism.languages.plain;
      return Prism.highlight(src, grammar, selectedOption.prism);
    },
    [selectedOption.prism],
  );

  return (
    <div ref={formRef} className="flex flex-col gap-4">
      {/* ── Toolbar row ── */}
      <div className="flex flex-wrap items-center gap-3">
        {/* Language selector */}
        <div className="flex items-center gap-2">
          <Code2 className="h-4 w-4 text-slate-400" aria-hidden />
          <select
            value={language}
            onChange={(e) => {
              setLanguage(e.target.value as Language);
              setAutoDetect(false);
            }}
            className="
              rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm
              font-medium text-slate-700 shadow-sm
              focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-500/30
              dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200
            "
            aria-label="Programming language"
          >
            {LANGUAGES.map((l) => (
              <option key={l.value} value={l.value}>{l.label}</option>
            ))}
          </select>
        </div>

        {/* Auto-detect toggle */}
        <button
          type="button"
          onClick={() => setAutoDetect((v) => !v)}
          title="Auto-detect language from code"
          className={`
            flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium
            transition-colors
            ${autoDetect
              ? 'border-indigo-300 bg-indigo-50 text-indigo-700 dark:border-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-300'
              : 'border-slate-200 bg-white text-slate-500 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-400'
            }
          `}
        >
          <Wand2 className="h-3.5 w-3.5" aria-hidden />
          Auto-detect
        </button>

        {/* Byte counter — right-aligned */}
        <div className="ml-auto flex items-center gap-2">
          <div className="h-1.5 w-24 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700">
            <div
              className={`h-full rounded-full transition-all ${
                isOverLimit
                  ? 'bg-red-500'
                  : fillPct > 80
                  ? 'bg-amber-400'
                  : 'bg-indigo-500'
              }`}
              style={{ width: `${fillPct}%` }}
            />
          </div>
          <span
            className={`text-xs tabular-nums ${
              isOverLimit ? 'font-semibold text-red-500' : 'text-slate-400'
            }`}
          >
            {charCount.toLocaleString()} chars
          </span>
        </div>
      </div>

      {/* ── Code editor ── */}
      <div
        className={`
          code-editor relative overflow-hidden rounded-xl border transition-colors
          ${isOverLimit
            ? 'border-red-300 dark:border-red-700'
            : 'border-slate-200 dark:border-slate-700'
          }
          bg-[#1e2127] shadow-sm
        `}
      >
        <Editor
          value={code}
          onValueChange={setCode}
          highlight={highlightCode}
          padding={16}
          textareaId="code-input"
          className="min-h-[320px] font-mono text-sm leading-relaxed"
          style={{
            fontFamily: "'JetBrains Mono', 'Fira Code', monospace",
            fontSize: '13px',
            lineHeight: '1.75',
            background: 'transparent',
            minHeight: '320px',
          }}
          textareaClassName="focus:outline-none"
          placeholder={`Paste your ${selectedOption.label} code here…`}
          aria-label="Code to review"
          aria-describedby={isOverLimit ? 'code-size-error' : undefined}
        />

        {/* Line count badge */}
        {code && (
          <span className="absolute bottom-2 right-3 rounded bg-slate-700/70 px-1.5 py-0.5 text-[10px] text-slate-400">
            {code.split('\n').length} lines
          </span>
        )}
      </div>

      {/* Size error */}
      {isOverLimit && (
        <p id="code-size-error" className="flex items-center gap-1.5 text-sm text-red-600 dark:text-red-400">
          <AlertCircle className="h-4 w-4 shrink-0" aria-hidden />
          Code exceeds the 100 KB limit. Please submit a smaller snippet.
        </p>
      )}

      {/* API error */}
      {error && (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700 dark:border-red-800 dark:bg-red-900/20 dark:text-red-300"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden />
          {error}
        </div>
      )}

      {/* ── Action row ── */}
      <div className="flex items-center justify-between gap-3">
        {/* Clear button */}
        <button
          type="button"
          onClick={() => { setCode(''); setAutoDetect(true); }}
          disabled={!code || isLoading}
          className="
            flex items-center gap-2 rounded-lg border border-slate-200 bg-white
            px-4 py-2 text-sm font-medium text-slate-600 shadow-sm
            transition-colors hover:bg-slate-50 hover:text-slate-800
            disabled:cursor-not-allowed disabled:opacity-40
            dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300
            dark:hover:bg-slate-700
          "
        >
          <Trash2 className="h-4 w-4" aria-hidden />
          Clear
        </button>

        <div className="flex items-center gap-3">
          {/* Keyboard hint */}
          <span className="hidden items-center gap-1 text-xs text-slate-400 sm:flex">
            <Keyboard className="h-3.5 w-3.5" aria-hidden />
            <kbd className="rounded border border-slate-200 bg-white px-1 py-0.5 font-mono text-[10px] dark:border-slate-700 dark:bg-slate-800">
              ⌘ Enter
            </kbd>
          </span>

          {/* Submit button */}
          <button
            type="submit"
            onClick={(e) => void handleSubmit(e)}
            disabled={!code.trim() || isLoading || isOverLimit}
            className="
              flex items-center gap-2 rounded-lg bg-indigo-600 px-5 py-2
              text-sm font-semibold text-white shadow-sm
              transition-colors hover:bg-indigo-700
              focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:ring-offset-2
              disabled:cursor-not-allowed disabled:opacity-50
              dark:focus:ring-offset-slate-900
            "
          >
            {isLoading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" aria-hidden />
                Reviewing…
              </>
            ) : (
              <>
                <Send className="h-4 w-4" aria-hidden />
                Review Code
              </>
            )}
          </button>
        </div>
      </div>
    </div>
  );
}

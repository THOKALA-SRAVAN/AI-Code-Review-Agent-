/** @type {import('tailwindcss').Config} */
export default {
  content: [
    './index.html',
    './src/**/*.{js,ts,jsx,tsx}',
  ],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        // Severity-level palette used consistently across badges and borders
        severity: {
          critical: { bg: '#fef2f2', text: '#991b1b', border: '#fecaca', dot: '#ef4444' },
          high:     { bg: '#fff7ed', text: '#9a3412', border: '#fed7aa', dot: '#f97316' },
          medium:   { bg: '#fefce8', text: '#854d0e', border: '#fde68a', dot: '#eab308' },
          low:      { bg: '#eff6ff', text: '#1e40af', border: '#bfdbfe', dot: '#3b82f6' },
          info:     { bg: '#f8fafc', text: '#475569', border: '#e2e8f0', dot: '#94a3b8' },
        },
      },
      fontFamily: {
        mono: [
          'JetBrains Mono',
          'Fira Code',
          'Cascadia Code',
          'ui-monospace',
          'SFMono-Regular',
          'Menlo',
          'Monaco',
          'Consolas',
          'monospace',
        ],
      },
      animation: {
        'spin-slow': 'spin 1.5s linear infinite',
        'fade-in': 'fadeIn 0.2s ease-out',
      },
      keyframes: {
        fadeIn: {
          '0%': { opacity: '0', transform: 'translateY(-4px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' },
        },
      },
    },
  },
  plugins: [],
};

/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  darkMode: 'class',
  theme: {
    extend: {
      colors: {
        surface: '#121414',
        'surface-dim': '#121414',
        'surface-container': '#1e2020',
        'surface-container-low': '#1a1c1c',
        'surface-container-high': '#292a2a',
        'surface-container-highest': '#333535',
        'surface-container-lowest': '#0d0e0f',
        'surface-variant': '#333535',
        'on-surface': '#e3e2e2',
        'on-surface-variant': '#e9bcb9',
        'on-background': '#e3e2e2',
        primary: '#ffb3af',
        'primary-container': '#ff5357',
        'on-primary': '#68000e',
        'on-primary-container': '#5c000b',
        error: '#ffb4ab',
        'error-container': '#93000a',
        'on-error': '#690005',
        'on-error-container': '#ffdad6',
        secondary: '#c8c6c5',
        'secondary-fixed-dim': '#c8c6c5',
        'secondary-container': '#4a4949',
        tertiary: '#c7c6c6',
        'on-tertiary-fixed-variant': '#464747',
        background: '#121414',
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', 'sans-serif'],
        mono: ['JetBrains Mono', 'Consolas', 'monospace'],
        label: ['JetBrains Mono', 'monospace'],
      },
      spacing: {
        gutter: '16px',
        'margin-desktop': '32px',
      },
      maxWidth: {
        container: '1440px',
      },
      animation: {
        scan: 'scan 3s linear infinite',
        'pulse-red': 'pulse-red 2s infinite',
      },
      keyframes: {
        scan: {
          '0%': { transform: 'translateY(-100%)' },
          '100%': { transform: 'translateY(400%)' },
        },
        'pulse-red': {
          '0%': { boxShadow: '0 0 0 0 rgba(255, 83, 87, 0.4)' },
          '70%': { boxShadow: '0 0 0 10px rgba(255, 83, 87, 0)' },
          '100%': { boxShadow: '0 0 0 0 rgba(255, 83, 87, 0)' },
        },
      },
    },
  },
  plugins: [],
};

/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{js,ts,jsx,tsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["Inter", "Noto Sans Telugu", "system-ui", "-apple-system", "sans-serif"],
      },
      colors: {
        surface: {
          bg: "var(--color-bg)",
          card: "var(--color-card)",
          subtle: "var(--color-surface-subtle)",
          border: "var(--color-border)",
        },
        brand: {
          primary: "var(--color-brand)",
          hover: "var(--color-brand-hover)",
          soft: "var(--color-brand-soft)",
        },
        ink: {
          primary: "var(--color-text)",
          secondary: "var(--color-text-secondary)",
        },
      },
    },
  },
  plugins: [],
};

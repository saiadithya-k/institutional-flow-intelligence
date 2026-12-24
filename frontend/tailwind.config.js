/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        obsidian: {
          outer: "#050504",
          bg: "#0b0a09",
          graphite: "#100f0e",
          surface: "#141210",
          elevated: "#1b1815",
          border: "rgba(255, 255, 255, 0.07)",
          copper: "#e07b42",
          amber: "#f59e0b",
          cyan: "#2dd4bf",
          mint: "#3ee08f",
          coral: "#f26b6b",
        },
      },
      fontFamily: {
        sans: ['"Plus Jakarta Sans"', "Inter", "system-ui", "-apple-system", "sans-serif"],
        mono: ['"JetBrains Mono"', "ui-monospace", "SFMono-Regular", "monospace"],
      },
      zIndex: {
        base: "0",
        sticky: "20",
        popover: "30",
        drawer: "40",
        modal: "50",
        toast: "60",
      },
      transitionDuration: {
        fast: "140ms",
        normal: "220ms",
        slow: "340ms",
      },
    },
  },
  plugins: [],
};

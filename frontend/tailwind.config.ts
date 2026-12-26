import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: "class",
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        obsidian: {
          bg: "#07080A",
          dim: "#050608",
          surface: "#0C0E12",
          card: "#11141A",
          high: "#181C24",
          border: "rgba(255,255,255,0.08)",
          text: "#F4F6F8",
          muted: "#9A9FA8",
          outline: "#636A75",
          accent: "#F4F6F8",
          crimson: "#FF4655",
          emerald: "#34D399",
          gold: "#FBBF24",
        },
        arena: {
          bg: "#07080A",
          dim: "#050608",
          surface: "#0C0E12",
          card: "#11141A",
          high: "#181C24",
          highest: "#1F242E",
          border: "rgba(255,255,255,0.08)",
          text: "#F4F6F8",
          muted: "#9A9FA8",
          outline: "#636A75",
          accent: "#F4F6F8",
          primary: "#F4F6F8",
          onPrimary: "#07080A",
          crimson: "#FF4655",
          emerald: "#34D399",
          gold: "#FBBF24",
          goldContainer: "#D97706",
          error: "#FF4655",
          errorBg: "#3F1218",
        },
      },
      fontFamily: {
        display: ["var(--font-sans)", "ui-sans-serif", "system-ui", "sans-serif"],
        sans: ["var(--font-sans)", "ui-sans-serif", "system-ui", "sans-serif"],
        mono: ["var(--font-mono)", "ui-monospace", "monospace"],
      },
      borderRadius: {
        sm: "4px",
        DEFAULT: "6px",
        md: "8px",
        lg: "12px",
      },
    },
  },
  plugins: [],
};

export default config;

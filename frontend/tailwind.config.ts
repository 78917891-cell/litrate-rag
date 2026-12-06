import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        // 偏蓝灰的中性色：比纯灰更干净，和蓝色主色同色系
        ink: {
          50: "#f5f7fb",
          100: "#e9eef6",
          200: "#dbe3ef",
          300: "#bcc9dd",
          400: "#8e9db8",
          500: "#6b7c9c",
          600: "#52617f",
          700: "#3e4a63",
          800: "#2a3346",
          900: "#171d2b",
        },
        // 主色改为明亮的天蓝—宝蓝，呼应成绩页那种蓝白观感
        brand: {
          50: "#eff5ff",
          100: "#dbeafe",
          200: "#bfdbfe",
          300: "#93c5fd",
          400: "#60a5fa",
          500: "#3b82f6",
          600: "#2563eb",
          700: "#1d4ed8",
          800: "#1e40af",
          900: "#1e3a8a",
        },
      },
      fontFamily: {
        sans: ["var(--font-sans)", "system-ui", "PingFang SC", "Microsoft YaHei", "sans-serif"],
        mono: ["ui-monospace", "SFMono-Regular", "Menlo", "Consolas", "monospace"],
      },
      borderRadius: {
        xl: "0.9rem",
        "2xl": "1.15rem",
        "3xl": "1.6rem",
      },
      boxShadow: {
        card: "0 1px 2px rgba(16, 42, 80, .04), 0 10px 28px -16px rgba(16, 42, 80, .24)",
        pop: "0 20px 50px -20px rgba(16, 42, 80, .35)",
        float: "0 10px 26px -12px rgba(37, 99, 235, .55)",
        inset: "inset 0 1px 0 rgba(255, 255, 255, .7)",
      },
      keyframes: {
        fadeUp: {
          "0%": { opacity: "0", transform: "translateY(8px)" },
          "100%": { opacity: "1", transform: "translateY(0)" },
        },
        blink: { "0%,100%": { opacity: "1" }, "50%": { opacity: ".25" } },
        floaty: {
          "0%,100%": { transform: "translateY(0)" },
          "50%": { transform: "translateY(-8px)" },
        },
      },
      animation: {
        fadeUp: "fadeUp .32s ease-out both",
        blink: "blink 1.1s ease-in-out infinite",
        floaty: "floaty 6s ease-in-out infinite",
      },
    },
  },
  plugins: [],
};

export default config;

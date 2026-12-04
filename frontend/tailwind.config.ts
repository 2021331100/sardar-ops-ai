// Scaffold by Sagor. Design tokens belong to Ebratul (ebratul.md): colours read CSS variables from
// src/ui/tokens.css; the fallbacks below are the same token values so the shell renders before tokens land.
// Tailwind's default palette is replaced, not extended: only token colours exist.
import type { Config } from "tailwindcss";

const v = (name: string, fallback: string) => `var(--${name}, ${fallback})`;

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    colors: {
      transparent: "transparent",
      current: "currentColor",
      white: "#FFFFFF",
      bg: v("bg", "#F7F7F5"),
      surface: v("surface", "#FFFFFF"),
      "surface-2": v("surface-2", "#F1F1EE"),
      border: v("border", "#E2E2DC"),
      "border-strong": v("border-strong", "#C9C9C1"),
      text: v("text", "#1C1F1E"),
      "text-2": v("text-2", "#4A504D"),
      "text-3": v("text-3", "#7A807C"),
      accent: v("accent", "#2F5D50"),
      "accent-hover": v("accent-hover", "#264C41"),
      "accent-soft": v("accent-soft", "#E6EFEB"),
      sev1: v("sev1", "#B42318"),
      "sev1-soft": v("sev1-soft", "#FDECEA"),
      sev2: v("sev2", "#B54708"),
      "sev2-soft": v("sev2-soft", "#FEF3E2"),
      sev3: v("sev3", "#475467"),
      "sev3-soft": v("sev3-soft", "#EEF1F4"),
      ok: v("ok", "#2E7D4F"),
      "ok-soft": v("ok-soft", "#E8F3EC"),
      info: v("info", "#1F5FA8"),
    },
    fontFamily: {
      sans: ['"IBM Plex Sans"', "system-ui", "sans-serif"],
      mono: ['"IBM Plex Mono"', "ui-monospace", "monospace"],
    },
    borderRadius: { none: "0", sm: "4px", DEFAULT: "4px", md: "6px" },
    boxShadow: { none: "none", dialog: "0 8px 24px rgba(0,0,0,.12)" },
    extend: {
      fontSize: { xs: ["12px", "16px"], sm: ["13px", "20px"], base: ["13px", "20px"], md: ["15px", "22px"], lg: ["20px", "28px"] },
    },
  },
  plugins: [],
} satisfies Config;

/**
 * Tailwind v3 preset with the same class names as theme.css (v4).
 * Only needed if the app is pinned to Tailwind 3:
 *
 *   // tailwind.config.ts
 *   import uiPreset from "./src/ui/tailwind-preset";
 *   export default { presets: [uiPreset], content: ["./index.html", "./src/**\/*.{ts,tsx}"] };
 *
 * `theme` (not `extend`) replaces Tailwind's defaults, so the default palette,
 * large radii, shadows and type scale are unavailable.
 */
const v = (name: string) => `var(--${name})`;

const colorNames = [
  "bg", "surface", "surface-2", "surface-3", "border", "border-strong", "overlay",
  "text", "text-2", "text-3", "on-accent",
  "accent", "accent-hover", "accent-soft", "accent-border",
  "nav-bg", "nav-surface", "nav-border", "nav-text", "nav-text-strong", "nav-accent",
  "sev1", "sev1-hover", "sev1-soft", "sev1-border", "sev2", "sev2-soft", "sev2-border",
  "sev3", "sev3-soft", "sev3-border", "ok", "ok-soft", "ok-border", "info", "info-soft", "info-border",
] as const;

const colors: Record<string, string> = { transparent: "transparent", current: "currentColor" };
for (const name of colorNames) colors[name] = v(name);

const uiPreset = {
  theme: {
    colors,
    fontFamily: { sans: [v("ui-font-sans")], mono: [v("ui-font-mono")] },
    fontSize: {
      sm: ["12px", { lineHeight: "16px" }],
      base: ["13px", { lineHeight: "20px" }],
      md: ["15px", { lineHeight: "22px" }],
      lg: ["20px", { lineHeight: "28px" }],
    },
    borderRadius: { none: "0", sm: v("radius-control"), md: v("radius-panel"), full: "9999px" },
    boxShadow: { none: "none", control: v("ui-shadow-control"), panel: v("ui-shadow-panel"), dialog: v("ui-shadow-dialog") },
    dropShadow: {},
    blur: {},
  },
};

export default uiPreset;

/**
 * Tailwind v3 preset with the same class names as theme.css (v4).
 * Only needed if the app is pinned to Tailwind 3:
 *
 *   // tailwind.config.ts
 *   import uiPreset from "./src/ui/tailwind-preset";
 *   export default { presets: [uiPreset], content: ["./index.html", "./src/**\/*.{ts,tsx}"] };
 *
 * `theme` (not `extend`) replaces Tailwind's defaults, so the default palette,
 * other radii, shadows and type scale are unavailable; only these tokens exist.
 */
const v = (name: string) => `var(--${name})`;

const colorNames = [
  "bg", "surface", "surface-2", "surface-3", "border", "border-strong", "overlay",
  "text", "text-2", "text-3", "on-accent",
  "accent", "accent-hover", "accent-soft", "accent-soft-hover", "accent-border",
  "nav-bg", "nav-surface", "nav-border", "nav-text", "nav-text-strong", "nav-accent",
  "sev1", "sev1-hover", "sev1-soft", "sev1-border", "sev2", "sev2-soft", "sev2-border",
  "sev3", "sev3-soft", "sev3-border", "ok", "ok-soft", "ok-border", "info", "info-soft", "info-border",
] as const;

/** Section colour families (tokens.css --sec-*): leaf, sky, teal, ochre, plum, indigo, moss, slate. */
export const sectionFamilies = ["leaf", "sky", "teal", "ochre", "plum", "indigo", "moss", "slate"] as const;
const sectionNames = sectionFamilies.flatMap((f) => [`sec-${f}`, `sec-${f}-strong`, `sec-${f}-soft`, `sec-${f}-border`]);

const colors: Record<string, string> = { transparent: "transparent", current: "currentColor" };
for (const name of [...colorNames, ...sectionNames]) colors[name] = v(name);

const uiPreset = {
  theme: {
    colors,
    fontFamily: { sans: [v("ui-font-sans")], mono: [v("ui-font-mono")] },
    fontSize: {
      // 14 secondary · 16 body · 18 section title · 26 page title (HCI: 16px body reads at arm's length)
      sm: ["14px", { lineHeight: "20px" }],
      base: ["16px", { lineHeight: "24px" }],
      md: ["18px", { lineHeight: "26px" }],
      lg: ["26px", { lineHeight: "34px" }],
    },
    borderRadius: { none: "0", badge: v("radius-tag"), sm: v("radius-control"), md: v("radius-panel"), full: "9999px" },
    boxShadow: {
      none: "none", control: v("ui-shadow-control"), panel: v("ui-shadow-panel"),
      raised: v("ui-shadow-raised"), dialog: v("ui-shadow-dialog"),
    },
    dropShadow: {},
    blur: {},
  },
};

export default uiPreset;

// Owner: Sagor (scaffold). The theme is Ebratul's design system: src/ui/tailwind-preset.ts replaces Tailwind's
// defaults (`theme`, not `extend`), so only token colours, the four font sizes and the two radii exist.
import type { Config } from "tailwindcss";
import uiPreset from "./src/ui/tailwind-preset";

export default {
  // The preset object is untyped (src/ui is Ebratul's); its fontSize tuples are valid at run time.
  presets: [uiPreset as unknown as Partial<Config>],
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  plugins: [],
} satisfies Config;

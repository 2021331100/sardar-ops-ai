/**
 * Team-wide guard for PLAN.md §5: scans every .ts/.tsx file under frontend/src
 * for styling that makes the app look AI-generated or bypasses the tokens.
 * Tailwind's theme already removes the default palette, big radii and shadows;
 * this catches what a theme cannot (gradients, blur, emoji, raw colours).
 */
import { describe, expect, it } from "vitest";

// Vite reads the files at test time; no Node APIs needed. Keys are relative to this file.
const files = import.meta.glob<string>(["../../**/*.{ts,tsx}", "!../../**/__tests__/**", "!../../**/*.d.ts"], {
  query: "?raw",
  import: "default",
  eager: true,
});

const forbiddenClass =
  /(?<![\w-])(bg-(gradient|linear|radial|conic)-[\w-]+|(from|via)-(accent|sev\d|ok|info|surface|text|bg)[\w-]*|backdrop-blur[\w-]*|blur-(sm|md|lg|xl|2xl|3xl)|drop-shadow[\w-]*|rounded-(lg|xl|2xl|3xl)|shadow-(sm|md|lg|xl|2xl|inner)|text-(xs|xl|2xl|3xl|4xl|5xl|6xl)|animate-(bounce|ping)|bg-clip-text)(?![\w-])/g;
const emoji = /\p{Extended_Pictographic}/gu;
const aiCopy = /\b(AI[- ]powered|AI magic)\b/gi;
const rawColour = /#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?\b|\b(rgb|rgba|hsl|hsla|oklch)\(/g;

function scan(): string[] {
  const hits: string[] = [];
  for (const [path, source] of Object.entries(files)) {
    const rel = path.replace(/^(\.\.\/)+/, "");
    // Only the design system may hold literal colours (chart fallbacks); features use tokens.
    const insideUi = path.startsWith("../") && !path.startsWith("../../");
    source.split("\n").forEach((text, i) => {
      const add = (rule: string, re: RegExp) => {
        for (const m of text.matchAll(re)) hits.push(`${insideUi ? "ui/" : ""}${rel}:${i + 1}  ${rule}: ${m[0]}`);
      };
      add("forbidden class (PLAN.md §5)", forbiddenClass);
      add("emoji", emoji);
      add("AI badge copy", aiCopy);
      if (!insideUi) add("raw colour outside src/ui", rawColour);
    });
  }
  return hits;
}

describe("style guard", () => {
  it("scans the frontend sources", () => {
    expect(Object.keys(files).length).toBeGreaterThan(10);
  });

  it("finds no forbidden styling in frontend/src", () => {
    expect(scan()).toEqual([]);
  });
});

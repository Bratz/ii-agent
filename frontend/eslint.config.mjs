import { dirname } from "path";
import { fileURLToPath } from "url";
import { FlatCompat } from "@eslint/eslintrc";

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

const compat = new FlatCompat({
  baseDirectory: __dirname,
});

const eslintConfig = [
  ...compat.extends("next/core-web-vitals", "next/typescript"),
  // Banking redirection: primitive-colour enforcement. Phase 2/3 swept all
  // existing primitive Tailwind colours (text-blue-500 etc.) — this rule
  // keeps them out for good. The companion hex-literal rule from the handoff
  // is deliberately omitted for now: ~270 pre-existing inline-style hex
  // colours exist in legacy workflow-canvas code (EnhancedRowboatDashboard,
  // a2ui-surface, rowboat-integration). Add the hex selector below once those
  // files are migrated off inline styles:
  //
  //   { selector: "Literal[value=/^#[0-9a-fA-F]{3,8}$/]",
  //     message: "No hex colours in component code. Use a CSS variable from
  //               design-tokens.css (e.g. var(--color-accent))." }
  {
    files: ["**/*.{ts,tsx,jsx,js}"],
    // Quarantine: _legacy/ is handoff-blessed dead code. EnhancedRowboatDashboard
    // and rowboat/** were slated for Phase 3 quarantine but stayed in place
    // because they're imported by agentic-ui/registry.ts — they still contain
    // ~50 primitive colours from inline-style workflow-canvas code. Remove
    // these ignores once those files migrate onto tokens or move to _legacy/.
    ignores: [
      "**/_legacy/**",
      "**/EnhancedRowboatDashboard.tsx",
      "**/rowboat/**",
      // Office routes — pre-existing WIP not yet migrated onto tokens.
      // ~10 primitive-colour matches. Remove once swept.
      "**/app/office/**",
      "**/*.test.*",
      "node_modules/**",
      ".next/**",
    ],
    rules: {
      "no-restricted-syntax": [
        "error",
        {
          // ESLint AST selectors use a JS-compatible regex inside the
          // `Literal[value=/.../]` form. Inside a JS string literal, the
          // escape that becomes `\b` in the regex is `"\\b"` (two characters).
          // The earlier `"\\\\b"` was four characters in the string → the
          // selector regex saw a literal backslash+b and never matched a
          // word boundary, so the rule silently fired on nothing.
          selector:
            "Literal[value=/\\b(bg|text|border|from|to|via|ring|fill|stroke)-(red|green|blue|purple|yellow|emerald|amber|pink|indigo|cyan|teal|orange|rose|sky|violet|fuchsia)-\\d+/]",
          message:
            "Use semantic colour tokens (text-primary, bg-danger, text-warn, etc.) instead of primitive Tailwind colours. See Banking Direction §2.",
        },
      ],
    },
  },
];

export default eslintConfig;

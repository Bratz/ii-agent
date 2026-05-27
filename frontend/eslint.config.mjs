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
  // Banking redirection — three regression-prevention rules:
  //
  //   1. Primitive Tailwind colours       (Phase 4)   — no text-blue-500 etc.
  //   2. backdrop-blur-* utilities        (Phase 8)   — no glass surfaces
  //   3. Alpha-suffixed surface tokens    (Phase 8)   — no bg-card/80 panels
  //
  // The hex-literal rule from the original handoff is deliberately omitted —
  // ~270 inline-style hex colours exist in legacy workflow-canvas code
  // (EnhancedRowboatDashboard, a2ui-surface, rowboat-integration). Add the
  // hex selector below once those files migrate off inline styles:
  //
  //   { selector: "Literal[value=/^#[0-9a-fA-F]{3,8}$/]",
  //     message: "No hex colours in component code. Use a CSS variable from
  //               design-tokens.css (e.g. var(--color-accent))." }
  //
  // REGEX-ESCAPE LESSON (Phase 5):
  //   ESLint selectors use a JS-compatible regex inside the
  //   `Literal[value=/.../]` form. Inside a JS string literal, the two
  //   characters `\\b` become the regex word-boundary `\b`. The four
  //   characters `\\\\b` become a literal backslash+b and never match.
  //   Use `\\b` here (and not `\\\\b`). Same for `\\d+`.
  //
  // SLASH-ESCAPE LESSON (Phase 8):
  //   The selector parser uses `/` as the regex delimiter and chokes on
  //   both `\/` (premature end of pattern) and `[/]` (unterminated char
  //   class). Encode forward slashes as `\\u002F` — the runtime regex
  //   engine resolves the Unicode escape back to `/` cleanly.
  {
    files: ["**/*.{ts,tsx,jsx,js}"],
    // Quarantined paths: _legacy/ is handoff-blessed dead code.
    // EnhancedRowboatDashboard / rowboat/** still contain ~50 primitive
    // colours from inline-style workflow-canvas code and were deferred in
    // Phase 3. app/office/** is pre-existing user WIP. Remove these ignores
    // once those files migrate onto tokens or move to _legacy/.
    ignores: [
      "**/_legacy/**",
      "**/EnhancedRowboatDashboard.tsx",
      "**/rowboat/**",
      "**/app/office/**",
      "**/*.test.*",
      "node_modules/**",
      ".next/**",
    ],
    rules: {
      "no-restricted-syntax": [
        "error",
        // Rule 1 — Primitive Tailwind colours (Phase 4).
        {
          selector:
            "Literal[value=/\\b(bg|text|border|from|to|via|ring|fill|stroke)-(red|green|blue|purple|yellow|emerald|amber|pink|indigo|cyan|teal|orange|rose|sky|violet|fuchsia)-\\d+/]",
          message:
            "Use semantic colour tokens (text-primary, bg-danger, text-warn, etc.) instead of primitive Tailwind colours. See Banking Direction §2.",
        },
        // Rule 2 — backdrop-blur-* (Phase 8 / Modals 3).
        // Catches: backdrop-blur-sm/md/lg/xl/2xl/3xl, the bare `backdrop-blur`
        // (no suffix), and arbitrary `backdrop-blur-[Xpx]`. Hover/focus/dark
        // variants (hover:backdrop-blur-*) are also caught — there's no
        // legitimate use for backdrop-blur in the banking design.
        {
          selector:
            "Literal[value=/\\bbackdrop-blur(?:-(?:sm|md|lg|xl|2xl|3xl|\\[[^\\]]+\\]))?\\b/]",
          message:
            "No backdrop-blur in component code. Banking direction is flat, hairline-bordered surfaces. Use .surface-1 / .surface-2 / .surface-floating from utilities.css. See Modals Audit §Failure B.",
        },
        // Rule 3 — Alpha-suffixed PANEL surface tokens (Phase 8 / Modals 3).
        // Scoped narrower than the handoff's original list — only the
        // tokens that are genuinely panel-shaped: background/card/popover.
        // The wider list (muted/secondary/primary) was dropped because
        // bg-muted/50 etc. are widely used on chips, badges, and input
        // fills — not panel surfaces. Catching them produced ~160 false
        // positives across legitimate chip/badge code.
        //
        // The (?<!:) lookbehind exempts hover:/focus:/dark: variants.
        // Forward slash encoded as `/` because the ESLint selector
        // parser chokes on both `\/` and `[/]` — see SLASH-ESCAPE LESSON
        // above. Banking direction: panels are opaque on hairline borders,
        // never translucent fills.
        {
          selector:
            "Literal[value=/(?<!:)\\b(?:bg|border)-(?:background|card|popover)\\u002F\\d+\\b/]",
          message:
            "No alpha-suffixed panel surface colours (bg-card/80, bg-background/70, bg-popover/N). Banking panels are opaque on hairline borders. Use `bg-card`, `bg-background`, or one of the .surface-* utilities. Hover states (hover:bg-card/N) are exempt.",
        },
      ],
    },
  },
];

export default eslintConfig;

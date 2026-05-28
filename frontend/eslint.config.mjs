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
  // Banking redirection — five regression-prevention rules:
  //
  //   1. Primitive Tailwind colours       (Phase 4)   — no text-blue-500 etc.
  //   2. backdrop-blur-* utilities        (Phase 8)   — no glass surfaces
  //   3. Alpha-suffixed surface tokens    (Phase 8)   — no bg-card/80 panels
  //   4. bg-gradient-* utilities          (Phase 12)  — no gradients on chrome
  //   5. Arbitrary RGBA shadows           (Phase 12)  — no bespoke rgba()
  //                                                     shadows on UI controls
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
        // Catches: backdrop-blur-sm/md/lg/xl/2xl/3xl and arbitrary [Xpx].
        // Hover/focus/dark variants (hover:backdrop-blur-*) also caught —
        // there's no legitimate use for backdrop-blur in the banking design.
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
        // The forward slash is encoded as `/` because the ESLint
        // selector parser uses `/` as the regex delimiter and chokes on
        // both `\/` (premature end) and `[/]` (unterminated char class).
        // The runtime regex engine resolves `/` back to `/` cleanly.
        // Banking direction: panels are opaque on hairline borders, never
        // translucent fills.
        {
          selector:
            "Literal[value=/(?<!:)\\b(?:bg|border)-(?:background|card|popover)\\u002F\\d+\\b/]",
          message:
            "No alpha-suffixed panel surface colours (bg-card/80, bg-background/70, bg-popover/N). Banking panels are opaque on hairline borders. Use `bg-card`, `bg-background`, or one of the .surface-* utilities. Hover states (hover:bg-card/N) are exempt.",
        },
        // Rule 4 — bg-gradient-* utilities (Phase 12 / Sidebar & Chatbox 3).
        // Catches: bg-gradient-to-r, bg-gradient-skyblue-lavender,
        // bg-gradient-brand, etc. Variant prefixes also caught — there's
        // no legitimate use for gradients on banking chrome. The
        // `[a-z0-9-]+` catchall makes the whole alternation broad.
        {
          selector:
            "Literal[value=/\\bbg-gradient-(?:to-|from-|via-|brand|primary|skyblue-lavender|[a-z0-9-]+)\\b/]",
          message:
            "No gradient backgrounds. Banking direction is flat surfaces. Use bg-accent / bg-card / bg-muted from design-tokens.",
        },
        // Rule 5 — Arbitrary RGBA shadows (Phase 12 / Sidebar & Chatbox 3).
        // Catches: shadow-[0_4px_10px_rgba(0,0,0,0.2)],
        // shadow-[0_8px_32px_rgba(...)], etc. The chatbox and sidebar
        // both carried bespoke shadows that didn't read in light mode;
        // the token system (shadow-sm/md/lg) is the single source.
        {
          selector:
            "Literal[value=/\\bshadow-\\[[^\\]]*rgba?\\(/]",
          message:
            "No bespoke RGBA shadows. Use shadow-sm / shadow-md / shadow-lg from the token system, or no shadow.",
        },
      ],
    },
  },
];

export default eslintConfig;

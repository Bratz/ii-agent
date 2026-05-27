# Quarantined workflow editors

These files were quarantined on **2026-05-27** as part of the Phase 3 workflow
consolidation (banking-staff visual redirection — see `Claude Code Handoff.md`).

The codebase had **four parallel workflow editors**. The canonical one is
[`rowboat/structured-workflow-builder.tsx`](../rowboat/structured-workflow-builder.tsx)
— it is Tailwind-native, lightest, and the leaf component the others wrap.

## What's in here

| File | Why quarantined |
|---|---|
| `LanggraphWorkflowDesigner.tsx` | Inline-style canvas with hardcoded `hsl(var(--…))` wrapping oklch tokens (silently invalid CSS). No importers in the current codebase. |
| `AgentWorkflowVisualizer.jsx` | JSX (not TSX), defined and exported but never imported. Dead code. |

## What was NOT quarantined (yet)

`rowboat/rowboat-integration.tsx` (3,200 lines, hex palette) and
`EnhancedRowboatDashboard.tsx` (1,600 lines, dark canvas) were *also* slated for
quarantine in the handoff but are currently imported by `agentic-ui/registry.ts`.
Moving them would require restructuring the AG-UI component registry with a
feature flag. Deferred — see the Phase 3 commit body for the call.

## Re-enabling

These files compile if moved back to `frontend/components/`. To keep them in
the quarantine but conditionally render them in user-facing pages, gate JSX
references with:

```tsx
{process.env.NEXT_PUBLIC_ENABLE_LEGACY_WORKFLOWS === "true" && (
  // legacy editor render
)}
```

## Deletion timeline

Quarantined files stay here until one full release cycle confirms nothing
externally references them. Delete after **2026-08-27** if no resurrections.
